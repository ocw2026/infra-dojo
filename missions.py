# -*- coding: utf-8 -*-
"""インフラ特訓道場 共通モジュール

パス・状態(state.json)・ミッション定義・プロセス確認をまとめたもの。
すべて ~/infra-dojo の中だけで完結します。
"""

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _root():
    env = (os.environ.get("DOJO_HOME") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return HERE


ROOT = _root()
CONFIG = ROOT / "config.json"
CONFIG_BAK = ROOT / "config.json.bak"
STATE = ROOT / "state.json"
LOGS = ROOT / "logs"
RUN = ROOT / "run"
DATA = ROOT / "data"
SECRET = DATA / "dojo_secret.txt"
LOCK = RUN / "dojo.lock"
ROGUE_PID_FILE = RUN / "rogue.pid"
SERVER_PID_FILE = RUN / "server.pid"
ROGUE_SCRIPT = ROOT / "rogue_worker.py"
BIG_LOG = LOGS / "bloated_debug.log"

# ---------------------------------------------------------------------------
# 5つの特訓ミッション
# ---------------------------------------------------------------------------
MISSIONS = [
    {
        "id": 1,
        "emoji": "🛑",
        "name": "サービスが停止した",
        "story": "道場のサーバーが、何の前ぶれもなく止まってしまいました。"
                 "ブラウザで道場の画面が開けません。",
        "hint": [
            "「止まっている」ときは systemctl の出番です。",
            "・状態を見る : sudo systemctl status infra-dojo",
            "・起こしてあげる : sudo systemctl start infra-dojo",
            "・緑の active (running) が出たら復旧完了です。",
        ],
        "fix": "sudo systemctl start infra-dojo",
        "check": ["sudo systemctl status infra-dojo"],
    },
    {
        "id": 2,
        "emoji": "📝",
        "name": "設定ファイルがこわれた",
        "story": "config.json を書き換えたときに、カンマを1つ忘れてしまったようです。"
                 "サービスが起動できません。",
        "hint": [
            "まずログを読む : sudo journalctl -u infra-dojo -n 30",
            "ログに『何行目』が出るので、そこを nano で直します。",
            "・開く : nano ~/infra-dojo/config.json",
            "・文法チェック : python3 -m json.tool ~/infra-dojo/config.json",
            "・元の設定は config.json.bak に残っています。",
        ],
        "fix": "nano ~/infra-dojo/config.json  (または cp ~/infra-dojo/config.json.bak ~/infra-dojo/config.json)",
        "check": ["sudo journalctl -u infra-dojo -n 30", "cat -n ~/infra-dojo/config.json"],
    },
    {
        "id": 3,
        "emoji": "🗑️",
        "name": "ログが増えすぎて容量オーバー",
        "story": "デバッグログを取りっぱなしにしていたら、logs フォルダが"
                 "10MB の上限を超えてしまいました。",
        "hint": [
            "一覧とサイズを見る : ls -lh ~/infra-dojo/logs/",
            "合計を見る : du -sh ~/infra-dojo/logs/",
            "不要なログを消す : rm ~/infra-dojo/logs/ファイル名",
        ],
        "fix": "rm ~/infra-dojo/logs/bloated_debug.log",
        "check": ["ls -lh ~/infra-dojo/logs/", "du -sh ~/infra-dojo/logs/"],
    },
    {
        "id": 4,
        "emoji": "🔒",
        "name": "秘密ファイルの権限エラー",
        "story": "data/dojo_secret.txt の権限が消えて、サーバーがファイルを"
                 "読めなくなりました (Permission denied)。",
        "hint": [
            "権限を見る : ls -l ~/infra-dojo/data/",
            "「----------」のようになっていたら権限ゼロです。",
            "読める権限を戻す :",
            "  chmod 644 ~/infra-dojo/data/dojo_secret.txt",
        ],
        "fix": "chmod 644 ~/infra-dojo/data/dojo_secret.txt",
        "check": ["ls -l ~/infra-dojo/data/"],
    },
    {
        "id": 5,
        "emoji": "👻",
        "name": "邪魔な裏プロセス",
        "story": "いつの間にか rogue_worker という怪しいプロセスが裏で動いていて、"
                 "サーバーがロック競合で起動できません。",
        "hint": [
            "犯人さがし : ps aux | grep rogue",
            "止める : kill 表示されたPIDの数字",
            "確認 : ps aux | grep rogue で何も出なければOK",
        ],
        "fix": "kill <PID>",
        "check": ["ps aux | grep rogue", "ps aux | grep infra-dojo"],
    },
]


def mission_by_id(mid):
    try:
        mid = int(mid)
    except (TypeError, ValueError):
        return None
    for m in MISSIONS:
        if m["id"] == mid:
            return m
    return None


DEFAULT_STATE = {
    "cleared_count": 0,
    "cleared": [],
    "active_mission": None,
    "active_started_at": None,
    "last_mission": 0,
    "pending_celebration": False,
    "last_cleared": None,
    "last_failure": None,
}


def load_state():
    st = {
        "cleared_count": 0,
        "cleared": [],
        "active_mission": None,
        "active_started_at": None,
        "last_mission": 0,
        "pending_celebration": False,
        "last_cleared": None,
        "last_failure": None,
    }
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return st
    except Exception:
        return st
    if isinstance(data, dict):
        st.update(data)
    if not isinstance(st.get("cleared"), list):
        st["cleared"] = []
    return st


def save_state(st):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, STATE)


