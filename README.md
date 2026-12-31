English | [Español](README.es.md)

# test-quality-kit

Four small tools with no dependencies (Python standard library). They check whether your tests catch a bug, run only the tests that a change affects, cap the memory of a command, and keep a log of the tasks that a worker could not finish.

| Tool | What it does |
| --- | --- |
| `bin/mutate-check` | Mutation testing for any test command: applies each listed change to a **copy** of the project and requires the tests to fail. A mutant that survives means the tests do not protect that rule. |
| `bin/affected-tests` | Chooses only the Python test files that depend on what changed (static import graph, `--since GIT_REF`), and can run them. |
| `bin/tree-bounded-run` | Runs a command with a memory cap on its **whole process tree**, a time limit and bounded console output; the full output goes to a log. |
| `bin/impossible-log` | Append-only log of tasks a worker could not finish (literal prompt, starting commit, failing check and the last 4000 characters of its output) with secret scrubbing, to retry them later with a better model or tool. |
| [`tools/leaky-tests`](tools/leaky-tests) | For [Blood](https://github.com/anomalyco/blood) packages: names the test that left a process running. Written in Blood, built apart from the four Python tools. |
| [`tools/lint-allow`](tools/lint-allow) | For [Blood](https://github.com/anomalyco/blood) packages: allows a `blood lint` finding in one place, with a reason, and reports entries that no longer hide anything. Written in Blood. |

> **`tree-bounded-run` can empty a file that your command reads.** Update if you use v0.1.0 to v0.3.0. Newer versions still empty it if it is only named inside `sh -c '…'`, a script, `@file` or a folder: give `--log` a new file. See [the file you can lose](#the-file-you-can-lose).

## Try it with one command

```sh
uv run -q --script https://raw.githubusercontent.com/mateopinto56-go/test-quality-kit/v0.4.0/bin/tree-bounded-run --max-mem-mb 100 -- python3 -c 'import time; x = bytearray(3 * 10**8); time.sleep(9)'
```

The Python command asks for about 300 MB; `tree-bounded-run` stops it for going over the 100 MB cap and exits with 125. You need [uv](https://docs.astral.sh/uv/); there is nothing to clone.

![Terminal: tree-bounded-run stops a command that goes over 100 MB: exit=125 peak=299MB](docs/demo.gif)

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

Without `--run`, `affected-tests` only lists the affected test files. Exit codes are documented in each tool's `--help` (`tree-bounded-run`: 124 time limit, 125 memory cap, 128 plus the signal number if it is stopped with SIGTERM or SIGHUP, which also ends the command; `mutate-check`: 1 survivors, 2 setup error).

## In GitHub Actions

Copy this to `.github/workflows/mutants.yml`:

```yaml
name: mutants
on: pull_request
permissions:
  contents: read
jobs:
  mutants:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - uses: mateopinto56-go/test-quality-kit@v0.4.0
```

and say in `mutants.json`, at the top of your repository, how to run your tests and what to break:

```json
{
  "command": "python3 -m unittest discover -s tests",
  "mutants": [
    {"name": "adult-boundary", "file": "src/calc.py", "find": ">= 18", "replace": "> 18"}
  ]
}
```

The job fails if your tests still pass with `>= 18` changed to `> 18`: nobody checks age 18. The command can be in any language. Before you use it:

- The tests run in copies of your project: once unchanged, once per change and, if a change was noticed, once more unchanged. If they fail unchanged, the exit code is 2, so they must be able to run again on the same machine, also after a failure.
- The copies leave out `.git`, `node_modules`, `.venv` and `venv`. If your tests need one of them, create it inside the command: `npm ci && npm test`.
- If your tests need packages, install them between the two `uses`, for example `- run: python3 -m pip install pytest`.
- Do not install your own project with `pip install`: the tests could read the original code and not the changed copy. Use `PYTHONPATH=src python3 -m pytest`.
- Each run may take 120 seconds. A change that goes past the limit counts as `KILLED`. The runs without changes may build all the files you list, not only one. For slower tests or builds, add `"timeout": 600` to `mutants.json`.
- For another file name, add `with: {config: ci/mutants.json}`. If it is in a subfolder, as here, say in it where the top of the project is: `"cwd": ".."`.

## The file you can lose

- `tree-bounded-run` empties the `--log` file before your command starts, in every version. v0.1.0 to v0.3.0 do not check whether your command uses it.
- If your command reads that same file, as in `tree-bounded-run --log data.txt -- sort data.txt`, what was in it is lost.
- Since v0.4.0 it exits with 2, and runs nothing, if that file is the command, one of its arguments or its standard input.
- It does not see a file named inside `sh -c '…'`, a script, `@file` or a folder, and still empties it: give `--log` a new file.

## Limits

- `mutate-check` applies the exact text replacements you list; it does not generate mutants for you. It copies the project, so large trees are slow. The copies, also those for the runs without changes, leave out `.git`, `node_modules`, `.venv` and `venv`: if your tests need one, create it inside the command, as in `npm ci && npm test`. After each run it ends what the command left running, but not a process that moved to its own session (`setsid`).
- `affected-tests` is a **static** graph, and it counts what loads before a test file: the `conftest.py` and the `__init__.py` of its folder and of those above, and the modules in `pytest_plugins`, if they are written as text with `=` or `+=`; a variable, `.append` or `.extend` is not seen.
- The `conftest.py` and `__init__.py` files above `--root` are not seen. Dynamic imports, plugins and data files are invisible, so keep a full run in CI.
- Changes to `conftest.py`, `pyproject.toml`, `requirements*.txt` and similar select all tests: anywhere in the repository with `--since`, but only inside `--root` if you name the files.
- `tree-bounded-run` samples memory every `--poll` seconds and can miss a shorter spike; RSS counts shared pages once per process. Memory that the system has compressed (macOS does it with idle processes) or moved to swap is not counted, so a command can use more than `--max-mem-mb` without being stopped.
- `impossible-log` scrubs known secret shapes and refuses entries that still look like a secret, but it cannot guarantee that no sensitive text remains: review entries before sharing them.
- A password made only of lowercase words that starts with disk, task, risk, desk or mask, such as `desk-lamp-orange-river`, stays in sight unless something on the same line, at most 200 characters before it, marks it as a password (`password`, `token`, `=`, `:`, `-p`, a user in a URL). v0.1.0 hid it. To hide it, write `password=` right before it, or remove it.

## Tests

```sh
bash tests/run.sh
```

## License

MIT, see [LICENSE](LICENSE).

---

Want it set up for you? → [We install it for you](https://github.com/mateopinto56-go/agent-ops-toolkit/blob/main/docs/lo-instalamos.md?utm_source=github&utm_medium=readme&utm_campaign=test-quality-kit)
