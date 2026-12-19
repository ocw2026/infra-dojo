# -*- coding: utf-8 -*-
"""インフラ特訓道場 共通モジュール

パス・状態(state.json)・ミッション定義（基礎編1〜30＋応用編31〜50）・
プロセス確認・初期ファイル作成をまとめたもの。
すべて ~/infra-dojo の中だけで完結します。
"""

import json
import os
import shutil
import signal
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
WORKER_SCRIPT = ROOT / "worker_guard.py"
WORKER_PID_FILE = RUN / "worker.pid"
MAINT_LOCK = RUN / "maintenance.lock"
BIG_LOG = LOGS / "bloated_debug.log"
APP_ENV = DATA / "app.env"
APP_ENV_BAK = DATA / "app.env.bak"
ALLOWLIST = DATA / "allowlist.txt"
MOTD = DATA / "motd.txt"
MOTD_BAK = DATA / "motd.txt.bak"
STATE_NOTE = DATA / "state_note.txt"
BOOT_RESULT = DATA / "boot_result.txt"
QUEUE = DATA / "queue.txt"
HTOKEN = DATA / ".htoken"
KEYS = DATA / "keys"
PUBLIC_KEY = KEYS / "public.key"
PRIVATE_KEY = KEYS / "private.key"
CURRENT_LINK = DATA / "current"
RELEASES = ROOT / "releases"
TOOLS = ROOT / "tools"
CLEANUP_TOOL = TOOLS / "cleanup.py"
BACKUPS = ROOT / "backups"
TMP_OLD = DATA / "tmp_old"
CACHE = DATA / "cache"
INBOX = DATA / "inbox"
TODO_LIST = DATA / "todo.list"
READY = DATA / "ready"
APP_LOG = LOGS / "app.log"
ARCHIVE = LOGS / "archive"

# 基準となるファイルの中身（正常な状態）
MOTD_TEXT = "ようこそ インフラ特訓道場へ\n"
ALLOWLIST_TEXT = ("# 信頼する接続元（1行に1つ）\n"
                  "trusted=127.0.0.1\n"
                  "trusted=::1\n")
STATE_NOTE_OK = "# 道場の状態メモ\nday=1\nstatus=OK\n"
STATE_NOTE_NG = "# 道場の状態メモ\nday=1\nstatus=NG\n"
BOOT_OK = "result=OK\n"
BOOT_NG = "result=NG\n"
QUEUE_TEXT = "job=ping\n"
HTOKEN_TEXT = "token=dojo-ok\n"
PUBLIC_KEY_TEXT = "dojo-public-key\n"
PRIVATE_KEY_TEXT = "dojo-private-key\n"
TODO_LINES = ["1. 巡回\n", "2. 点検\n", "3. 掃除\n"]
TOOLS_CLEANUP_TEXT = "#!/usr/bin/env python3\nprint(\"cleanup ok\")\n"
APP_LOG_BASE = ("INFO dojo started\n"
                "INFO ready\n")


def app_env_text(port):
    return ("# 道場の環境設定（KEY=VALUE の形で書く）\n"
            "DOJO_ENV=dojo\n"
            "DOJO_PORT=%d\n"
            "DOJO_OWNER=master\n" % int(port))


