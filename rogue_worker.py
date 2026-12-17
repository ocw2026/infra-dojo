#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rogue_worker: ミッション5用の「邪魔な裏プロセス」

安全のため、何も壊さず・CPUも使わず、1秒ごとに眠るだけのプロセスです。
起動すると run/dojo.lock を作り、止められると（SIGTERM）自分で片付けます。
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
LOCK = RUN / "dojo.lock"
PIDFILE = RUN / "rogue.pid"


def cleanup(*_args):
    for path in (LOCK, PIDFILE):
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass
    sys.exit(0)


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    PIDFILE.write_text(str(os.getpid()) + "\n", encoding="utf-8")
    LOCK.write_text("rogue_worker pid=%d since=%s\n"
                    % (os.getpid(), time.strftime("%Y-%m-%d %H:%M:%S")),
                    encoding="utf-8")
    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)
    sys.stderr.write("[rogue_worker] pid=%d で待機中（sleepループ）\n" % os.getpid())
    sys.stderr.flush()
    while True:
        time.sleep(1)


if __name__ == "__main__":
    main()
