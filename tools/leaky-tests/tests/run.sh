#!/usr/bin/env bash
# Unit tests, then the built tool on copies of example/. Needs `blood` 0.0.26 on PATH.
# Every check has its own folder, so four run at a time.
set -u
here="$(cd "$(dirname "$0")/.." && pwd)"
top="$(cd "$(mktemp -d)" && pwd -P)"; work="$top/work"; mkdir -p "$work/log" "$top/real"
# A link, as the temporary folder of macOS is.
ln -s real "$top/tmp"; export TMPDIR="$top/tmp"
cp "$here"/*.blood "$work"/ && cd "$work" || exit 2
blood test || exit 1
blood build -o leaky-tests || exit 2
base="$(cat "$here/example/flaky.blood")"
sleeping() { ps -axo pid=,command= | awk '$2 == "sleep" && $3 ~ /^34[1-7]$/ {print $1}' | sort; }
before="$(sleeping)"

project() { # NAME SOURCE
  mkdir -p "$work/$1"; cp "$here/example/package.blood" "$work/$1/"; printf '%s\n' "$2" > "$work/$1/flaky.blood"
}
run() { # NAME EXPECTED_EXIT EXPECTED_TEXT FOLDER
  local out code
  out="$(cd "$work/$4" && "$work/leaky-tests" 2>&1)"; code=$?
  if [ "$code" = "$2" ] && [[ "$out" == *"$3"* ]]; then echo "ok   $1"; else echo "FAIL $1: exit $code, wanted $2 and: $3"; echo "$out"; fi
}
check() { # NAME EXPECTED_EXIT EXPECTED_TEXT SOURCE
  while [ "$(jobs -rp | wc -l)" -ge 4 ]; do sleep 0.2; done
  project "$1" "$4"; run "$1" "$2" "$3" "$1" > "$work/log/$1" 2>&1 &
}

# Somebody else's processes, started in the project folder while the tests run: a server whose
# script has ended, and a pipeline. Both have to be alive afterwards.
not_ours() {
  project not_ours "$(sed 's#exit 0#sleep 3#' <<<"$base")"
  (cd "$work/not_ours" && exec bash -c 'sleep 1; (sleep 346 &); set -m; true | sleep 346 & wait') > /dev/null 2>&1 & local other=$! theirs
  run not_ours 1 "left_running=2" not_ours
  theirs="$(ps -axo pid=,command= | awk '$2 == "sleep" && $3 == 346 {print $1}')"
  if [ "$(wc -w <<<"$theirs" | tr -d ' ')" = 2 ]; then echo "ok   not_ours_alive"; else echo "FAIL not_ours_alive: wanted two processes, got: $theirs"; fi
  for p in $theirs; do kill "$p"; done; wait "$other"
}
not_ours > "$work/log/not_ours" 2>&1 &

leak='sleep 34[12] >/dev/null 2>&1 & '
once='[ -e seen ] || { touch seen; sleep 343 >\/dev\/null 2>\&1 \& }; '
second='s#sleep 342 >/dev/null 2>&1 & ##'
check leaks 1 $'LEAK flaky.leaves a child\n  sleep 341' "$base"
check clean 0 "left_running=0" "$(sed "s#$leak##" <<<"$base")"
# A process that is there in the first look and gone before the second: it ends 0.7 seconds after `ps` was first asked.
late="$work/late"; mkdir "$late"
cat > "$late/blood" <<EOF
#!/bin/sh
"$(command -v blood)" "\$@"; code=\$?
(while [ ! -e "$late/looked" ]; do sleep 0.05; done; sleep 0.7) >/dev/null 2>&1 &
exit \$code
EOF
printf '#!/bin/sh\n"%s" "$@"; touch "%s/looked"\n' "$(command -v ps)" "$late" > "$late/ps"; chmod +x "$late/blood" "$late/ps"
PATH="$late:$PATH" check already_ending 0 "left_running=0" "$(sed "s#$leak##" <<<"$base")"
# A script that ends and leaves another process, with another number, between the two looks.
for s in 0.8 1.3; do check "new_number_$s" 1 "LEAKY" "$(sed "s#sleep 341 >#(sleep $s; sleep 344 \&) >#; $second" <<<"$base")"; done
check only_once 1 "not seen again when tests ran alone" "$(sed "s#sleep 341 >/dev/null 2>&1 & #$once#" <<<"$base")"
check failing_test 1 "FAILED executed=3" "$(sed "s#$leak##; s/exit 0/exit 3/" <<<"$base")"
check does_not_compile 2 "refused=1" "broken("
# A process that leads its own group, as std.sys.SpawnOptions.piped() makes them, and one that also has a child.
check own_group 1 $'LEAK flaky.leaves a child\n  sleep 345' "$(sed "s#sleep 341 >#perl -e 'setpgrp; exec q(sleep), 345' >#; $second" <<<"$base")"
check with_child 1 "left_running=2" "$(sed "s#sleep 341 >#perl -e 'setpgrp; system q(sleep), 347' >#; $second" <<<"$base")"
# On macOS lsof is in /usr/sbin, which is not always on PATH.
bare="$work/bare"; mkdir -p "$bare"; ln -s "$(command -v blood)" "$bare/blood"
PATH="$bare:/usr/bin:/bin" check short_path 1 $'LEAK flaky.leaves a child\n  sleep 341' "$base"
# A package that needs another one of its workspace: the whole workspace is copied.
project space/pkg/flaky "$(sed 's/exit 0/exit ${helper.zero()}/' <<<"$base")"
echo 'Workspace { members: ["pkg/*"] }' > "$work/space/workspace.blood"
printf 'Package {\n    name: "flaky"\n    deps: [Dep { name: "helper" }]\n    test_caps: [.Process, .Fs, .Env, .Stdio]\n}\n' > "$work/space/pkg/flaky/package.blood"
mkdir "$work/space/pkg/helper"; echo 'Package { name: "helper" }' > "$work/space/pkg/helper/package.blood"
printf 'namespace helper\npub fn zero() -> u64 { 0 }\n' > "$work/space/pkg/helper/helper.blood"
run workspace 1 $'LEAK flaky.leaves a child\n  sleep 341' space/pkg/flaky > "$work/log/workspace" 2>&1 &
wait

{
  if [ -n "$(comm -13 <(echo "$before") <(sleeping))" ]; then echo "FAIL a process is still running"; else echo "ok   nothing left running"; fi
  if ls -d "$TMPDIR"/.leaky-tests.* > /dev/null 2>&1; then echo "FAIL a copy is still there"; else echo "ok   no copy left"; fi
} > "$work/log/z_after"
cat "$work"/log/*
[ "$(cat "$work"/log/* | grep -c '^ok   ')" = 16 ] && ! grep -q '^FAIL' "$work"/log/*
