#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""worker_guard: ミッション10・37用の「古いPIDファイルの処理」

安全のため、何も壊さず・CPUも使わず、1秒ごとに眠るだけのプロセスです。
起動すると run/worker.pid に自分のPIDを書き、
止められると（SIGTERM）自分で run/worker.pid を片付けます。
"""

import os
import signal
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def base():
    env = (os.environ.get("DOJO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return HERE


BASE = base()
RUN = BASE / "run"
PIDFILE = RUN / "worker.pid"


def cleanup(*_args):
    try:
        if PIDFILE.exists() and PIDFILE.read_text().strip() == str(os.getpid()):
            PIDFILE.unlink()
    except Exception:
        pass
    sys.exit(0)


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    PIDFILE.write_text(str(os.getpid()) + "\n", encoding="utf-8")
    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)
    sys.stderr.write("[worker_guard] pid=%d で待機中（sleepループ）\n" % os.getpid())
    sys.stderr.flush()
    while True:
        time.sleep(1)


if __name__ == "__main__":
    main()
