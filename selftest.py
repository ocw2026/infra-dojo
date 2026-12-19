#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""インフラ特訓道場 自動テスト（selftest.py）

全50ミッション（基礎編1〜30 ＋ 応用編31〜50）について
「事件発生 → 起動失敗を検知 → 修正 → 復旧＆クリア記録」を
実際に動かして確認します。
応用編は「1つ直すと次の異常のエラーが出る」ことも1段ずつ確認します。

本番の ~/infra-dojo には触りません。
/tmp に作った練習用フォルダ（DOJO_HOME）の中だけで動きます。

  python3 ~/infra-dojo/selftest.py
"""

import glob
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
        "worker_guard.py", "setup.py", "config.json"]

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
        # 道場の基準ファイルを用意（setup.py がやることと同じ）
        res = subprocess.run(
            [PY, "-c", "import missions; missions.ensure_baseline()"],
            env=self.env, cwd=str(self.home), capture_output=True, text=True,
            timeout=30)
        if res.returncode != 0:
            raise RuntimeError("baseline setup failed: %s" % res.stderr)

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

    def start(self, wait=15.0):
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
            time.sleep(0.1)
        return self.health()

    def start_expect_fail(self, timeout=25):
        """起動に失敗するはず、の実行。exitコードと出力を返す。
        起動してしまって成功した場合（異常なし）は None を返す。"""
        p = subprocess.Popen([PY, str(self.home / "server.py")],
                             env=self.env, cwd=str(self.home),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)
        try:
            out, err = p.communicate(timeout=timeout)
            return p.returncode, (out or "") + (err or "")
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
            return None, (out or "") + (err or "")
            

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

    def _proc_pids(self, script):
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
            if script in cmd and str(self.home) in cmd:
                try:
                    os.kill(pid, 0)
                    found.append(pid)
                except OSError:
                    pass
        return sorted(found)

    def rogue_pids(self):
        """テスト環境の rogue_worker のPIDを /proc から探す。"""
        return self._proc_pids("rogue_worker.py")

    def worker_pids(self):
        """テスト環境の worker_guard のPIDを /proc から探す。"""
        return self._proc_pids("worker_guard.py")

    def cleanup(self):
        self.stop()
        for pid in self.rogue_pids() + self.worker_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
        for name in ("rogue.pid", "worker.pid", "dojo.lock", "maintenance.lock"):
            try:
                p = self.home / "run" / name
                if p.exists():
                    p.unlink()
            except Exception:
                pass


# ---------------------------------------------------------------------------
def clear_check(ev, mid, name, before):
    st = ev.state()
    cleared = st.get("cleared") or []
    ids = [c.get("mission") for c in cleared]
    check(st.get("active_mission") is None, "ミッション解除 (%s)" % name)
    check(st.get("cleared_count") == before + 1,
          "クリア数が %d → %s" % (before, st.get("cleared_count")))
    check(mid in ids, "クリア記録に Mission %d が入った" % mid)
    try:
        page = ev.page()
        check("🎉 ミッションクリア" in page, "画面にクリア表示", name)
        check("正常稼働中" in page, "画面が🟢正常稼働中")
        check("python3 ~/infra-dojo/dojo.py next" in page,
              "画面に next コマンド案内")
        check("<details>" in page and "<details open" not in page,
              "ヒントは折りたたみ(初期は閉)")
        check("全50問マップ" in page, "画面に全50問マップ")
    except Exception as exc:
        ng("画面の確認", str(exc))


# ---------------------------------------------------------------------------
# 修正の道具（ユーザーが打つコマンドと同じ動き）
# ---------------------------------------------------------------------------
def h(ev, *parts):
    return str(ev.home.joinpath(*parts))


def run_cmd(cmd):
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError("%s failed: %s" % (" ".join(cmd), res.stderr))


def rm_file(ev, *parts):
    p = ev.home.joinpath(*parts)
    if p.is_symlink() or p.exists():
        p.unlink()


def cp_file(ev, src, dst):
    shutil.copy2(h(ev, *src), h(ev, *dst))


def mv_file(ev, src, dst):
    os.replace(h(ev, *src), h(ev, *dst))


def write_text(ev, text, *parts):
    Path(h(ev, *parts)).write_text(text, encoding="utf-8")


def chmod_path(ev, mode, *parts):
    os.chmod(h(ev, *parts), mode)


def sed_i(ev, expr, *parts):
    run_cmd(["sed", "-i", expr, h(ev, *parts)])


def kill_pidfile(ev, *parts, wait_alive=None):
    pidfile = ev.home.joinpath(*parts)
    pid = int(pidfile.read_text(encoding="utf-8").strip())
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
            # ゾンビは無視できないので /proc の状態を見る
            stat = Path("/proc/%d/stat" % pid).read_text(errors="replace")
            if stat.rsplit(")", 1)[-1].split()[0] == "Z":
                break
        except OSError:
            break
        time.sleep(0.1)
    if pidfile.exists():
        try:
            pidfile.unlink()
        except OSError:
            pass


def kill_all(ev, pids):
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + 8
    while time.time() < deadline and pids:
        pids = [p for p in pids if _alive(p)]
        time.sleep(0.1)


def _alive(pid):
    try:
        os.kill(pid, 0)
        stat = Path("/proc/%d/stat" % pid).read_text(errors="replace")
        return stat.rsplit(")", 1)[-1].split()[0] != "Z"
    except Exception:
        return False


# --- 個別の修正 ------------------------------------------------------------
def fix_rm_big(ev):
    rm_file(ev, "logs", "bloated_debug.log")


def fix_tmp_delete(ev):
    run_cmd(["find", h(ev, "logs"), "-name", "*.tmp", "-delete"])


def fix_cp_cfg_bak(ev):
    cp_file(ev, ("config.json.bak",), ("config.json",))


def fix_chmod644_secret(ev):
    chmod_path(ev, 0o644, "data", "dojo_secret.txt")


def fix_kill_rogue(ev):
    kill_all(ev, ev.rogue_pids())


def fix_append_allow(ev):
    res = subprocess.run(
        "echo 'trusted=127.0.0.1' >> %s" % h(ev, "data", "allowlist.txt"),
        shell=True, capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise RuntimeError(res.stderr)


def fix_queue_ping(ev):
    res = subprocess.run(
        "echo 'job=ping' > %s" % h(ev, "data", "queue.txt"),
        shell=True, capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise RuntimeError(res.stderr)


def fix_todo_trim(ev):
    p = ev.home / "data" / "todo.list"
    lines = p.read_text(encoding="utf-8").splitlines(True)[:3]
    new = ev.home / "data" / "todo.list.new"
    new.write_text("".join(lines), encoding="utf-8")
    os.replace(str(new), str(p))


def fix_env_port(ev):
    cfg = json.loads((ev.home / "config.json").read_text(encoding="utf-8"))
    port = cfg["port"]
    p = ev.home / "data" / "app.env"
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.startswith("DOJO_PORT="):
            out.append("DOJO_PORT=%d" % port)
        else:
            out.append(line)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")


def fix_ln_current(ev):
    run_cmd(["ln", "-sfn", h(ev, "releases", "v2"), h(ev, "data", "current")])


def fix_chmod600_priv(ev):
    chmod_path(ev, 0o600, "data", "keys", "private.key")


def fix_chmod755_backups(ev):
    chmod_path(ev, 0o755, "backups")


def fix_chmod_x_tool(ev):
    run_cmd(["chmod", "+x", h(ev, "tools", "cleanup.py")])


def fix_rmdir_tmp_old(ev):
    os.rmdir(h(ev, "data", "tmp_old"))


# ---------------------------------------------------------------------------
# ミッション別テスト表
#   (id, 名前, 最初に出るエラー文の断片, [ (修正関数, 次に出るエラー断片 or None) ])
# ---------------------------------------------------------------------------
TESTS = [
    (2, "設定破損", ["設定ファイル config.json の文法エラー", "4行目"],
     [(fix_cp_cfg_bak, None)]),
    (3, "容量オーバー", ["ログフォルダが容量上限 10MB を超えています",
                    "bloated_debug.log"],
     [(fix_rm_big, None)]),
    (4, "権限エラー", ["権限エラー", "Permission denied", "dojo_secret.txt", "000"],
     [(fix_chmod644_secret, None)]),
    (5, "裏プロセス", ["rogue_worker", "PID"],
     [(fix_kill_rogue, None)]),
    (6, "ポート設定", ["port が不正です", "port の値:"],
     [(fix_cp_cfg_bak, None)]),
    (7, "ログフォルダなし", ["ログフォルダが見つかりません"],
     [(lambda ev: os.mkdir(h(ev, "logs")), None)]),
    (8, ".env 書き方", ["data/app.env の書き方が不正です", "'=' がありません"],
     [(lambda ev: cp_file(ev, ("data", "app.env.bak"), ("data", "app.env")), None)]),
    (9, "一時ファイル", ["一時ファイル (*.tmp) が残っています"],
     [(fix_tmp_delete, None)]),
    (10, "古いPID", ["PIDファイル run/worker.pid の処理がまだ動いています",
                 "worker_guard.py"],
     [(lambda ev: kill_pidfile(ev, "run", "worker.pid"), None)]),
    (11, "ロック残り", ["メンテナンスロックが残っています"],
     [(lambda ev: rm_file(ev, "run", "maintenance.lock"), None)]),
    (12, "秘密ファイル行方不明", ["秘密ファイルが見つかりません"],
     [(lambda ev: mv_file(ev, ("data", "dojo_secret.txt.saved"),
                          ("data", "dojo_secret.txt")), None)]),
    (13, "設定ファイルなし", ["設定ファイルが見つかりません"],
     [(fix_cp_cfg_bak, None)]),
    (14, "改行コード CRLF", ["改行コードが Windows 形式 (CRLF) です"],
     [(lambda ev: sed_i(ev, "s/\\r$//", "data", "dojo_secret.txt"), None)]),
    (15, "公開キー紛失", ["公開キーが見つかりません"],
     [(lambda ev: mv_file(ev, ("logs", "public.key"),
                          ("data", "keys", "public.key")), None)]),
    (16, "リンク切れ", ["シンボリックリンク data/current の参照先がありません"],
     [(fix_ln_current, None)]),
    (17, "motd 破損", ["ようこそメッセージ (motd.txt) の内容が正しくありません"],
     [(lambda ev: cp_file(ev, ("data", "motd.txt.bak"), ("data", "motd.txt")), None)]),
    (18, "allowlist 不足", ["許可リストに trusted=127.0.0.1 がありません"],
     [(fix_append_allow, None)]),
    (19, "state_note NG", ["data/state_note.txt の最終行が status=NG です"],
     [(lambda ev: sed_i(ev, "s/^status=NG$/status=OK/", "data", "state_note.txt"), None)]),
    (20, "キュー空", ["キュー data/queue.txt が空です"],
     [(fix_queue_ping, None)]),
    (21, "隠しファイル名前ミス", ["隠しファイル data/.htoken が見つかりません"],
     [(lambda ev: mv_file(ev, ("data", "htoken"), ("data", ".htoken")), None)]),
    (22, "実行権限なし", ["tools/cleanup.py に実行権限がありません"],
     [(fix_chmod_x_tool, None)]),
    (23, "backups 書込不可", ["バックアップフォルダ backups に書き込めません"],
     [(fix_chmod755_backups, None)]),
    (24, "tmp_old 残り", ["古い一時フォルダ data/tmp_old が残っています"],
     [(fix_rmdir_tmp_old, None)]),
    (25, "log_level debug", ["config.json の log_level が不正です"],
     [(lambda ev: sed_i(ev, "s/\"debug\"/\"info\"/", "config.json"), None)]),
    (26, "キャッシュ巨大", ["キャッシュフォルダが上限 1MB を超えています"],
     [(lambda ev: rm_file(ev, "data", "cache", "huge_cache.bin"), None)]),
    (27, "todo 行数超過", ["data/todo.list が上限 3行 を超えています"],
     [(fix_todo_trim, None)]),
    (28, "起動印なし", ["起動印ファイル data/ready がありません"],
     [(lambda ev: Path(h(ev, "data", "ready")).touch(), None)]),
    (29, "古いアーカイブ", ["古いアーカイブが残っています"],
     [(lambda ev: [Path(p).unlink() for p in
                   glob.glob(h(ev, "logs", "archive", "*.old"))], None)]),
    (30, "秘密鍵権限緩い", ["秘密鍵の権限が緩すぎます"],
     [(fix_chmod600_priv, None)]),

    # ---------- 応用編（31〜50） ----------
    (31, "裏プロセス＋ロック", ["rogue_worker が邪魔しています"],
     [(fix_kill_rogue, ["メンテナンスロックが残っています"]),
      (lambda ev: rm_file(ev, "run", "maintenance.lock"), None)]),
    (32, "設定破損＋権限", ["設定ファイル config.json の文法エラー"],
     [(fix_cp_cfg_bak, ["権限エラー (Permission denied)"]),
      (fix_chmod644_secret, None)]),
    (33, "巨大ログ＋一時ファイル", ["ログフォルダが容量上限 10MB を超えています"],
     [(fix_rm_big, ["一時ファイル (*.tmp) が残っています"]),
      (fix_tmp_delete, None)]),
    (34, "banner_file 追跡＋motd",
     ["config.json の banner_file が指すファイルが見つかりません"],
     [(lambda ev: sed_i(ev, "s/banner_old.txt/motd.txt/", "config.json"),
       ["ようこそメッセージ (motd.txt) の内容が正しくありません"]),
      (lambda ev: cp_file(ev, ("data", "motd.txt.bak"), ("data", "motd.txt")), None)]),
    (35, "port 設定＋.env", ["port が不正です"],
     [(fix_cp_cfg_bak, ["data/app.env の書き方が不正です"]),
      (lambda ev: cp_file(ev, ("data", "app.env.bak"), ("data", "app.env")), None)]),
    (36, "権限＋CRLF", ["権限エラー (Permission denied)"],
     [(fix_chmod644_secret, ["改行コードが Windows 形式 (CRLF) です"]),
      (lambda ev: sed_i(ev, "s/\\r$//", "data", "dojo_secret.txt"), None)]),
    (37, "古いPID＋ロック", ["PIDファイル run/worker.pid の処理がまだ動いています"],
     [(lambda ev: kill_pidfile(ev, "run", "worker.pid"),
       ["メンテナンスロックが残っています"]),
      (lambda ev: rm_file(ev, "run", "maintenance.lock"), None)]),
    (38, "隠しファイル＋リンク", ["隠しファイル data/.htoken が見つかりません"],
     [(lambda ev: mv_file(ev, ("data", "htoken"), ("data", ".htoken")),
       ["シンボリックリンク data/current の参照先がありません"]),
      (fix_ln_current, None)]),
    (39, "公開キー＋秘密鍵権限", ["公開キーが見つかりません"],
     [(lambda ev: mv_file(ev, ("logs", "public.key"),
                          ("data", "keys", "public.key")),
       ["秘密鍵の権限が緩すぎます"]),
      (fix_chmod600_priv, None)]),
    (40, "log_level＋allowlist", ["config.json の log_level が不正です"],
     [(lambda ev: sed_i(ev, "s/\"debug\"/\"info\"/", "config.json"),
       ["許可リストに trusted=127.0.0.1 がありません"]),
      (fix_append_allow, None)]),
    (41, "ログ ERROR さかのぼり", ["起動前チェックの結果が NG です", "logs/app.log"],
     [(lambda ev: sed_i(ev, "s/^status=NG$/status=OK/", "data", "state_note.txt"),
       ["起動前チェックの結果が NG です"]),
      (lambda ev: sed_i(ev, "s/result=NG/result=OK/", "data", "boot_result.txt"), None)]),
    (42, "条件つき整理 inbox", ["data/inbox に一時ファイル (*.tmp) が残っています"],
     [(lambda ev: run_cmd(["find", h(ev, "data", "inbox"),
                           "-name", "*.tmp", "-delete"]), None)]),
    (43, "奥の巨大キャッシュ", ["キャッシュフォルダが上限 1MB を超えています"],
     [(lambda ev: rm_file(ev, "data", "cache", "level1", "big_cache.bin"), None)]),
    (44, "DOJO_PORT 食い違い＋キュー空",
     ["環境変数 DOJO_PORT と config.json の port が食い違っています"],
     [(fix_env_port, ["キュー data/queue.txt が空です"]),
      (fix_queue_ping, None)]),
    (45, "ツール権限＋backups 権限", ["tools/cleanup.py に実行権限がありません"],
     [(fix_chmod_x_tool, ["バックアップフォルダ backups に書き込めません"]),
      (fix_chmod755_backups, None)]),
    (46, "state_note＋todo", ["data/state_note.txt の最終行が status=NG です"],
     [(lambda ev: sed_i(ev, "s/^status=NG$/status=OK/", "data", "state_note.txt"),
       ["data/todo.list が上限 3行 を超えています"]),
      (fix_todo_trim, None)]),
    (47, "アーカイブ＋キャッシュ", ["古いアーカイブが残っています"],
     [(lambda ev: [Path(p).unlink() for p in
                   glob.glob(h(ev, "logs", "archive", "*.old"))],
       ["キャッシュフォルダが上限 1MB を超えています"]),
      (lambda ev: rm_file(ev, "data", "cache", "huge_cache.bin"), None)]),
    (48, "CRLF＋隠しファイル", ["改行コードが Windows 形式 (CRLF) です"],
     [(lambda ev: sed_i(ev, "s/\\r$//", "data", "dojo_secret.txt"),
       ["隠しファイル data/.htoken が見つかりません"]),
      (lambda ev: mv_file(ev, ("data", "htoken"), ("data", ".htoken")), None)]),
    (49, "総仕上げ① 設定＋rogue＋ロック", ["config.json の log_level が不正です"],
     [(lambda ev: sed_i(ev, "s/\"debug\"/\"info\"/", "config.json"),
       ["rogue_worker が邪魔しています"]),
      (fix_kill_rogue, ["メンテナンスロックが残っています"]),
      (lambda ev: rm_file(ev, "run", "maintenance.lock"), None)]),
    (50, "最終ボス tmp＋権限＋隠し＋ロック",
     ["一時ファイル (*.tmp) が残っています"],
     [(fix_tmp_delete, ["権限エラー (Permission denied)"]),
      (fix_chmod644_secret, ["隠しファイル data/.htoken が見つかりません"]),
      (lambda ev: mv_file(ev, ("data", "htoken"), ("data", ".htoken")),
       ["メンテナンスロックが残っています"]),
      (lambda ev: rm_file(ev, "run", "maintenance.lock"), None)]),
]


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
    if not check(ev.start(), "復旧: サービス再起動"):
        return
    clear_check(ev, 1, "サービス停止", before)
    ev.stop()


def do_mission(ev, mid, name, first_expect, steps):
    print("\n◆ Mission %d: %s" % (mid, name))
    before = ev.state().get("cleared_count", 0)
    if not check(ev.start(), "サービス起動"):
        return
    res = ev.cli("next", str(mid))
    check(res.returncode == 0, "dojo.py next %d が成功" % mid,
          "" if res.returncode == 0 else res.stdout)
    check("事件発生" in res.stdout and ("Mission %d" % mid) in res.stdout,
          "事件の案内が出た")
    ev.stop()
    code, out = ev.start_expect_fail()
    check(code == 1, "起動が exit 1 で失敗", "code=%s" % code)
    check("=====" in out and "原因:" in out, "===== の枠つきの日本語エラー")
    for sub in first_expect:
        check(sub in out, "1段目のエラー文: %s" % sub)
    for i, (fn, expect) in enumerate(steps):
        try:
            fn(ev)
        except Exception as exc:
            ng("修正操作 (%d段目)" % (i + 1), str(exc))
            return
        if expect is None:
            if not check(ev.start(), "復旧: 起動に成功"):
                return
            clear_check(ev, mid, name, before)
            ev.stop()
        else:
            code, out = ev.start_expect_fail()
            check(code == 1, "%d段目修正後も次の異常で起動失敗" % (i + 1),
                  "code=%s" % code)
            for sub in expect:
                check(sub in out, "%d段目修正後のエラー文: %s" % (i + 1, sub))


def mission41_log_check(ev):
    """Mission 41 の前に: bin ではなくログに ERROR 行があることの追加確認"""
    pass


def extra_checks(ev):
    print("\n◆ 追加チェック")
    res = ev.cli("list")
    check(res.returncode == 0 and "Mission 50" in res.stdout
          and "Mission 25" in res.stdout, "dojo.py list（全50問）")
    res = ev.cli("help")
    check(res.returncode == 0 and "next" in res.stdout, "dojo.py help")
    res = ev.cli("status")
    check("クリア数" in res.stdout, "dojo.py status")
    res = ev.cli("hint")
    check(res.returncode == 0, "dojo.py hint（進行中なし）")
    if ev.start():
        res = ev.cli("next", "51")
        check(res.returncode == 2 and "50" in res.stdout,
              "範囲外の番号は止められる")
        ev.stop()
    st = ev.state()
    check(st.get("cleared_count") == 50, "50ミッション全部クリア記録",
          "count=%s" % st.get("cleared_count"))
    # reset が片付けまでやるか（ミッション50で確認）
    if ev.start():
        res = ev.cli("next", "50")
        check(res.returncode == 0, "reset 前: next 50")
        ev.stop()
        check((ev.home / "run" / "maintenance.lock").exists(),
              "reset前: ロックファイルがある")
        res = ev.cli("reset")
        check("reset 完了" in res.stdout, "dojo.py reset が動く")
        check(not (ev.home / "run" / "maintenance.lock").exists(),
              "reset でロックが消えた")
        check((ev.home / "data" / ".htoken").exists(),
              "reset で .htoken が戻った")
        check(os.access(h(ev, "data", "dojo_secret.txt"), os.R_OK),
              "reset で秘密ファイルが読める")
        check(ev.state().get("active_mission") is None, "reset でミッション解除")
        if check(ev.start(), "reset後に起動できる"):
            check(ev.state().get("cleared_count") == 50,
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
    # ミッション定義が50件そろっているか
    res = ev.cli("list")
    lines = [l for l in res.stdout.splitlines() if l.strip().startswith("Mission ")]
    check(len(lines) == 50, "ミッション定義が50件", "件数=%d" % len(lines))


def main():
    print("=" * 58)
    print(" インフラ特訓道場 自動テスト（全50問）")
    print(" 練習用フォルダ(/tmp)の中で、本番には触らずに動かします")
    print("=" * 58)
    tmp = Path(tempfile.mkdtemp(prefix="dojo-selftest-"))
    ev = None
    try:
        ev = Env(tmp)
        print(" テスト環境: %s (port %d)" % (ev.home, ev.port))
        mission1(ev)
        for mid, name, first_expect, steps in TESTS:
            do_mission(ev, mid, name, first_expect, steps)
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
    print(" 🎉 すべて成功！50のミッションが動きます。")
    print("=" * 58)
    return 0


if __name__ == "__main__":
    sys.exit(main())
