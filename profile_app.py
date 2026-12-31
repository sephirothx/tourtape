# ruff: noqa
import cProfile, os, pstats, sys, tempfile, time
from pathlib import Path
from starlette.testclient import TestClient
from tourtape.app import create_app
from tourtape.runtime import Runtime
from tourtape import pages

for n in pages._templates.env.list_templates(extensions=["html"]):
    pages._templates.env.get_template(n)


def go():
    return create_app(
        Runtime(
            data_dir=Path(tempfile.mkdtemp(dir="/dev/shm" if os.path.exists("/dev/shm") else None))
        )
    )


def child(f):
    sys.stdout.flush()
    pid = os.fork()
    if not pid:
        f()
        sys.stdout.flush()
        os._exit(0)
    os.waitpid(pid, 0)


def timed():
    a = time.perf_counter()
    go()
    print("RESULT create_app median", time.perf_counter() - a)


def prof():
    p = cProfile.Profile()
    p.enable()
    go()
    p.disable()
    pstats.Stats(p).sort_stats("cumtime").print_stats(40)


for _ in range(3):
    child(timed)
child(prof)
