#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""インフラ特訓道場 指令室（dojo.py）

使い方:
  python3 ~/infra-dojo/dojo.py next     # 次の事件を起こす
  python3 ~/infra-dojo/dojo.py hint     # 進行中のミッションのヒント
  python3 ~/infra-dojo/dojo.py status    # いまの状態
  python3 ~/infra-dojo/dojo.py list      # 5つのミッション一覧（答えなし）
  python3 ~/infra-dojo/dojo.py reset     # 事件を取り消して片付ける
  python3 ~/infra-dojo/dojo.py reset --all  # クリア数も0に戻す

事件は ~/infra-dojo の中だけで完結し、
ほかのアプリ(8080/8090など)には一切触りません。
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import missions
from missions import (BIG_LOG, CONFIG, CONFIG_BAK, DATA, LOCK, LOGS, MISSIONS,
                      ROOT, ROGUE_PID_FILE, ROGUE_SCRIPT, RUN, SECRET,
                      SERVER_PID_FILE, http_ok, load_state, mission_by_id,
                      now_str, pid_alive, save_state, scan_rogue_pids,
                      service_pid)

BIG_SIZE = 50 * 1024 * 1024
UNIT_PATH = Path("/etc/systemd/system/infra-dojo.service")


# ---------------------------------------------------------------------------
# 設定・状態
# ---------------------------------------------------------------------------
def read_config():
    """壊れていれば None を返す（next を止めるため）。"""
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:
        return None
    return cfg if isinstance(cfg, dict) else None


def port_of(cfg):
    try:
        port = int(cfg.get("port", 8099))
    except Exception:
        return 8099
    return port if 1 <= port <= 65535 else 8099


def service_up(cfg):
    pid = service_pid()
    if not pid:
        return False
    return http_ok(port_of(cfg or {}), timeout=1.5)


def stop_service():
    """道場のサービスを止める。root権限がなくても止まるようにしている。"""
    how = None
    installed = (ROOT == Path(__file__).resolve().parent
                 and UNIT_PATH.exists()
                 and not os.environ.get("DOJO_NO_SYSTEMCTL"))
    if installed:
        for cmd in (["systemctl", "stop", "infra-dojo"],
                    ["sudo", "-n", "systemctl", "stop", "infra-dojo"]):
            try:
                res = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, timeout=20)
                if res.returncode == 0:
                    how = " ".join(cmd)
                    break
            except Exception:
                continue
    pid = service_pid()
    if pid and how is None:
        try:
            os.kill(pid, signal.SIGTERM)
            how = "プロセス停止 (PID %d)" % pid
        except OSError as exc:
            return "停止できませんでした: %s" % exc
    for _ in range(60):
        if service_pid() is None:
            break
        time.sleep(0.1)
    if service_pid() is not None:
        try:
            os.kill(service_pid(), signal.SIGKILL)
            how = (how or "") + " / SIGKILL"
            time.sleep(0.3)
        except OSError:
            pass
    return how or "もともと停止していました"


# ---------------------------------------------------------------------------
# 事件の発生
# ---------------------------------------------------------------------------
def fault_service_stopped():
    how = stop_service()
    return "サービスを止めました（%s）" % how


def fault_broken_config():
    try:
        if CONFIG.exists() and not CONFIG_BAK.exists():
            shutil.copy2(str(CONFIG), str(CONFIG_BAK))
        broken = (
            "{\n"
            "  \"host\": \"0.0.0.0\",\n"
            "  \"port\": 8099\n"
            "  \"max_logs_mb\": 10\n"
            "}\n"
        )
        CONFIG.write_text(broken, encoding="utf-8")
    except OSError as exc:
        return "config.json を書き換えられませんでした: %s" % exc
    how = stop_service()
    return "config.json を書き換えました（2行目のあとにカンマ抜け）／%s" % how


