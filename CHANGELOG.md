# Changelog

## Unreleased

### Fixed

- `impossible-log` hides a key that starts with `sk-` again when a letter or a digit comes right before it, as in `\nsk-…`, `%3Dsk-…` or colored terminal output.
  `main` stopped doing it on 22 December 2026 at 21:37 UTC (commit 69c7598). No released version has this problem, and v0.1.0 hides those keys.
  If you logged tasks with a copy of `main` taken since then and before this fix, read your log and replace any key you find in it.
