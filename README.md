English | [Español](README.es.md)

# test-quality-kit

Four small, dependency-free tools (Python standard library) that make a test suite trustworthy and cheap to run, especially when much of the code is written by automated workers.

| Tool | What it does |
| --- | --- |
| `bin/mutate-check` | Mutation testing for any test command: applies each listed change to a **copy** of the project and requires the tests to fail. A mutant that survives means the tests do not protect that rule. |
| `bin/affected-tests` | Chooses only the Python test files that depend on what changed (static import graph, `--since GIT_REF`), and can run them. |
| `bin/tree-bounded-run` | Runs a command with a memory cap on its **whole process tree**, a time limit and bounded console output; the full output goes to a log. |
| `bin/impossible-log` | Append-only log of tasks a worker could not finish (literal prompt, starting commit, failing check and output) with secret scrubbing, to retry them later with a better model or tool. |

> **Known problem (22 December 2026):** in copies of `main` taken after 21:37 UTC on that day, `impossible-log` can save a key that starts with `sk-` without hiding it. It happens when a letter or a digit comes right before the key, as in `\nsk-…`, `%3Dsk-…` or colored terminal output. v0.1.0 does not have this problem: `git checkout v0.1.0`. If you logged tasks with one of those copies, read your log and replace any key you find in it.

> **Known problem (all versions since v0.1.0):** `tree-bounded-run` empties the `--log` file before your command starts. If your command reads that same file, you lose what was in it. For example, `tree-bounded-run --log data.txt -- sort data.txt` leaves `data.txt` empty and exits with 0. To avoid it, give `--log` the name of a new file, or leave `--log` out: the log then goes to a new temporary file.

## Install

```sh
git clone https://github.com/mateopinto56-go/test-quality-kit.git && cd test-quality-kit && chmod +x bin/*
export PATH="$PWD/bin:$PATH"
```

Python 3.8+ and git. macOS or Linux (`tree-bounded-run` reads `ps`).

## Examples

The first command exits with 1 on purpose: the `adult-boundary` mutant survives because the example tests never check age 18. `npm test` stands for your own test command.

```sh
mutate-check examples/mutants.example.json
affected-tests --since origin/main
affected-tests --since origin/main --run -- python3 -m pytest -q
tree-bounded-run --max-mem-mb 2048 --timeout 600 -- npm test
impossible-log add --task "Flaky upload test" --prompt "Make it deterministic" --check "pytest -q" --output "1 failed"
impossible-log rerun 1 --model model-x --result "passes now"
```

Without `--run`, `affected-tests` only lists the affected test files. Exit codes are documented in each tool's `--help` (`tree-bounded-run`: 124 time limit, 125 memory cap; `mutate-check`: 1 survivors, 2 setup error).

## Limits

- `mutate-check` applies the exact text replacements you list; it does not generate mutants for you. It copies the project, so large trees are slow.
- `affected-tests` is a **static** graph: dynamic imports, plugins and data files are invisible, so keep a full run in CI. Changes to `conftest.py`, `pyproject.toml`, `requirements*.txt` and similar select all tests.
- `tree-bounded-run` samples memory every `--poll` seconds and can miss a shorter spike; RSS counts shared pages once per process.
- `impossible-log` scrubs known secret shapes and refuses entries that still look like a secret, but it cannot guarantee that no sensitive text remains: review entries before sharing them.

## Tests

```sh
bash tests/run.sh
```

## License

MIT, see [LICENSE](LICENSE).

---

Want it set up for you? → [We install it for you](https://github.com/mateopinto56-go/agent-ops-toolkit/blob/main/docs/lo-instalamos.md?utm_source=github&utm_medium=readme&utm_campaign=test-quality-kit)
