# leaky-tests

Names the test that left a process running. For [Blood](https://github.com/anomalyco/blood) packages.

A test starts a server and forgets to stop it. The test passes, the process stays, and some later test fails because the port is taken. `blood test` 0.0.24 says nothing about it:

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

**What it misses:** a process that starts its own group or session (`setsid`, most daemons), and one that changes to a folder outside the project. Neither is reported.

**Version:** written for and tested with Blood 0.0.24. Blood is pre-alpha and changes without keeping compatibility, so a newer version may break this tool.

## Use

```sh
cd tools/leaky-tests && blood build -o leaky-tests
cd your-package && /path/to/leaky-tests        # extra arguments go to `blood test`
```

Exit code: 0 nothing left behind, 1 a test left a process, 2 usage or setup error, otherwise the exit code of `blood test`.

Processes left behind are ended with SIGKILL. `--keep` leaves the ones from the full run alive; those from the repeated runs are always ended.

## How it works

1. It runs the suite once and compares the process list before and after. Blood gives each test its own process group, so a new process whose group leader is gone, working inside the project folder, was left by a test.
2. If there is none, that is all.
3. If there is one, it repeats only the tests that hold the `Process` capability, one at a time, and names the ones that do it again.

A process started from the project folder by something else at that moment, whose parent has already ended, would be taken for a leak.

## Tests

```sh
bash tests/run.sh
```

Needs `ps`; on macOS also `lsof`.

## Compare it yourself

`bench/compare.sh` runs both ways ten times and checks that they name the same tests: this tool, and the by-hand way (each test alone, with the process list before and after).

```sh
bash bench/series.sh /tmp/clean 0 && bash bench/compare.sh /tmp/clean    # nothing left behind
bash bench/series.sh /tmp/leaky 3 && bash bench/compare.sh /tmp/leaky    # three tests leave a process
CAP=60 HAND=1 bash bench/compare.sh /path/to/blood/pkg/walk     # Blood's own tests, at tag v0.0.24
```

With nothing left behind it needs one run of the suite, so it is much faster than running each test alone. When something is left behind it repeats every test that can start a process, and then it is slower than the by-hand way. What it saves there is the work of doing it, not time.
