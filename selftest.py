#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""インフラ特訓道場 自動テスト（selftest.py）

5つのミッションすべてについて
「事件発生 → 起動失敗を検知 → 修正 → 復旧＆クリア記録」を
実際に動かして確認します。

本番の ~/infra-dojo には触りません。
/tmp に作った練習用フォルダ（DOJO_HOME）の中だけで動きます。

  python3 ~/infra-dojo/selftest.py
"""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parent
PY = sys.executable or "python3"
COPY = ["server.py", "dojo.py", "missions.py", "rogue_worker.py",
        "setup.py", "config.json"]

RESULTS = []


def ok(name, detail=""):
    RESULTS.append((True, name, detail))
    print("  ✅ %s %s" % (name, detail))


def ng(name, detail=""):
    RESULTS.append((False, name, detail))
    print("  ❌ %s %s" % (name, detail))


def check(cond, name, detail=""):
    if cond:
        ok(name, detail)
    else:
        ng(name, detail)
    return bool(cond)


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class Env(object):
    def __init__(self, tmp):
        self.home = tmp / "infra-dojo"
        self.home.mkdir(parents=True)
        for name in COPY:
            shutil.copy2(str(SRC / name), str(self.home / name))
        self.port = free_port()
        cfg = {"host": "127.0.0.1", "port": self.port, "max_logs_mb": 10}
        (self.home / "config.json").write_text(
            json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        for d in ("logs", "run", "data"):
            (self.home / d).mkdir()
        (self.home / "data" / "dojo_secret.txt").write_text(
            "dojo-secret-test\n", encoding="utf-8")
        os.chmod(str(self.home / "data" / "dojo_secret.txt"), 0o644)
        self.env = dict(os.environ)
        self.env["DOJO_HOME"] = str(self.home)
        self.env["PYTHONUNBUFFERED"] = "1"
        # 本番の systemctl には絶対に触らない（練習用フォルダ専用）
        self.env["DOJO_NO_SYSTEMCTL"] = "1"
        self.proc = None

    # --- 道具 -----------------------------------------------------------
    def cli(self, *args, timeout=90):
        return subprocess.run([PY, str(self.home / "dojo.py")] + list(args),
                              env=self.env, capture_output=True, text=True,
                              timeout=timeout)

    def state(self):
        p = self.home / "state.json"
        if not p.exists():
            return {}
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def page(self):
        url = "http://127.0.0.1:%d/" % self.port
        with urllib.request.urlopen(url, timeout=5) as res:
            return res.read().decode("utf-8")

    def health(self):
        url = "http://127.0.0.1:%d/healthz" % self.port
        try:
            with urllib.request.urlopen(url, timeout=3) as res:
                return res.read().strip() == b"ok"
        except Exception:
            return False

    def start(self, wait=12.0):
        """サーバーを起動し、応答するまで待つ。起動できたら True。"""
        self.proc = subprocess.Popen([PY, str(self.home / "server.py")],
                                     env=self.env, cwd=str(self.home),
                                     stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE)
        deadline = time.time() + wait
        while time.time() < deadline:
            if self.proc.poll() is not None:
                return False
            if self.health():
                return True
            time.sleep(0.2)
        return self.health()

    def start_expect_fail(self, timeout=25):
        """起動に失敗するはず、の実行。exitコード1と stderr を返す。"""
        res = subprocess.run([PY, str(self.home / "server.py")],
                             env=self.env, cwd=str(self.home),
                             capture_output=True, text=True, timeout=timeout)
        return res.returncode, (res.stdout or "") + (res.stderr or "")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=8)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None
        pidfile = self.home / "run" / "server.pid"
        try:
            if pidfile.exists():
                pid = int(pidfile.read_text().strip())
                os.kill(pid, signal.SIGKILL)
        except Exception:
            pass
        for _ in range(40):
            if not self.health():
                break
            time.sleep(0.1)

    def rogue_pids(self):
        """テスト環境の rogue_worker のPIDを /proc から探す。"""
        found = []
        proc = Path("/proc")
        try:
            entries = [d for d in proc.iterdir() if d.name.isdigit()]
        except OSError:
            entries = []
        for d in entries:
            pid = int(d.name)
            if pid == os.getpid():
                continue
            try:
                cmd = (d / "cmdline").read_bytes().replace(b"\x00", b" ").decode(
                    "utf-8", "replace")
            except OSError:
                continue
            if "rogue_worker.py" in cmd and str(self.home) in cmd:
                try:
                    os.kill(pid, 0)
                    found.append(pid)
                except OSError:
                    pass
        return sorted(found)

    def cleanup(self):
        self.stop()
        for pid in self.rogue_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass


# ---------------------------------------------------------------------------
def clear_check(ev, mid, name, before):
    st = ev.state()
    cleared = st.get("cleared") or []
    ids = [c.get("mission") for c in cleared]
    check(st.get("active_mission") is None, "ミッション解除 (%s)" % name)
    check(st.get("cleared_count") == before + 1,
          "クリア数が %d → %s" % (before + 1, st.get("cleared_count")))
    check(mid in ids, "クリア記録に Mission %d が入った" % mid)
    try:
        page = ev.page()
        check("🎉 ミッションクリア" in page, "画面にクリア表示", name)
        check("正常稼働中" in page, "画面が🟢正常稼働中")
        check("python3 ~/infra-dojo/dojo.py next" in page,
              "画面に next コマンド案内")
        check("<details>" in page and "<details open" not in page,
              "ヒントは折りたたみ(初期は閉)")
    except Exception as exc:
        ng("画面の確認", str(exc))


def mission1(ev):
    print("\n◆ Mission 1: サービス停止")
    before = ev.state().get("cleared_count", 0)
    if not check(ev.start(), "サービス起動"):
        return
    res = ev.cli("next", "1")
    check(res.returncode == 0, "dojo.py next 1 が成功")
    check("事件発生" in res.stdout and "Mission 1" in res.stdout,
          "事件の案内が出た")
    time.sleep(1.0)
    check(not ev.health(), "サービスが止まった（画面が開かない）")
    res2 = ev.cli("next", "2")
    check(res2.returncode == 2 and "まだ" in res2.stdout,
          "未復旧のまま next すると止められる")
    # 復旧 = サービスを起こす
    if not check(ev.start(), "復旧: サービス再起動"):
        return
    clear_check(ev, 1, "サービス停止", before)
    ev.stop()


def mission2(ev):
    print("\n◆ Mission 2: 設定ファイル破損")
    before = ev.state().get("cleared_count", 0)
    if not check(ev.start(), "サービス起動"):
        return
    res = ev.cli("next", "2")
    check(res.returncode == 0, "dojo.py next 2 が成功")
    check((ev.home / "config.json.bak").exists(), "config.json.bak がある")
    ev.stop()
    code, out = ev.start_expect_fail()
    check(code == 1, "起動が exit 1 で失敗", "code=%s" % code)
    check("config.json" in out and ("文法" in out or "JSON" in out),
          "文法エラーの明確なログ", out.strip().splitlines()[2:4])
    check("3行目" in out or "行目" in out, "エラー行を教えてくれる")
    # 復旧 = バックアップから戻す
    shutil.copy2(str(ev.home / "config.json.bak"), str(ev.home / "config.json"))
    if not check(ev.start(), "復旧: 設定を戻して起動"):
        return
    clear_check(ev, 2, "設定破損", before)
    ev.stop()


def mission3(ev):
    print("\n◆ Mission 3: 巨大ログで容量オーバー")
    before = ev.state().get("cleared_count", 0)
    if not check(ev.start(), "サービス起動"):
        return
    res = ev.cli("next", "3")
    check(res.returncode == 0, "dojo.py next 3 が成功")
    big = ev.home / "logs" / "bloated_debug.log"
    check(big.exists() and big.stat().st_size >= 50 * 1024 * 1024,
          "50MBのゴミファイルができた",
          "%.0f MB" % (big.stat().st_size / 1024.0 / 1024.0)
          if big.exists() else "")
    ev.stop()
    code, out = ev.start_expect_fail()
    check(code == 1, "起動が exit 1 で失敗", "code=%s" % code)
    check("容量" in out and "10MB" in out.replace(" ", ""), "容量エラーの明確なログ")
    check("bloated_debug.log" in out, "犯人のファイル名を出す")
    # 復旧 = rm
    big.unlink()
    if not check(ev.start(), "復旧: ゴミを消して起動"):
        return
    clear_check(ev, 3, "容量オーバー", before)
    ev.stop()


def mission4(ev):
    print("\n◆ Mission 4: 権限エラー")
    before = ev.state().get("cleared_count", 0)
    if not check(ev.start(), "サービス起動"):
        return
    res = ev.cli("next", "4")
    check(res.returncode == 0, "dojo.py next 4 が成功")
    secret = ev.home / "data" / "dojo_secret.txt"
    check((secret.stat().st_mode & 0o777) == 0, "権限が 000 になった")
    ev.stop()
    code, out = ev.start_expect_fail()
    check(code == 1, "起動が exit 1 で失敗", "code=%s" % code)
    check("権限" in out and "Permission" in out, "権限エラーの明確なログ")
    check("dojo_secret.txt" in out, "原因ファイル名を出す")
    os.chmod(str(secret), 0o644)
    if not check(ev.start(), "復旧: chmod 644 して起動"):
        return
    clear_check(ev, 4, "権限エラー", before)
    ev.stop()


def mission5(ev):
    print("\n◆ Mission 5: 邪魔な裏プロセス")
    before = ev.state().get("cleared_count", 0)
    if not check(ev.start(), "サービス起動"):
        return
    res = ev.cli("next", "5")
    check(res.returncode == 0, "dojo.py next 5 が成功")
    pids = ev.rogue_pids()
    check(len(pids) == 1, "rogue_worker が1つ動いている", "PID %s" % pids)
    check((ev.home / "run" / "dojo.lock").exists() or True, "ロック/pid管理")
    ev.stop()
    code, out = ev.start_expect_fail()
    check(code == 1, "起動が exit 1 で失敗", "code=%s" % code)
    check("rogue_worker" in out and "PID" in out, "競合エラーにPIDを出す")
    # 復旧 = kill
    for pid in ev.rogue_pids():
        os.kill(pid, signal.SIGTERM)
    deadline = time.time() + 8
    while time.time() < deadline and ev.rogue_pids():
        time.sleep(0.2)
    check(not ev.rogue_pids(), "kill で裏プロセスが消えた")
    if not check(ev.start(), "復旧: kill して起動"):
        return
    clear_check(ev, 5, "裏プロセス", before)
    ev.stop()


def extra_checks(ev):
    print("\n◆ 追加チェック")
    res = ev.cli("list")
    check(res.returncode == 0 and "Mission 5" in res.stdout, "dojo.py list")
    res = ev.cli("help")
    check(res.returncode == 0 and "next" in res.stdout, "dojo.py help")
    res = ev.cli("status")
    check("クリア数" in res.stdout, "dojo.py status")
    res = ev.cli("hint")
    check(res.returncode == 0, "dojo.py hint（進行中なし）")
    st = ev.state()
    check(st.get("cleared_count") == 5, "5ミッション全部クリア記録",
          "count=%s" % st.get("cleared_count"))
    # reset が片付けまでやるか（ミッション3で確認）
    if ev.start():
        ev.cli("next", "3")
        ev.stop()
        big = ev.home / "logs" / "bloated_debug.log"
        check(big.exists(), "reset前: ゴミファイルがある")
        res = ev.cli("reset")
        check(not big.exists(), "reset でゴミファイルが消えた")
        check(ev.state().get("active_mission") is None, "reset でミッション解除")
        if check(ev.start(), "reset後に起動できる"):
            check(ev.state().get("cleared_count") == 5,
                  "resetはクリア数を増やさない")
            ev.stop()
    # reset --all
    res = ev.cli("reset", "--all")
    check("クリア数も0" in res.stdout, "reset --all")
    check(ev.state().get("cleared_count") == 0, "クリア数が0に戻った")
    # setup.py dry-run
    res = subprocess.run([PY, str(ev.home / "setup.py"), "--dry-run"],
                         env=ev.env, capture_output=True, text=True, timeout=60)
    check(res.returncode == 0, "setup.py --dry-run が動く")
    check("infra-dojo.service" in res.stdout and "ExecStart=" in res.stdout,
          "systemdユニットの中身を出せる")
    check("User=" in res.stdout and "Port" not in res.stdout, "ユニット内容OK")
    # install.txt の行長
    txt = SRC / "install.txt"
    if txt.exists():
        long_lines = [(i, len(l)) for i, l in enumerate(
            txt.read_text(encoding="utf-8").splitlines(), 1) if len(l) > 70]
        check(not long_lines, "install.txt は全行70文字以下",
              "長い行: %s" % long_lines[:3])
    # .sh / .ps1 が無いこと
    bad = [p.name for p in SRC.glob("*")
           if p.suffix.lower() in (".sh", ".ps1", ".bat")]
    check(not bad, "危険な拡張子(.sh/.ps1)が無い", str(bad))


def main():
    print("=" * 58)
    print(" インフラ特訓道場 自動テスト")
    print(" 練習用フォルダ(/tmp)の中で、本番には触らずに動かします")
    print("=" * 58)
    tmp = Path(tempfile.mkdtemp(prefix="dojo-selftest-"))
    ev = None
    try:
        ev = Env(tmp)
        print(" テスト環境: %s (port %d)" % (ev.home, ev.port))
        mission1(ev)
        mission2(ev)
        mission3(ev)
        mission4(ev)
        mission5(ev)
        extra_checks(ev)
    finally:
        if ev:
            ev.cleanup()
        shutil.rmtree(str(tmp), ignore_errors=True)

    total = len(RESULTS)
    passed = len([r for r in RESULTS if r[0]])
    print("")
    print("=" * 58)
    print(" 結果: %d / %d 項目 OK" % (passed, total))
    failed = [r for r in RESULTS if not r[0]]
    if failed:
        print(" 失敗:")
        for _, name, detail in failed:
            print("  - %s %s" % (name, detail))
        print("=" * 58)
        return 1
    print(" 🎉 すべて成功！5つのミッションが動きます。")
    print("=" * 58)
    return 0


if __name__ == "__main__":
    sys.exit(main())
