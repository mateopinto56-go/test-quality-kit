# lint-allow

Allows a `blood lint` rule in one place, with a reason. For [Blood](https://github.com/anomalyco/blood) packages.

`blood-lint.json` in Blood 0.0.26 turns a rule off for the whole workspace, so the next real finding of that rule is hidden too. Only `unmarked_copy` can skip single declarations there. `lint-allow` runs `blood lint` and hides only what you list in `lint-allow.json`:

```json
[
  {"rule": "unused_local", "in": "lints.a.sum", "reason": "kept for the debugger"}
]
```

```text
$ lint-allow
b/b.blood:5:5: warning lint[unused_local] (lints.b.sum): ...
FAILED shown=1 allowed=1 unused_entries=0
```

**What it does not do:** your editor and anyone who runs plain `blood lint` still see every finding. It takes names and files, not the flags of `blood lint`.

An entry hides every finding of that rule in that place, including ones added later, so make the place as small as you can.

**Version:** tested with Blood 0.0.26. Blood is pre-alpha and changes without keeping compatibility, so a newer version may break this tool.

## Entries

- `rule`: the code between brackets, such as `unused_local`.
- `in`: a declaration (`gpu.decode`), a file ending in `.blood` or a folder ending in `/`. Paths are written as `blood lint` prints them.
- `reason`: required. Without it the tool stops with exit code 2.

An entry that hides nothing is reported and fails the run, so forgotten entries come out. An entry for a whole folder stays while one finding is left in it. That check is skipped when you name what to lint, as in `lint-allow a/a.blood`.

A few findings carry no file (some `empty_catch_swallow`, for example). Those can only be allowed by declaration.

Exit code: 0 clean or advice only; 1 a warning or an unused entry; 2 a bad `lint-allow.json`, a flag, or code that does not compile.

## Use

```sh
git clone https://github.com/mateopinto56-go/test-quality-kit.git
cd test-quality-kit/tools/lint-allow && blood build -o lint-allow
cd your-package && /path/to/lint-allow
```

## Tests

```sh
bash tests/run.sh
```
