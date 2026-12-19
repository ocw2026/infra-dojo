#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""インフラ特訓道場 セットアップ（systemd 登録）

使い方（ラズパイ側で1回だけ）:
  sudo python3 ~/infra-dojo/setup.py

その他の使い方:
  sudo python3 ~/infra-dojo/setup.py --uninstall   # 道場を取り外す
  sudo python3 ~/infra-dojo/setup.py --timer       # 毎朝7時に自動で事件
  sudo python3 ~/infra-dojo/setup.py --no-timer    # 自動事件をやめる
  python3 ~/infra-dojo/setup.py --dry-run          # 何も変えずに中身を確認

作るもの:
  /etc/systemd/system/infra-dojo.service   （ポート8099の道場）
  /etc/systemd/system/infra-dojo-drill.*   （--timer のときだけ）
道場のデータは ~/infra-dojo の中だけに置きます。
"""

import os
import pwd
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import missions
from missions import (CONFIG, DATA, LOGS, ROOT, RUN, SECRET, STATE,
                      SERVER_PID_FILE, ensure_baseline, load_state, save_state,
                      service_pid)

UNIT = Path("/etc/systemd/system/infra-dojo.service")
TIMER_SERVICE = Path("/etc/systemd/system/infra-dojo-drill.service")
TIMER_UNIT = Path("/etc/systemd/system/infra-dojo-drill.timer")
DEFAULT_PORT = 8099


# ---------------------------------------------------------------------------
def owner_info(root):
    """道場フォルダの持ち主（＝SSHで使っているユーザー）を調べる。"""
    try:
        st = root.stat()
    except OSError:
        st = None
    uid = st.st_uid if st else os.getuid()
    try:
        pw = pwd.getpwuid(uid)
        return pw.pw_name, pw.pw_dir
    except KeyError:
        name = os.environ.get("SUDO_USER") or "admin"
        return name, "/home/%s" % name


def python_bin():
    for cand in ("/usr/bin/python3", shutil.which("python3")):
        if cand and Path(cand).exists():
            return cand
    return "/usr/bin/python3"


def unit_text(user):
    py = python_bin()
    return """[Unit]
Description=Infra Dojo (training server, port 8099)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User={user}
Group={user}
WorkingDirectory={root}
Environment=PYTHONUNBUFFERED=1
Environment=DOJO_HOME={root}
ExecStart={py} {root}/server.py
Restart=no
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
""".format(user=user, root=ROOT, py=py)


def timer_service_text(user):
    py = python_bin()
    return """[Unit]
Description=Infra Dojo daily drill (next mission)

[Service]
Type=oneshot
User={user}
Group={user}
WorkingDirectory={root}
Environment=DOJO_HOME={root}
ExecStart={py} {root}/dojo.py next
""".format(user=user, root=ROOT, py=py)


def timer_text():
    return """[Unit]
Description=Infra Dojo daily drill at 07:00

[Timer]
OnCalendar=*-*-* 07:00:00
Persistent=true
Unit=infra-dojo-drill.service

