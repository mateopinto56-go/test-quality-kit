import sys; sys.dont_write_bytecode = True
import importlib.machinery, importlib.util, json, os, re, shutil, signal, socket, subprocess, tempfile, textwrap, time, unittest
from unittest import mock
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "bin"

for k in [k for k in os.environ if k.startswith("GIT_")]:
    del os.environ[k]  # inside a git hook, the git commands of the tests would write to the repository of the hook
if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
    signal.signal(signal.SIGINT, signal.default_int_handler)  # a script that starts the tests with & leaves Ctrl-C ignored, here and in what they run


def tool(name, *args, cwd=None, env=None):
    return subprocess.run([sys.executable, str(BIN / name), *map(str, args)], capture_output=True, text=True, cwd=cwd, env={**os.environ, **(env or {})}, timeout=120)


def write(root, files):
    for name, content in files.items():
        p = Path(root) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(content))


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(BIN / name))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


# Ends every number that a test looks for in ps, so two runs of these tests on one machine do not see each other.
RUN = "%05d" % (os.getpid() % 100000)


def running(text):
    """True if a command line that contains text is still there after 2 seconds; the sleeps in the tests last much longer."""
    end = time.monotonic() + 2
    while text in subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True, check=True).stdout:
        if time.monotonic() > end:
            return True
        time.sleep(0.1)
    return False


def setUpModule():
    """Every temporary folder of the tests, and of the tools they run, goes inside one that is deleted at the end."""
    tempfile.tempdir = os.environ["TMPDIR"] = tempfile.mkdtemp(prefix="tqk-")


def tearDownModule():  # not addModuleCleanup: Python 3.9 only runs those when this function exists
    shutil.rmtree(tempfile.tempdir, ignore_errors=True)


