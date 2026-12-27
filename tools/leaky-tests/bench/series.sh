#!/usr/bin/env bash
# Writes a package with 40 tests: 8 start a process and LEAKS of those (default 3) leave it running.
#   bench/series.sh FOLDER [LEAKS]
set -eu
mkdir -p "$1"
sed 's/"flaky"/"series"/' "$(dirname "$0")/../example/package.blood" > "$1/package.blood"
{
  sed '/^test "/,$d; s/^namespace flaky/namespace series/' "$(dirname "$0")/../example/flaky.blood"
  for i in $(seq 1 40); do
    if [ "$i" -le 8 ]; then
      run="exit 0"; [ "$i" -gt "${2:-3}" ] || run="sleep 34$i >/dev/null 2>&1 & exit 0"
      printf 'test "process %s" {\n    provide { std.sys.SystemProcess } { let _ = sh("%s")? }\n}\n\n' "$i" "$run"
    else
      printf 'test "plain %s" {\n    assert %su64 + 1 == %su64\n}\n\n' "$i" "$i" "$((i + 1))"
    fi
  done
} > "$1/series.blood"
