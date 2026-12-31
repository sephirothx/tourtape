# ruff: noqa
"""Measures where the tests spend time. Prints sums over all workers. -p meter"""

import json, os, resource, time, glob, atexit
from collections import Counter

T = Counter()
OUT = os.environ.get("METER_DIR", "/tmp/meter")
START = time.perf_counter()


def wrap(cls, name, key):
    old = getattr(cls, name)

    def new(*a, **k):
        w = time.perf_counter()
        c = time.thread_time()
        try:
            return old(*a, **k)
        finally:
            T[key + ".wall"] += time.perf_counter() - w
            T[key + ".cpu"] += time.thread_time() - c
            T[key + ".n"] += 1

    setattr(cls, name, new)


def pytest_configure(config):
    os.makedirs(OUT, exist_ok=True)
    from tests import harness
    from tests.fakes import base

    wrap(harness.Tourtape, "start", "app start")
    wrap(harness.Tourtape, "stop", "app stop")
    wrap(harness.Browser, "_send", "browser send+parse")
    wrap(harness.Page, "__init__", "parse")
    wrap(harness.Browser, "__init__", "new client")
    wrap(harness.Browser, "wait_for", "wait_for")
    wrap(base.FakeService, "__init__", "fake start")
    wrap(base.FakeService, "close", "fake close")


def pytest_unconfigure(config):
    if not hasattr(config, "workerinput") and config.getoption("numprocesses", None):
        time.sleep(0.3)
        s = Counter()
        for f in glob.glob(OUT + "/*.json"):
            s.update(json.load(open(f)))
            os.remove(f)
        for k, v in sorted(s.items()):
            print(f"METER {k:28} {v:.1f}")
        return
    r = resource.getrusage(resource.RUSAGE_SELF)
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    T["zz worker user"] = r.ru_utime
    T["zz worker sys"] = r.ru_stime
    T["zz apps user"] = c.ru_utime
    T["zz apps sys"] = c.ru_stime
    json.dump(T, open(f"{OUT}/{os.getpid()}.json", "w"))
