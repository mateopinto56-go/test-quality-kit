#!/usr/bin/env bash
# Compares leaky-tests with the by-hand way: each test alone, process list before and after.
#   bench/compare.sh PACKAGE_FOLDER...      e.g. pkg/walk pkg/watch of anomalyco/blood at v0.0.24
# REPS (default 10) runs of each; HAND (default REPS) runs of the by-hand way;
# CAP=seconds (default 240) stops one by-hand run and says how far it got.
set -u
tool="$(cd "$(dirname "$0")/.." && pwd)/leaky-tests"; CAP="${CAP:-240}"; REPS="${REPS:-10}"; HAND="${HAND:-$REPS}"; TIMEFORMAT='%R'
tmp="$(mktemp -d)"
left() { ps -axo pid=,pgid=,command= | awk '{p[$1]=1;l[NR]=$0;g[NR]=$2} END{for(i=1;i<=NR;i++) if(!(g[i] in p)) print l[i]}' | sort; }
cwd_of() { readlink "/proc/$1/cwd" 2>/dev/null || lsof -a -d cwd -p "$1" -Fn 2>/dev/null | sed -n 's/^n//p'; }

for dir in "$@"; do
  cd "$dir" || exit 2
  root="$(pwd -P)"; echo "## $dir"
  blood test > "$tmp/warm" 2>&1; echo "blood test exit $?: $(tail -1 "$tmp/warm" | cut -c1-200)"
  for r in $(seq "$REPS"); do
    a="$({ time blood test > /dev/null 2>&1; } 2>&1)"
    b="$({ time "$tool" > "$tmp/ours" 2> /dev/null; } 2>&1)"
    echo "run $r: blood test ${a}s, leaky-tests ${b}s"
  done
  tail -1 "$tmp/ours"
  blood test --list | sed -n 's/ (depth .*//p' > "$tmp/list"
  for r in $(seq "$HAND"); do
    : > "$tmp/hand"; start=$SECONDS; n=0
    while read -r t; do
      [ $((SECONDS - start)) -ge "$CAP" ] && break
      left > "$tmp/a"; blood test -k "$t" --exact < /dev/null > /dev/null 2>&1; left > "$tmp/b"; n=$((n + 1))
      comm -13 "$tmp/a" "$tmp/b" | while read -r pid _; do
        case "$(cwd_of "$pid")" in "$root"|"$root"/*) echo "$t" >> "$tmp/hand"; kill -9 "$pid";; esac
      done
    done < "$tmp/list"
    echo "by hand $r: $((SECONDS - start))s for $n of $(wc -l < "$tmp/list" | tr -d ' ') tests"
  done
  sed -n 's/^LEAK //p' "$tmp/ours" | grep -v '^(' | sort -u > "$tmp/x"; sort -u "$tmp/hand" > "$tmp/y"
  echo "named by leaky-tests: $(wc -l < "$tmp/x" | tr -d ' '), by hand: $(wc -l < "$tmp/y" | tr -d ' ')"
  if cmp -s "$tmp/x" "$tmp/y"; then echo "same names"; else echo "DIFFERENT names"; diff "$tmp/x" "$tmp/y"; fi
  cd "$OLDPWD" || exit 2
done