[Install]
WantedBy=timers.target
"""


def port_free(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def v4_ip():
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True,
                             text=True, timeout=8)
        ip = (out.stdout or "").strip().splitlines()
        if out.returncode == 0 and ip:
            return ip[0].strip()
    except Exception:
        pass
    return None


def apply_owner(user):
    """rootで作ったファイルを、SSHで使うユーザーの持ち物に直す。
    （サーバーはSSHのユーザーで動くので、state.json などを書ける必要がある）"""
    try:
        pw = pwd.getpwnam(user)
    except KeyError:
        return 0
    fixed = 0
    targets = [ROOT]
    try:
        targets += sorted(ROOT.rglob("*"))
    except OSError:
        pass
    for path in targets:
        try:
            os.chown(str(path), pw.pw_uid, pw.pw_gid)
            fixed += 1
        except OSError:
            pass
        if path.is_symlink():
            continue
        try:
            if path.is_dir():
                os.chmod(str(path), 0o755)
            elif path.name == "private.key":
                os.chmod(str(path), 0o600)
            elif path.name == "cleanup.py":
                os.chmod(str(path), 0o755)
            elif path.is_file():
                os.chmod(str(path), 0o644)
        except OSError:
            pass
    return fixed


def make_files(user):
    for d in (LOGS, RUN, DATA):
        d.mkdir(parents=True, exist_ok=True)
    if not CONFIG.exists():
        CONFIG.write_text(
            "{\n"
            "  \"host\": \"0.0.0.0\",\n"
            "  \"port\": %d,\n"
            "  \"max_logs_mb\": 10\n"
            "}\n" % DEFAULT_PORT,
            encoding="utf-8")
        print(" ・config.json を作りました (port %d)" % DEFAULT_PORT)
    else:
        print(" ・config.json はそのまま使います")
    if not SECRET.exists():
        SECRET.write_text("dojo-secret-%s\n" % os.urandom(8).hex(),
                          encoding="utf-8")
        os.chmod(str(SECRET), 0o644)
        print(" ・data/dojo_secret.txt を作りました")
    if not STATE.exists():
        save_state(load_state())
        print(" ・state.json を作りました")
    made = ensure_baseline()
    if made:
        print(" ・道場の基準ファイルを用意しました（%d個）" % len(made))
    else:
        print(" ・道場の基準ファイルはそろっています")
    fixed = apply_owner(user)
    if fixed:
        print(" ・%s の持ち物を %s にしておきました" % (ROOT.name, user))


def run(cmd, check=True):
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    except Exception as exc:
        print(" ! %s を実行できません: %s" % (" ".join(cmd), exc))
        return 1
    if res.stdout.strip():
        print("   " + res.stdout.strip().replace("\n", "\n   "))
    if res.returncode != 0 and check:
        print(" ! %s が失敗しました: %s"
              % (" ".join(cmd), (res.stderr or "").strip()))
    return res.returncode


def read_port():
    try:
        import json
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        return int(cfg.get("port", DEFAULT_PORT))
    except Exception:
        return DEFAULT_PORT


# ---------------------------------------------------------------------------
def do_install(with_timer):
    print("── インフラ特訓道場 セットアップ ──")
    user, home = owner_info(ROOT)
    print(" ・フォルダ: %s" % ROOT)
    print(" ・実行ユーザー: %s (%s)" % (user, home))

    port = read_port()
    if not port_free(port) and service_pid() is None:
        print(" ! ポート %d はほかのアプリが使っています。" % port)
        print("   config.json の port を 8098 などに変えてから、もう一度。")
        return 1
    print(" ・ポート: %d（空いています）" % port)

    make_files(user)
    UNIT.write_text(unit_text(user), encoding="utf-8")
    os.chmod(str(UNIT), 0o644)
    print(" ・%s を書きました" % UNIT)

    run(["systemctl", "daemon-reload"], check=False)
    run(["systemctl", "enable", "infra-dojo.service"], check=False)
    run(["systemctl", "restart", "infra-dojo.service"], check=False)

    if with_timer:
        TIMER_SERVICE.write_text(timer_service_text(user), encoding="utf-8")
        TIMER_UNIT.write_text(timer_text(), encoding="utf-8")
        run(["systemctl", "daemon-reload"], check=False)
        run(["systemctl", "enable", "--now", "infra-dojo-drill.timer"],
            check=False)
        print(" ・毎朝7時の自動事件を ON にしました")
    else:
        run(["systemctl", "disable", "--now", "infra-dojo-drill.timer"],
            check=False)

    ip = v4_ip()
    print("")
    print("── できました！ ──")
    print(" 画面: http://%s:%d/" % (ip or "<このラズパイのIP>", port))
    print(" 状態: sudo systemctl status infra-dojo")
    print(" 事件: python3 ~/infra-dojo/dojo.py next")
    print(" ヒント: python3 ~/infra-dojo/dojo.py hint")
    print("")
    print(" ※ほかのアプリ(8080/8090)には触っていません。")
    return 0


def do_uninstall():
    print("── インフラ特訓道場 取り外し ──")
    run(["systemctl", "disable", "--now", "infra-dojo-drill.timer"],
        check=False)
    run(["systemctl", "disable", "--now", "infra-dojo.service"], check=False)
    for path in (UNIT, TIMER_SERVICE, TIMER_UNIT):
        try:
            if path.exists():
                path.unlink()
                print(" ・%s を消しました" % path)
        except OSError as exc:
            print(" ! %s を消せません: %s" % (path, exc))
    run(["systemctl", "daemon-reload"], check=False)
    print("")
    print(" サービスは取り外しました（データは %s に残しています）。" % ROOT)
    print(" 完全に消すとき: rm -rf ~/infra-dojo")
    return 0


def main(argv):
    args = set(argv[1:])
    user, _home = owner_info(ROOT)

    if "--dry-run" in args:
        print("── dry-run: 何も変更しません ──")
        print("ユーザー: %s / フォルダ: %s / python: %s"
              % (user, ROOT, python_bin()))
        print("ポート %d 空き: %s" % (read_port(), port_free(read_port())))
        print("")
        print("--- infra-dojo.service ---")
        print(unit_text(user))
        if "--timer" in args:
            print("--- infra-dojo-drill.timer ---")
            print(timer_text())
        return 0

    if "--uninstall" in args:
        if os.geteuid() != 0:
            print("sudo を付けて実行してください: sudo python3 %s --uninstall"
                  % Path(__file__))
            return 1
        return do_uninstall()

    if os.geteuid() != 0:
        print("sudo を付けて実行してください:")
        print("  sudo python3 ~/infra-dojo/setup.py")
        return 1
    if "--no-timer" in args:
        return do_install(False)
    return do_install("--timer" in args)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