class MutateCheck(unittest.TestCase):
    def project(self, tests):
        d = Path(tempfile.mkdtemp())
        write(d, {"src/calc.py": "def add(a, b):\n    return a + b\n\ndef is_adult(age):\n    return age >= 18\n",
                  "tests/test_calc.py": tests})
        cfg = {"command": "python3 -m unittest discover -s tests", "timeout": 60, "mutants": [
            {"name": "plus-to-minus", "file": "src/calc.py", "find": "a + b", "replace": "a - b"},
            {"name": "boundary", "file": "src/calc.py", "find": ">= 18", "replace": "> 18"}]}
        (d / "m.json").write_text(json.dumps(cfg))
        return d

    GOOD = "import sys; sys.path.insert(0, 'src')\nimport unittest\nfrom calc import add, is_adult\nclass T(unittest.TestCase):\n    def test_add(self): self.assertEqual(add(2, 3), 5)\n    def test_age(self): self.assertTrue(is_adult(18)); self.assertFalse(is_adult(17))\nif __name__ == '__main__': unittest.main()\n"
    WEAK = GOOD.replace("self.assertTrue(is_adult(18)); ", "")

    def test_shipped_example_runs_and_reports_one_survivor(self):
        r = tool("mutate-check", BIN.parent / "examples" / "mutants.example.json")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr); self.assertIn("1 killed, 1 survived", r.stdout)

    def test_all_killed_exit_0(self):
        d = self.project(self.GOOD)
        r = tool("mutate-check", d / "m.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn("2 killed", r.stdout)

    def test_survivor_exit_1_and_names_it(self):
        d = self.project(self.WEAK)
        r = tool("mutate-check", d / "m.json")
        self.assertEqual(r.returncode, 1); self.assertRegex(r.stdout, r"SURVIVED\s+boundary"); self.assertIn("KILLED", r.stdout)

    def test_original_files_are_never_touched(self):
        d = self.project(self.WEAK)
        before = (d / "src/calc.py").read_text()
        tool("mutate-check", d / "m.json")
        self.assertEqual((d / "src/calc.py").read_text(), before)

    def test_tests_that_need_a_folder_that_is_not_copied_are_a_setup_error(self):
        for folder in (".git", "node_modules", ".venv", "venv"):
            with self.subTest(folder=folder):
                d = self.project(self.WEAK)
                (d / folder).mkdir()
                cfg = json.loads((d / "m.json").read_text()); cfg["command"] = "test -d %s && %s" % (folder, cfg["command"])
                (d / "m.json").write_text(json.dumps(cfg))
                r = tool("mutate-check", d / "m.json")  # every mutant would count as killed, and nothing was tested
                self.assertEqual((r.returncode, r.stdout), (2, "")); self.assertIn("node_modules, .venv and venv are not copied", r.stderr)

    def test_a_server_left_running_does_not_answer_the_next_run(self):
        d = self.project(self.GOOD)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
        write(d, {"server.py": """\
            import http.server, sys
            http.server.HTTPServer.allow_reuse_address = True
            http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), http.server.SimpleHTTPRequestHandler).serve_forever()
            """, "check.py": """\
            import sys, time, urllib.request
            for _ in range(100):
                try:
                    page = urllib.request.urlopen("http://127.0.0.1:%s/page.html" % sys.argv[1], timeout=5).read()
                    sys.exit(b"Shop" not in page)
                except urllib.error.HTTPError:
                    sys.exit(1)
                except OSError:
                    time.sleep(0.1)
            sys.exit(1)
            """, "page.html": "Shop, price 10\n"})
        cfg = {"command": "python3 server.py %d & python3 check.py %d" % (port, port), "timeout": 60,
               "mutants": [{"name": "price", "file": "page.html", "find": "10", "replace": "99"}]}
        (d / "m.json").write_text(json.dumps(cfg))
        r = tool("mutate-check", d / "m.json")  # nobody checks the price
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr); self.assertRegex(r.stdout, r"SURVIVED\s+price")
        self.assertFalse(running("server.py %d" % port))

    def test_what_cannot_be_read_is_a_setup_error_not_a_survivor(self):
        def not_text(d, cfg): (d / "src/calc.py").write_bytes(b"# \xff\nreturn a + b\n")
        def pipe(d, cfg): os.mkfifo(d / "pipe")
        def number(d, cfg): cfg["command"] = 5
        for change in (not_text, pipe, number, None):
            with self.subTest(change=change):
                d = self.project(self.GOOD)
                cfg = json.loads((d / "m.json").read_text()); cfg["command"] = "true"
                if change:
                    change(d, cfg)
                (d / "m.json").write_text(json.dumps(cfg if change else [cfg]))
                r = tool("mutate-check", d / "m.json", env={"PYTHONUTF8": "1"})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("error: ", r.stderr); self.assertNotIn("Traceback", r.stderr)

    def test_failing_baseline_and_missing_text_are_setup_errors(self):
        d = self.project(self.GOOD.replace("5)", "6)"))
        self.assertEqual(tool("mutate-check", d / "m.json").returncode, 2)
        d = self.project(self.GOOD)
        cfg = json.loads((d / "m.json").read_text()); cfg["mutants"][0]["find"] = "no such text"
        (d / "m.json").write_text(json.dumps(cfg))
        r = tool("mutate-check", d / "m.json")
        self.assertEqual(r.returncode, 2); self.assertIn("not found", r.stdout)

    def test_dangling_symlink_in_project_does_not_crash(self):
        d = self.project(self.GOOD)
        os.symlink("nowhere", d / "dangling")
        r = tool("mutate-check", d / "m.json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr); self.assertIn("2 killed", r.stdout)

    def test_unknown_only_is_a_setup_error(self):
        d = self.project(self.GOOD)
        for name in ("plus-to-minsu", ""):
            with self.subTest(name=name):
                r = tool("mutate-check", d / "m.json", "--only", name)
                self.assertEqual(r.returncode, 2)
                self.assertIn("error: no mutant named %r" % name, r.stderr)
                self.assertIn("plus-to-minus", r.stderr)
                self.assertIn("boundary", r.stderr)

    def test_empty_mutants_is_a_config_error(self):
        d = self.project(self.GOOD)
        path = d / "m.json"
        cfg = json.loads(path.read_text())
        cfg["mutants"] = []
        path.write_text(json.dumps(cfg))
        r = tool("mutate-check", path)
        self.assertEqual(r.returncode, 2)
        self.assertIn("error: bad config: no mutants listed", r.stderr)

    def test_only_and_json(self):
        d = self.project(self.WEAK)
        r = tool("mutate-check", d / "m.json", "--only", "plus-to-minus", "--json")
        data = json.loads(r.stdout)
        self.assertEqual([x["name"] for x in data["results"]], ["plus-to-minus"]); self.assertEqual(r.returncode, 0)

    def test_file_outside_the_project_is_a_config_error_and_original_untouched(self):
        outside = Path(tempfile.mkdtemp()) / "victim.txt"; outside.write_text("keep me\n")
        for bad in (str(outside), "../" + outside.parent.name + "/victim.txt", "../../../../../.." + str(outside), "src/../../x"):
            d = self.project(self.GOOD)
            cfg = json.loads((d / "m.json").read_text())
            cfg["mutants"] = [{"name": "evil", "file": bad, "find": "keep", "replace": "gone"}]
            (d / "m.json").write_text(json.dumps(cfg))
            r = tool("mutate-check", d / "m.json")
            self.assertEqual(r.returncode, 2, bad); self.assertIn("inside the project", r.stderr)
            self.assertEqual(outside.read_text(), "keep me\n", bad)

    def test_symlink_escape_is_refused(self):
        outside = Path(tempfile.mkdtemp()) / "victim.txt"; outside.write_text("keep me\n")
        d = self.project(self.GOOD)
        os.symlink(outside, d / "src" / "link.txt")
        cfg = json.loads((d / "m.json").read_text())
        cfg["mutants"] = [{"name": "evil", "file": "src/link.txt", "find": "keep", "replace": "gone"}]
        (d / "m.json").write_text(json.dumps(cfg))
        self.assertEqual(tool("mutate-check", d / "m.json").returncode, 2)
        self.assertEqual(outside.read_text(), "keep me\n")

    def test_path_that_is_inside_the_project_but_outside_the_copy_is_refused(self):
        d = self.project(self.GOOD)
        (d / "src" / "a" / "b").mkdir(parents=True); os.symlink("src/a/b", d / "link")  # in the copy, link is a real folder
        cfg = json.loads((d / "m.json").read_text())
        cfg["mutants"] = [{"name": "evil", "file": "link/../../calc.py", "find": "a + b", "replace": "a - b"}]
        (d / "m.json").write_text(json.dumps(cfg))
        r = tool("mutate-check", d / "m.json")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr); self.assertIn("escapes the project", r.stdout)

    def test_timeout_kills_process_group_and_temp_copy_is_removed(self):
        import glob
        before = set(glob.glob(tempfile.gettempdir() + "/mutate-*"))
        d = self.project(self.GOOD)
        cfg = json.loads((d / "m.json").read_text())
        cfg["command"] = "python3 -m unittest discover -s tests && if grep -q SLOWMARK src/calc.py; then sleep 3142.%s & sleep 3142.%s; fi" % (RUN, RUN)
        cfg["timeout"] = 3
        cfg["mutants"] = [{"name": "slow", "file": "src/calc.py", "find": "a + b", "replace": "a + b  # SLOWMARK"}]
        (d / "m.json").write_text(json.dumps(cfg))
        r = tool("mutate-check", d / "m.json")
        self.assertEqual(r.returncode, 0, r.stdout); self.assertIn("KILLED", r.stdout)
        self.assertEqual(set(glob.glob(tempfile.gettempdir() + "/mutate-*")), before)
        ps = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True).stdout
        self.assertNotIn("sleep 3142." + RUN, ps)

    def test_bad_config(self):
        bad = Path(tempfile.mkdtemp()) / "x.json"; bad.write_text("{}")
        self.assertEqual(tool("mutate-check", bad).returncode, 2)

    def test_mutant_without_find_is_a_setup_error_not_a_survivor(self):
        d = self.project(self.GOOD)
        cfg = json.loads((d / "m.json").read_text()); del cfg["mutants"][0]["find"]
        (d / "m.json").write_text(json.dumps(cfg))
        r = tool("mutate-check", d / "m.json")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_a_baseline_past_the_limit_says_so(self):
        d = self.project(self.GOOD)
        for command, word in (("exec sleep 30.3148", '"timeout"'), ("exit 1", "fix the tests"), ("exit 124", "fix the tests")):
            with self.subTest(command=command):
                cfg = json.loads((d / "m.json").read_text()); cfg.update(command=command, timeout=0.5)
                (d / "m.json").write_text(json.dumps(cfg))
                r = tool("mutate-check", d / "m.json")
                self.assertEqual((r.returncode, r.stdout), (2, "")); self.assertIn(word, r.stderr)
                self.assertEqual("0.5 seconds" in r.stderr, word == '"timeout"')

    def test_a_command_that_only_passes_once_is_not_all_killed(self):
        d = self.project(self.GOOD)
        for command in ("mkdir '%s'" % (d / "once"), "mkdir '%s' || exec sleep 30.3149" % (d / "slow")):
            with self.subTest(command=command):
                cfg = json.loads((d / "m.json").read_text()); cfg.update(command=command, timeout=2)
                (d / "m.json").write_text(json.dumps(cfg))
                r = tool("mutate-check", d / "m.json")
                self.assertEqual((r.returncode, r.stdout), (2, "")); self.assertIn("passed the first time and not the last", r.stderr)

    def test_a_build_that_cannot_run_in_the_copy_is_not_all_killed(self):
        d = self.project(self.GOOD)
        write(d, {"built": ""}); (d / "node_modules").mkdir()
        os.utime(d / "src/calc.py", (1, 1))  # already built: only a changed file is built again, with a tool that is not copied
        cfg = json.loads((d / "m.json").read_text()); cfg["command"] = "[ built -nt src/calc.py ] || [ -d node_modules ]"
        os.utime(d / "built", (2, 2)); (d / "m.json").write_text(json.dumps(cfg))
        r = tool("mutate-check", d / "m.json")
        self.assertEqual((r.returncode, r.stdout), (2, "")); self.assertIn("node_modules", r.stderr)

    def test_a_change_past_the_limit_has_the_code_124(self):
        d = self.project(self.GOOD)
        cfg = json.loads((d / "m.json").read_text()); cfg.update(command="grep -q 'a + b' src/calc.py || exec sleep 30.3150", timeout=1); del cfg["mutants"][1]
        (d / "m.json").write_text(json.dumps(cfg))
        r = tool("mutate-check", d / "m.json", "--json")
        self.assertEqual((r.returncode, [(m["status"], m["exit"]) for m in json.loads(r.stdout)["results"]]), (0, [("killed", 124)]))

    def test_bad_timeout_is_a_config_error_and_nothing_runs(self):
        d = self.project(self.GOOD)
        cfg = json.loads((d / "m.json").read_text()); cfg["command"] = "touch ran"
        for bad in ("60", float("nan"), 0, -1, True):
            with self.subTest(timeout=bad):
                cfg["timeout"] = bad
                (d / "m.json").write_text(json.dumps(cfg))
                r = tool("mutate-check", d / "m.json")
                self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("timeout must be a number", r.stderr)
                self.assertNotIn("Traceback", r.stderr); self.assertFalse((d / "ran").exists())

    def test_timeout_can_be_null_infinite_or_huge(self):
        d = self.project(self.GOOD)
        cfg = json.loads((d / "m.json").read_text()); cfg["command"] = "grep -q 'a + b' src/calc.py"; del cfg["mutants"][1]
        for value in (None, float("inf"), 10 ** 9):
            with self.subTest(timeout=value):
                cfg["timeout"] = value
                (d / "m.json").write_text(json.dumps(cfg))
                r = tool("mutate-check", d / "m.json")
                self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("1 killed", r.stdout)

    def test_git_in_the_tests_does_not_reach_the_repository_of_a_hook(self):
        d = self.project(self.GOOD); repo = Path(tempfile.mkdtemp())
        g = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True, text=True).stdout
        g("init", "-q"); g("commit", "-q", "--allow-empty", "-m", "base")
        cfg = json.loads((d / "m.json").read_text())
        cfg["command"] = "git init -q . && git -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m tests && " + cfg["command"]
        (d / "m.json").write_text(json.dumps(cfg))
        r = tool("mutate-check", d / "m.json", env={"GIT_DIR": str(repo / ".git"), "GIT_INDEX_FILE": str(repo / ".git" / "index")})  # as git does for a hook in a worktree
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertEqual(g("log", "--format=%s"), "base\n")

    def test_command_is_ended_when_the_wait_fails(self):
        m = load("mutate-check")
        with mock.patch.object(m.subprocess.Popen, "wait", side_effect=[RuntimeError("wait failed"), 0]):
            with self.assertRaises(RuntimeError):
                m.run_command("exec sleep 30.3146" + RUN, ".", 5)
        self.assertFalse(running("sleep 30.3146" + RUN))

    def test_nonexistent_cwd_is_a_setup_error_not_a_crash(self):
        d = Path(tempfile.mkdtemp())
        cfg = {"command": "true", "cwd": "does-not-exist", "timeout": 60, "mutants": []}
        (d / "m.json").write_text(json.dumps(cfg))
        r = tool("mutate-check", d / "m.json")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)


    def test_the_block_to_copy_into_github_actions(self):
        root = BIN.parent
        action = (root / "action.yml").read_text()
        default, run = re.search(r"default: (\S+)", action)[1], re.search(r"run: (.+)", action)[1]
        for name in ("README.md", "README.es.md"):
            config = re.search(r"```json\n(.*?)```", (root / name).read_text(encoding="utf-8"), re.S)[1]
            for tests, code, word in ((self.WEAK, 1, "SURVIVED"), (self.GOOD, 0, "KILLED")):
                with self.subTest(readme=name, word=word):
                    d = self.project(tests)
                    (d / default).write_text(config)
                    r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run], cwd=d, capture_output=True, text=True, timeout=120,
                                       env={**os.environ, "GITHUB_ACTION_PATH": str(root), "MUTATE_CHECK_CONFIG": default})
                    self.assertEqual((r.returncode, r.stdout.split()[:2], r.stderr), (code, [word, "adult-boundary"], ""))


