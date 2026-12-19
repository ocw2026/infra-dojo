#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""インフラ特訓道場 モニターサーバー

Python 標準ライブラリだけで動く、特訓専用のWebサーバーです。
ポートは config.json の "port"（初期値 8099）を使います。

起動時に次の順番で「事件」の気配をチェックし、
異常があれば 日本語の明確なエラーを stderr に出して exit 1 します。
  1) config.json の文法・内容（port / log_level）
  2) logs/ の有無・合計サイズ上限・*.tmp・古いアーカイブ
  3) data/dojo_secret.txt の有無・権限・改行コード
  4) data/keys/ の公開キー・秘密鍵の権限
  5) config.json の banner_file と motd.txt の内容
  6) data/app.env（KEY=VALUE と DOJO_PORT）
  7) data/allowlist.txt / boot_result.txt / state_note.txt / queue.txt
  8) data/.htoken / tools/cleanup.py / backups / data/tmp_old
  9) data/current シンボリックリンク / data/cache / data/todo.list
 10) data/ready / data/inbox の *.tmp
 11) run/worker.pid のプロセス / rogue_worker / run/maintenance.lock
正常に起動できたときは、進行中のミッションをクリアとして記録します。
"""

import html
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import missions
from missions import (ALLOWLIST, APP_ENV, APP_LOG, ARCHIVE, BACKUPS, BIG_LOG,
                      BOOT_RESULT, CACHE, CLEANUP_TOOL, CONFIG, CONFIG_BAK,
                      CURRENT_LINK, DATA, HTOKEN, INBOX, KEYS, LOCK, LOGS,
                      MAINT_LOCK, MISSIONS, MOTD, MOTD_TEXT, QUEUE, READY,
                      RELEASES, ROOT, RUN, SECRET, SERVER_PID_FILE, STATE_NOTE,
                      TODO_LIST, TMP_OLD, PUBLIC_KEY, PRIVATE_KEY, WORKER_PID_FILE,
                      dir_total_bytes, load_state, mission_by_id, now_str,
                      save_state, scan_rogue_pids, service_pid, worker_pid_alive)

START_TS = time.time()
PORT = 0
HOST = "0.0.0.0"


# ---------------------------------------------------------------------------
# 起動時のチェックと、失敗時の記録
# ---------------------------------------------------------------------------
def record_failure(title, lines):
    try:
        st = load_state()
        st["last_failure"] = {
            "title": title,
            "lines": list(lines),
            "at": now_str(),
            "mission": st.get("active_mission"),
        }
        save_state(st)
    except Exception:
        pass


def die(title, lines, checks=None):
    record_failure(title, lines)
    out = ["", "=" * 58,
           "[infra-dojo] 起動に失敗しました (exit 1)",
           "原因: %s" % title]
    for line in lines:
        out.append("  " + line)
    if checks:
        out.append("確認コマンド:")
        for cmd in checks:
            out.append("  " + cmd)
    out.append("=" * 58)
    sys.stderr.write("\n".join(out) + "\n")
    sys.stderr.flush()
    sys.exit(1)


def load_config():
    global PORT, HOST
    if not CONFIG.exists():
        die("設定ファイルが見つかりません",
            ["ファイル: %s" % CONFIG,
             "config.json が置かれていません。",
             "バックアップ config.json.bak から戻せます。"],
            ["ls -l %s" % ROOT,
             "cp %s %s" % (CONFIG_BAK, CONFIG)])
    try:
        raw = CONFIG.read_text(encoding="utf-8")
    except OSError as exc:
        die("設定ファイルを開けません", ["ファイル: %s" % CONFIG, str(exc)],
            ["ls -l %s" % CONFIG])
    try:
        cfg = json.loads(raw)
    except json.JSONDecodeError as exc:
        die("設定ファイル config.json の文法エラー",
            ["ファイル: %s" % CONFIG,
             "エラー位置: %d行目の %d文字目あたり" % (exc.lineno, exc.colno),
             "内容: %s" % exc.msg],
            ["cat -n %s" % CONFIG,
             "python3 -m json.tool %s" % CONFIG,
             "sudo journalctl -u infra-dojo -n 30"])
    if not isinstance(cfg, dict):
        die("設定ファイル config.json の内容が不正です",
            ["ファイル: %s" % CONFIG, "中身は { ... } の形で書きます。"],
            ["cat -n %s" % CONFIG])

    port = cfg.get("port")
    if not isinstance(port, int) or port is True or not (1 <= port <= 65535):
        die("設定ファイル config.json の port が不正です",
            ["ファイル: %s" % CONFIG,
             "port の値: %r （1〜65535の整数にします）" % (port,),
             "正しい例: \"port\": 8099"],
            ["cat -n %s" % CONFIG,
             "python3 -m json.tool %s" % CONFIG])
    level = cfg.get("log_level", "info")
    if level not in ("info", "warn", "error"):
        die("config.json の log_level が不正です",
            ["ファイル: %s" % CONFIG,
             "log_level の値: %r （本番では使いません）" % (level,),
             "log_level は \"info\" にしてください。"],
            ["grep log_level %s" % CONFIG,
             "cat -n %s" % CONFIG])
    HOST = str(cfg.get("host") or "0.0.0.0")
    PORT = port
    return cfg


def check_logs(cfg):
    if not LOGS.is_dir():
        die("ログフォルダが見つかりません",
            ["フォルダ: %s" % LOGS,
             "logs フォルダがありません。mkdir -p で作ってください。"],
            ["ls -ld %s" % LOGS,
             "mkdir -p %s" % LOGS])
    try:
        max_mb = int(cfg.get("max_logs_mb", 10))
    except (TypeError, ValueError):
        max_mb = 10
    total, files = dir_total_bytes(LOGS)
    limit = max_mb * 1024 * 1024
    if total > limit:
        lines = ["フォルダ: %s" % LOGS,
                 "合計サイズ: %.1f MB" % (total / 1024.0 / 1024.0),
                 "上限: %d MB" % max_mb,
                 "大きいファイル:"]
        for size, path in files[:5]:
            lines.append("  %.1f MB  %s" % (size / 1024.0 / 1024.0, path))
        die("ログフォルダが容量上限 %dMB を超えています" % max_mb, lines,
            ["du -sh %s/*" % LOGS, "ls -lh %s" % LOGS])
    tmps = sorted(LOGS.rglob("*.tmp"))
    if tmps:
        lines = ["フォルダ: %s" % LOGS,
                 "一時ファイルの数: %d個" % len(tmps)]
        for path in tmps[:5]:
            lines.append("  %s" % path)
        die("一時ファイル (*.tmp) が残っています", lines,
            ["find %s -name \"*.tmp\"" % LOGS,
             "find %s -name \"*.tmp\" -delete" % LOGS])
    arch_files = []
    if ARCHIVE.is_dir():
        for f in sorted(ARCHIVE.rglob("*")):
            if f.is_file():
                arch_files.append(f)
    if arch_files:
        lines = ["フォルダ: %s" % ARCHIVE,
                 "残っているファイルの数: %d個" % len(arch_files)]
        for path in arch_files[:5]:
            lines.append("  %s" % path)
        die("古いアーカイブが残っています", lines,
            ["ls -lh %s/" % ARCHIVE,
             "rm %s/*.old" % ARCHIVE])


def check_secret():
    if not SECRET.exists():
        die("秘密ファイルが見つかりません",
            ["ファイル: %s" % SECRET,
             "data フォルダに dojo_secret.txt がありません。",
             "名前を変えてしまった場合は find で探せます。"],
            ["ls -la %s" % DATA,
             "find ~/infra-dojo -name \"dojo_secret*\""])
    try:
        mode = SECRET.stat().st_mode & 0o777
    except OSError as exc:
        die("秘密ファイルの状態を確認できません",
            ["ファイル: %s" % SECRET, str(exc)], ["ls -l %s" % DATA])
    if mode & 0o444 == 0:
        die("権限エラー (Permission denied)",
            ["ファイル: %s" % SECRET,
             "現在のパーミッション: %03o" % mode,
             "このファイルを読み取る権限がありません。"],
            ["ls -l %s" % DATA, "sudo journalctl -u infra-dojo -n 30"])
    try:
        raw = SECRET.read_bytes()
    except PermissionError:
        die("権限エラー (Permission denied)",
            ["ファイル: %s" % SECRET,
             "現在のパーミッション: %03o" % mode,
             "このファイルを読み取る権限がありません。"],
            ["ls -l %s" % DATA])
    except OSError as exc:
        die("秘密ファイルの読み取りエラー",
            ["ファイル: %s" % SECRET, str(exc)], ["ls -l %s" % DATA])
    if b"\r" in raw:
        die("改行コードが Windows 形式 (CRLF) です",
            ["ファイル: %s" % SECRET,
             "Linux では LF 改行が必要です。",
             "CR を消して LF にそろえてください。"],
            ["file %s" % SECRET,
             "sed -i 's/\\r$//' %s" % SECRET])


def check_keys():
    if not PUBLIC_KEY.exists():
        die("公開キーが見つかりません",
            ["ファイル: %s" % PUBLIC_KEY,
             "data/keys/public.key がありません。",
             "logs など別のフォルダに紛れていないか find で探せます。"],
            ["ls -l %s" % KEYS,
             "find ~/infra-dojo -name \"public.key\""])
    try:
        mode = PRIVATE_KEY.stat().st_mode & 0o777
    except OSError:
        die("秘密鍵が見つかりません",
            ["ファイル: %s" % PRIVATE_KEY],
            ["ls -l %s" % KEYS])
    if mode & 0o077:
        die("秘密鍵の権限が緩すぎます",
            ["ファイル: %s" % PRIVATE_KEY,
             "現在のパーミッション: %03o" % mode,
             "秘密鍵は自分だけが読める 600 にしてください。"],
            ["ls -l %s" % KEYS,
             "chmod 600 %s" % PRIVATE_KEY])


def check_motd(cfg):
    rel = cfg.get("banner_file") or "data/motd.txt"
    path = Path(rel)
    if not path.is_absolute():
        path = ROOT / rel
    if not path.exists():
        die("config.json の banner_file が指すファイルが見つかりません",
            ["banner_file の値: %s" % rel,
             "ファイル: %s" % path,
             "config.json の banner_file を確かめてください。"],
            ["grep banner_file %s" % CONFIG,
             "ls -la %s" % DATA])
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        die("ようこそメッセージ (motd.txt) を読めません",
            ["ファイル: %s" % path, str(exc)],
            ["ls -l %s" % path])
    if text != MOTD_TEXT:
        die("ようこそメッセージ (motd.txt) の内容が正しくありません",
            ["ファイル: %s" % path,
             "中身が書き換わっているか壊れています。",
             "バックアップ motd.txt.bak と見比べて戻してください。"],
            ["cat %s" % path,
             "diff %s %s.bak" % (path, path)])


def check_env():
    if not APP_ENV.exists():
        die("環境設定ファイルが見つかりません",
            ["ファイル: %s" % APP_ENV,
             "data/app.env がありません。"],
            ["ls -la %s" % DATA])
    try:
        text = APP_ENV.read_text(encoding="utf-8")
    except OSError as exc:
        die("環境設定ファイルを読めません",
            ["ファイル: %s" % APP_ENV, str(exc)], ["ls -l %s" % APP_ENV])
    values = {}
    for no, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if "=" not in s:
            die("data/app.env の書き方が不正です",
                ["ファイル: %s" % APP_ENV,
                 "%d行目に '=' がありません: %s" % (no, s),
                 "KEY=VALUE の形に直してください（例: DOJO_PORT=8099）。"],
                ["cat -n %s" % APP_ENV])
        k, v = s.split("=", 1)
        values[k.strip()] = v.strip()
    if values.get("DOJO_ENV") != "dojo":
        die("環境変数 DOJO_ENV が正しくありません",
            ["ファイル: %s" % APP_ENV,
             "DOJO_ENV の値: %r （正しくは dojo）" % (values.get("DOJO_ENV"),),
             "DOJO_ENV=dojo に直してください。"],
            ["grep DOJO_ENV %s" % APP_ENV,
             "cat -n %s" % APP_ENV])
    if "DOJO_PORT" in values:
        val = values.get("DOJO_PORT")
        try:
            ok_port = int(val) == PORT
        except (TypeError, ValueError):
            ok_port = False
        if not ok_port:
            die("環境変数 DOJO_PORT と config.json の port が食い違っています",
                ["data/app.env の DOJO_PORT: %s" % val,
                 "config.json の port: %d" % PORT,
                 "同じ数字にそろえてください。"],
                ["grep DOJO_PORT %s" % APP_ENV,
                 "grep port %s" % CONFIG])


def check_allowlist():
    try:
        text = ALLOWLIST.read_text(encoding="utf-8")
    except OSError:
        die("許可リストが見つかりません",
            ["ファイル: %s" % ALLOWLIST],
            ["ls -la %s" % DATA])
    lines = [l.strip() for l in text.splitlines()]
    if "trusted=127.0.0.1" not in lines:
        die("許可リストに trusted=127.0.0.1 がありません",
            ["ファイル: %s" % ALLOWLIST,
             "信頼する接続元 trusted=127.0.0.1 の行が見つかりません。",
             "1行追加してください。"],
            ["cat %s" % ALLOWLIST,
             "grep trusted %s" % ALLOWLIST])


def _last_nonempty_line(path):
    try:
        lines = [l.strip() for l in
                 path.read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return None
    for l in reversed(lines):
        if l:
            return l
    return None


def check_boot_result():
    if not BOOT_RESULT.exists():
        die("起動前チェックの記録がありません",
            ["ファイル: %s" % BOOT_RESULT],
            ["ls -la %s" % DATA])
    last = _last_nonempty_line(BOOT_RESULT)
    if last != "result=OK":
        die("起動前チェックの結果が NG です",
            ["ファイル: %s" % BOOT_RESULT,
             "最終行: %s" % last,
             "本当の原因は logs/app.log の最新の ERROR 行にあります。"],
            ["tail -n 5 %s" % APP_LOG,
             "grep ERROR %s" % APP_LOG])


def check_state_note():
    if not STATE_NOTE.exists():
        die("状態メモが見つかりません",
            ["ファイル: %s" % STATE_NOTE],
            ["ls -la %s" % DATA])
    last = _last_nonempty_line(STATE_NOTE)
    if last != "status=OK":
        die("data/state_note.txt の最終行が status=NG です",
            ["ファイル: %s" % STATE_NOTE,
             "最終行: %s" % last,
             "最後の行を status=OK に直してください。"],
            ["tail -n 3 %s" % STATE_NOTE,
             "grep status %s" % STATE_NOTE])


def check_queue():
    if not QUEUE.exists():
        die("キューが見つかりません",
            ["ファイル: %s" % QUEUE],
            ["ls -la %s" % DATA])
    try:
        size = QUEUE.stat().st_size
    except OSError:
        size = 0
    if size == 0:
        die("キュー data/queue.txt が空です",
            ["ファイル: %s" % QUEUE,
             "サイズ: 0 バイト",
             "job=ping の1行を入れてください。"],
            ["ls -l %s" % QUEUE,
             "cat %s" % QUEUE])
    text = QUEUE.read_text(encoding="utf-8", errors="replace")
    if not any(l.strip().startswith("job=") for l in text.splitlines()):
        die("キューに job= の行がありません",
            ["ファイル: %s" % QUEUE,
             "job=ping の1行を入れてください。"],
            ["cat %s" % QUEUE,
             "ls -l %s" % QUEUE])


def check_hidden_token():
    if not HTOKEN.exists():
        die("隠しファイル data/.htoken が見つかりません",
            ["ファイル: %s" % HTOKEN,
             "先頭がドット(.)の隠しファイルです。",
             "ls -la で隠しファイルも表示して確認してください。"],
            ["ls -la %s" % DATA,
             "find ~/infra-dojo -name \"*htoken*\""])


def check_tools():
    if not CLEANUP_TOOL.exists():
        die("ツール tools/cleanup.py が見つかりません",
            ["ファイル: %s" % CLEANUP_TOOL],
            ["ls -l %s" % ROOT / "tools"])
    mode = CLEANUP_TOOL.stat().st_mode & 0o777
    if mode & 0o100 == 0:
        die("tools/cleanup.py に実行権限がありません",
            ["ファイル: %s" % CLEANUP_TOOL,
             "現在のパーミッション: %03o" % mode,
             "chmod +x で実行できるようにしてください。"],
            ["ls -l %s" % (ROOT / "tools"),
             "chmod +x %s" % CLEANUP_TOOL])


def check_backups():
    if not BACKUPS.is_dir():
        die("バックアップフォルダが見つかりません",
            ["フォルダ: %s" % BACKUPS],
            ["ls -l %s" % ROOT])
    mode = BACKUPS.stat().st_mode & 0o777
    if mode & 0o200 == 0:
        die("バックアップフォルダ backups に書き込めません",
            ["フォルダ: %s" % BACKUPS,
             "現在のパーミッション: %03o" % mode,
             "chmod 755 で書き込めるようにしてください。"],
            ["ls -ld %s" % BACKUPS,
             "chmod 755 %s" % BACKUPS])


def check_tmp_old():
    if TMP_OLD.exists():
        try:
            items = list(TMP_OLD.iterdir())
        except OSError:
            items = []
        msg = ("中は空です。rmdir でフォルダごと消せます。" if not items
               else "中にファイルが残っています。")
        die("古い一時フォルダ data/tmp_old が残っています",
            ["フォルダ: %s" % TMP_OLD, msg],
            ["ls -la %s" % TMP_OLD,
             "rmdir %s" % TMP_OLD])


def check_release_link():
    if not CURRENT_LINK.exists() and not CURRENT_LINK.is_symlink():
        die("data/current が見つかりません",
            ["リンク: %s" % CURRENT_LINK,
             "今使っている版を指すショートカットがありません。",
             "releases/v2 を指すように作ってください。"],
            ["ls -l %s" % DATA,
             "ln -sfn %s %s" % (RELEASES / "v2", CURRENT_LINK)])
    if not CURRENT_LINK.exists():
        try:
            target = os.readlink(str(CURRENT_LINK))
        except OSError:
            target = "?"
        die("シンボリックリンク data/current の参照先がありません",
            ["リンク: %s" % CURRENT_LINK,
             "参照先: %s" % target,
             "releases フォルダの中を見て正しい版 (v2) を指し直してください。"],
            ["ls -l %s" % CURRENT_LINK,
             "ls -l %s" % RELEASES,
             "ln -sfn %s %s" % (RELEASES / "v2", CURRENT_LINK)])
    try:
        target = os.readlink(str(CURRENT_LINK))
    except OSError:
        target = "?"
    ver = None
    try:
        ver = (CURRENT_LINK / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        ver = None
    if ver != "2":
        die("data/current が古いリリースを指しています",
            ["参照先: %s" % target,
             "VERSION: %s" % (ver or "?"),
             "releases/v2 を指し直してください。"],
            ["ls -l %s" % CURRENT_LINK,
             "ls -l %s" % RELEASES,
             "ln -sfn %s %s" % (RELEASES / "v2", CURRENT_LINK)])


def check_cache(cfg):
    try:
        limit_mb = int(cfg.get("max_cache_mb", 1))
    except (TypeError, ValueError):
        limit_mb = 1
    total, files = dir_total_bytes(CACHE)
    if total > limit_mb * 1024 * 1024:
        lines = ["フォルダ: %s" % CACHE,
                 "合計サイズ: %.1f MB" % (total / 1024.0 / 1024.0),
                 "上限: %d MB" % limit_mb,
                 "大きいファイル:"]
        for size, path in files[:5]:
            lines.append("  %.1f MB  %s" % (size / 1024.0 / 1024.0, path))
        die("キャッシュフォルダが上限 %dMB を超えています" % limit_mb, lines,
            ["du -sh %s/*" % CACHE, "ls -lh %s" % CACHE])


def check_todo():
    try:
        text = TODO_LIST.read_text(encoding="utf-8")
    except OSError:
        die("todo リストが見つかりません",
            ["ファイル: %s" % TODO_LIST], ["ls -la %s" % DATA])
    n = len(text.splitlines())
    if n > 3:
        die("data/todo.list が上限 3行 を超えています",
            ["ファイル: %s" % TODO_LIST,
             "現在の行数: %d行 (上限 3行)" % n,
             "最初の3行だけ残してください。"],
            ["wc -l %s" % TODO_LIST,
             "cat -n %s" % TODO_LIST])


def check_ready():
    if not READY.exists():
        die("起動印ファイル data/ready がありません",
            ["ファイル: %s" % READY,
             "準備OKの印が必要です。touch で作れます。"],
            ["ls -la %s" % DATA,
             "touch %s" % READY])


def check_inbox():
    if not INBOX.is_dir():
        return
    keep = INBOX / ".keep"
    if not keep.exists():
        die("data/inbox/.keep が見つかりません",
            ["ファイル: %s" % keep,
             "消してはいけない目印ファイルです。",
             ".keep は残しておく必要があります。"],
            ["ls -la %s" % INBOX])
    tmps = sorted(INBOX.rglob("*.tmp"))
    if tmps:
        lines = ["フォルダ: %s" % INBOX,
                 "一時ファイルの数: %d個" % len(tmps)]
        for path in tmps[:5]:
            lines.append("  %s" % path)
        die("data/inbox に一時ファイル (*.tmp) が残っています", lines,
            ["find %s -name \"*.tmp\"" % INBOX,
             "find %s -name \"*.tmp\" -delete" % INBOX])


def check_worker_pid():
    pid = worker_pid_alive()
    if pid:
        die("PIDファイル run/worker.pid の処理がまだ動いています",
            ["PIDファイル: %s" % WORKER_PID_FILE,
             "PID: %d (worker_guard.py)" % pid,
             "この処理を止めるには kill %d を実行します。" % pid],
            ["cat %s" % WORKER_PID_FILE,
             "ps aux | grep worker_guard",
             "kill %d" % pid])
    if WORKER_PID_FILE.exists():
        try:
            WORKER_PID_FILE.unlink()
            sys.stderr.write("[infra-dojo] 古いPIDファイルを片付けました: %s\n"
                             % WORKER_PID_FILE)
        except OSError:
            pass


def check_rogue():
    RUN.mkdir(parents=True, exist_ok=True)
    pids = scan_rogue_pids()
    if pids:
        pid_text = ", ".join(str(p) for p in pids)
        die("ポート/ロック競合: rogue_worker が邪魔しています (PID: %s)" % pid_text,
            ["邪魔なプロセス: %s" % pid_text,
             "このプロセスが動いている間は、道場のサーバーを起動できません。"],
            ["ps aux | grep rogue", "kill <PID>"])
    if LOCK.exists():
        try:
            LOCK.unlink()
            sys.stderr.write("[infra-dojo] 古いロックファイルを片付けました: %s\n"
                             % LOCK)
        except OSError:
            pass


def check_maintenance_lock():
    if MAINT_LOCK.exists():
        try:
            first = (MAINT_LOCK.read_text(encoding="utf-8",
                                          errors="replace").splitlines() or [""])[0]
        except OSError:
            first = ""
        die("メンテナンスロックが残っています",
            ["ファイル: %s" % MAINT_LOCK,
             "中身: %s" % first,
             "動いている作業はありません。古いロックを rm で消してください。"],
            ["ls -l %s" % RUN,
             "cat %s" % MAINT_LOCK,
             "rm %s" % MAINT_LOCK])


def record_start():
    """正常に起動できた = 進行中のミッションをクリアした、と記録する。"""
    st = load_state()
    st["started_at"] = now_str()
    mid = st.get("active_mission")
    if not mid:
        save_state(st)
        return None
    m = mission_by_id(mid)
    name = m["name"] if m else "ミッション %s" % mid
    st.setdefault("cleared", []).append(
        {"mission": int(mid), "name": name, "cleared_at": now_str()})
    st["cleared_count"] = len(st["cleared"])
    st["active_mission"] = None
    st["active_started_at"] = None
    st["pending_celebration"] = True
    st["last_cleared"] = {"mission": int(mid), "name": name, "at": now_str()}
    save_state(st)
    return m


# ---------------------------------------------------------------------------
# 画面（日本語・明るいモニター）
# ---------------------------------------------------------------------------
CSS = """
* { box-sizing: border-box; }
body { margin:0; padding:18px 14px 44px; color:#1f2937;
  font-family:-apple-system,BlinkMacSystemFont,"Hiragino Sans","Noto Sans JP",
  "Yu Gothic",sans-serif;
  background:linear-gradient(165deg,#e0f2fe 0%,#f8fafc 42%,#fef9c3 100%);
  min-height:100vh; }
.wrap { max-width:720px; margin:0 auto; }
h1 { font-size:23px; text-align:center; margin:6px 0 4px; letter-spacing:.5px; }
.sub { text-align:center; color:#6b7280; font-size:13px; margin-bottom:16px; }
.card { background:#fff; border-radius:18px; padding:16px 18px; margin:0 0 14px;
  box-shadow:0 6px 20px rgba(15,23,42,.08); border:1px solid #eef2f7; }
.status { display:flex; align-items:center; gap:14px; }
.status .emoji { font-size:38px; line-height:1; }
.status .text { font-size:21px; font-weight:800; }
.status .note { font-size:13px; color:#6b7280; margin-top:3px; }
.ok .text { color:#059669; }
.warn .text { color:#d97706; }
.rows { display:flex; gap:12px; margin-top:4px; }
.tile { flex:1; background:#f8fafc; border:1px solid #eef2f7; border-radius:14px;
  padding:12px; text-align:center; }
.tile .num { font-size:30px; font-weight:800; color:#2563eb; line-height:1.1; }
.tile .lbl { font-size:12px; color:#6b7280; margin-top:2px; }
h2 { font-size:16px; margin:0 0 10px; }
.celebrate { background:linear-gradient(135deg,#fef9c3,#dcfce7);
  border:2px solid #86efac; text-align:center; padding:18px 14px; }
.celebrate .big { font-size:22px; font-weight:800; color:#15803d; }
.celebrate .small { font-size:13px; color:#165534; margin-top:6px; }
code, pre { font-family:"SFMono-Regular",Consolas,"Courier New",monospace; }
pre { background:#0f172a; color:#e2e8f0; border-radius:12px; padding:12px 14px;
  font-size:13px; line-height:1.6; overflow-x:auto; margin:0; }
.hintbox { background:#f1f5f9; border-radius:12px; padding:12px 14px;
  font-size:13px; line-height:1.7; white-space:pre-wrap; }
details { background:#fff; border:1px solid #e5e7eb; border-radius:14px;
  padding:12px 16px; margin:0 0 14px; }
details > summary { cursor:pointer; font-weight:700; font-size:14px;
  color:#2563eb; outline:none; }
details[open] > summary { margin-bottom:10px; }
.muted { color:#6b7280; font-size:12.5px; line-height:1.7; }
ul.hist { margin:6px 0 0; padding-left:20px; font-size:13px; color:#374151;
  line-height:1.8; }
.tag { display:inline-block; background:#e0e7ff; color:#3730a3;
  border-radius:999px; padding:1px 9px; font-size:11.5px; margin-left:6px; }
.foot { text-align:center; color:#94a3b8; font-size:11.5px; margin-top:18px;
  line-height:1.8; }
.cat-title { font-size:13px; font-weight:800; margin:10px 0 6px; color:#2563eb; }
.cat-title.adv { color:#b45309; }
.mlist { display:grid; grid-template-columns:1fr; gap:3px; }
@media (min-width:560px) { .mlist { grid-template-columns:1fr 1fr; } }
.mrow { font-size:12.5px; line-height:1.5; padding:2px 4px; border-radius:6px;
  color:#374151; }
.mrow.done { color:#059669; font-weight:700; }
.mrow.active { background:#fef3c7; color:#92400e; font-weight:800; }
.mnum { display:inline-block; min-width:26px; font-family:monospace; }
"""


def _esc(text):
    return html.escape(str(text), quote=True)


def _cat_label(m):
    return "応用編" if m.get("category") == "advanced" else "基礎編"


def render_page():
    st = load_state()
    mid = st.get("active_mission")
    m = mission_by_id(mid) if mid else None
    cleared = st.get("cleared") or []
    count = st.get("cleared_count", len(cleared))
    done_ids = set()
    for item in cleared:
        try:
            done_ids.add(int(item.get("mission")))
        except Exception:
            continue
    uptime = int(time.time() - START_TS)
    uptime_txt = "%d時間%d分" % (uptime // 3600, (uptime % 3600) // 60) \
        if uptime >= 3600 else "%d分%d秒" % (uptime // 60, uptime % 60)

    if m:
        status_cls, emoji, text = "warn", "⚠️", "ミッション進行中"
        note = "%s Mission %d: %s" % (_cat_label(m), m["id"], m["name"])
    else:
        status_cls, emoji, text = "ok", "🟢", "正常稼働中"
        note = "いつでも次の問題を出せます"

    parts = []
    parts.append("<!DOCTYPE html><html lang=\"ja\"><head><meta charset=\"utf-8\">")
    parts.append("<meta name=\"viewport\" content=\"width=device-width, "
                 "initial-scale=1\">")
    parts.append("<title>🛠️ インフラ特訓道場 モニター</title>")
    parts.append("<style>%s</style></head><body><div class=\"wrap\">" % CSS)
    parts.append("<h1>🛠️ インフラ特訓道場 モニター</h1>")
    parts.append("<div class=\"sub\">今日もラズパイで腕だめし！ 全50問（基礎30＋応用20）</div>")

    # 状態
    parts.append("<div class=\"card\"><div class=\"status %s\">" % status_cls)
    parts.append("<div class=\"emoji\">%s</div><div>" % emoji)
    parts.append("<div class=\"text\">%s</div>" % _esc(text))
    parts.append("<div class=\"note\">%s</div></div></div>" % _esc(note))
    parts.append("<div class=\"rows\">")
    parts.append("<div class=\"tile\"><div class=\"num\">%s</div>"
                 "<div class=\"lbl\">クリアしたミッション (/50)</div></div>" % _esc(count))
    parts.append("<div class=\"tile\"><div class=\"num\">%s</div>"
                 "<div class=\"lbl\">連続稼働</div></div>" % _esc(uptime_txt))
    parts.append("</div></div>")

    # クリアのお祝い
    if st.get("pending_celebration") and st.get("last_cleared"):
        lc = st["last_cleared"]
        lcm = mission_by_id(lc.get("mission"))
        cat = ("（%s）" % _cat_label(lcm)) if lcm else ""
        parts.append("<div class=\"card celebrate\">")
        parts.append("<div class=\"big\">🎉 ミッションクリア！</div>")
        parts.append("<div class=\"small\">Mission %s「%s」%sを復旧しました。お見事です！"
                     "</div>" % (_esc(lc.get("mission")), _esc(lc.get("name")),
                                 _esc(cat)))
        parts.append("<div class=\"small\">次の問題は下のコマンドで出せます👇</div>")
        parts.append("</div>")

    # 次の問題
    parts.append("<div class=\"card\"><h2>▶ 次の問題を出す</h2>")
    parts.append("<div class=\"muted\">Termius（SSH）でラズパイに入り、"
                 "これを貼り付けてEnter👇</div>")
    parts.append("<pre>python3 ~/infra-dojo/dojo.py next</pre>")
    parts.append("<div class=\"muted\" style=\"margin-top:8px\">"
                 "番号を指定したいときは <code>dojo.py next 31</code> のように書けます"
                 "（1〜50）。</div>")
    parts.append("<div class=\"muted\" style=\"margin-top:8px\">"
                 "新しい事件が起きると、この画面は開けなくなります。"
                 "（＝サービスが止まっている合図です）</div></div>")

    # ミッション名とヒント（折りたたみ・初期は閉じる）
    parts.append("<details><summary>💡 今のミッション名とヒントを見る"
                 "（ネタバレ注意）</summary>")
    if m:
        parts.append("<div style=\"font-size:15px;font-weight:700;margin-bottom:6px\">"
                     "%s Mission %d：%s %s</div>"
                     % (_esc(_cat_label(m)), m["id"], _esc(m["emoji"]),
                        _esc(m["name"])))
        parts.append("<div class=\"muted\" style=\"margin-bottom:8px\">%s</div>"
                     % _esc(m["story"]))
        parts.append("<div class=\"hintbox\">%s</div>" % _esc("\n".join(m["hint"])))
    else:
        parts.append("<div class=\"muted\" style=\"margin-bottom:8px\">"
                     "いまは進行中のミッションがありません。</div>")
        if st.get("last_cleared"):
            lc = st["last_cleared"]
            parts.append("<div class=\"muted\">前回クリア：Mission %s「%s」"
                         "（%s）</div>" % (_esc(lc.get("mission")),
                                          _esc(lc.get("name")),
                                          _esc(lc.get("at"))))
    lf = st.get("last_failure")
    if lf:
        parts.append("<div class=\"muted\" style=\"margin-top:14px\">"
                     "🩹 前回の起動エラー（%s）</div>" % _esc(lf.get("at")))
        parts.append("<div class=\"hintbox\" style=\"margin-top:6px\">%s</div>"
                     % _esc(lf.get("title")))
    parts.append("</details>")

    # 全50問マップ
    parts.append("<div class=\"card\"><h2>🗺️ 全50問マップ</h2>"
                 "<div class=\"muted\">クリアした問題には ✅ がつきます</div>")
    for cat, label, cls in (("basic", "基礎編（1〜30）", ""),
                            ("advanced", "応用編（31〜50）", " adv")):
        ms = [x for x in MISSIONS if x.get("category") == cat]
        parts.append("<div class=\"cat-title%s\">%s</div>" % (cls, _esc(label)))
        parts.append("<div class=\"mlist\">")
        for x in ms:
            row_cls = "mrow"
            mark = "・"
            if x["id"] in done_ids:
                row_cls += " done"
                mark = "✅"
            if m and x["id"] == m["id"]:
                row_cls += " active"
                mark = "▶"
            parts.append("<div class=\"%s\"><span class=\"mnum\">%s %d.</span>%s"
                         "</div>" % (row_cls, mark, x["id"], _esc(x["name"])))
        parts.append("</div>")
    parts.append("</div>")

    # クリア履歴
    if cleared:
        parts.append("<div class=\"card\"><h2>🏅 クリアの記録</h2><ul class=\"hist\">")
        for item in cleared[-8:][::-1]:
            parts.append("<li>Mission %s「%s」<span class=\"tag\">%s</span></li>"
                         % (_esc(item.get("mission")), _esc(item.get("name")),
                            _esc(item.get("cleared_at"))))
        parts.append("</ul></div>")

    # 豆知識
    parts.append("<div class=\"card\"><h2>📚 こまったとき</h2>")
    parts.append("<div class=\"muted\">この画面が開けないときは、サービスが"
                 "止まっています。まずはここ👇</div>")
    parts.append("<pre>sudo systemctl status infra-dojo\n"
                 "sudo journalctl -u infra-dojo -n 30</pre>")
    parts.append("<div class=\"muted\" style=\"margin-top:8px\">"
                 "ヒント：<code>python3 ~/infra-dojo/dojo.py hint</code>　"
                 "状況：<code>python3 ~/infra-dojo/dojo.py status</code></div>")
    parts.append("</div>")

    parts.append("<div class=\"foot\">道場ポート %s ／ サーバー時刻 %s<br>"
                 "ほかのアプリ(8080/8090)とは完全に別動です</div>"
                 % (_esc(PORT), _esc(now_str())))
    parts.append("</div></body></html>")
    return "".join(parts)


def render_state_json():
    st = load_state()
    st["service"] = "running"
    st["port"] = PORT
    st["now"] = now_str()
    st["missions"] = [{"id": m["id"], "name": m["name"],
                       "category": m.get("category", "basic")} for m in MISSIONS]
    return json.dumps(st, ensure_ascii=False, indent=2)


class Handler(BaseHTTPRequestHandler):
    server_version = "InfraDojo/2.0"

    def _send(self, code, body, ctype):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._send(200, render_page(), "text/html")
        elif path == "/state.json":
            self._send(200, render_state_json(), "application/json")
        elif path == "/healthz":
            self._send(200, "ok", "text/plain")
        else:
            self._send(404, "404 ページが見つかりません\n", "text/plain")

    def log_message(self, fmt, *args):
        # journal をうるさくしないように最小限だけ残す
        if PORT and "/healthz" in (self.path or ""):
            return
        sys.stderr.write("[infra-dojo] %s %s\n"
                         % (self.address_string(), fmt % args))


def main():
    missions.drop_to_owner()
    st = load_state()
    if not st.get("active_mission"):
        # 事件が起きていないときは、足りない基準ファイルを自動で用意する
        # （旧版からの更新直後でもそのまま起動できるように）
        missions.ensure_baseline()
    cfg = load_config()
    check_logs(cfg)
    check_secret()
    check_keys()
    check_motd(cfg)
    check_env()
    check_allowlist()
    check_boot_result()
    check_state_note()
    check_queue()
    check_hidden_token()
    check_tools()
    check_backups()
    check_tmp_old()
    check_release_link()
    check_cache(cfg)
    check_todo()
    check_ready()
    check_inbox()
    check_worker_pid()
    check_rogue()
    check_maintenance_lock()

    try:
        httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        die("ポート %d を開けません" % PORT,
            ["%s" % exc, "他のアプリがこのポートを使っている可能性があります。"],
            ["ss -ltnp | grep %d" % PORT])

    RUN.mkdir(parents=True, exist_ok=True)
    try:
        SERVER_PID_FILE.write_text(str(os.getpid()) + "\n", encoding="utf-8")
    except OSError:
        pass

    cleared = record_start()
    sys.stderr.write("[infra-dojo] 起動しました http://%s:%d/ (PID %d)\n"
                     % (HOST, PORT, os.getpid()))
    if cleared:
        sys.stderr.write("[infra-dojo] 🎉 ミッションクリア: Mission %d %s\n"
                         % (cleared["id"], cleared["name"]))
    sys.stderr.flush()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            httpd.server_close()
        except Exception:
            pass
        try:
            if SERVER_PID_FILE.exists() and \
                    SERVER_PID_FILE.read_text().strip() == str(os.getpid()):
                SERVER_PID_FILE.unlink()
        except Exception:
            pass


if __name__ == "__main__":
    main()
