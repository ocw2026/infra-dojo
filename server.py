#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""インフラ特訓道場 モニターサーバー

Python 標準ライブラリだけで動く、特訓専用のWebサーバーです。
ポートは config.json の "port"（初期値 8099）を使います。

起動時に次の順番で「事件」の気配をチェックし、
異常があれば 日本語の明確なエラーを stderr に出して exit 1 します。
  1) config.json の文法・内容
  2) logs/ の合計サイズ上限
  3) data/dojo_secret.txt が読めるか（権限）
  4) 邪魔な裏プロセス rogue_worker とロックファイル
正常に起動できたときは、進行中のミッションをクリアとして記録します。
"""

import html
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import missions
from missions import (BIG_LOG, CONFIG, CONFIG_BAK, DATA, LOCK, LOGS, MISSIONS,
                      ROOT, RUN, SECRET, SERVER_PID_FILE, load_state,
                      mission_by_id, now_str, save_state, scan_rogue_pids,
                      service_pid, dir_total_bytes)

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
            ["ファイル: %s" % CONFIG, "config.json が置かれていません。"],
            ["ls -l %s" % ROOT])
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
            ["cat -n %s" % CONFIG])
    HOST = str(cfg.get("host") or "0.0.0.0")
    PORT = port
    return cfg


def check_logs(cfg):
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


def check_secret():
    if not SECRET.exists():
        die("秘密ファイルが見つかりません",
            ["ファイル: %s" % SECRET, "data フォルダにファイルがありません。"],
            ["ls -l %s" % DATA])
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
        SECRET.read_text(encoding="utf-8")
    except PermissionError:
        die("権限エラー (Permission denied)",
            ["ファイル: %s" % SECRET,
             "現在のパーミッション: %03o" % mode,
             "このファイルを読み取る権限がありません。"],
            ["ls -l %s" % DATA])
    except OSError as exc:
        die("秘密ファイルの読み取りエラー",
            ["ファイル: %s" % SECRET, str(exc)], ["ls -l %s" % DATA])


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
.celebrate .small { font-size:13px; color:#166534; margin-top:6px; }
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
"""


def _esc(text):
    return html.escape(str(text), quote=True)


def render_page():
    st = load_state()
    mid = st.get("active_mission")
    m = mission_by_id(mid) if mid else None
    cleared = st.get("cleared") or []
    count = st.get("cleared_count", len(cleared))
    uptime = int(time.time() - START_TS)
    uptime_txt = "%d時間%d分" % (uptime // 3600, (uptime % 3600) // 60) \
        if uptime >= 3600 else "%d分%d秒" % (uptime // 60, uptime % 60)

    if m:
        status_cls, emoji, text = "warn", "⚠️", "ミッション進行中"
        note = "Mission %d: %s" % (m["id"], m["name"])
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
    parts.append("<div class=\"sub\">今日もラズパイで腕だめし！</div>")

    # 状態
    parts.append("<div class=\"card\"><div class=\"status %s\">" % status_cls)
    parts.append("<div class=\"emoji\">%s</div><div>" % emoji)
    parts.append("<div class=\"text\">%s</div>" % _esc(text))
    parts.append("<div class=\"note\">%s</div></div></div>" % _esc(note))
    parts.append("<div class=\"rows\">")
    parts.append("<div class=\"tile\"><div class=\"num\">%s</div>"
                 "<div class=\"lbl\">クリアしたミッション</div></div>" % _esc(count))
    parts.append("<div class=\"tile\"><div class=\"num\">%s</div>"
                 "<div class=\"lbl\">連続稼働</div></div>" % _esc(uptime_txt))
    parts.append("</div></div>")

    # クリアのお祝い
    if st.get("pending_celebration") and st.get("last_cleared"):
        lc = st["last_cleared"]
        parts.append("<div class=\"card celebrate\">")
        parts.append("<div class=\"big\">🎉 ミッションクリア！</div>")
        parts.append("<div class=\"small\">Mission %s「%s」を復旧しました。お見事です！"
                     "</div>" % (_esc(lc.get("mission")), _esc(lc.get("name"))))
        parts.append("<div class=\"small\">次の問題は下のコマンドで出せます👇</div>")
        parts.append("</div>")

    # 次の問題
    parts.append("<div class=\"card\"><h2>▶ 次の問題を出す</h2>")
    parts.append("<div class=\"muted\">Termius（SSH）でラズパイに入り、"
                 "これを貼り付けてEnter👇</div>")
    parts.append("<pre>python3 ~/infra-dojo/dojo.py next</pre>")
    parts.append("<div class=\"muted\" style=\"margin-top:8px\">"
                 "新しい事件が起きると、この画面は開けなくなります。"
                 "（＝サービスが止まっている合図です）</div></div>")

    # ミッション名とヒント（折りたたみ・初期は閉じる）
    parts.append("<details><summary>💡 今のミッション名とヒントを見る"
                 "（ネタバレ注意）</summary>")
    if m:
        parts.append("<div style=\"font-size:15px;font-weight:700;margin-bottom:6px\">"
                     "Mission %d：%s %s</div>"
                     % (m["id"], _esc(m["emoji"]), _esc(m["name"])))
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
    st["missions"] = [{"id": m["id"], "name": m["name"]} for m in MISSIONS]
    return json.dumps(st, ensure_ascii=False, indent=2)


class Handler(BaseHTTPRequestHandler):
    server_version = "InfraDojo/1.0"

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
    cfg = load_config()
    check_logs(cfg)
    check_secret()
    check_rogue()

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
