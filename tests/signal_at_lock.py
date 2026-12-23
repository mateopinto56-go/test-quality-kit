"""Runs a tool (argv[1:]) and sends it SIGTERM just when Popen has taken its internal lock, where an exception would leave it taken."""
import os, runpy, signal, subprocess, sys

class Lock:
    def __init__(self, lock): self.lock, self.taken = lock, 0
    def acquire(self, *a):
        got = self.lock.acquire(*a); self.taken += 1
        if self.taken == 5: os.kill(os.getpid(), signal.SIGTERM)
        return got
    def release(self): self.lock.release()
    def __enter__(self): self.lock.acquire()
    def __exit__(self, *a): self.lock.release()

init = subprocess.Popen.__init__
def wrapped(self, *a, **k):
    init(self, *a, **k); self._waitpid_lock = Lock(self._waitpid_lock)
subprocess.Popen.__init__ = wrapped
subprocess.Popen._wait_pidfd = subprocess.Popen._wait_kqueue = lambda *a: False  # Python 3.15 waits without the lock; earlier versions do not
del sys.argv[0]
runpy.run_path(sys.argv[0], run_name="__main__")