# ---------------------------------------------------------------------------
# 50の特訓ミッション（基礎編 1〜30 ＋ 応用編 31〜50）
# ---------------------------------------------------------------------------
MISSIONS = [
    # ===================== 基礎編（1〜30） =====================
    {
        "id": 1,
        "category": "basic",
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
        "category": "basic",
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
        "category": "basic",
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
        "category": "basic",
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
        "category": "basic",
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
    {
        "id": 6,
        "category": "basic",
        "emoji": "🔢",
        "name": "ポート番号の設定がおかしい",
        "story": "config.json の port を書き換えたときに、数字を引用符で"
                 "囲んでしまいました。サーバーが port を数字として読めず、起動できません。",
        "hint": [
            "まずログを読む : sudo journalctl -u infra-dojo -n 30",
            "設定ファイルの中を見る : cat -n ~/infra-dojo/config.json",
            "文法チェック : python3 -m json.tool ~/infra-dojo/config.json",
            "port は引用符なしの数字で書きます（例: \"port\": 8099）。",
            "バックアップから戻すのもOK : cp ~/infra-dojo/config.json.bak ~/infra-dojo/config.json",
        ],
        "fix": "nano ~/infra-dojo/config.json で \"port\": 8099 に直す"
               "（または cp ~/infra-dojo/config.json.bak ~/infra-dojo/config.json）",
        "check": ["cat -n ~/infra-dojo/config.json",
                  "python3 -m json.tool ~/infra-dojo/config.json"],
    },
    {
        "id": 7,
        "category": "basic",
        "emoji": "📁",
        "name": "ログフォルダが消えた",
        "story": "掃除のつもりで logs フォルダごと消してしまいました。"
                 "サーバーはログを保存する場所が見つからず、起動できません。",
        "hint": [
            "フォルダがあるか見る : ls -ld ~/infra-dojo/logs",
            "無いことが分かったら作る : mkdir -p ~/infra-dojo/logs",
            "起動して確認 : sudo systemctl start infra-dojo",
        ],
        "fix": "mkdir -p ~/infra-dojo/logs",
        "check": ["ls -ld ~/infra-dojo/logs"],
    },
    {
        "id": 8,
        "category": "basic",
        "emoji": "📨",
        "name": ".env ファイルの書き方がおかしい",
        "story": "環境設定ファイル data/app.env を書き換えたとき、1行だけ"
                 "「=」を忘れてしまいました。サーバーが設定を読み取れず、起動できません。",
        "hint": [
            "ログを見る : sudo journalctl -u infra-dojo -n 30",
            "ファイルを行番号つきで見る : cat -n ~/infra-dojo/data/app.env",
            "「=」が抜けた行を nano で KEY=VALUE の形に直します。",
            "バックアップから戻すなら : cp ~/infra-dojo/data/app.env.bak ~/infra-dojo/data/app.env",
        ],
        "fix": "nano ~/infra-dojo/data/app.env（または cp ~/infra-dojo/data/app.env.bak ~/infra-dojo/data/app.env）",
        "check": ["cat -n ~/infra-dojo/data/app.env"],
    },
    {
        "id": 9,
        "category": "basic",
        "emoji": "🧹",
        "name": "一時ファイル (*.tmp) が残っている",
        "story": "作業の途中で止まったせいで、logs フォルダの中に拡張子 .tmp の"
                 "一時ファイルがたくさん残っています。サーバーはゴミがあると起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "一時ファイルを探す : find ~/infra-dojo/logs -name \"*.tmp\"",
            "見つかったら消す : find ~/infra-dojo/logs -name \"*.tmp\" -delete",
        ],
        "fix": "find ~/infra-dojo/logs -name \"*.tmp\" -delete",
        "check": ["find ~/infra-dojo/logs -name \"*.tmp\""],
    },
    {
        "id": 10,
        "category": "basic",
        "emoji": "🕯️",
        "name": "古いPIDファイルのプロセスが生きている",
        "story": "前の作業で使った worker_guard という処理が、裏でまだ動き続けています。"
                 "run/worker.pid に書かれた番号 (PID) のプロセスが生きているため、起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "PIDファイルの中身を見る : cat ~/infra-dojo/run/worker.pid",
            "その番号のプロセスを止める : kill 表示された数字",
            "確認 : ps aux | grep worker_guard で何も出なければOK",
        ],
        "fix": "kill <PID>（run/worker.pid に書かれた番号）",
        "check": ["cat ~/infra-dojo/run/worker.pid", "ps aux | grep worker_guard"],
    },
    {
        "id": 11,
        "category": "basic",
        "emoji": "🔐",
        "name": "メンテナンスロックが残った",
        "story": "メンテナンス中に付けるロックファイル run/maintenance.lock が残ったままです。"
                 "誰も作業していないのに「作業中」と見なされ、サーバーが起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "run フォルダを見る : ls -l ~/infra-dojo/run/",
            "ロックの中身を見る : cat ~/infra-dojo/run/maintenance.lock",
            "古いロックを消す : rm ~/infra-dojo/run/maintenance.lock",
        ],
        "fix": "rm ~/infra-dojo/run/maintenance.lock",
        "check": ["ls -l ~/infra-dojo/run/", "cat ~/infra-dojo/run/maintenance.lock"],
    },
    {
        "id": 12,
        "category": "basic",
        "emoji": "🗝️",
        "name": "秘密ファイルが行方不明",
        "story": "data/dojo_secret.txt が見当たりません。誤って名前を変えてしまったようです。"
                 "サーバーは秘密ファイルがないと起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "data の中を隠しファイルも含めて見る : ls -la ~/infra-dojo/data/",
            "道場の中から探す : find ~/infra-dojo -name \"dojo_secret*\"",
            "見つかったら名前を戻す : mv 見つけたファイル ~/infra-dojo/data/dojo_secret.txt",
        ],
        "fix": "mv ~/infra-dojo/data/dojo_secret.txt.saved ~/infra-dojo/data/dojo_secret.txt",
        "check": ["ls -la ~/infra-dojo/data/", "find ~/infra-dojo -name \"dojo_secret*\""],
    },
    {
        "id": 13,
        "category": "basic",
        "emoji": "📄",
        "name": "設定ファイルが消えた",
        "story": "config.json そのものが見当たりません。"
                 "サーバーは設定ファイルがないと起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "道場のフォルダを見る : ls -l ~/infra-dojo",
            "バックアップを確認する : ls -l ~/infra-dojo/config.json.bak",
            "バックアップから戻す : cp ~/infra-dojo/config.json.bak ~/infra-dojo/config.json",
        ],
        "fix": "cp ~/infra-dojo/config.json.bak ~/infra-dojo/config.json",
        "check": ["ls -l ~/infra-dojo"],
    },
    {
        "id": 14,
        "category": "basic",
        "emoji": "↩️",
        "name": "改行コードが Windows 形式 (CRLF)",
        "story": "data/dojo_secret.txt が Windows 式の改行 (CRLF) で保存されてしまいました。"
                 "Linux は LF 改行しか受け付けないので、サーバーが起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "ファイルの種類を見る : file ~/infra-dojo/data/dojo_secret.txt",
            "CR を消して LF にそろえる : sed -i 's/\\r$//' ~/infra-dojo/data/dojo_secret.txt",
        ],
        "fix": "sed -i 's/\\r$//' ~/infra-dojo/data/dojo_secret.txt",
        "check": ["file ~/infra-dojo/data/dojo_secret.txt"],
    },
    {
        "id": 15,
        "category": "basic",
        "emoji": "🔑",
        "name": "公開キーが別の場所に紛れている",
        "story": "data/keys/public.key があるべき場所にありません。"
                 "どこかのフォルダに紛れ込んでしまったようです。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "あるべき場所を見る : ls -l ~/infra-dojo/data/keys/",
            "道場の中を探す : find ~/infra-dojo -name \"public.key\"",
            "見つかったら戻す : mv 見つけたファイル ~/infra-dojo/data/keys/public.key",
        ],
        "fix": "mv ~/infra-dojo/logs/public.key ~/infra-dojo/data/keys/public.key",
        "check": ["ls -l ~/infra-dojo/data/keys/", "find ~/infra-dojo -name \"public.key\""],
    },
    {
        "id": 16,
        "category": "basic",
        "emoji": "🔗",
        "name": "シンボリックリンクの参照先が切れた",
        "story": "data/current は「今使っている版」を指すショートカット（シンボリックリンク）です。"
                 "その参照先が存在しない場所に変わってしまいました。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "リンクの向き先を見る : ls -l ~/infra-dojo/data/current",
            "リリースの中身を見る : ls -l ~/infra-dojo/releases/",
            "正しい版 (v2) を指し直す : ln -sfn ~/infra-dojo/releases/v2 ~/infra-dojo/data/current",
        ],
        "fix": "ln -sfn ~/infra-dojo/releases/v2 ~/infra-dojo/data/current",
        "check": ["ls -l ~/infra-dojo/data/current", "ls -l ~/infra-dojo/releases/"],
    },
    {
        "id": 17,
        "category": "basic",
        "emoji": "📝",
        "name": "ようこそメッセージが壊れた",
        "story": "data/motd.txt の中身が書き換わってしまいました。"
                 "サーバーは起動時にこのファイルをチェックし、内容が違うと起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "いまの中身を見る : cat ~/infra-dojo/data/motd.txt",
            "バックアップと見比べる : diff ~/infra-dojo/data/motd.txt ~/infra-dojo/data/motd.txt.bak",
            "バックアップから戻す : cp ~/infra-dojo/data/motd.txt.bak ~/infra-dojo/data/motd.txt",
        ],
        "fix": "cp ~/infra-dojo/data/motd.txt.bak ~/infra-dojo/data/motd.txt",
        "check": ["cat ~/infra-dojo/data/motd.txt",
                  "diff ~/infra-dojo/data/motd.txt ~/infra-dojo/data/motd.txt.bak"],
    },
    {
        "id": 18,
        "category": "basic",
        "emoji": "✅",
        "name": "許可リストに1行足りない",
        "story": "data/allowlist.txt に、信頼する接続元 trusted=127.0.0.1 の行がありません。"
                 "書き換えで消えてしまったようです。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "中身を見る : cat ~/infra-dojo/data/allowlist.txt",
            "trusted の行を検索する : grep trusted ~/infra-dojo/data/allowlist.txt",
            "1行追加する : echo \"trusted=127.0.0.1\" >> ~/infra-dojo/data/allowlist.txt",
        ],
        "fix": "echo \"trusted=127.0.0.1\" >> ~/infra-dojo/data/allowlist.txt",
        "check": ["cat ~/infra-dojo/data/allowlist.txt",
                  "grep trusted ~/infra-dojo/data/allowlist.txt"],
    },
    {
        "id": 19,
        "category": "basic",
        "emoji": "🏁",
        "name": "状態メモの最後の行が NG",
        "story": "data/state_note.txt の最後の行が status=NG になってしまいました。"
                 "サーバーは最後の行が status=OK でないと起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "最後の3行を見る : tail -n 3 ~/infra-dojo/data/state_note.txt",
            "NG を OK に直す : sed -i 's/^status=NG$/status=OK/' ~/infra-dojo/data/state_note.txt",
        ],
        "fix": "sed -i 's/^status=NG$/status=OK/' ~/infra-dojo/data/state_note.txt",
        "check": ["tail -n 3 ~/infra-dojo/data/state_note.txt"],
    },
    {
        "id": 20,
        "category": "basic",
        "emoji": "📦",
        "name": "キューが空っぽ",
        "story": "data/queue.txt（作業の待ち行列）が空 (0バイト) になっています。"
                 "サーバーは仕事が1件もないと起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "サイズと中身を見る : ls -l ~/infra-dojo/data/queue.txt と cat ~/infra-dojo/data/queue.txt",
            "1行書き込む : echo \"job=ping\" > ~/infra-dojo/data/queue.txt",
            "※ > は上書き、>> は追加の記号です",
        ],
        "fix": "echo \"job=ping\" > ~/infra-dojo/data/queue.txt",
        "check": ["cat ~/infra-dojo/data/queue.txt"],
    },
    {
        "id": 21,
        "category": "basic",
        "emoji": "👻",
        "name": "隠しファイルの名前が違う",
        "story": "data/.htoken（先頭がドットの隠しファイル）がありません。"
                 "名前からドットが抜けて、ただの htoken になってしまったようです。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "隠しファイルも含めて見る : ls -la ~/infra-dojo/data/",
            "名前を戻す : mv ~/infra-dojo/data/htoken ~/infra-dojo/data/.htoken",
        ],
        "fix": "mv ~/infra-dojo/data/htoken ~/infra-dojo/data/.htoken",
        "check": ["ls -la ~/infra-dojo/data/"],
    },
    {
        "id": 22,
        "category": "basic",
        "emoji": "⚙️",
        "name": "ツールに実行権限がない",
        "story": "tools/cleanup.py から実行権限 (x) が消えてしまいました。"
                 "サーバーはこの道具を実行できないので起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "権限を見る : ls -l ~/infra-dojo/tools/",
            "実行権限を付ける : chmod +x ~/infra-dojo/tools/cleanup.py",
        ],
        "fix": "chmod +x ~/infra-dojo/tools/cleanup.py",
        "check": ["ls -l ~/infra-dojo/tools/"],
    },
    {
        "id": 23,
        "category": "basic",
        "emoji": "🛡️",
        "name": "バックアップフォルダに書き込めない",
        "story": "backups フォルダの権限が 555（読むだけ）になっていて、"
                 "サーバーがバックアップを書き込めません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "フォルダの権限を見る : ls -ld ~/infra-dojo/backups",
            "書き込める権限に直す : chmod 755 ~/infra-dojo/backups",
        ],
        "fix": "chmod 755 ~/infra-dojo/backups",
        "check": ["ls -ld ~/infra-dojo/backups"],
    },
    {
        "id": 24,
        "category": "basic",
        "emoji": "🗂️",
        "name": "空っぽの古い一時フォルダが残っている",
        "story": "data/tmp_old という昔の一時フォルダが残っています。"
                 "中身は空なので、フォルダごと消せます。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "中身が空か確認する : ls -la ~/infra-dojo/data/tmp_old/",
            "空のフォルダを消す : rmdir ~/infra-dojo/data/tmp_old",
            "※ 中身があると rmdir できません。その時は中のファイルを rm で消してから。",
        ],
        "fix": "rmdir ~/infra-dojo/data/tmp_old",
        "check": ["ls -la ~/infra-dojo/data/"],
    },
    {
        "id": 25,
        "category": "basic",
        "emoji": "🎚️",
        "name": "log_level が debug のまま",
        "story": "config.json の log_level が debug になっています。"
                 "道場のサーバーは本番で debug を使わない決まりで、起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "設定の中を見る : grep log_level ~/infra-dojo/config.json",
            "info に直す : sed -i 's/\"debug\"/\"info\"/' ~/infra-dojo/config.json",
            "文法チェック : python3 -m json.tool ~/infra-dojo/config.json",
        ],
        "fix": "sed -i 's/\"debug\"/\"info\"/' ~/infra-dojo/config.json",
        "check": ["grep log_level ~/infra-dojo/config.json",
                  "python3 -m json.tool ~/infra-dojo/config.json"],
    },
    {
        "id": 26,
        "category": "basic",
        "emoji": "🧊",
        "name": "キャッシュが大きすぎる",
        "story": "data/cache フォルダの中に巨大なキャッシュファイルができてしまいました。"
                 "上限 (1MB) を超えているので起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "中身とサイズを見る : du -sh ~/infra-dojo/data/cache/*",
            "大きいファイルを消す : rm ~/infra-dojo/data/cache/huge_cache.bin",
        ],
        "fix": "rm ~/infra-dojo/data/cache/huge_cache.bin",
        "check": ["du -sh ~/infra-dojo/data/cache/*", "ls -lh ~/infra-dojo/data/cache/"],
    },
    {
        "id": 27,
        "category": "basic",
        "emoji": "📋",
        "name": "todo の行数が上限オーバー",
        "story": "data/todo.list にやることが増えすぎました。道場のルールでは最大3行まで。"
                 "4行以上あると起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "行数を数える : wc -l ~/infra-dojo/data/todo.list",
            "最初の3行だけ残す : head -n 3 ~/infra-dojo/data/todo.list > ~/infra-dojo/data/todo.list.new",
            "本物と入れ替える : mv ~/infra-dojo/data/todo.list.new ~/infra-dojo/data/todo.list",
        ],
        "fix": "head -n 3 ~/infra-dojo/data/todo.list > ~/infra-dojo/data/todo.list.new "
               "してから mv ~/infra-dojo/data/todo.list.new ~/infra-dojo/data/todo.list",
        "check": ["wc -l ~/infra-dojo/data/todo.list",
                  "cat -n ~/infra-dojo/data/todo.list"],
    },
    {
        "id": 28,
        "category": "basic",
        "emoji": "🪄",
        "name": "起動印ファイルがない",
        "story": "data/ready という「準備OK」の印ファイルがありません。"
                 "サーバーは印がないと起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "data の中を見る : ls -la ~/infra-dojo/data/",
            "空の印ファイルを作る : touch ~/infra-dojo/data/ready",
        ],
        "fix": "touch ~/infra-dojo/data/ready",
        "check": ["ls -la ~/infra-dojo/data/"],
    },
    {
        "id": 29,
        "category": "basic",
        "emoji": "🗃️",
        "name": "古いアーカイブが残っている",
        "story": "logs/archive に昔の .old ファイルが残ったままです。"
                 "サーバーはアーカイブが残っていると起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "アーカイブを見る : ls -lh ~/infra-dojo/logs/archive/",
            "*.old をまとめて消す : rm ~/infra-dojo/logs/archive/*.old",
        ],
        "fix": "rm ~/infra-dojo/logs/archive/*.old",
        "check": ["ls -lh ~/infra-dojo/logs/archive/"],
    },
    {
        "id": 30,
        "category": "basic",
        "emoji": "🔏",
        "name": "秘密鍵の権限が緩すぎる",
        "story": "data/keys/private.key が 644（みんな読める）になっています。"
                 "秘密鍵は自分だけが読める 600 にしないと起動できません。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "権限を見る : ls -l ~/infra-dojo/data/keys/",
            "自分だけ読める権限にする : chmod 600 ~/infra-dojo/data/keys/private.key",
        ],
        "fix": "chmod 600 ~/infra-dojo/data/keys/private.key",
        "check": ["ls -l ~/infra-dojo/data/keys/"],
    },
    # ===================== 応用編（31〜50） =====================
    {
        "id": 31,
        "category": "advanced",
        "emoji": "🧟",
        "name": "裏プロセスとロックの二重わざ",
        "story": "一件直しても起動しません。裏で rogue_worker が動いていて、"
                 "さらにメンテナンスロックも残っているようです。順番に片付けましょう。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① まず rogue_worker を退治 : ps aux | grep rogue でPIDを調べて kill PID",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ 次にロックを消す : rm ~/infra-dojo/run/maintenance.lock",
            "④ 最後に起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "kill <PID> → rm ~/infra-dojo/run/maintenance.lock → sudo systemctl start infra-dojo",
        "check": ["ps aux | grep rogue", "ls -l ~/infra-dojo/run/"],
    },
    {
        "id": 32,
        "category": "advanced",
        "emoji": "🧩",
        "name": "設定ファイルと秘密ファイルの二重わざ",
        "story": "config.json のカンマ抜けと、dojo_secret.txt の権限ゼロが同時に起きています。"
                 "1つずつ直して、そのたびにログを確認しましょう。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 設定を戻す : cp ~/infra-dojo/config.json.bak ~/infra-dojo/config.json",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ 権限を戻す : chmod 644 ~/infra-dojo/data/dojo_secret.txt",
            "④ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "cp ~/infra-dojo/config.json.bak ~/infra-dojo/config.json → "
               "chmod 644 ~/infra-dojo/data/dojo_secret.txt → sudo systemctl start infra-dojo",
        "check": ["cat -n ~/infra-dojo/config.json", "ls -l ~/infra-dojo/data/"],
    },
    {
        "id": 33,
        "category": "advanced",
        "emoji": "🗑️",
        "name": "巨大ログと一時ファイルの二重わざ",
        "story": "logs フォルダが容量オーバーなうえ、*.tmp の一時ファイルも残っています。"
                 "大きい方を消してから、一時ファイルも片付けます。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 巨大ログを消す : rm ~/infra-dojo/logs/bloated_debug.log",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ 一時ファイルを消す : find ~/infra-dojo/logs -name \"*.tmp\" -delete",
            "④ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "rm ~/infra-dojo/logs/bloated_debug.log → "
               "find ~/infra-dojo/logs -name \"*.tmp\" -delete → sudo systemctl start infra-dojo",
        "check": ["ls -lh ~/infra-dojo/logs/", "find ~/infra-dojo/logs -name \"*.tmp\""],
    },
    {
        "id": 34,
        "category": "advanced",
        "emoji": "🧭",
        "name": "設定の参照先をたどる",
        "story": "config.json の banner_file が、存在しないファイルを指しています。"
                 "参照先をたどって正しいファイルに直し、その中身も確かめましょう。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 設定の参照先を見る : grep banner_file ~/infra-dojo/config.json",
            "② data の中を見て正しいファイル名を確かめる : ls -la ~/infra-dojo/data/",
            "③ 参照先を data/motd.txt に直す : sed -i 's/banner_old.txt/motd.txt/' ~/infra-dojo/config.json",
            "④ もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "⑤ 中身が壊れていたら戻す : cp ~/infra-dojo/data/motd.txt.bak ~/infra-dojo/data/motd.txt",
            "⑥ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "sed -i 's/banner_old.txt/motd.txt/' ~/infra-dojo/config.json → "
               "cp ~/infra-dojo/data/motd.txt.bak ~/infra-dojo/data/motd.txt → sudo systemctl start infra-dojo",
        "check": ["grep banner_file ~/infra-dojo/config.json", "cat ~/infra-dojo/data/motd.txt"],
    },
    {
        "id": 35,
        "category": "advanced",
        "emoji": "🧩",
        "name": "設定値と .env の二重わざ",
        "story": "config.json の port が文字列になっていて、data/app.env にも"
                 "「=」の抜けた行があります。2つの設定ファイルを順に直します。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 設定を戻す : cp ~/infra-dojo/config.json.bak ~/infra-dojo/config.json",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ .env を直す : cp ~/infra-dojo/data/app.env.bak ~/infra-dojo/data/app.env",
            "④ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "cp ~/infra-dojo/config.json.bak ~/infra-dojo/config.json → "
               "cp ~/infra-dojo/data/app.env.bak ~/infra-dojo/data/app.env → sudo systemctl start infra-dojo",
        "check": ["python3 -m json.tool ~/infra-dojo/config.json", "cat -n ~/infra-dojo/data/app.env"],
    },
    {
        "id": 36,
        "category": "advanced",
        "emoji": "🔒",
        "name": "権限ゼロと CRLF の二重わざ",
        "story": "dojo_secret.txt の権限がゼロで、さらに改行コードも Windows 形式になっています。"
                 "権限を戻してから、改行コードを直します。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 権限を戻す : chmod 644 ~/infra-dojo/data/dojo_secret.txt",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ 改行コードを直す : sed -i 's/\\r$//' ~/infra-dojo/data/dojo_secret.txt",
            "④ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "chmod 644 ~/infra-dojo/data/dojo_secret.txt → "
               "sed -i 's/\\r$//' ~/infra-dojo/data/dojo_secret.txt → sudo systemctl start infra-dojo",
        "check": ["ls -l ~/infra-dojo/data/", "file ~/infra-dojo/data/dojo_secret.txt"],
    },
    {
        "id": 37,
        "category": "advanced",
        "emoji": "🕯️",
        "name": "古いプロセスとロックの二重わざ",
        "story": "worker_guard のプロセスが生きていて、さらにメンテナンスロックも残っています。"
                 "プロセスを止めてから、ロックを消します。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① PIDファイルを見る : cat ~/infra-dojo/run/worker.pid",
            "② 止める : kill 表示された数字",
            "③ もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "④ ロックを消す : rm ~/infra-dojo/run/maintenance.lock",
            "⑤ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "kill <PID> → rm ~/infra-dojo/run/maintenance.lock → sudo systemctl start infra-dojo",
        "check": ["ps aux | grep worker_guard", "ls -l ~/infra-dojo/run/"],
    },
    {
        "id": 38,
        "category": "advanced",
        "emoji": "👻",
        "name": "隠しファイルとリンクの二重わざ",
        "story": ".htoken の名前ミスと、data/current のリンク切れが同時に起きています。"
                 "2つとも直しましょう。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 隠しファイルの名前を戻す : mv ~/infra-dojo/data/htoken ~/infra-dojo/data/.htoken",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ リンクを直す : ln -sfn ~/infra-dojo/releases/v2 ~/infra-dojo/data/current",
            "④ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "mv ~/infra-dojo/data/htoken ~/infra-dojo/data/.htoken → "
               "ln -sfn ~/infra-dojo/releases/v2 ~/infra-dojo/data/current → sudo systemctl start infra-dojo",
        "check": ["ls -la ~/infra-dojo/data/", "ls -l ~/infra-dojo/data/current"],
    },
    {
        "id": 39,
        "category": "advanced",
        "emoji": "🔑",
        "name": "公開キーと秘密鍵の二重わざ",
        "story": "public.key が logs に紛れていて、さらに private.key の権限が緩くなっています。"
                 "鍵を戻してから、権限を締めます。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 公開キーを戻す : mv ~/infra-dojo/logs/public.key ~/infra-dojo/data/keys/public.key",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ 秘密鍵の権限を600に : chmod 600 ~/infra-dojo/data/keys/private.key",
            "④ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "mv ~/infra-dojo/logs/public.key ~/infra-dojo/data/keys/public.key → "
               "chmod 600 ~/infra-dojo/data/keys/private.key → sudo systemctl start infra-dojo",
        "check": ["ls -l ~/infra-dojo/data/keys/"],
    },
    {
        "id": 40,
        "category": "advanced",
        "emoji": "🎚️",
        "name": "設定値と許可リストの二重わざ",
        "story": "config.json の log_level が debug で、allowlist.txt にも"
                 "trusted=127.0.0.1 の行がありません。2つの設定を直します。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① log_level を直す : sed -i 's/\"debug\"/\"info\"/' ~/infra-dojo/config.json",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ 許可リストに1行足す : echo \"trusted=127.0.0.1\" >> ~/infra-dojo/data/allowlist.txt",
            "④ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "sed -i 's/\"debug\"/\"info\"/' ~/infra-dojo/config.json → "
               "echo \"trusted=127.0.0.1\" >> ~/infra-dojo/data/allowlist.txt → sudo systemctl start infra-dojo",
        "check": ["grep log_level ~/infra-dojo/config.json",
                  "grep trusted ~/infra-dojo/data/allowlist.txt"],
    },
    {
        "id": 41,
        "category": "advanced",
        "emoji": "🔍",
        "name": "ログの ERROR をさかのぼる",
        "story": "起動前チェックの結果ファイル data/boot_result.txt が NG を返しています。"
                 "本当の原因はログ（logs/app.log）の最新の ERROR 行に書かれています。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "道場のアプリログの最後を見る : tail -n 5 ~/infra-dojo/logs/app.log",
            "ERROR 行だけ探す : grep ERROR ~/infra-dojo/logs/app.log",
            "ERROR が指すファイルを直す : sed -i 's/^status=NG$/status=OK/' ~/infra-dojo/data/state_note.txt",
            "判定ファイルも OK に書き換える : sed -i 's/result=NG/result=OK/' ~/infra-dojo/data/boot_result.txt",
            "起動して確認 : sudo systemctl start infra-dojo",
        ],
        "fix": "sed -i 's/^status=NG$/status=OK/' ~/infra-dojo/data/state_note.txt → "
               "sed -i 's/result=NG/result=OK/' ~/infra-dojo/data/boot_result.txt → sudo systemctl start infra-dojo",
        "check": ["tail -n 5 ~/infra-dojo/logs/app.log", "cat ~/infra-dojo/data/boot_result.txt"],
    },
    {
        "id": 42,
        "category": "advanced",
        "emoji": "🧺",
        "name": "条件つきのファイル整理",
        "story": "data/inbox に一時ファイル (*.tmp) がたくさんたまっています。"
                 "ただし、中にある .keep ファイルだけは残さないといけません。"
                 "消すものと残すものを見分けましょう。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "中身を全部見る（隠しファイルも）: ls -la ~/infra-dojo/data/inbox/",
            "*.tmp だけ探す : find ~/infra-dojo/data/inbox -name \"*.tmp\"",
            "*.tmp だけ消す : find ~/infra-dojo/data/inbox -name \"*.tmp\" -delete",
            "※ .keep を消すと別のエラーになります。残っているか確認。",
        ],
        "fix": "find ~/infra-dojo/data/inbox -name \"*.tmp\" -delete",
        "check": ["ls -la ~/infra-dojo/data/inbox/",
                  "find ~/infra-dojo/data/inbox -name \"*.tmp\""],
    },
    {
        "id": 43,
        "category": "advanced",
        "emoji": "🗄️",
        "name": "奥のフォルダの巨大キャッシュ",
        "story": "data/cache の容量が上限を超えています。でも、どのファイルが犯人かは"
                 "一発では見えません。フォルダを順にたどって大きいファイルを見つけましょう。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "まずフォルダ全体の大きさを見る : du -sh ~/infra-dojo/data/cache/*",
            "犯人のフォルダの中を見る : du -sh ~/infra-dojo/data/cache/level1/*",
            "見つけた大きいファイルを消す : rm ~/infra-dojo/data/cache/level1/big_cache.bin",
        ],
        "fix": "rm ~/infra-dojo/data/cache/level1/big_cache.bin",
        "check": ["du -sh ~/infra-dojo/data/cache/*",
                  "du -sh ~/infra-dojo/data/cache/level1/*"],
    },
    {
        "id": 44,
        "category": "advanced",
        "emoji": "🔌",
        "name": "環境変数とキューの二重わざ",
        "story": "data/app.env の DOJO_PORT が config.json の port と食い違っています。"
                 "さらに data/queue.txt も空になっています。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "config の port を確認 : grep port ~/infra-dojo/config.json",
            "app.env の DOJO_PORT を同じ数字に直す : nano ~/infra-dojo/data/app.env",
            "もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "キューに1行入れる : echo \"job=ping\" > ~/infra-dojo/data/queue.txt",
            "起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "app.env の DOJO_PORT を config.json の port と同じ数字にする → "
               "echo \"job=ping\" > ~/infra-dojo/data/queue.txt → sudo systemctl start infra-dojo",
        "check": ["grep DOJO_PORT ~/infra-dojo/data/app.env", "grep port ~/infra-dojo/config.json",
                  "cat ~/infra-dojo/data/queue.txt"],
    },
    {
        "id": 45,
        "category": "advanced",
        "emoji": "⚙️",
        "name": "ツールの権限とフォルダの権限",
        "story": "tools/cleanup.py の実行権限が消えていて、backups フォルダも"
                 "書き込み禁止 (555) です。2つの権限を順に直します。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① ツールに実行権限を付ける : chmod +x ~/infra-dojo/tools/cleanup.py",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ バックアップフォルダを直す : chmod 755 ~/infra-dojo/backups",
            "④ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "chmod +x ~/infra-dojo/tools/cleanup.py → "
               "chmod 755 ~/infra-dojo/backups → sudo systemctl start infra-dojo",
        "check": ["ls -l ~/infra-dojo/tools/", "ls -ld ~/infra-dojo/backups"],
    },
    {
        "id": 46,
        "category": "advanced",
        "emoji": "🏁",
        "name": "状態メモと todo の二重わざ",
        "story": "state_note.txt の最終行が status=NG で、todo.list も上限の3行を超えています。"
                 "状態メモを直してから、todo を3行に整理します。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 状態メモを直す : sed -i 's/^status=NG$/status=OK/' ~/infra-dojo/data/state_note.txt",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ todo を3行にする : head -n 3 ~/infra-dojo/data/todo.list > ~/infra-dojo/data/todo.list.new",
            "④ 入れ替える : mv ~/infra-dojo/data/todo.list.new ~/infra-dojo/data/todo.list",
            "⑤ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "sed -i 's/^status=NG$/status=OK/' ~/infra-dojo/data/state_note.txt → "
               "head -n 3 ~/infra-dojo/data/todo.list > ~/infra-dojo/data/todo.list.new → "
               "mv ~/infra-dojo/data/todo.list.new ~/infra-dojo/data/todo.list → sudo systemctl start infra-dojo",
        "check": ["tail -n 3 ~/infra-dojo/data/state_note.txt",
                  "wc -l ~/infra-dojo/data/todo.list"],
    },
    {
        "id": 47,
        "category": "advanced",
        "emoji": "🗃️",
        "name": "古いアーカイブとキャッシュの二重わざ",
        "story": "logs/archive に古い .old ファイルが残っていて、data/cache も容量オーバーです。"
                 "アーカイブを片付けてから、キャッシュの犯人を消します。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 古いアーカイブを消す : rm ~/infra-dojo/logs/archive/*.old",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ キャッシュを見る : du -sh ~/infra-dojo/data/cache/*",
            "④ 犯人を消す : rm ~/infra-dojo/data/cache/huge_cache.bin",
            "⑤ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "rm ~/infra-dojo/logs/archive/*.old → rm ~/infra-dojo/data/cache/huge_cache.bin → sudo systemctl start infra-dojo",
        "check": ["ls -lh ~/infra-dojo/logs/archive/", "du -sh ~/infra-dojo/data/cache/*"],
    },
    {
        "id": 48,
        "category": "advanced",
        "emoji": "↩️",
        "name": "改行コードと隠しファイルの二重わざ",
        "story": "dojo_secret.txt が CRLF 改行になっていて、.htoken の名前からも"
                 "ドットが抜けています。順に直しましょう。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 改行コードを直す : sed -i 's/\\r$//' ~/infra-dojo/data/dojo_secret.txt",
            "② もう一度起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ 隠しファイルの名前を戻す : mv ~/infra-dojo/data/htoken ~/infra-dojo/data/.htoken",
            "④ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "sed -i 's/\\r$//' ~/infra-dojo/data/dojo_secret.txt → "
               "mv ~/infra-dojo/data/htoken ~/infra-dojo/data/.htoken → sudo systemctl start infra-dojo",
        "check": ["file ~/infra-dojo/data/dojo_secret.txt", "ls -la ~/infra-dojo/data/"],
    },
    {
        "id": 49,
        "category": "advanced",
        "emoji": "👑",
        "name": "総仕上げ① 設定・裏プロセス・ロック",
        "story": "config.json の log_level、裏の rogue_worker、メンテナンスロックの3つが"
                 "重なっています。設定 → プロセス → ロックの順に片付けます。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① log_level を直す : sed -i 's/\"debug\"/\"info\"/' ~/infra-dojo/config.json",
            "② 起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ 裏プロセスを探す : ps aux | grep rogue → kill 表示されたPID",
            "④ 起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "⑤ ロックを消す : rm ~/infra-dojo/run/maintenance.lock",
            "⑥ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "sed（log_level）→ kill <PID> → rm ~/infra-dojo/run/maintenance.lock → sudo systemctl start infra-dojo",
        "check": ["grep log_level ~/infra-dojo/config.json", "ps aux | grep rogue",
                  "ls -l ~/infra-dojo/run/"],
    },
    {
        "id": 50,
        "category": "advanced",
        "emoji": "🏆",
        "name": "最終ボス 一時ファイル・権限・隠しファイル・ロック",
        "story": "4つの事件が重なった最終ボスです。logs の一時ファイル、dojo_secret.txt の権限ゼロ、"
                 ".htoken の名前ミス、メンテナンスロック。1つ直すたびに起動してログを見ましょう。",
        "hint": [
            "ログを読む : sudo journalctl -u infra-dojo -n 30",
            "① 一時ファイルを消す : find ~/infra-dojo/logs -name \"*.tmp\" -delete",
            "② 起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "③ 秘密ファイルの権限を戻す : chmod 644 ~/infra-dojo/data/dojo_secret.txt",
            "④ 起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "⑤ 隠しファイルの名前を戻す : mv ~/infra-dojo/data/htoken ~/infra-dojo/data/.htoken",
            "⑥ 起動してログを見る : sudo systemctl start infra-dojo → sudo journalctl -u infra-dojo -n 30",
            "⑦ ロックを消す : rm ~/infra-dojo/run/maintenance.lock",
            "⑧ 起動 : sudo systemctl start infra-dojo",
        ],
        "fix": "find -delete → chmod 644 → mv htoken .htoken → rm maintenance.lock → sudo systemctl start infra-dojo",
        "check": ["find ~/infra-dojo/logs -name \"*.tmp\"", "ls -l ~/infra-dojo/data/",
                  "ls -l ~/infra-dojo/run/"],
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


def scan_worker_pids(root=None):
    """root の中で動いている worker_guard.py のPID一覧（自分自身は除く）。"""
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
            if "worker_guard.py" in cmd and key in cmd and pid_alive(pid):
                found.append(pid)
    try:
        pid = int(WORKER_PID_FILE.read_text(encoding="utf-8").strip())
        if pid not in found and pid != os.getpid() and pid_alive(pid):
            if "worker_guard.py" in _cmdline(pid):
                found.append(pid)
    except Exception:
        pass
    return sorted(found)


def worker_pid_alive():
    """run/worker.pid の番号の worker_guard.py が生きていれば番号を返す。"""
    try:
        pid = int(WORKER_PID_FILE.read_text(encoding="utf-8").strip())
    except Exception:
        return None
    if pid_alive(pid) and "worker_guard.py" in _cmdline(pid):
        return pid
    return None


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


# ---------------------------------------------------------------------------
# 基準ファイル（初回・更新時に setup.py が作る。無いものだけ作る）
# ---------------------------------------------------------------------------
def config_port():
    for path in (CONFIG, CONFIG_BAK):
        try:
            cfg = json.loads(path.read_text(encoding="utf-8"))
            p = cfg.get("port")
            if isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= 65535:
                return p
        except Exception:
            continue
    return 8099


def _put(path, text, mode=0o644, changed=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(text, encoding="utf-8")
        try:
            os.chmod(str(path), mode)
        except OSError:
            pass
        if changed is not None:
            changed.append(str(path))
        return True
    return False


def ensure_baseline():
    """足りない基準ファイル・フォルダを作る（あるものは触らない）。"""
    changed = []
    for d in (LOGS, RUN, DATA, KEYS, CACHE, INBOX, ARCHIVE,
              RELEASES / "v1", RELEASES / "v2", TOOLS, BACKUPS):
        if not d.is_dir():
            d.mkdir(parents=True, exist_ok=True)
            changed.append(str(d))
    port = config_port()
    if not CONFIG.exists():
        _put(CONFIG, json.dumps({"host": "0.0.0.0", "port": port,
                                 "max_logs_mb": 10}, indent=2) + "\n",
             0o644, changed)
    if not CONFIG_BAK.exists():
        try:
            data = json.loads(CONFIG.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not dict")
            text = CONFIG.read_text(encoding="utf-8")
        except Exception:
            text = json.dumps({"host": "0.0.0.0", "port": port,
                               "max_logs_mb": 10}, indent=2) + "\n"
        (CONFIG_BAK).write_text(text, encoding="utf-8")
        changed.append(str(CONFIG_BAK))
    _put(SECRET, "dojo-secret-%s\n" % os.urandom(8).hex(), 0o644, changed)
    _put(APP_ENV, app_env_text(port), 0o644, changed)
    _put(APP_ENV_BAK, app_env_text(port), 0o644, changed)
    _put(ALLOWLIST, ALLOWLIST_TEXT, 0o644, changed)
    _put(MOTD, MOTD_TEXT, 0o644, changed)
    _put(MOTD_BAK, MOTD_TEXT, 0o644, changed)
    _put(STATE_NOTE, STATE_NOTE_OK, 0o644, changed)
    _put(BOOT_RESULT, BOOT_OK, 0o644, changed)
    _put(QUEUE, QUEUE_TEXT, 0o644, changed)
    _put(HTOKEN, HTOKEN_TEXT, 0o644, changed)
    _put(PUBLIC_KEY, PUBLIC_KEY_TEXT, 0o644, changed)
    _put(PRIVATE_KEY, PRIVATE_KEY_TEXT, 0o600, changed)
    _put(CLEANUP_TOOL, TOOLS_CLEANUP_TEXT, 0o755, changed)
    _put(RELEASES / "v1" / "VERSION", "1\n", 0o644, changed)
    _put(RELEASES / "v2" / "VERSION", "2\n", 0o644, changed)
    _put(INBOX / ".keep", "", 0o644, changed)
    _put(TODO_LIST, "".join(TODO_LINES), 0o644, changed)
    _put(READY, "ready\n", 0o644, changed)
    _put(APP_LOG, APP_LOG_BASE, 0o644, changed)
    if not CURRENT_LINK.exists() and not CURRENT_LINK.is_symlink():
        try:
            os.symlink(str(RELEASES / "v2"), str(CURRENT_LINK))
            changed.append(str(CURRENT_LINK))
        except OSError:
            pass
    return changed


def _write(path, text, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        try:
            path.unlink()
        except OSError:
            pass
    path.write_text(text, encoding="utf-8")
    if mode is not None:
        try:
            os.chmod(str(path), mode)
        except OSError:
            pass


def _force_symlink(link, target):
    try:
        if link.is_symlink() or link.exists():
            link.unlink()
    except OSError:
        pass
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(str(target), str(link))
    except OSError:
        pass


def _rm_tree_contents(path):
    p = Path(path)
    if not p.is_dir():
        return
    for child in list(p.iterdir()):
        try:
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(str(child), ignore_errors=True)
            else:
                child.unlink()
        except OSError:
            pass


def repair_all():
    """reset 用: 50問のどんな事件が起きていても、基準の状態に戻す。"""
    notes = []
    # プロセス
    for pid in scan_worker_pids():
        try:
            os.kill(pid, signal.SIGTERM)
            notes.append("worker_guard (PID %d) を止めました" % pid)
        except OSError:
            pass
    for pid in scan_rogue_pids():
        try:
            os.kill(pid, signal.SIGTERM)
            notes.append("rogue_worker (PID %d) を止めました" % pid)
        except OSError:
            pass
    time.sleep(0.2)
    # ログの退避フォルダを戻す
    old_logs = ROOT / "logs_old_backup"
    if old_logs.is_dir():
        try:
            if not LOGS.exists():
                shutil.move(str(old_logs), str(LOGS))
            else:
                shutil.rmtree(str(old_logs), ignore_errors=True)
            notes.append("退避していた logs フォルダを戻しました")
        except OSError:
            pass
    ensure_baseline()
    # 設定ファイルを正しい形に戻す
    port = config_port()
    cfg = None
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:
        cfg = None
    if not isinstance(cfg, dict):
        try:
            cfg = json.loads(CONFIG_BAK.read_text(encoding="utf-8"))
        except Exception:
            cfg = None
        if isinstance(cfg, dict):
            notes.append("config.json をバックアップから戻しました")
    if not isinstance(cfg, dict):
        cfg = {"host": "0.0.0.0", "port": port, "max_logs_mb": 10}
    host = cfg.get("host")
    if not isinstance(host, str) or not host:
        host = "0.0.0.0"
    try:
        max_logs = int(cfg.get("max_logs_mb", 10))
    except Exception:
        max_logs = 10
    if max_logs < 1:
        max_logs = 10
    clean_cfg = {"host": host, "port": port, "max_logs_mb": max_logs}
    text = json.dumps(clean_cfg, indent=2) + "\n"
    try:
        if CONFIG.read_text(encoding="utf-8") != text:
            _write(CONFIG, text, 0o644)
            notes.append("config.json を正しい形に戻しました")
    except OSError:
        _write(CONFIG, text, 0o644)
        notes.append("config.json を作り直しました")
    _write(CONFIG_BAK, text, 0o644)
    # 秘密ファイル（000 でも上書きできるように、先に権限を戻す）
    try:
        os.chmod(str(SECRET), 0o644)
    except OSError:
        pass
    try:
        raw = SECRET.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    except OSError:
        raw = ("dojo-secret-%s\n" % os.urandom(8).hex()).encode("utf-8")
    _write(SECRET, raw.decode("utf-8", "replace"), 0o644)
    saved = DATA / "dojo_secret.txt.saved"
    if saved.exists():
        try:
            saved.unlink()
        except OSError:
            pass
    # 鍵
    if not PUBLIC_KEY.exists():
        _write(PUBLIC_KEY, PUBLIC_KEY_TEXT, 0o644)
        try:
            stray = LOGS / "public.key"
            if stray.exists():
                stray.unlink()
        except OSError:
            pass
    try:
        priv_text = PRIVATE_KEY.read_text(encoding="utf-8")
    except OSError:
        priv_text = PRIVATE_KEY_TEXT
    _write(PRIVATE_KEY, priv_text, 0o600)
    # 各種ファイルを基準に戻す
    _write(APP_ENV, app_env_text(port), 0o644)
    _write(APP_ENV_BAK, app_env_text(port), 0o644)
    _write(ALLOWLIST, ALLOWLIST_TEXT, 0o644)
    try:
        MOTD.write_text(MOTD_BAK.read_text(encoding="utf-8"), encoding="utf-8")
    except OSError:
        _write(MOTD, MOTD_TEXT, 0o644)
    _write(MOTD_BAK, MOTD_TEXT, 0o644)
    _write(STATE_NOTE, STATE_NOTE_OK, 0o644)
    _write(BOOT_RESULT, BOOT_OK, 0o644)
    _write(QUEUE, QUEUE_TEXT, 0o644)
    _write(HTOKEN, HTOKEN_TEXT, 0o644)
    stray_tok = DATA / "htoken"
    if stray_tok.exists():
        try:
            stray_tok.unlink()
        except OSError:
            pass
    _write(CLEANUP_TOOL, TOOLS_CLEANUP_TEXT, 0o755)
    try:
        os.chmod(str(BACKUPS), 0o755)
    except OSError:
        pass
    if TMP_OLD.exists():
        shutil.rmtree(str(TMP_OLD), ignore_errors=True)
        notes.append("data/tmp_old を消しました")
    _force_symlink(CURRENT_LINK, RELEASES / "v2")
    _write(RELEASES / "v1" / "VERSION", "1\n", 0o644)
    _write(RELEASES / "v2" / "VERSION", "2\n", 0o644)
    # キャッシュ・一時ファイル・アーカイブ
    _rm_tree_contents(CACHE)
    _rm_tree_contents(ARCHIVE)
    _write(INBOX / ".keep", "")
    for child in list(INBOX.iterdir()):
        if child.name != ".keep":
            try:
                if child.is_dir():
                    shutil.rmtree(str(child), ignore_errors=True)
                else:
                    child.unlink()
            except OSError:
                pass
    try:
        for f in list(LOGS.rglob("*.tmp")):
            f.unlink()
    except OSError:
        pass
    if BIG_LOG.exists():
        try:
            BIG_LOG.unlink()
            notes.append("bloated_debug.log を消しました")
        except OSError:
            pass
    _write(TODO_LIST, "".join(TODO_LINES), 0o644)
    stray_todo = DATA / "todo.list.new"
    if stray_todo.exists():
        try:
            stray_todo.unlink()
        except OSError:
            pass
    _write(READY, "ready\n", 0o644)
    _write(APP_LOG, APP_LOG_BASE, 0o644)
    # ロック・PIDファイル
    for path in (LOCK, ROGUE_PID_FILE, WORKER_PID_FILE, MAINT_LOCK):
        try:
            if path.exists():
                path.unlink()
                notes.append("%s を消しました" % path.name)
        except OSError:
            pass
    gone = ROOT / "config.json.gone"
    if gone.exists():
        try:
            gone.unlink()
        except OSError:
            pass
    return notes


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
