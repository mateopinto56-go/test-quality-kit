# Changelog

## [v0.4.0](https://github.com/mateopinto56-go/test-quality-kit/releases/tag/v0.4.0) - 2026-12-30

### Added

[`tools/lint-allow`](tools/lint-allow), for [Blood](https://github.com/anomalyco/blood) packages: allows a `blood lint` finding in one place, with a reason, and reports entries that no longer hide anything.

### Fixed

**`tree-bounded-run --log` could empty a file of yours.** It emptied the log file before your command started, so `tree-bounded-run --log data.txt -- sort data.txt` left `data.txt` empty and exited with 0. It happens from v0.1.0 to v0.3.0. Now, if the log is the command itself, one of its arguments (also as `--option=FILE`) or its standard input, nothing runs and it exits with 2. That also refuses a command that writes to its own log by name, once that file exists. A file named inside `sh -c '…'`, a script, `@file` or a folder is not noticed and is still emptied.

`affected-tests` selected no test, gave no warning and exited with 0 in three cases. Now it selects them:

- A deleted file given relative to the current folder, when that folder is not `--root`, as in `affected-tests --root backend $(git diff --name-only)`. A name is now looked up in both folders.
- A test file that reaches the changed module only through a fixture: it imports nothing, and `conftest.py` imports the module. What is loaded before a test file counts now: the `conftest.py` in its folder and in the folders above, the modules named in `pytest_plugins` and the `__init__.py` of its folder and of the folders above. If your `conftest.py` imports most of your code, most changes now select every test below it.
- On a disk that ignores capitals, as on most Macs, a changed file written with other capitals than on the disk: `PKG/core.py` for `pkg/core.py`, or `Requirements.txt` for `requirements.txt`.

`mutate-check` said that every change was noticed when the changed file had to be built again with a tool that is not copied, for example one from `node_modules`. Now the first run, without changes, gives a new date to the files you list, so a build that looks at dates, like `make`, runs there too, and `mutate-check` stops with exit code 2. A build that compares contents is still not noticed.

`mutate-check` in a git hook of a worktree: git commands in your tests went to your repository and not to the one that the test had made, so a test that commits added its commits to your branch. Git tells its hooks where the repository is with variables such as `GIT_DIR`; now they are not passed on.

## [v0.3.0](https://github.com/mateopinto56-go/test-quality-kit/releases/tag/v0.3.0) - 2026-12-29

### Added

`mutate-check` can be used as a step in GitHub Actions: see the README.

### Fixed

`mutate-check` said that every change was noticed when the command only passed the first time, for example because it creates a database outside the project and fails if it is already there. Now, if a change was noticed, it runs the command once more without changes, and stops with exit code 2 if that run does not pass.

If the first run, without changes, goes past the time limit, `mutate-check` now says so and tells you to set a higher `timeout`. Before, it told you to fix the tests. The exit code is still 2.

`affected-tests` on a disk that ignores capitals, as on most Macs: if a changed file and `--root` wrote the same folder with different capitals (`proj` and `Proj`), the file counted as outside, no test was selected and the exit code was 0. Now it is the same folder.

## [v0.2.1](https://github.com/mateopinto56-go/test-quality-kit/releases/tag/v0.2.1) - 2026-12-25

### Fixed

`mutate-check` could say that every change was noticed when nothing had been tested. This happens in v0.1.0 (11 December 2026) and v0.2.0 (23 December 2026).

- **When it happens:** your tests need `.git`, `node_modules`, `.venv` or `venv` inside the project folder. The first run, with the code unchanged, was in your project. The runs with a change were in copies without those folders, so the tests failed there for that reason, and each failure counted as `KILLED`, with exit code 0.
- **What it does now:** the first run is in a copy too. If the tests cannot pass there, it stops with exit code 2 and says which folders are not copied.
- **What to do:** if your tests need one of those folders, do not trust a result of all `KILLED` from those versions. Run it again with this one, and create the folder inside the command: `npm ci && npm test`.

Also fixed:

- A server or another process that the command leaves running is now ended after each run. Before, it could answer the next one with the files of an earlier copy.
- A project that cannot be copied, a file that is not text and a malformed config ended with exit code 1, the code for a survivor. Now they end with 2.

## [v0.2.0](https://github.com/mateopinto56-go/test-quality-kit/releases/tag/v0.2.0) - 2026-12-23

### Fixed

`impossible-log` could write a secret to the log without hiding it. There were five cases:

- A key that starts with `sk-`, when a letter or a digit comes right before it, as in `\nsk-…`, `%3Dsk-…` or colored terminal output. Only in `main`, since 22 December 2026 at 21:37 UTC (commit 69c7598).
- A password or a second `Bearer` key, when it comes after `bearer` and words such as `disk-space-monitor-service.password=…`. Only in `main`, since the same commit.
- The value after a long name that contains `sk-`, such as `risk-engine-prod-api_key=…` or `disk-monitor-service_password=…`. In v0.1.0, and in `main` until the same commit.
- The rest of a `Bearer` key from the first character such as `+`, `/`, `=` or `~`, as in `Authorization: Bearer …+…`. In v0.1.0 and in `main`.
- The rest of a quoted password from an escaped quote, or from the first space if the closing quote is missing, as in `password="one two`. In v0.1.0 and in `main`.

If you used `impossible-log` in v0.1.0 or in a copy of `main`, read your whole log, and do not search only for `sk-`.
If you find a key or a password, revoke it where it was issued and create a new one. Then remove it from the log.
If you shared or committed the log, deleting the text is not enough.

Also fixed:

- `impossible-log` still refuses every entry that v0.1.0 or `main` refused. One case that v0.1.0 stored is now refused, as in `main`: a long key that starts with `sk-` right after a letter or a digit.
- A password made only of lowercase words that starts with disk, task, risk, desk or mask, such as `desk-lamp-orange-river`, stays in sight unless something on the same line, at most 200 characters before it, marks it as a password (`password`, `token`, `=`, `:`, `-p`, a user in a URL). v0.1.0 hid it. To hide it, write `password=` right before it, or remove it.
- `impossible-log rerun` keeps the group and the permissions of the log. While it writes, it keeps a whole copy next to the log. If it is cut short, the next use of `impossible-log` says where the copy is and stops. If it is cut short while it saves that copy, the log is intact, but a hidden file whose name starts with `.impossible-log-` can stay next to it. Delete it.
- `affected-tests` no longer says that a link inside `--root` is outside when `--root` is itself a link.

The notes of the v0.2.0 release list the other changes, such as the new exit codes.