def now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# プロセス確認（/proc を見るだけ。他サービスには触りません）
# ---------------------------------------------------------------------------
def pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False
    try:
        stat = Path("/proc/%d/stat" % pid).read_text(errors="replace")
        rest = stat.rsplit(")", 1)[-1].split()
        if rest and rest[0] == "Z":
            return False
    except Exception:
        pass
    return True


def _cmdline(pid):
    try:
        raw = Path("/proc/%d/cmdline" % pid).read_bytes()
    except Exception:
        return ""
    return raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()


def service_pid():
    """道場のサーバー(server.py)のPID。動いていなければ None。"""
    try:
        pid = int(SERVER_PID_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return None
    if not pid_alive(pid):
        return None
    if "server.py" not in _cmdline(pid):
        return None
    return pid


def scan_rogue_pids(root=None):
    """root の中で動いている rogue_worker.py のPID一覧（自分自身は除く）。"""
    root = Path(root or ROOT).resolve()
    key = str(root)
    found = []
    proc = Path("/proc")
    if proc.is_dir():
        try:
            entries = list(proc.iterdir())
        except OSError:
            entries = []
        for d in entries:
            if not d.name.isdigit():
                continue
            pid = int(d.name)
            if pid == os.getpid():
                continue
            cmd = _cmdline(pid)
            if "rogue_worker.py" in cmd and key in cmd and pid_alive(pid):
                found.append(pid)
    try:
        pid = int(ROGUE_PID_FILE.read_text(encoding="utf-8").strip())
        if pid not in found and pid != os.getpid() and pid_alive(pid):
            if "rogue_worker.py" in _cmdline(pid):
                found.append(pid)
    except Exception:
        pass
    return sorted(found)


def dir_total_bytes(path):
    total = 0
    files = []
    p = Path(path)
    if not p.is_dir():
        return 0, files
    for f in p.rglob("*"):
        try:
            if f.is_file() and not f.is_symlink():
                size = f.stat().st_size
                total += size
                files.append((size, f))
        except OSError:
            continue
    files.sort(key=lambda x: x[0], reverse=True)
    return total, files


def drop_to_owner():
    """sudo 付きで実行されても、道場の持ち主として動く。

    そうしないと state.json などが root のものになり、
    SSHユーザーで動くサーバーが書き込めなくなります。
    """
    if os.geteuid() != 0:
        return False
    try:
        st = ROOT.stat()
    except OSError:
        return False
    uid, gid = st.st_uid, st.st_gid
    if uid == 0:
        return False
    try:
        os.setgroups([])
    except Exception:
        pass
    try:
        os.setgid(gid)
        os.setuid(uid)
    except Exception:
        return False
    sys.stderr.write("[infra-dojo] sudo で起動されたので、"
                     "持ち主のユーザー(uid=%d)で動きます\n" % uid)
    return True


def http_ok(port, host="127.0.0.1", timeout=2.0):
    url = "http://%s:%d/healthz" % (host, port)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read().strip() == b"ok"
    except Exception:
        return False
