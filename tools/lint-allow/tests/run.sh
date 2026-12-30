#!/usr/bin/env bash
# Unit tests, then the built tool on copies of example/. Needs `blood` 0.0.26 on PATH.
set -u
here="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"; bad=0
cp "$here"/*.blood "$work"/ && cd "$work" || exit 2
blood test || bad=1
blood build -o lint-allow || exit 2

check() { # NAME EXPECTED_EXIT EXPECTED_LINE ENTRIES [ARGS...]
  local name="$1" want="$2" line="$3" entries="$4"; shift 4
  cp -R "$here/example" "$work/$name"
  if [ -n "$entries" ]; then printf '%s\n' "$entries" > "$work/$name/lint-allow.json"; else mv "$work/$name/lint-allow.json" "$work/$name/off"; fi
  [ "$name" = does_not_compile ] && echo 'broken(' > "$work/$name/a/a.blood"
  out="$(cd "$work/$name" && "$work/lint-allow" "$@" 2>&1)"; code=$?
  if [ "$code" = "$want" ] && grep -qF -- "$line" <<<"$out"; then echo "ok   $name"; else echo "FAIL $name: exit $code, wanted $want and: $line"; echo "$out"; bad=1; fi
}
e() { printf '{"rule":"unused_local","in":"%s","reason":"%s"}' "$1" "${2-r}"; }
check no_file          1 "FAILED shown=2 allowed=0 unused_entries=0" ""
check one_declaration  1 "FAILED shown=1 allowed=1 unused_entries=0" "[$(e lints.a.sum)]"
check the_other_stays  1 "b/b.blood:5" "[$(e lints.a.sum)]"
check one_file         1 "FAILED shown=1 allowed=1 unused_entries=0" "[$(e a/a.blood)]"
check two_folders      0 "ok shown=0 allowed=2 unused_entries=0" "[$(e a/),$(e b/)]"
check unused_entry     1 "entry 3 hides nothing: unused_local in c/ (r)" "[$(e a/),$(e b/),$(e c/)]"
check no_reason        2 "entry 2 needs a reason" "[$(e a/),$(e b/ '')]"
check not_json         2 "not a readable JSON list" "{"
check does_not_compile 2 "[load] rejected syntax_error" "[$(e a/),$(e b/)]"
check dead_flag        2 "flags are not accepted" "[$(e a/),$(e b/)]" --dead
check fix_flag         2 "flags are not accepted" "[$(e a/),$(e b/)]" --fix
# a `blood` that says there is nothing to show, and fails
mkdir "$work/fake"; printf '#!/bin/sh\necho "{\\"schema_version\\":1,\\"findings\\":[]}"; exit %s\n' '$FAKE_EXIT' > "$work/fake/blood"; chmod +x "$work/fake/blood"
real="$PATH"; export FAKE_EXIT
for FAKE_EXIT in 1 2; do PATH="$work/fake:$real"; check "lint_fails_$FAKE_EXIT" 2 "failed without a finding to show" ""; done
exit $bad