class AffectedTests(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        write(self.d, {
            "pkg/__init__.py": "", "pkg/core.py": "VALUE = 1\n", "pkg/util.py": "from . import core\n", "pkg/other.py": "X = 2\n",
            "tests/test_core.py": "from pkg import core\n", "tests/test_util.py": "from pkg.util import *\n", "tests/test_other.py": "import pkg.other\n",
            "tests/test_standalone.py": "import os\n", "requirements.txt": "x\n", "docs/readme.md": "x\n"})

    def pick(self, *files, **kw):
        r = tool("affected-tests", "--root", self.d, *files, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split()

    def test_direct_and_transitive_dependents(self):
        self.assertEqual(self.pick("pkg/core.py"), ["tests/test_core.py", "tests/test_util.py"])
        self.assertEqual(self.pick("pkg/other.py"), ["tests/test_other.py"])

    def test_what_a_conftest_imports_affects_the_tests_below_it(self):
        write(self.d, {"tests/web/conftest.py": "from pkg.util import *\npytest_plugins = ['tests.fix.db', 'pytester']\n", "tests/fix/db.py": "import pkg.other\n",
                       "tests/web/test_page.py": "def test_page(client): client.get('/')\n", "tests/web/deep/test_form.py": "", "tests/webs/test_near.py": ""})
        below = ["tests/web/deep/test_form.py", "tests/web/test_page.py"]
        self.assertEqual(self.pick("pkg/core.py"), ["tests/test_core.py", "tests/test_util.py", *below])
        self.assertEqual(self.pick("pkg/other.py"), ["tests/test_other.py", *below])
        write(self.d, {"conftest.py": "import pkg.core\n"})
        self.assertEqual(self.pick("pkg/core.py"), self.pick("--list-all"))

    def test_every_way_to_write_pytest_plugins(self):
        write(self.d, {"tests/web/test_page.py": "", "tests/fix/db.py": "import pkg.other\n"})
        for line in ("pytest_plugins = 'tests.fix.db'", "pytest_plugins = 'pytester,tests.fix.db'", "pytest_plugins = ('tests.fix.db',)",
                     "pytest_plugins: list[str] = ['tests.fix.db']", "pytest_plugins = []\npytest_plugins += ['tests.fix.db']"):
            with self.subTest(line=line):
                write(self.d, {"tests/web/conftest.py": line + "\n"})
                self.assertEqual(self.pick("pkg/other.py"), ["tests/test_other.py", "tests/web/test_page.py"])
        write(self.d, {"tests/web/conftest.py": "pytest_plugins: list[str]\n"})
        self.assertEqual(self.pick("pkg/other.py"), ["tests/test_other.py"])

    def test_the_init_of_the_folders_above_a_test_counts(self):
        write(self.d, {"checks/__init__.py": "import pkg.other\n", "checks/in/__init__.py": "", "checks/in/test_a.py": "", "checks/out/test_b.py": "", "checks/test_c.py": ""})
        self.assertEqual(self.pick("pkg/other.py"), ["checks/in/test_a.py", "checks/out/test_b.py", "checks/test_c.py", "tests/test_other.py"])
        write(self.d, {"pkg/__init__.py": "from .util import core\n", "pkg/test_in.py": ""})
        r = tool("affected-tests", "--root", self.d / "pkg", self.d / "pkg/core.py")
        self.assertEqual((r.returncode, r.stdout.split()), (0, ["test_in.py"]), r.stderr)  # --root is a package

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_a_link_inside_a_linked_root_is_inside(self):
        write(self.d, {"p/test_b.py": "", "shared/requirements.txt": "x\n"})
        (self.d / "p/requirements.txt").symlink_to("../shared/requirements.txt"); (self.d / "alias").symlink_to("p")
        for path in (self.d / "alias/requirements.txt", "alias/requirements.txt", self.d / "p/requirements.txt"):
            with self.subTest(path=path):
                r = tool("affected-tests", "--root", "alias", path, cwd=self.d)
                self.assertEqual((r.returncode, r.stdout.split(), r.stderr), (0, ["test_b.py"], ""))
        self.assertEqual(tool("affected-tests", "--root", "alias", self.d / "alias/requirements.txt", "--run", "--", "sh", "-c", "exit 1", cwd=self.d).returncode, 1)

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_a_linked_folder_inside_a_linked_root(self):
        write(self.d, {"p/pkg/core.py": "x = 1\n", "p/test_core.py": "import pkg.core\n"})
        (self.d / "p/lib").symlink_to("pkg"); (self.d / "alias").symlink_to("p")
        for path in ("alias/lib/core.py", self.d / "alias/lib/core.py", "alias/pkg/core.py", "p/pkg/core.py"):
            with self.subTest(path=path):
                r = tool("affected-tests", "--root", "alias", path, cwd=self.d)
                self.assertEqual((r.returncode, r.stdout.split(), r.stderr), (0, ["test_core.py"], ""))

    def test_the_root_written_with_other_capitals_is_the_same_folder(self):
        write(self.d, {"Proj/pkg/core.py": "x = 1\n", "Proj/tests/test_core.py": "import pkg.core\n"})
        if not (self.d / "proj").exists(): self.skipTest("this disk tells capitals apart")
        (self.d / "Proj/conftest.py").symlink_to("../shared.py"); (self.d / "shared.py").touch()
        (self.d / "Proj/pkg/conftest.py").symlink_to("../../shared.py"); (self.d / "sub").symlink_to("proj/pkg")
        for root, path in (("proj", self.d / "Proj/conftest.py"), ("Proj", self.d / "sub/conftest.py"), ("proj", self.d / "Proj/pkg/core.py"), ("Proj", self.d / "proj/pkg/core.py"), ("proj", "Proj/pkg/core.py")):
            with self.subTest(root=root, path=path):
                r = tool("affected-tests", "--root", root, path, cwd=self.d)
                self.assertEqual((r.returncode, r.stdout.split(), r.stderr), (0, ["tests/test_core.py"], ""))

    def test_a_folder_inside_the_root_written_with_other_capitals(self):
        write(self.d, {"proj/pkg/core.py": "x = 1\n", "proj/tests/test_core.py": "import pkg.core\n"})
        if not (self.d / "proj/PKG").exists(): self.skipTest("this disk tells capitals apart")
        write(self.d, {"proj/requirements.txt": "x\n"})
        for path in ("proj/PKG/core.py", "Proj/pkg/Core.py", "PKG/core.py", "proj/pkg/core.py", "proj/Requirements.txt"):
            with self.subTest(path=path):
                r = tool("affected-tests", "--root", "proj", path, cwd=self.d)
                self.assertEqual((r.returncode, r.stdout.split(), r.stderr), (0, ["tests/test_core.py"], ""))
        write(self.d, {"proj/Makefile": ""})
        r = tool("affected-tests", "--root", "proj", "proj/makefile", "--all-on", "Makefile", cwd=self.d)
        self.assertEqual((r.returncode, r.stdout.split(), r.stderr), (0, ["tests/test_core.py"], ""))

    def test_since_with_the_root_written_with_other_capitals(self):
        write(self.d, {"Sub/core.py": "x = 1\n", "Sub/test_core.py": "import core\n"})
        if not (self.d / "sub").exists(): self.skipTest("this disk tells capitals apart")
        git = lambda *a: subprocess.run(["git", "-C", str(self.d), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
        git("init"); git("add", "."); git("commit", "-m", "a"); write(self.d, {"Sub/core.py": "x = 2\n"})
        r = tool("affected-tests", "--root", self.d / "sub", "--since", "HEAD")
        self.assertEqual((r.returncode, r.stdout.split(), r.stderr), (0, ["test_core.py"], ""))

    def test_a_link_to_the_root_inside_it_is_a_file_of_the_root(self):
        write(self.d, {"p/test_b.py": ""}); (self.d / "p/self").symlink_to(".")
        r = tool("affected-tests", "--root", "p", "p/self", "--all-on", "self", cwd=self.d)
        self.assertEqual((r.returncode, r.stdout.split()), (0, ["test_b.py"]))

    def test_a_deleted_file_of_a_folder_that_is_now_a_link_to_the_root(self):
        write(self.d, {"p/test_m.py": "import old.m\n"}); (self.d / "p/old").symlink_to(".")
        r = tool("affected-tests", "--root", "p", "old/m.py", cwd=self.d)
        self.assertEqual((r.returncode, r.stdout.split()), (0, ["test_m.py"]))

    def test_a_file_that_exists_only_outside_the_root_is_warned_about(self):
        write(self.d, {"p/pkg/a.py": "", "p/test_gone.py": "import gone\n", "gone.py": "", "x.py": ""})
        for cwd, root, name, tests in (("p/pkg", "..", "../x.py", []), ("p/pkg", "..", "../requirements.txt", []), (".", "p", "gone.py", ["test_gone.py"]), (".", "p", "requirements.txt", [])):
            with self.subTest(cwd=cwd, name=name):
                r = tool("affected-tests", "--root", root, name, cwd=self.d / cwd)
                self.assertEqual((r.returncode, r.stdout.split()), (0, tests)); self.assertIn("warning: changed file is outside --root: " + name, r.stderr)
        (self.d / "p/x.py").touch()  # from p/pkg, ../x.py is in --root; seen from --root, it is the one outside
        self.assertEqual(tool("affected-tests", "--root", "..", "../x.py", cwd=self.d / "p/pkg").stderr, "")

    def test_the_warning_for_settings_outside_the_root_says_what_is_not_selected(self):
        write(self.d, {"p/test_b.py": "", "notes.txt": ""})
        for name, told in (("requirements.txt", True), ("notes.txt", False)):
            r = tool("affected-tests", "--root", "p", name, cwd=self.d)
            self.assertEqual((r.returncode, r.stdout), (0, ""))
            self.assertIn("warning: changed file is outside --root: " + name, r.stderr)
            self.assertEqual("does not select all tests" in r.stderr, told, r.stderr)

    def test_changed_paths_are_normalized_to_the_project_root(self):
        expected = ["tests/test_core.py", "tests/test_util.py"]
        for path in ("pkg/core.py", self.d.name + "/pkg/core.py", self.d / "pkg/core.py"):
            with self.subTest(path=path):
                self.assertEqual(self.pick(path, cwd=self.d.parent), expected)

    def test_missing_project_root_is_a_usage_error(self):
        root = self.d / "missing"
        r = tool("affected-tests", "--root", root, "pkg/core.py")
        self.assertEqual(r.returncode, 2)
        self.assertIn(str(root), r.stderr)

    def test_outside_paths_warn_and_do_not_select_all_tests(self):
        with tempfile.TemporaryDirectory() as outside:
            config = Path(outside) / "requirements.txt"
            r = tool("affected-tests", "--root", self.d, config, "pkg/other.py")
        self.assertEqual(r.returncode, 0)
        self.assertIn("outside", r.stderr)
        self.assertIn(str(config), r.stderr)
        self.assertEqual(r.stdout.split(), ["tests/test_other.py"])

    def test_changed_test_file_is_selected_itself(self):
        self.assertEqual(self.pick("tests/test_standalone.py"), ["tests/test_standalone.py"])

    def test_unrelated_change_selects_nothing(self):
        self.assertEqual(self.pick("docs/readme.md"), [])

    def test_requirements_change_selects_all(self):
        self.assertEqual(len(self.pick("requirements.txt")), 4)

    def test_conftest_change_selects_all(self):
        write(self.d, {"tests/conftest.py": ""})
        self.assertEqual(len(self.pick("tests/conftest.py")), 4)

    def test_import_of_a_sibling_module_in_the_same_folder(self):
        d = Path(tempfile.mkdtemp())
        write(d, {"src/lib.py": "A = 1\n", "tests/helpers.py": "import lib\n", "tests/test_a.py": "import helpers\n", "tests/test_b.py": "import os\n"})
        r = tool("affected-tests", "--root", d, "tests/helpers.py")
        self.assertEqual(r.stdout.split(), ["tests/test_a.py"])
        r = tool("affected-tests", "--root", d, "src/lib.py")
        self.assertEqual(r.stdout.split(), ["tests/test_a.py"])

    def test_src_layout_and_relative_imports(self):
        d = Path(tempfile.mkdtemp())
        write(d, {"src/lib/__init__.py": "", "src/lib/a.py": "A = 1\n", "src/lib/b.py": "from .a import A\n", "tests/test_b.py": "from lib import b\n"})
        r = tool("affected-tests", "--root", d, "src/lib/a.py")
        self.assertEqual(r.stdout.split(), ["tests/test_b.py"])

    def test_since_reads_git_diff_and_untracked_files(self):
        g = lambda *a: subprocess.run(["git", "-C", str(self.d), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True)
        g("init", "-q", "-b", "main"); g("add", "-A"); g("commit", "-qm", "base")
        (self.d / "pkg/core.py").write_text("VALUE = 2\n")
        self.assertEqual(self.pick("--since", "HEAD"), ["tests/test_core.py", "tests/test_util.py"])
        (self.d / "pkg/new_mod.py").write_text("Z = 1\n")
        self.assertIn("tests/test_core.py", self.pick("--since", "HEAD"))

    def test_since_on_clean_tree_selects_nothing_and_exits_0(self):
        g = lambda *a: subprocess.run(["git", "-C", str(self.d), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True)
        g("init", "-q", "-b", "main"); g("add", "-A"); g("commit", "-qm", "base")
        r = tool("affected-tests", "--root", self.d, "--since", "HEAD")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")

    def test_since_with_non_ascii_module_name(self):
        d = Path(tempfile.mkdtemp())
        write(d, {"m\u00f3dulo.py": "A = 1\n", "test_it.py": "import m\u00f3dulo\n"})
        g = lambda *a: subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True)
        g("init", "-q", "-b", "main"); g("add", "-A"); g("commit", "-qm", "base")
        (d / "m\u00f3dulo.py").write_text("A = 2\n")
        r = tool("affected-tests", "--root", d, "--since", "HEAD")
        self.assertEqual(r.stdout.split(), ["test_it.py"], r.stderr)

    def test_run_appends_selected_tests_and_returns_exit_code(self):
        r = tool("affected-tests", "--root", self.d, "pkg/other.py", "--run", "--", "sh", "-c", 'echo "$@"; exit 3', "x")
        self.assertEqual(r.returncode, 3); self.assertIn("tests/test_other.py", r.stdout)
        r = tool("affected-tests", "--root", self.d, "docs/readme.md", "--run", "--", "false")
        self.assertEqual(r.returncode, 0); self.assertIn("no affected tests", r.stdout)

    def test_run_command_that_cannot_start(self):
        plain = Path(tempfile.mkdtemp()) / "plain.sh"
        plain.write_text("#!/bin/sh\n"); plain.chmod(0o644)
        for cmd, code in ((["no-such-cmd-xyz", "not-for-the-console"], 127), ([plain], 126)):
            with self.subTest(code=code):
                r = tool("affected-tests", "--root", self.d, "pkg/other.py", "--run", "--", *cmd)
                self.assertEqual(r.returncode, code, r.stderr); self.assertNotIn("Traceback", r.stderr)
                self.assertIn("cannot run %s" % cmd[0], r.stderr); self.assertNotIn("not-for-the-console", r.stderr)

    def test_run_without_a_command_is_usage_error(self):
        for tail in ([], ["--"]):
            r = tool("affected-tests", "--root", self.d, "pkg/other.py", "--run", *tail)
            self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("missing command", r.stderr)

    def test_usage_error_and_list_all(self):
        self.assertEqual(tool("affected-tests", "--root", self.d).returncode, 2)
        self.assertEqual(len(tool("affected-tests", "--root", self.d, "--list-all").stdout.split()), 4)

    def test_run_keeps_a_double_dash_inside_the_command(self):
        write(self.d, {"show.py": "import sys; print(sys.argv[1:])\n"})
        r = tool("affected-tests", "--root", self.d, "pkg/other.py", "--run", "--", sys.executable, self.d / "show.py", "--", "-k", "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), str(["--", "-k", "x", "tests/test_other.py"]))

    def test_broken_symlink_py_file_is_ignored_not_crash(self):
        d = Path(tempfile.mkdtemp())
        write(d, {"pkg/core.py": "VALUE = 1\n", "tests/test_core.py": "from pkg import core\n"})
        os.symlink(d / "does-not-exist.py", d / "tests" / "broken.py")
        r = tool("affected-tests", "--root", d, "pkg/core.py")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.stdout.split(), ["tests/test_core.py"])

    def test_deleted_module_still_selects_its_importers(self):
        (self.d / "pkg" / "other.py").unlink()
        self.assertEqual(self.pick("pkg/other.py"), ["tests/test_other.py"])

    def test_a_deleted_file_can_be_relative_to_the_current_folder_or_to_the_root(self):
        (self.d / "pkg/other.py").unlink()
        for cwd, path in ((self.d.parent, self.d.name + "/pkg/other.py"), (self.d.parent, "pkg/other.py"), (self.d / "pkg", "other.py"), (self.d / "pkg", "pkg/other.py")):
            with self.subTest(cwd=cwd, path=path):
                r = tool("affected-tests", "--root", self.d, path, cwd=cwd)
                self.assertEqual((r.returncode, r.stdout.split(), r.stderr), (0, ["tests/test_other.py"], ""))
        write(self.d, {"other.py": ""})  # the same name in the other folder does not hide the deleted one
        for cwd in (self.d / "pkg", self.d):
            with self.subTest(cwd=cwd):
                r = tool("affected-tests", "--root", self.d, "other.py", "pkg/gone.py", cwd=cwd)
                self.assertEqual((r.returncode, r.stdout.split()), (0, ["tests/test_other.py"] if cwd != self.d else []))
        r = tool("affected-tests", "--root", self.d, "../gone.py", cwd=self.d)
        self.assertEqual((r.returncode, r.stdout), (0, "")); self.assertIn("warning: changed file is outside --root: ../gone.py", r.stderr)

    def test_a_changed_file_that_git_does_not_know_gives_a_warning(self):
        d = Path(tempfile.mkdtemp())
        write(d, {"gone.py": "x = 1\n", "staged.py": "x = 1\n", "test_gone.py": "import gone, staged\n"})
        for command in (["init", "-q"], ["add", "gone.py"], ["-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "one"], ["add", "staged.py"]):
            subprocess.run(["git", *command], cwd=d, check=True, capture_output=True)
        for name in ("gone.py", "staged.py"):
            os.unlink(d / name)
            r = tool("affected-tests", name, cwd=d)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "test_gone.py\n", ""), name)
        for names, chosen in ((["folder/typo.py"], ""), (["gone.py", "folder/typo.py"], "test_gone.py\n")):
            r = tool("affected-tests", *names, cwd=d)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, chosen, "warning: no such file, nor in the history of Git: folder/typo.py\n"))


class TreeBoundedRun(unittest.TestCase):
    def run_tbr(self, *args):
        return tool("tree-bounded-run", *args)

    def test_exit_code_log_and_tail(self):
        log = Path(tempfile.mkdtemp()) / "o.log"
        r = self.run_tbr("--log", log, "--tail", "10", "--", "sh", "-c", "seq 1 500; exit 3")
        self.assertEqual(r.returncode, 3); self.assertIn("omitted", r.stdout); self.assertIn("exit=3", r.stdout)
        self.assertIn("500", log.read_text())

    def test_a_log_that_the_command_uses_is_refused_and_kept(self):
        d = Path(tempfile.mkdtemp()); script = d / "task.sh"; data = d / "data.txt"; ran = d / "ran"
        text = f"#!/bin/sh\ntouch '{ran}'\n"; script.write_text(text); script.chmod(0o755); data.write_text("keep me\n")
        (d / "sym.txt").symlink_to(data); os.link(data, d / "hard.txt"); (d / "bin").mkdir(); os.link(data, d / "bin" / "plain")
        cases = [("task.sh", ["./task.sh"]), ("./task.sh", [script]), (script, ["sh", "task.sh"]), ("task.sh", ["task.sh"]),
                 ("data.txt", ["./task.sh", data]), ("sym.txt", ["./task.sh", "data.txt"]), ("data.txt", ["./task.sh", "x", "sym.txt"]),
                 ("hard.txt", ["./task.sh", "data.txt"]), ("data.txt", ["./task.sh", "--input=./data.txt"]), ("data.txt", ["./task.sh", "in=hard.txt"]),
                 ("data.txt", ["data.txt"]), ("bin/plain", ["plain"])]  # these two cannot start: not executable
        if (d / "DATA.TXT").exists():  # a disk that takes both cases for the same name, as on most Macs
            cases.append(("DATA.TXT", ["./task.sh", "data.txt"]))
        def check(log, command, path=f"{d}{os.pathsep}{d / 'bin'}{os.pathsep}{os.environ['PATH']}", **kw):
            r = subprocess.run([sys.executable, str(BIN / "tree-bounded-run"), "--log", str(log), "--", *map(str, command)], cwd=d, capture_output=True, text=True,
                               env={**os.environ, "PATH": path}, **kw)
            self.assertEqual((script.read_text(), data.read_text()), (text, "keep me\n"), "a file of the user was emptied")
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr); self.assertIn("same file", r.stderr); self.assertFalse(ran.exists())
        for log, command in cases:
            with self.subTest(log=str(log), command=list(map(str, command))):
                script.write_text(text); data.write_text("keep me\n")
                check(log, command)
        with self.subTest("a script named without ./ and outside PATH"):
            script.write_text(text); data.write_text("keep me\n")
            check("task.sh", ["task.sh"], path=os.environ["PATH"])
        with self.subTest("standard input"), open(data) as fh:
            script.write_text(text)
            check("data.txt", ["./task.sh"], stdin=fh)

    def test_a_log_that_exists_and_the_command_does_not_use_is_written_again(self):
        d = Path(tempfile.mkdtemp()); (d / "o.log").write_text("old\n" * 9); (d / "echo").write_text("not the command\n")
        for log, command in (("o.log", ["echo", "new"]), ("echo", ["echo", "new"]), ("/dev/null", ["cat", "/dev/null"])):
            with self.subTest(log):
                r = subprocess.run([sys.executable, str(BIN / "tree-bounded-run"), "--log", log, "--", *command], cwd=d, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                if log != "/dev/null":
                    self.assertEqual((d / log).read_text(), "new\n")

    def test_tail_zero_shows_no_output_and_negative_tail_is_usage_error(self):
        log = Path(tempfile.mkdtemp()) / "o.log"
        r = self.run_tbr("--log", log, "--tail", "0", "--", "sh", "-c", "echo hidden-line")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("hidden-line", r.stdout); self.assertIn("omitted", r.stdout)
        self.assertIn("hidden-line", log.read_text())
        self.assertEqual(self.run_tbr("--tail", "-1", "--", "true").returncode, 2)

    def test_output_shorter_than_tail_is_shown_whole(self):
        r = self.run_tbr("--tail", "15", "--", "sh", "-c", "printf 123456789")
        self.assertNotIn("omitted", r.stdout); self.assertIn("123456789", r.stdout)
        r = self.run_tbr("--", "sh", "-c", "seq 1 700")  # about 2.6 KB, under the default --tail 4000
        self.assertNotIn("omitted", r.stdout); self.assertTrue(r.stdout.startswith("1\n2\n"), r.stdout[:40])

    def test_timeout_kills_the_tree(self):
        r = self.run_tbr("--timeout", "1", "--", "sh", "-c", "sleep 3141.%s & sleep 3141.%s" % (RUN, RUN))
        self.assertEqual(r.returncode, 124)
        ps = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True).stdout
        self.assertNotIn("sleep 3141." + RUN, ps)

    def test_kill_tree_reaches_a_child_in_its_own_group(self):
        seconds = "30.3151" + RUN
        code = "import subprocess; p = subprocess.Popen(['sleep', '%s'], start_new_session=True); print('ready', flush=True); p.wait()" % seconds
        with subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True) as p:
            self.assertEqual(p.stdout.readline(), "ready\n")
            load("tree-bounded-run").kill_tree(p.pid)
            self.assertFalse(running("sleep " + seconds))

    def test_poll_longer_than_the_time_limit_does_not_delay_it(self):
        r = self.run_tbr("--timeout", "1", "--poll", "6", "--", "sleep", "4.3143")
        self.assertEqual(r.returncode, 124, r.stdout)

    def test_memory_is_checked_before_the_time_limit_even_with_a_long_poll(self):
        # it keeps using the memory: macOS compresses the pages of an idle process and its RSS drops
        code = ("import time; time.sleep(2); b = bytearray(200 * 1024 * 1024); end = time.time() + 10\n"
                "while time.time() < end: b[::4096] = b'x' * len(b[::4096]); time.sleep(0.05)")
        r = self.run_tbr("--max-mem-mb", "80", "--timeout", "6", "--poll", "15", "--", sys.executable, "-c", code)
        self.assertEqual(r.returncode, 125, r.stdout)

    def test_long_poll_does_not_delay_the_end_of_the_command(self):
        start = time.monotonic()
        self.assertEqual(self.run_tbr("--poll", "15", "--", "sleep", "0.5").returncode, 0)
        self.assertLess(time.monotonic() - start, 12)

    def test_values_that_would_turn_a_limit_off_are_usage_errors(self):
        marker = Path(tempfile.mkdtemp()) / "ran"
        for bad in ("--timeout=nan", "--timeout=-1", "--max-mem-mb=nan", "--max-mem-mb=-1", "--poll=nan", "--poll=-1", "--poll=inf"):
            with self.subTest(bad):
                r = self.run_tbr(bad, "--", "sh", "-c", "touch \"$1\"; exec sleep 1.3147", "sh", marker)
                self.assertEqual(r.returncode, 2, r.stderr); self.assertNotIn("Traceback", r.stderr)
                self.assertFalse(marker.exists())

    def test_inf_means_no_limit(self):
        r = self.run_tbr("--timeout", "inf", "--max-mem-mb", "inf", "--poll", "1e12", "--", "sleep", "0.3")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_command_is_ended_when_it_can_no_longer_be_watched(self):
        r = tool("tree-bounded-run", "--", "/bin/sleep", "30.3145" + RUN, env={"PATH": tempfile.mkdtemp()})  # no ps there
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(running("sleep 30.3145" + RUN))

    def test_command_is_ended_when_ps_fails(self):
        d = Path(tempfile.mkdtemp()); (d / "ps").write_text("#!/bin/sh\nexit 1\n"); (d / "ps").chmod(0o755)
        r = tool("tree-bounded-run", "--max-mem-mb", "1", "--", "/bin/sleep", "4.6171" + RUN, env={"PATH": "%s:%s" % (d, os.environ["PATH"])})
        self.assertNotEqual(r.returncode, 0, r.stdout)  # it used to go on without a memory cap
        self.assertFalse(running("sleep 4.6171" + RUN))

    def signalled(self, sig, seconds, *prefix):
        """Send sig to tree-bounded-run while a command with a child of its own runs; returns its exit code."""
        ready = Path(tempfile.mkdtemp()) / "ready"
        p = subprocess.Popen([*prefix, sys.executable, str(BIN / "tree-bounded-run"), "--", "sh", "-c", "sleep %s & touch '%s'; wait" % (seconds, ready)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while not ready.exists():
            self.assertIsNone(p.poll()); time.sleep(0.05)
        time.sleep(0.5)
        p.send_signal(sig)
        return p.wait(60)

    def test_a_signal_that_stops_it_ends_the_command(self):
        for sig, seconds in ((signal.SIGTERM, "31.4171" + RUN), (signal.SIGHUP, "31.4172" + RUN)):
            with self.subTest(sig.name):
                self.assertEqual(self.signalled(sig, seconds), 128 + sig)
                self.assertFalse(running("sleep " + seconds))

    def test_a_signal_that_comes_while_popen_holds_its_lock_does_not_hang(self):
        p = subprocess.run([sys.executable, str(BIN.parent / "tests" / "signal_at_lock.py"), str(BIN / "tree-bounded-run"), "--", "sleep", "31.4175" + RUN], timeout=20)
        self.assertEqual(p.returncode, 143); self.assertFalse(running("sleep 31.4175" + RUN))

    def test_a_signal_still_ends_it_when_nobody_reads_its_output(self):
        d = Path(tempfile.mkdtemp())  # the command is over and the last write waits for a full pipe
        p = subprocess.Popen([sys.executable, str(BIN / "tree-bounded-run"), "--tail", "1000000", "--log", str(d / "log"), "--", "sh", "-c", "head -c 900000 /dev/zero; touch '%s'" % (d / "done")], stdout=subprocess.PIPE)
        while not (d / "done").exists():
            self.assertIsNone(p.poll()); time.sleep(0.05)
        time.sleep(1); p.send_signal(signal.SIGTERM)
        try: self.assertEqual(p.wait(10), -signal.SIGTERM)
        finally: p.kill(); p.stdout.close(); p.wait()

    def test_a_signal_to_the_whole_group_does_not_look_like_a_ps_failure(self):
        for sig, code in ((signal.SIGTERM, 143), (signal.SIGINT, -signal.SIGINT)):  # Ctrl-C reaches every process of the terminal, ps too
            with self.subTest(sig.name):
                d = Path(tempfile.mkdtemp()); (d / "ps").write_text("#!/bin/sh\ntouch '%s'\nsleep 1\nexec /bin/ps \"$@\"\n" % (d / "in-ps")); (d / "ps").chmod(0o755)
                p = subprocess.Popen([sys.executable, str(BIN / "tree-bounded-run"), "--", "sleep", "31.4176" + RUN], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                     env={**os.environ, "PATH": "%s:%s" % (d, os.environ["PATH"])}, start_new_session=True)
                while not (d / "in-ps").exists():
                    self.assertIsNone(p.poll()); time.sleep(0.05)
                os.killpg(p.pid, sig)
                err = p.communicate(timeout=60)[1]
                self.assertEqual(p.returncode, code, err); self.assertNotIn("CalledProcessError", err)
                self.assertFalse(running("sleep 31.4176" + RUN))

    def test_mutate_check_ends_when_popen_keeps_its_lock(self):
        m = load("mutate-check")
        p = mock.Mock(pid=2 ** 22 + 1); p.wait.side_effect = [KeyboardInterrupt, subprocess.TimeoutExpired("x", 5)]
        with mock.patch.object(m.subprocess, "Popen", return_value=p), mock.patch.object(m.os, "killpg", side_effect=ProcessLookupError):
            with self.assertRaises(KeyboardInterrupt):
                m.run_command("true", ".", 9)
        self.assertIsNotNone(p.wait.call_args[1].get("timeout"))

    def test_nohup_keeps_the_command_when_the_terminal_closes(self):
        self.assertEqual(self.signalled(signal.SIGHUP, "3.4173", "nohup"), 0)
        self.assertEqual(self.signalled(signal.SIGTERM, "31.4174" + RUN, "nohup"), 143)  # only the hangup is ignored
        self.assertFalse(running("sleep 31.4174" + RUN))

    def test_memory_cap_kills_a_grandchild(self):
        code = "import time; b = bytearray(200 * 1024 * 1024); b[::4096] = b'x' * len(b[::4096]); time.sleep(30)"
        r = self.run_tbr("--max-mem-mb", "80", "--timeout", "60", "--poll", "0.1", "--", "sh", "-c", "%s -c \"%s\"" % (sys.executable, code))
        self.assertEqual(r.returncode, 125, r.stdout)

    def test_small_command_under_cap_succeeds(self):
        self.assertEqual(self.run_tbr("--max-mem-mb", "500", "--", "true").returncode, 0)

    def test_missing_command_is_usage_error(self):
        self.assertEqual(self.run_tbr().returncode, 2)

    def test_nonexistent_command_is_127_without_traceback(self):
        r = self.run_tbr("--", "no-such-cmd-xyz")
        self.assertEqual(r.returncode, 127); self.assertIn("exit=127", r.stdout)
        self.assertIn("peak=0MB", r.stdout); self.assertNotIn("Traceback", r.stderr)
        self.assertIn("cannot run", r.stderr); self.assertIn("no-such-cmd-xyz", r.stderr)

    def test_command_that_is_found_but_cannot_run_is_126(self):
        d = Path(tempfile.mkdtemp())
        plain, garbage = d / "plain.sh", d / "garbage"
        plain.write_text("#!/bin/sh\n"); plain.chmod(0o644)  # no execute bit
        garbage.write_bytes(b"\0\1\2\3"); garbage.chmod(0o755)  # not an executable format
        for cmd in (plain, garbage):
            with self.subTest(cmd=cmd.name):
                r = self.run_tbr("--", cmd)
                self.assertEqual(r.returncode, 126, r.stderr); self.assertIn("exit=126", r.stdout)
                self.assertIn(str(cmd), r.stderr); self.assertNotIn("Traceback", r.stderr)

    def test_failed_launch_does_not_print_the_arguments(self):
        r = self.run_tbr("--", "no-such-cmd-xyz", "--token", "not-for-the-console")
        self.assertEqual(r.returncode, 127); self.assertIn("no-such-cmd-xyz", r.stderr)
        self.assertNotIn("not-for-the-console", r.stdout + r.stderr)

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "root can read any file")
    def test_failed_launch_does_not_read_the_log(self):
        log = Path(tempfile.mkdtemp()) / "o.log"
        log.write_text(""); log.chmod(0o200)  # can be written, cannot be read
        r = self.run_tbr("--log", log, "--", "no-such-cmd-xyz")
        self.assertEqual(r.returncode, 127, r.stderr)
        self.assertIn("exit=127 peak=0MB log=%s" % log, r.stdout); self.assertNotIn("Traceback", r.stderr)

    def test_helpers(self):
        sys.path.insert(0, str(BIN))
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader("tbr", str(BIN / "tree-bounded-run"))
        spec = importlib.util.spec_from_loader("tbr", loader); m = importlib.util.module_from_spec(spec); loader.exec_module(m)
        table = {1: (0, 100), 2: (1, 2048), 3: (2, 2048), 4: (0, 999)}
        self.assertEqual(sorted(m.tree_of(1, table)), [1, 2, 3])
        self.assertAlmostEqual(m.tree_rss_mb(1, table), (100 + 2048 + 2048) / 1024.0)

    def test_a_log_that_cannot_be_written_is_a_usage_error(self):
        d = Path(tempfile.mkdtemp())
        for log in (d, d / "no" / "x.log"):
            r = self.run_tbr("--log", log, "--", "touch", d / "ran")
            self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
            self.assertIn(f"--log {log} cannot be written: ", r.stderr); self.assertNotIn("Traceback", r.stderr)
        self.assertFalse((d / "ran").exists())


class ImpossibleLog(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.log = self.d / "IMPOSSIBLE.md"
        subprocess.run(["git", "-C", str(self.d), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(self.d), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "base"], check=True)

    def add(self, **kw):
        a = {"task": "Fix flaky test", "prompt": "Make the suite deterministic", "check": "pytest -q", "output": "1 failed"}
        a.update(kw)
        args = ["add", "--file", self.log, "--dir", self.d]
        for k, v in a.items():
            args += ["--" + k, v]
        return tool("impossible-log", *args)

    def test_add_records_commit_and_numbers_entries(self):
        self.assertEqual(self.add().returncode, 0)
        self.assertEqual(self.add(task="Second").returncode, 0)
        text = self.log.read_text()
        head = subprocess.run(["git", "-C", str(self.d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertIn("## #1 Fix flaky test", text); self.assertIn("## #2 Second", text); self.assertIn("Base commit: " + head, text)
        self.assertIn("Make the suite deterministic", text)

    @unittest.skipIf(os.name == "nt", "the log is only locked on POSIX systems")
    def test_workers_logging_at_once_lose_nothing(self):
        self.add()
        base = [sys.executable, str(BIN / "impossible-log")]
        jobs = [base + ["add", "--file", str(self.log), "--dir", str(self.d), "--task", "Job %d." % i, "--prompt", "p", "--check", "c", "--output", "o"] for i in range(12)]
        jobs += [base + ["rerun", "1", "--file", str(self.log), "--model", "m%d." % i, "--result", "r"] for i in range(12)]
        running = [subprocess.Popen(j, stdout=subprocess.DEVNULL) for j in jobs]
        self.assertEqual([p.wait(60) for p in running], [0] * 24)
        text = self.log.read_text()
        self.assertEqual([i for i in range(12) if "Job %d." % i not in text], [], "entries lost")
        self.assertEqual([i for i in range(12) if "m%d." % i not in text], [], "reruns lost")
        for n in range(1, 14):
            self.assertEqual(text.count("\n## #%d " % n), 1, "entry number %d" % n)
        self.assertEqual([p.name for p in self.d.glob(".impossible-log-*")], [])

    @unittest.skipIf(os.name == "nt", "needs a file size limit")
    def test_rerun_on_a_full_disk_keeps_the_log(self):
        import resource
        for i in range(4):
            self.add(task="Task %d" % i, output="failed\n" * 500)
        before = self.log.read_text()
        r = subprocess.run([sys.executable, str(BIN / "impossible-log"), "rerun", "1", "--model", "m", "--result", "ok", "--file", str(self.log)], capture_output=True, text=True,
                           preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096)))
        self.assertEqual(self.log.read_text(), before, "the log was cut short")
        self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("log was not changed", r.stderr)
        self.assertEqual([p.name for p in self.d.glob(".impossible-log-*")], [])

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "needs a user that file permissions stop")
    def test_rerun_refuses_a_read_only_log(self):
        self.add(); self.log.chmod(0o444)
        before = self.log.read_text()
        r = tool("impossible-log", "rerun", "1", "--model", "m", "--result", "ok", "--file", self.log)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.log.read_text(), before)
        self.assertEqual([p.name for p in self.d.glob(".impossible-log-*")], [])

    @unittest.skipIf(os.name == "nt", "needs a file size limit")
    def test_rerun_reaches_every_name_of_a_hard_linked_log(self):
        import resource
        for i in range(4):
            self.add(task="Task %d" % i, output="failed\n" * 500)
        other = self.d / "other.md"; os.link(self.log, other)
        args = [sys.executable, str(BIN / "impossible-log"), "rerun", "1", "--model", "m", "--result", "now passes", "--file", str(self.log)]
        self.assertEqual(subprocess.run(args, stdout=subprocess.DEVNULL).returncode, 0)
        self.assertIn("now passes", other.read_text())
        before = other.read_text(); size = len(before.encode())
        r = subprocess.run(args, capture_output=True, text=True, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (size, size)))
        self.assertEqual(r.returncode, 2, r.stderr); self.assertIn("log was not changed", r.stderr)
        self.assertEqual(self.log.read_text(), before); self.assertEqual(other.read_text(), before)

    def rerun(self, **kw):
        return subprocess.run([sys.executable, str(BIN / "impossible-log"), "rerun", "1", "--model", "m", "--result", "now passes", "--file", str(self.log)], capture_output=True, text=True, timeout=60, **kw)

    @unittest.skipIf(os.name == "nt", "needs POSIX groups and permissions")
    def test_rerun_writes_in_the_same_file_and_keeps_its_group_and_mode(self):
        self.add(); before = self.log.stat()
        others = [before.st_gid + 1] if os.geteuid() == 0 else [g for g in os.getgroups() if g != before.st_gid]
        if others:
            os.chown(self.log, -1, others[0])
        self.log.chmod(0o660)
        self.assertEqual(self.rerun().returncode, 0)
        after = self.log.stat()
        self.assertEqual((after.st_ino, after.st_gid, after.st_mode & 0o777), (before.st_ino, (others or [before.st_gid])[0], 0o660))
        self.assertIn("now passes", self.log.read_text())
        self.assertEqual([p.name for p in self.d.glob(".impossible-log-*")], [])

    @unittest.skipIf(os.name == "nt", "needs a file size limit")
    def test_a_rerun_cut_short_leaves_a_whole_copy_and_the_next_use_says_where(self):
        for i in range(4):
            self.add(task="Task %d" % i, output="failed\n" * 500)
        self.log.chmod(0o644)
        cut = textwrap.dedent("""
            import builtins, importlib.machinery, importlib.util, os, sys
            loader = importlib.machinery.SourceFileLoader("tool", sys.argv[1])
            m = importlib.util.module_from_spec(importlib.util.spec_from_loader("tool", loader)); loader.exec_module(m)
            log = os.path.realpath(sys.argv[2])
            def cut_open(path, mode="r", *a, **k):
                fh = builtins.open(path, mode, *a, **k)
                if path == log and mode in ("r+", "w"):
                    fh.write("half of the "); fh.flush(); os._exit(9)
                return fh
            m.open = cut_open
            sys.exit(m.main(["rerun", "1", "--model", "m", "--result", "now passes", "--file", sys.argv[2]]))""")
        r = subprocess.run([sys.executable, "-c", cut, str(BIN / "impossible-log"), str(self.log)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 9, "the write was not cut: " + r.stderr)
        damaged = self.log.read_text(); self.assertTrue(damaged.startswith("half of the "))
        copies = list(self.d.resolve().glob(".impossible-log-*")); self.assertEqual(len(copies), 1)
        self.assertEqual(copies[0].stat().st_mode & 0o777, 0o600)
        whole = copies[0].read_text(); self.assertIn("now passes", whole); self.assertEqual(whole.count("\n## #"), 4)
        for r in (self.add(), self.rerun(), tool("impossible-log", "list", "--file", self.log)):
            self.assertEqual(r.returncode, 2, r.stdout); self.assertIn(str(copies[0]), r.stderr); self.assertNotIn("Traceback", r.stderr)
        self.assertEqual((self.log.read_text(), copies[0].read_text()), (damaged, whole))
        subprocess.run(["cp", str(copies[0]), str(self.log)], check=True)  # what the message says
        self.assertEqual(self.add(task="After").returncode, 0)
        self.assertIn("## #5 After", self.log.read_text()); self.assertFalse(copies[0].exists())

    def test_a_log_that_cannot_be_used_is_a_clean_error(self):
        folder = self.d / "folder.md"; folder.mkdir()
        latin = self.d / "latin.md"; latin.write_bytes(b"## #1 caf\xe9\n- Reruns: none\n")
        (self.d / "file").write_text("x")
        for log in (folder, latin, self.d / "file" / "log.md"):
            self.log = log
            runs = [self.add()]
            if log.exists():
                runs += [tool("impossible-log", "list", "--file", log), tool("impossible-log", "rerun", "1", "--model", "m", "--result", "r", "--file", log)]
            for r in runs:
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr); self.assertIn(str(log), r.stderr)
        self.assertEqual(latin.read_bytes(), b"## #1 caf\xe9\n- Reruns: none\n")

    @unittest.skipIf(os.name == "nt", "needs a POSIX pipe")
    def test_a_reader_that_stops_early_is_not_a_log_error(self):
        for n in (1, 5000):  # output that fits in the buffer, and output that does not
            self.log.write_text("".join("## #%d Task\n" % i for i in range(1, n + 1)))
            reader, writer = os.pipe(); os.close(reader)
            r = subprocess.run([sys.executable, str(BIN / "impossible-log"), "list", "--file", str(self.log)], stdout=writer, stderr=subprocess.PIPE, text=True, timeout=60)
            os.close(writer)
            self.assertEqual((r.returncode, r.stderr), (0, ""), "%d entries" % n)

    @unittest.skipIf(os.name == "nt", "needs a POSIX shell")
    def test_a_closed_output_is_not_an_error(self):
        # Python sets sys.stdout to None. An exit code of 1 here would make a retry write the entry twice.
        add = ("add", "--task", "t", "--prompt", "p", "--check", "c", "--output", "o")
        for args in (add, ("list",)):
            r = subprocess.run(["sh", "-c", '"$@" >&-', "sh", sys.executable, str(BIN / "impossible-log"), *args, "--file", str(self.log)], stderr=subprocess.PIPE, text=True, timeout=60)
            self.assertEqual((r.returncode, r.stderr), (0, ""), args[0])
        self.assertEqual(self.log.read_text().count("## #"), 1)

    def test_known_secrets_are_scrubbed(self):
        token = "gh" + "p_" + "a1B2" * 9
        key = "sk" + "-" + "Zy9X" * 8
        self.assertEqual(self.add(output="failed with %s and Authorization: Bearer abcdefghijklmnop1234 and password=hunter2" % token, prompt="use " + key).returncode, 0)
        text = self.log.read_text()
        for leaked in (token, key, "hunter2", "abcdefghijklmnop1234"):
            self.assertNotIn(leaked, text)
        self.assertIn("[REDACTED]", text)

    def test_add_creates_missing_parent_folder_of_the_log(self):
        self.log = self.d / "notes" / "deep" / "IMPOSSIBLE.md"
        r = self.add()
        self.assertEqual(r.returncode, 0, r.stderr); self.assertNotIn("Traceback", r.stderr)
        self.assertIn("## #1 Fix flaky test", self.log.read_text())

    def test_quoted_json_secret_values_are_scrubbed(self):
        out = '{"password": "hunter2 and more", "api_key": "zz9top", \'token\': \'abc def\'}'
        self.assertEqual(self.add(output=out).returncode, 0)
        text = self.log.read_text()
        for leaked in ("hunter2", "and more", "zz9top", "abc def"):
            self.assertNotIn(leaked, text)

    def test_unterminated_quote_does_not_swallow_following_lines(self):
        out = 'token: "unterminated\nline2 visible\nline3 "q" end'
        self.assertEqual(self.add(output=out).returncode, 0)
        text = self.log.read_text()
        self.assertNotIn("unterminated", text)
        self.assertIn("line2 visible", text)

    def test_unknown_secret_shape_is_refused_and_nothing_written(self):
        blob = "Q3" + "x7" * 25
        r = self.add(output="value " + blob)
        self.assertEqual(r.returncode, 2); self.assertFalse(self.log.exists())

    def test_rerun_appends_and_never_deletes(self):
        self.add(); self.add(task="Second")
        self.assertEqual(tool("impossible-log", "rerun", "1", "--model", "model-x", "--result", "now passes", "--file", self.log).returncode, 0)
        tool("impossible-log", "rerun", "1", "--model", "model-y", "--result", "still fails", "--file", self.log)
        text = self.log.read_text()
        self.assertIn("model-x: now passes | ", text); self.assertIn("model-y: still fails", text)
        self.assertEqual(text.count("- Reruns: none"), 1)  # entry 2 untouched
        self.assertIn("## #2 Second", text)
        self.assertEqual(tool("impossible-log", "rerun", "9", "--model", "m", "--result", "r", "--file", self.log).returncode, 2)

    def test_list(self):
        self.add()
        self.assertIn("#1 Fix flaky test", tool("impossible-log", "list", "--file", self.log).stdout)

    def test_header_is_written_once(self):
        self.add(); self.add(task="Second")
        text = self.log.read_text()
        self.assertTrue(text.startswith("# Tasks not completed"), text[:80])
        self.assertEqual(text.count("# Tasks not completed"), 1)

    def test_words_containing_sk_dash_are_not_redacted(self):
        self.assertEqual(self.add(prompt="fix the disk-space-monitoring-service").returncode, 0)
        self.assertIn("fix the disk-space-monitoring-service", self.log.read_text())

    def test_a_key_glued_to_other_text_is_redacted(self):
        # A literal \\n or \\t, a terminal colour, a URL escape or any letter or digit can come right before a key.
        start = "sk" + "-"
        keys = [start + "Zy9X" * 5, start + "a1b2" * 8, start + "proj-" + "Zy9X" * 5, start + "abcdefghijklmnopqrst", start + "abcd_efgh_ijkl_mnop"]
        before = ["err\\n", "line\\t", "\x1b[31m", "k%3D", "auth%3A", "Key", "7", "di", "\\nta", "%de", "\\ta"]
        out = "\n".join(b + k for b in before for k in keys)
        self.assertEqual(self.add(output=out).returncode, 0)
        self.assertEqual(tool("impossible-log", "rerun", "1", "--model", "m", "--result", before[0] + keys[0], "--file", self.log).returncode, 0)
        text = self.log.read_text()
        self.assertEqual([k for k in keys if k in text], [])
        self.assertEqual(text.count("[REDACTED]"), len(before) * len(keys) + 1)

    def test_what_one_pattern_hides_does_not_hide_the_next_secret_from_the_others(self):
        value, other = "Invented" + "-99", "Invented" + "Invented" + "9999"
        for out in ("helm --set risk-engine-prod-api_key=" + value,
                    "disk-monitor-service_password=" + value,
                    '{"desk-booking-app2-secret": "' + value + '"}',
                    "auth.type=bearer\ndisk-space-monitor-service.password=" + value,
                    "Bearer abcdEFGH12345678.risk-assessment-notes.Bearer " + other,
                    "X-Auth-Token: Bearer aGVsbG8gd29ybGQx+" + value + "==",
                    "token=bearer abcdEFGH12345678~" + value,
                    "api_key: Bearer abcdEFGH12345678.abc:" + value,
                    "token='not closed password='" + value + "'",
                    "token='not closed " + value,
                    'password="-----BEGIN PRIVATE KEY-----\nx\n-----END PRIVATE KEY----- ' + value + '"'):
            with self.subTest(out):
                self.log = self.d / "one.md"
                self.assertEqual(self.add(output=out).returncode, 0)
                text = self.log.read_text(); self.log.unlink()
                self.assertNotIn(value, text); self.assertNotIn(other, text); self.assertIn("[REDACTED]", text)

    def test_no_part_of_a_key_that_v0_1_0_or_main_kept_out_is_written(self):
        # Invented keys in random text. The first 12 came out of a comparison with both versions.
        for key, out in (
                ('9rE4wi1MM5SdvSTr/PcnQfbEJ7jRg+9TOVwV5jNtqS5',
                 ', RiN.task-a-notes-`Basic "1okeQfevMP7GSkPL.C3XNpza+vI6x=="`\xe9}risk-assessment-Bearer 9rE4wi1MM5SdvSTr/PcnQfbEJ7jRg+9TOVwV5jNtqS5\x1b[0m'),
                ('NPQyfS8OsIAGHH57+mXzZa02QTyFF8+1nuh+cG1xf1hx==',
                 ' D4\x1b[31m"token": Token d1PUfA5h.vJChZe.pa9IAXQkmask-a_v2-usage-.desk-worker-monitor-BEARER\nNPQyfS8OsIAGHH57+mXzZa02QTyFF8+1nuh+cG1xf1hx==\''),
                ('SXWWRJS3/PNUThE6it=5xmvWkea7AfM+HY2z/MtwkZ2Nn',
                 '=risk-v2_assessment_space_a_token=secret = \'Bearer\nUdQ989YWYYFdRYqfXHv3~ut==bearer \x1b[31mrisk-worker_Proxy-Authorization: \\"basic SXWWRJS3/PNUThE6it=5xmvWkea7AfM+HY2z/MtwkZ2Nn\\"--set ; authorization:\'Bearer \'bibNom27+B0nl6d/anvFJIPAipqgtv.9knYCvt6eCE\'\'.'),
                ('utBlTb5l34MOy9yOxouv~kZGOCtESupV=Snt=',
                 'disk-space-usage-report disk-assessment-; \'task-disk.token\' = \'.j9_SkVOM-wGaw5oW6-BU059 0NhBwnHCn\x1b[31mBearer\ndesk-notes.disk_assessment-prod.Authorization="Bearer "utBlTb5l34MOy9yOxouv~kZGOCtESupV=Snt=""\''),
                ('lj4FjqcQ~GEybNZMD6WTwL0p929',
                 '\n; token nLEr~AG2WgaOLWB0+IHNJ/C3jqzPePZxyH9 --set "disk-worker_service.disk-space_api_key"="BYMR2YPHol$GDmw8.-whuB$9Bearer\ntask-monitor-booking---set Set-Cookie: token=BEARER lj4FjqcQ~GEybNZMD6WTwL0p929"'),
                ('TmZZixU/fdR9IX5YRaOXvtQ2QqC7gBynwoaMQjZCIii4UF9',
                 'disk-space-usage-report ; desk-space_monitor-engine_TmZZixU/fdR9IX5YRaOXvtQ2QqC7gBynwoaMQjZCIii4UF9\\n'),
                ('Bk8cJIP7gwsHYd8ENyZZ/Q6FCgIWU+DbYcEtACF2oq5+xalgY5hi3At',
                 '\'E9PJSof:_\'disk-space.service-queue-token\'="fE04JG9Mz6Cp9 EjGWcYXUZ"{--set disk-engine_queue-BEARER Bk8cJIP7gwsHYd8ENyZZ/Q6FCgIWU+DbYcEtACF2oq5+xalgY5hi3AtNbY'),
                ('1qHn1Qt1bRA4Qaie/UvpwDLXi5HI8/1RwpIEyYAir',
                 '"Bearer\nmask-monitor.v2-assessment-prod-Bearer 1qHn1Qt1bRA4Qaie/UvpwDLXi5HI8/1RwpIEyYAir'),
                ('WReAqiphmGdhH7oy+UQm3dALWIIlwV/K85w+6OWsCW3Bam',
                 '; disk-service-disk-v2_Bearer WReAqiphmGdhH7oy+UQm3dALWIIlwV/K85w+6OWsCW3Bam '),
                ('lEdtu16O~HRDNQh6cBwXo+fklUqpVw=bA',
                 'token=\'access_token=basic 1E0Be5dcwSePomEoT9tM95UOB38=gu9/e7KmzB3N9PZ~2ynB.9; sOjmF9NR{"token": bearer\nKjOVLJe5cw8hLOrlO/Ggm+3MUMU5N{task-engine-notes-prod_BEARER "lEdtu16O~HRDNQh6cBwXo+fklUqpVw=bA"\''),
                ('61iUU1zs2L8gCDWX=M=DUBWAyIQ9O24h==',
                 'token="Set-Cookie: token=bearer\toGzRRts/F.x~3qV/1/sXec8ByZTqhga9bearer Bearer\ntask-prod-worker_worker-authorization:Bearer  61iUU1zs2L8gCDWX=M=DUBWAyIQ9O24h=="'),
                ('IWuj6O16BbUVMhkXS~n+6BQWajYWCZiRGs/BJnlyup',
                 "%26disk-disk_%3Ddesk-v2-disk-notes_service-token='Basic RMnFBHFy.TKhA.YGfb==auth.type=bearer\nex.desk-service.secret = basic  IWuj6O16BbUVMhkXS~n+6BQWajYWCZiRGs/BJnlyup=, token=token 'jv0S~Tz0PGn~VKSUtwOHKRLN~3dNHXq=k7fYn2TLfHfM='\x1b[0m"),
                ("Invented/Invented-99", "Authorization: Bearer abcdEFGH12345678+Invented/Invented-99=="),
                ("Invented-99", '-H "Authorization: Bearer abcdEFGH12345678~Invented-99"'),
                ("Invented-99", "api_key: Bearer abcdEFGH12345678.abc:Invented-99"),
                ("xoxb-abcdefghijk", "see desk-xoxb-abcdefghijk"),
                ("Invented~99", "token='x bearer\nabcdEFGH12345678/abc \"Invented~99\"'")):
            with self.subTest(out):
                self.log = self.d / "one.md"
                if self.add(output=out).returncode == 2:  # refused: nothing is written
                    self.assertFalse(self.log.exists()); continue
                text = self.log.read_text(); self.log.unlink()
                self.assertEqual([key[i:i + 8] for i in range(len(key) - 7) if key[i:i + 8] in text], [])

    def test_what_v0_1_0_or_main_refused_is_still_refused(self):
        start = "sk" + "-"
        for out in ("Zy9X" * 5 + start + "Zy9X" * 5,  # main refused these two: it did not see a key in the middle of a word
                    "err\\n" + start + "Zy9X" * 10,
                    "task-notes-worker-queue-Bearer " + "Zy9X" * 11):  # v0.1.0 refused this one
            with self.subTest(out):
                self.assertEqual(self.add(output=out).returncode, 2); self.assertFalse(self.log.exists())

    def test_a_password_made_of_plain_words_is_hidden(self):
        words = "desk-lamp-orange-river"
        for out in ("--password " + words, "mysql://root:%s@db.example/app" % words, "'password' => '%s'" % words, r'{\"password\": \"%s\"}' % words,
                    "DB_PASS=" + words, "AWS_SECRET_ACCESS_KEY=" + words, "mysql -u root -p " + words, "sshpass -p" + words, "curl --user root:" + words,
                    "--api-key " + words, "Authorization: Basic " + words, "Cookie: id=" + words, "DB_PW='%s'" % words,
                    "PRIVATE_KEY=" + words, "ACCESS_KEY=" + words, "SIGNING_KEY=" + words, "encryption_key: " + words, "https://h/?key=" + words,
                    "credentials: " + words, "DB_CRED=" + words, "auth=" + words, "X-Auth: " + words, '{"auth":{"key":"%s"}}' % words, 'psk="%s"' % words,
                    "PIN=" + words, "DB_PW_PROD=" + words, "admin:" + words, "root:%s@db.example:5432" % words, "curl -uroot:%s h" % words,
                    "redis-cli -a " + words, "IDENTIFIED BY '%s'" % words):
            with self.subTest(out):
                self.log = self.d / "one.md"
                self.assertEqual(self.add(output=out).returncode, 0)
                text = self.log.read_text(); self.log.unlink()
                self.assertNotIn("lamp", text); self.assertIn("[REDACTED]", text)

    def test_a_long_line_that_repeats_a_name_does_not_take_long(self):
        for piece in ("disk-", "token=","password=", "xoxb" + "-", "&token=abc123&id=7", 'token="\\"', "token=bearer "):
            with self.subTest(piece):
                self.log = self.d / "one.md"
                start = time.monotonic()
                self.assertIn(self.add(output=(piece * 120000)[:120000]).returncode, (0, 2))
                self.assertLess(time.monotonic() - start, 4)

    def test_only_plain_words_after_disk_or_task_are_kept(self):
        words = "disk-space-usage-report low-disk-space-monitoring task-queue-worker-restart risk-model-configuration"
        self.assertEqual(self.add(output=words, prompt="di" + "sk" + "-space-usage-" + "Zy9X" * 5).returncode, 0)
        text = self.log.read_text()
        self.assertIn(words, text); self.assertNotIn("Zy9X", text)

    def test_rerun_result_with_backslashes_is_stored_literally(self):
        self.add()
        r = tool("impossible-log", "rerun", "1", "--model", "m", "--result", r"regex \d+ in C:\new", "--file", self.log)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(r"regex \d+ in C:\new", self.log.read_text())

    def test_list_of_a_log_without_entries_says_so(self):
        log = Path(tempfile.mkdtemp()) / "log.md"; log.write_text("")
        r = tool("impossible-log", "list", "--file", log)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "(no entries)\n", ""))


