# leaky-tests

Names the test that left a process running. For [Blood](https://github.com/anomalyco/blood) packages.

A test starts a server and forgets to stop it. The test passes, the process stays, and some later test fails because the port is taken. `blood test` 0.0.26 says nothing about it:

```text
$ blood test
ok listed=0 picked=3 executed=3 passed=3 failed=0 skipped=0 refused=0

$ leaky-tests
LEAK flaky.leaves a child
  sleep 341
LEAK flaky.leaves another
  sleep 342
LEAKY executed=3 passed=3 failed=0 refused=0 can_start_processes=3 left_running=2
```

**It works in a copy.** It copies the project to a temporary folder, runs the tests there and removes it at the end. It ends only processes working inside that copy, with SIGKILL, so your terminals, editors and servers in the project folder are left alone.

**What it misses:** a process that works outside the copy, in `/`, in another temporary folder or in your real project, because it was started there or because it moved, as many daemons do; one that starts another and ends, over and over, faster than the list of processes can be read; and a command with ` --internal-` in it, which is how Blood starts its own workers.

**If you stop it** with Ctrl-C, the copy stays in your temporary folder, in `.leaky-tests.…`, and a process that a test left there can keep running.

**What the copy costs:** Blood builds again in every new folder, so each run takes as long as the first `blood test` after a clone, and more when something is left running, because it repeats tests. Each run also leaves about 15 MB for a small project in Blood's cache, `~/.cache/blood`, and about 30 MB when something is left running; `blood cache prune --max-gb 1` brings it down to 1 GB. In a workspace, all of it is copied. A test that uses an absolute path to your project works on the original, not on the copy, and can change it. A relative path that leaves the project or workspace is not found.

**Version:** tested with Blood 0.0.26. Blood is pre-alpha and changes without keeping compatibility, so a newer version may break this tool.

## Use

```sh
git clone https://github.com/mateopinto56-go/test-quality-kit.git
cd test-quality-kit/tools/leaky-tests && blood build -o leaky-tests
cd your-package && /path/to/leaky-tests        # extra arguments go to `blood test`
```

Exit code: 0 nothing left behind, 1 a test left a process or a test failed, 2 usage or setup error, otherwise the exit code of `blood test`.

The repeated runs do not use your extra arguments. A leak that needs `--release`, for example, is reported without a name.

## How it works

1. It copies the project and runs the suite once. A process still working inside the copy afterwards was left by a test.
2. If there is none, that is all.
3. If there is one, it looks again a second later and ends what is still there. Ending one can let another start, so it looks until nobody is left, five times at most. Then it repeats only the tests that can start a process, one at a time, and names the ones that do it again.

## Tests

```sh
bash tests/run.sh
```

Needs `ps`; on macOS also `lsof`.
