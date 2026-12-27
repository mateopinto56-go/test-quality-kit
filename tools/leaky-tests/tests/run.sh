#!/usr/bin/env bash
# Unit tests, then the built tool on copies of example/. Needs `blood` 0.0.24 on PATH.
set -u
here="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"; bad=0
cp "$here"/*.blood "$work"/ && cd "$work" || exit 2
blood test || bad=1
blood build -o leaky-tests || exit 2
base="$(cat "$here/example/flaky.blood")"

check() { # NAME EXPECTED_EXIT EXPECTED_TEXT SOURCE
  mkdir -p "$work/$1"; cp "$here/example/package.blood" "$work/$1/"; printf '%s\n' "$4" > "$work/$1/flaky.blood"
  out="$(cd "$work/$1" && "$work/leaky-tests" 2>&1)"; code=$?
  if [ "$code" = "$2" ] && [[ "$out" == *"$3"* ]]; then echo "ok   $1"; else echo "FAIL $1: exit $code, wanted $2 and: $3"; echo "$out"; bad=1; fi
}
leak='sleep 34[12] >/dev/null 2>&1 & '
once='[ -e seen ] || { touch seen; sleep 343 >\/dev\/null 2>\&1 \& }; '
check leaks 1 $'LEAK flaky.leaves a child\n  sleep 341' "$base"
check clean 0 "left_running=0" "$(sed "s#$leak##" <<<"$base")"
check already_ending 0 "left_running=0" "$(sed 's/sleep 34[12]/sleep 0.12/' <<<"$base")"
check only_once 1 "not seen again when tests ran alone" "$(sed "s#sleep 341 >/dev/null 2>&1 & #$once#" <<<"$base")"
check failing_test 1 "FAILED executed=3" "$(sed "s#$leak##; s/exit 0/exit 3/" <<<"$base")"
check does_not_compile 2 "refused=1" "broken("
# A process that leads its own group, as std.sys.SpawnOptions.piped() makes them.
check own_group 1 $'LEAK flaky.leaves a child\n  sleep 345' "$(sed "s#sleep 341 >#perl -e 'setpgrp; exec q(sleep), 345' >#; s#sleep 342 >/dev/null 2>&1 & ##" <<<"$base")"
# On macOS lsof is in /usr/sbin, which is not always on PATH.
bare="$work/bare"; mkdir -p "$bare"; ln -s "$(command -v blood)" "$bare/blood"
(PATH="$bare:/usr/bin:/bin"; check short_path 1 $'LEAK flaky.leaves a child\n  sleep 341' "$base"; exit $bad) || bad=1
# Somebody else's process: new, in the folder, its group leader gone, its parent alive.
mkdir -p "$work/not_ours"; cp "$here/example/package.blood" "$work/not_ours/"
sed "s#$leak##; s/exit 0/sleep 3/" <<<"$base" > "$work/not_ours/flaky.blood"
(cd "$work/not_ours" && exec bash -c 'sleep 1; set -m; true | sleep 346 & wait') & other=$!
out="$(cd "$work/not_ours" && "$work/leaky-tests" 2>&1)"; code=$?
theirs="$(ps -axo pid=,command= | awk '$2 == "sleep" && $3 == 346 {print $1}')"
if [ "$code" = 0 ] && [ -n "$theirs" ]; then echo "ok   not_ours"; else echo "FAIL not_ours: exit $code, wanted 0 and the process alive"; echo "$out"; bad=1; fi
[ -z "$theirs" ] || kill "$theirs"; wait "$other" 2>/dev/null
if ps -axo command= | grep -qE '^sleep 34[1235]$'; then echo "FAIL a process is still running"; bad=1; else echo "ok   nothing left running"; fi
(cd "$work/leaks" && "$work/leaky-tests" --keep > /dev/null 2>&1)
kept="$(ps -axo pid=,command= | awk '$2 == "sleep" && $3 ~ /^34[12]$/ {print $1}')"
if [ "$(wc -w <<<"$kept" | tr -d ' ')" = 2 ]; then echo "ok   keep"; else echo "FAIL keep: wanted 2 processes, got: $kept"; bad=1; fi
for p in $kept; do kill "$p"; done
exit $bad