def fault_big_log():
    LOGS.mkdir(parents=True, exist_ok=True)
    try:
        with open(str(BIG_LOG), "wb") as fh:
            chunk = b"DEBUG 2026-12-01 00:00:00 dummy noise line\n" * 512
            for _ in range(BIG_SIZE // len(chunk)):
                fh.write(chunk)
            fh.write(b"x" * (BIG_SIZE % len(chunk)))
    except OSError as exc:
        return "巨大ログを作れませんでした: %s" % exc
    how = stop_service()
    return "logs/bloated_debug.log を 50MB にしました／%s" % how


def fault_secret_permission():
    if not SECRET.exists():
        DATA.mkdir(parents=True, exist_ok=True)
        SECRET.write_text("dojo-secret-%s\n" % os.urandom(4).hex(),
                          encoding="utf-8")
    try:
        os.chmod(str(SECRET), 0o000)
    except OSError as exc:
        return "権限を変えられませんでした: %s" % exc
    how = stop_service()
    return "data/dojo_secret.txt を 000（誰も読めない）にしました／%s" % how


def fault_rogue_worker():
    RUN.mkdir(parents=True, exist_ok=True)
    already = scan_rogue_pids()
    if not already:
        env = dict(os.environ)
        env["DOJO_HOME"] = str(ROOT)
        try:
            subprocess.Popen([sys.executable, str(ROGUE_SCRIPT)],
                             cwd=str(ROOT), env=env,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except Exception as exc:
            return "rogue_worker を起動できませんでした: %s" % exc
        for _ in range(40):
            if scan_rogue_pids():
                break
            time.sleep(0.1)
    pids = scan_rogue_pids()
    how = stop_service()
    return ("rogue_worker を裏で起動しました (PID: %s)／%s"
            % (", ".join(str(p) for p in pids) or "?", how))


FAULTS = {
    1: fault_service_stopped,
    2: fault_broken_config,
    3: fault_big_log,
    4: fault_secret_permission,
    5: fault_rogue_worker,
}


def banner(m, detail):
    lines = [
        "",
        "=" * 54,
        " 🚨 事件発生！  Mission %d：%s %s" % (m["id"], m["emoji"], m["name"]),
        "=" * 54,
        " " + detail if detail else "",
        "",
        " 道場のサービスは止まっています。",
        " まずは、この2つを打ってみましょう:",
        "   sudo systemctl status infra-dojo",
        "   sudo journalctl -u infra-dojo -n 30",
        "",
        " ヒントが見たいとき:",
        "   python3 ~/infra-dojo/dojo.py hint",
        "",
        " 直したら、これで復旧:",
        "   sudo systemctl start infra-dojo",
        "",
        " モニター画面（復旧すると開きます）:",
        "   http://<このラズパイのIP>:8099/",
        "=" * 54,
        "",
    ]
    print("\n".join([x for x in lines if x is not None]))


def cmd_next(args):
    st = load_state()
    active = st.get("active_mission")
    if active:
        m = mission_by_id(active)
        print("⚠️ まだ Mission %s「%s」が残っています。"
              % (active, m["name"] if m else ""))
        print("   まず復旧させてください（今のヒントは hint で見られます）。")
        print("   どうしても取り消すとき: python3 ~/infra-dojo/dojo.py reset")
        return 2
    cfg = read_config()
    if cfg is None:
        print("⚠️ config.json が壊れているので、次の事件を出せません。")
        print("   まず設定ファイルを直してください:")
        print("     cat -n ~/infra-dojo/config.json")
        print("     python3 -m json.tool ~/infra-dojo/config.json")
        return 2
    if not service_up(cfg):
        print("⚠️ いま道場のサービスが動いていません。")
        print("   先に起動してから next してください:")
        print("     sudo systemctl start infra-dojo")
        print("     python3 ~/infra-dojo/dojo.py status")
        return 2

    mid = None
    if args:
        try:
            mid = int(args[0])
        except ValueError:
            mid = None
        if mid is not None and mission_by_id(mid) is None:
            print("ミッション番号は 1〜5 で指定してください。")
            return 2
    if mid is None:
        mid = (int(st.get("last_mission") or 0) % len(MISSIONS)) + 1

    m = mission_by_id(mid)
    st["active_mission"] = mid
    st["active_started_at"] = now_str()
    st["last_mission"] = mid
    st["pending_celebration"] = False
    save_state(st)

    try:
        detail = FAULTS[mid]()
    except Exception as exc:
        print("⚠️ 事件の発生中にエラー: %s" % exc)
        print("   python3 ~/infra-dojo/dojo.py reset で取り消せます。")
        return 3

    banner(m, detail)
    return 0


def cmd_status(args):
    cfg = read_config()
    st = load_state()
    pid = service_pid()
    up = service_up(cfg) if cfg else False
    print("── インフラ特訓道場 status ──")
    print(" 部屋: %s" % ROOT)
    if cfg is None:
        print(" 設定: ⚠️ config.json が壊れています")
    else:
        print(" 設定: OK (port %d)" % port_of(cfg))
    if up:
        print(" サービス: 🟢 動作中 (PID %s)" % pid)
    elif pid:
        print(" サービス: 🟡 プロセスはいるが応答なし (PID %s)" % pid)
    else:
        print(" サービス: 🔴 停止中")
    active = st.get("active_mission")
    if active:
        m = mission_by_id(active)
        print(" ミッション: ⚠️ Mission %s「%s」進行中（%s〜）"
              % (active, m["name"] if m else "", st.get("active_started_at")))
    else:
        print(" ミッション: なし（次の事件を出せます）")
    print(" クリア数: %s 回" % st.get("cleared_count", 0))
    if st.get("last_cleared"):
        lc = st["last_cleared"]
        print(" 前回クリア: Mission %s「%s」 %s"
              % (lc.get("mission"), lc.get("name"), lc.get("at")))
    lf = st.get("last_failure")
    if lf:
        print(" 前回の起動エラー: %s (%s)" % (lf.get("title"), lf.get("at")))
    rogues = scan_rogue_pids()
    if rogues:
        print(" ⚠️ rogue_worker: PID %s"
              % ", ".join(str(p) for p in rogues))
    if BIG_LOG.exists():
        print(" ⚠️ 巨大ログあり: %s (%.0f MB)"
              % (BIG_LOG, BIG_LOG.stat().st_size / 1024.0 / 1024.0))
    try:
        mode = SECRET.stat().st_mode & 0o777
        if mode & 0o444 == 0:
            print(" ⚠️ %s の権限が %03o です" % (SECRET, mode))
    except OSError:
        pass
    print("")
    print(" ヒント: python3 ~/infra-dojo/dojo.py hint")
    return 0 if up else 1


def cmd_hint(args):
    st = load_state()
    active = st.get("active_mission")
    if not active:
        print("いまは進行中のミッションがありません。")
        print("次の事件はこちら: python3 ~/infra-dojo/dojo.py next")
        return 0
    m = mission_by_id(active)
    print("=" * 54)
    print(" Mission %s：%s %s" % (active, m["emoji"], m["name"]))
    print("=" * 54)
    print(" " + m["story"])
    print("")
    print(" ヒント:")
    for line in m["hint"]:
        print("   " + line)
    print("")
    print(" それでも分からなければ、この画面のログをAIに貼って相談OK！")
    print("=" * 54)
    return 0


def cmd_list(args):
    print("── 5つのミッション（答えは hint で）──")
    for m in MISSIONS:
        print(" Mission %d  %s %s" % (m["id"], m["emoji"], m["name"]))
    print("")
    print(" 次の事件: python3 ~/infra-dojo/dojo.py next")
    print(" 番号を指定: python3 ~/infra-dojo/dojo.py next 3")
    return 0


def cmd_reset(args):
    st = load_state()
    notes = []
    for pid in scan_rogue_pids():
        try:
            os.kill(pid, signal.SIGTERM)
            notes.append("rogue_worker (PID %d) を止めました" % pid)
        except OSError:
            pass
    time.sleep(0.3)
    for path in (LOCK, ROGUE_PID_FILE):
        try:
            if path.exists():
                path.unlink()
                notes.append("%s を消しました" % path.name)
        except OSError:
            pass
    if BIG_LOG.exists():
        try:
            BIG_LOG.unlink()
            notes.append("bloated_debug.log を消しました")
        except OSError:
            pass
    if CONFIG_BAK.exists():
        try:
            json.loads(CONFIG.read_text(encoding="utf-8"))
        except Exception:
            try:
                shutil.copy2(str(CONFIG_BAK), str(CONFIG))
                notes.append("config.json をバックアップから戻しました")
            except OSError:
                pass
    if SECRET.exists():
        try:
            if (SECRET.stat().st_mode & 0o777) & 0o444 == 0:
                os.chmod(str(SECRET), 0o644)
                notes.append("dojo_secret.txt の権限を 644 に戻しました")
        except OSError:
            pass
    st["active_mission"] = None
    st["active_started_at"] = None
    st["pending_celebration"] = False
    if "--all" in args:
        st["cleared"] = []
        st["cleared_count"] = 0
        st["last_mission"] = 0
        st["last_cleared"] = None
        st["last_failure"] = None
        notes.append("クリア数も0に戻しました")
    save_state(st)
    print("── reset 完了 ──")
    for note in notes:
        print(" ・" + note)
    if not notes:
        print(" ・片付けるものはありませんでした")
    print("")
    print(" サービスを起動: sudo systemctl start infra-dojo")
    return 0


def cmd_help(args=None):
    print(__doc__.strip())
    return 0


COMMANDS = {
    "next": cmd_next,
    "status": cmd_status,
    "hint": cmd_hint,
    "list": cmd_list,
    "reset": cmd_reset,
    "help": cmd_help,
    "--help": cmd_help,
    "-h": cmd_help,
}


def main(argv):
    missions.drop_to_owner()
    if len(argv) < 2:
        return cmd_help()
    cmd = argv[1]
    handler = COMMANDS.get(cmd)
    if handler is None:
        print("知らないコマンドです: %s" % cmd)
        print("")
        return cmd_help()
    return handler(argv[2:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
