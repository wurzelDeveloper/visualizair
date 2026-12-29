"""Everything that a plugin can do wrong."""

import ctypes
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import visualizair as vz
from pydantic import BaseModel

print("printed while loading")
plugin = vz.Plugin(id="hazards", api=1)
runs = 0


class Params(BaseModel):
    text: str = ""
    seconds: float = 30


def analysis(function):
    return plugin.analysis(id=function.__name__.replace("_", "-"))(function)


@analysis
def process(ctx: vz.Context):
    """Tells which process this is, and for how many analyses it has been used."""
    global runs
    runs += 1
    return vz.Result(facts={"pid": os.getpid(), "runs": runs, "cwd": os.getcwd(), "gives way": _gives_way()})


def _gives_way() -> int:
    if sys.platform != "win32":
        return os.nice(0)
    this = ctypes.c_void_p(-1)
    return ctypes.windll.kernel32.GetPriorityClass(this)


@analysis
def wait(ctx: vz.Context, p: Params):
    ctx.progress(0.25, "Waiting")
    deadline = time.monotonic() + p.seconds
    while time.monotonic() < deadline and not (p.text and Path(p.text).exists()):
        time.sleep(0.05)
    return vz.Result(facts={"waited": "yes"})


@analysis
def sleep(ctx: vz.Context, p: Params):
    ctx.progress(0.25, "Sleeping")
    time.sleep(p.seconds)
    return vz.Result()


@analysis
def busy(ctx: vz.Context):
    ctx.progress(0.25, "Busy")
    while True:
        pass


@analysis
def stubborn(ctx: vz.Context):
    """Neither listens to a cancel nor to an interruption."""
    ctx.progress(0.25, "Not listening")
    while True:
        try:
            time.sleep(0.1)
        except BaseException:
            print("no")


@analysis
def regular_expression(ctx: vz.Context):
    """Keeps Python's lock, so no other thread of the process gets a turn."""
    ctx.progress(0.25, "Matching")
    time.sleep(0.3)
    re.match(r"(a+)+$", "a" * 60 + "b")


@analysis
def query(ctx: vz.Context):
    ctx.progress(0.25, "Query")
    long = "SELECT sum(sin(a.range * b.range)) AS s FROM range(1000000) a, range(1000000) b"
    return vz.Result(tables=[ctx.table("t", long)])


@analysis
def leave(ctx: vz.Context):
    print("last words")
    os._exit(3)


@analysis
def crash(ctx: vz.Context):
    if sys.platform == "win32":  # there ctypes makes an error of a crash, but not in a thread of the system
        system = ctypes.WinDLL("kernel32")
        system.CreateThread(None, 0, ctypes.c_void_p(16), None, 0, None)
        time.sleep(60)
    ctypes.string_at(0)


@analysis
def killed(ctx: vz.Context):
    os.kill(os.getpid(), signal.SIGKILL)


@analysis
def sys_exit(ctx: vz.Context):
    sys.exit("enough")


@analysis
def mistake(ctx: vz.Context):
    print("before the mistake")
    return {}["missing"]


@analysis
def no_memory(ctx: vz.Context):
    return bytearray(1 << 62)


@analysis
def endless_text(ctx: vz.Context):
    while True:
        print("x" * 100_000)


@analysis
def much_progress(ctx: vz.Context):
    for i in range(20_000):
        ctx.progress(i / 20_000, f"Step {i}")
    print("\n".join(f"line {i}" for i in range(300)))
    raise ValueError("end")


@analysis
def raw_output(ctx: vz.Context):
    """What would break the messages to the server if they shared the standard output."""
    os.write(1, b'{"type": "done", "id": 1}\n')
    subprocess.run([sys.executable, "-c", "print('from a child')"], check=True)
    sys.stdin.read()
    raise ValueError("end")


@analysis
def leaves_a_thread(ctx: vz.Context):
    threading.Thread(target=time.sleep, args=(60,), daemon=True).start()
    return vz.Result(facts={"pid": os.getpid()})


@analysis
def leaves_a_process(ctx: vz.Context):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    return vz.Result(facts={"pid": os.getpid(), "child": child.pid})


@analysis
def waits_with_a_process(ctx: vz.Context, p: Params):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    ctx.progress(0.25, f"{os.getpid()} {child.pid}")
    time.sleep(p.seconds)