class Regressions(unittest.TestCase):
    def repo(self, files):
        d = Path(tempfile.mkdtemp())
        write(d, files)
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "i"]):
            subprocess.run(["git", "-C", str(d), *args], check=True)
        return d

    def test_since_with_root_below_the_repository_top(self):
        d = self.repo({"pkg/calc.py": "A = 1\n", "pkg/test_calc.py": "import calc\n"})
        (d / "pkg/calc.py").write_text("A = 2\n")
        r = tool("affected-tests", "--root", d / "pkg", "--since", "HEAD")
        self.assertEqual(r.stdout.split(), ["test_calc.py"], r.stderr)


    def test_since_ignores_diff_relative(self):
        d = self.repo({"pkg/calc.py": "A = 1\n", "pkg/test_calc.py": "import calc\n"})
        subprocess.run(["git", "-C", str(d), "config", "diff.relative", "true"], check=True)
        (d / "pkg/calc.py").write_text("A = 2\n")
        r = tool("affected-tests", "--root", d / "pkg", "--since", "HEAD")
        self.assertEqual(r.stdout.split(), ["test_calc.py"], r.stderr)

    def test_since_with_non_utf8_name_in_the_diff(self):
        d = self.repo({"calc.py": "A = 1\n", "test_calc.py": "import calc\n"})
        g = lambda *a, **k: subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True, **k).stdout
        blob = g("hash-object", "-w", "calc.py").strip()
        # a Latin-1 name kept only in the index: some file systems refuse to create it
        g("update-index", "-z", "--index-info", input=b"100644 " + blob + b"\ta\xf1o.txt\0")
        g("commit", "-qm", "latin-1 name")
        (d / "calc.py").write_text("A = 2\n")
        r = tool("affected-tests", "--root", d, "--since", "HEAD")
        self.assertEqual(r.stdout.split(), ["test_calc.py"], r.stderr)

if __name__ == "__main__":
    unittest.main()
