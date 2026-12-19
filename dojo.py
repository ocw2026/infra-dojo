#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""インフラ特訓道場 指令室（dojo.py）

使い方:
  python3 ~/infra-dojo/dojo.py next     # 次の事件を起こす
  python3 ~/infra-dojo/dojo.py next 31  # 番号を指定して事件を起こす（1〜50）
  python3 ~/infra-dojo/dojo.py hint     # 進行中のミッションのヒント
  python3 ~/infra-dojo/dojo.py status   # いまの状態
  python3 ~/infra-dojo/dojo.py list     # 50のミッション一覧（答えなし）
  python3 ~/infra-dojo/dojo.py reset    # 事件を取り消して片付ける
  python3 ~/infra-dojo/dojo.py reset --all  # クリア数も0に戻す

ミッションは 基礎編1〜30 ＋ 応用編31〜50 の全50問です。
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
from missions import (ALLOWLIST, APP_ENV, APP_ENV_BAK, APP_LOG, ARCHIVE,
                      BACKUPS, BIG_LOG, BOOT_NG, BOOT_RESULT, CACHE,
                      CLEANUP_TOOL, CONFIG, CONFIG_BAK, CURRENT_LINK, DATA,
                      HTOKEN, INBOX, KEYS, LOCK, LOGS, MAINT_LOCK, MISSIONS,
                      MOTD, MOTD_BAK, MOTD_TEXT, PRIVATE_KEY, PUBLIC_KEY,
                      QUEUE, READY, RELEASES, ROOT, ROGUE_PID_FILE,
                      ROGUE_SCRIPT, RUN, SECRET, SERVER_PID_FILE,
                      STATE_NOTE, STATE_NOTE_NG, TODO_LIST, TOOLS, TMP_OLD,
                      WORKER_PID_FILE,
                      WORKER_SCRIPT, app_env_text, ensure_baseline, http_ok,
                      load_state, mission_by_id, now_str, pid_alive,
                      repair_all, save_state, scan_rogue_pids, scan_worker_pids,
                      service_pid, worker_pid_alive)

BIG_SIZE = 50 * 1024 * 1024
CACHE_SIZE = 2300000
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
# 事件の発生（共通の道具）
# ---------------------------------------------------------------------------
def _cfg():
    cfg = read_config()
    return cfg if isinstance(cfg, dict) else {}


def _save_cfg(cfg):
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")


def _backup_config():
    """いまの正常な config.json を config.json.bak に残す。"""
    cfg = read_config()
    if cfg is not None:
        shutil.copy2(str(CONFIG), str(CONFIG_BAK))


def _write(path, text, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mode is not None:
        try:
            os.chmod(str(path), mode)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# 基礎編（1〜30）の事件
# ---------------------------------------------------------------------------
def fault_service_stopped():
    how = stop_service()
    return "サービスを止めました（%s）" % how


def fault_broken_config():
    try:
        _backup_config()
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


def fault_bad_port():
    _backup_config()
    cfg = _cfg()
    cfg["port"] = str(cfg.get("port", 8099))
    _save_cfg(cfg)
    how = stop_service()
    return "config.json の port を文字列にしました／%s" % how


def fault_logs_missing():
    LOGS.mkdir(parents=True, exist_ok=True)
    bak = ROOT / "logs_old_backup"
    try:
        if bak.exists():
            shutil.rmtree(str(bak), ignore_errors=True)
        shutil.move(str(LOGS), str(bak))
    except OSError as exc:
        return "logs フォルダを動かせませんでした: %s" % exc
    how = stop_service()
    return "logs フォルダを消しました（logs_old_backup に退避）／%s" % how


def fault_env_noeq():
    try:
        lines = APP_ENV.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = app_env_text(port_of(_cfg())).splitlines()
    changed = False
    out = []
    for line in lines:
        s = line.strip()
        if (not changed and s and not s.startswith("#") and "=" in line):
            out.append(line.replace("=", " ", 1))
            changed = True
        else:
            out.append(line)
    if not changed:
        out = app_env_text(port_of(_cfg())).splitlines()
        out[1] = out[1].replace("=", " ", 1)
    _write(APP_ENV, "\n".join(out) + "\n")
    how = stop_service()
    return "data/app.env の1行から「=」を消しました／%s" % how


def fault_tmp_files():
    LOGS.mkdir(parents=True, exist_ok=True)
    for i in range(1, 6):
        p = LOGS / ("build_%02d.tmp" % i)
        p.write_text("temporary build data %d\n" % i * 20, encoding="utf-8")
    how = stop_service()
    return "logs に一時ファイル build_01.tmp 〜 build_05.tmp を作りました／%s" % how


def fault_worker_pid():
    RUN.mkdir(parents=True, exist_ok=True)
    if not worker_pid_alive():
        env = dict(os.environ)
        env["DOJO_HOME"] = str(ROOT)
        try:
            subprocess.Popen([sys.executable, str(WORKER_SCRIPT)],
                             cwd=str(ROOT), env=env,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except Exception as exc:
            return "worker_guard を起動できませんでした: %s" % exc
        for _ in range(40):
            if worker_pid_alive():
                break
            time.sleep(0.1)
    pid = worker_pid_alive()
    how = stop_service()
    return ("worker_guard を起動しました (PID: %s)／%s" % (pid or "?", how))


def fault_maintenance_lock():
    RUN.mkdir(parents=True, exist_ok=True)
    _write(MAINT_LOCK, "maintenance in progress\nstarted=manual\n")
    how = stop_service()
    return "run/maintenance.lock を置きました／%s" % how


def fault_secret_hidden():
    try:
        saved = DATA / "dojo_secret.txt.saved"
        if saved.exists():
            saved.unlink()
        SECRET.rename(saved)
    except OSError as exc:
        return "dojo_secret.txt の名前を変えられませんでした: %s" % exc
    how = stop_service()
    return "data/dojo_secret.txt の名前を dojo_secret.txt.saved に変えました／%s" % how


def fault_config_missing():
    try:
        _backup_config()
        if CONFIG.exists():
            CONFIG.unlink()
    except OSError as exc:
        return "config.json を消せませんでした: %s" % exc
    how = stop_service()
    return "config.json を消しました（バックアップは config.json.bak）／%s" % how


def fault_crlf():
    try:
        raw = SECRET.read_bytes()
    except OSError:
        raw = ("dojo-secret-%s\n" % os.urandom(4).hex()).encode("utf-8")
    body = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n").rstrip(b"\n")
    SECRET.write_bytes(body + b"\r\n")
    how = stop_service()
    return "data/dojo_secret.txt を CRLF 改行にしました／%s" % how


def fault_public_key_moved():
    LOGS.mkdir(parents=True, exist_ok=True)
    try:
        if PUBLIC_KEY.exists():
            PUBLIC_KEY.rename(LOGS / "public.key")
    except OSError as exc:
        return "public.key を動かせませんでした: %s" % exc
    how = stop_service()
    return "data/keys/public.key を logs の中に移しました／%s" % how


def fault_link_broken():
    try:
        if CURRENT_LINK.is_symlink() or CURRENT_LINK.exists():
            CURRENT_LINK.unlink()
        os.symlink(str(RELEASES / "v0"), str(CURRENT_LINK))
    except OSError as exc:
        return "シンボリックリンクを変えられませんでした: %s" % exc
    how = stop_service()
    return "data/current の参照先を存在しない releases/v0 に変えました／%s" % how


def fault_motd_corrupt():
    _write(MOTD_BAK, MOTD_TEXT)
    _write(MOTD, "??? broken welcome message ???\n")
    how = stop_service()
    return "data/motd.txt の中身を壊しました／%s" % how


def fault_allowlist_line():
    try:
        lines = ALLOWLIST.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    out = [l for l in lines if l.strip() != "trusted=127.0.0.1"]
    _write(ALLOWLIST, "\n".join(out) + "\n")
    how = stop_service()
    return "data/allowlist.txt から trusted=127.0.0.1 の行を消しました／%s" % how


def fault_state_ng():
    _write(STATE_NOTE, STATE_NOTE_NG)
    how = stop_service()
    return "data/state_note.txt の最後の行を status=NG にしました／%s" % how


def fault_queue_empty():
    _write(QUEUE, "")
    how = stop_service()
    return "data/queue.txt を空（0バイト）にしました／%s" % how


def fault_hidden_rename():
    try:
        if HTOKEN.exists():
            HTOKEN.rename(DATA / "htoken")
    except OSError as exc:
        return "隠しファイルの名前を変えられませんでした: %s" % exc
    how = stop_service()
    return "data/.htoken の名前を data/htoken に変えました／%s" % how


def fault_tools_noexec():
    try:
        os.chmod(str(CLEANUP_TOOL), 0o644)
    except OSError as exc:
        return "権限を変えられませんでした: %s" % exc
    how = stop_service()
    return "tools/cleanup.py の権限を 644（実行できない）にしました／%s" % how


def fault_backups_readonly():
    try:
        os.chmod(str(BACKUPS), 0o555)
    except OSError as exc:
        return "権限を変えられませんでした: %s" % exc
    how = stop_service()
    return "backups フォルダの権限を 555（書き込めない）にしました／%s" % how


def fault_tmp_old():
    TMP_OLD.mkdir(parents=True, exist_ok=True)
    how = stop_service()
    return "空のフォルダ data/tmp_old を作りました／%s" % how


def fault_log_level():
    _backup_config()
    cfg = _cfg()
    cfg["log_level"] = "debug"
    _save_cfg(cfg)
    how = stop_service()
    return "config.json に \"log_level\": \"debug\" を書き込みました／%s" % how


def fault_cache_huge():
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / "huge_cache.bin"
    try:
        with open(str(p), "wb") as fh:
            fh.write(b"cache-data-" * (CACHE_SIZE // 11 + 1))
    except OSError as exc:
        return "キャッシュを作れませんでした: %s" % exc
    how = stop_service()
    return "data/cache/huge_cache.bin (%.1fMB) を作りました／%s" % (
        p.stat().st_size / 1024.0 / 1024.0, how)


def fault_todo_many():
    lines = ["%d. やること%02d\n" % (i, i) for i in range(1, 11)]
    _write(TODO_LIST, "".join(lines))
    how = stop_service()
    return "data/todo.list を10行にしました（上限3行）／%s" % how


def fault_ready_missing():
    try:
        if READY.exists():
            READY.unlink()
    except OSError as exc:
        return "data/ready を消せませんでした: %s" % exc
    how = stop_service()
    return "起動印 data/ready を消しました／%s" % how


def fault_archive_old():
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for i in (1, 2):
        _write(ARCHIVE / ("session_%d.old" % i),
               ("old session log %d\n" % i) * 60)
    how = stop_service()
    return "logs/archive に古い .old ファイルを2つ置きました／%s" % how


def fault_private_key_open():
    try:
        os.chmod(str(PRIVATE_KEY), 0o644)
    except OSError as exc:
        return "権限を変えられませんでした: %s" % exc
    how = stop_service()
    return "data/keys/private.key の権限を 644 にしました／%s" % how


# ---------------------------------------------------------------------------
# 応用編（31〜50）の事件（2つ以上の異常を順に直す）
# ---------------------------------------------------------------------------
def fault_31():
    a = fault_rogue_worker()
    _write(MAINT_LOCK, "maintenance in progress\nstarted=manual\n")
    return "① %s ② run/maintenance.lock も置きました" % a


def fault_32():
    fault_broken_config()
    os.chmod(str(SECRET), 0o000)
    return "① config.json を壊しました ② dojo_secret.txt を 000 にしました"


def fault_33():
    fault_big_log()
    fault_tmp_files()
    return "① logs/bloated_debug.log 50MB ② logs/*.tmp 5個"


def fault_34():
    _backup_config()
    _write(MOTD_BAK, MOTD_TEXT)
    _write(MOTD, "??? broken welcome message ???\n")
    cfg = _cfg()
    cfg["banner_file"] = "data/banner_old.txt"
    _save_cfg(cfg)
    how = stop_service()
    return "① config.json の banner_file を data/banner_old.txt ② data/motd.txt の中身も壊しました／%s" % how


def fault_35():
    fault_bad_port()
    try:
        lines = APP_ENV.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = app_env_text(port_of(_cfg())).splitlines()
    out = []
    changed = False
    for line in lines:
        s = line.strip()
        if (not changed and s.startswith("DOJO_PORT") and "=" in line):
            out.append(line.replace("=", " ", 1))
            changed = True
        else:
            out.append(line)
    _write(APP_ENV, "\n".join(out) + "\n")
    return "① config.json の port を文字列 ② data/app.env の1行から「=」を削除"


def fault_36():
    fault_crlf()
    os.chmod(str(SECRET), 0o000)
    return "① dojo_secret.txt の改行コードを CRLF ② 権限を 000 にしました"


def fault_37():
    fault_worker_pid()
    _write(MAINT_LOCK, "maintenance in progress\nstarted=manual\n")
    return "① worker_guard (run/worker.pid) ② run/maintenance.lock も置きました"


def fault_38():
    fault_hidden_rename()
    fault_link_broken()
    return "① .htoken の名前ミス ② data/current のリンク切れ"


def fault_39():
    fault_public_key_moved()
    os.chmod(str(PRIVATE_KEY), 0o644)
    return "① public.key を logs へ ② private.key を 644 にしました"


def fault_40():
    fault_log_level()
    fault_allowlist_line()
    return "① log_level を debug ② allowlist から trusted=127.0.0.1 を削除"


def fault_41():
    _write(BOOT_RESULT, BOOT_NG)
    _write(STATE_NOTE, STATE_NOTE_NG)
    try:
        with open(str(APP_LOG), "a", encoding="utf-8") as fh:
            fh.write("INFO boot check start\n")
            fh.write("ERROR data/state_note.txt の最終行が status=NG です\n")
            fh.write("INFO retry boot check\n")
            fh.write("ERROR data/state_note.txt の最終行が status=NG です\n")
    except OSError:
        pass
    how = stop_service()
    return "① data/boot_result.txt を result=NG ② state_note.txt を status=NG にして logs/app.log に ERROR を追記／%s" % how


def fault_42():
    INBOX.mkdir(parents=True, exist_ok=True)
    if not (INBOX / ".keep").exists():
        _write(INBOX / ".keep", "")
    for i in range(1, 9):
        _write(INBOX / ("upload_%02d.tmp" % i), "tmp %d\n" % i)
    how = stop_service()
    return "data/inbox に *.tmp を8個作りました（.keep は残してあります）／%s" % how


def fault_43():
    lvl = CACHE / "level1"
    lvl.mkdir(parents=True, exist_ok=True)
    with open(str(lvl / "big_cache.bin"), "wb") as fh:
        fh.write(b"deep-cache-" * (CACHE_SIZE // 11 + 1))
    _write(CACHE / "small.dat", "small cache\n" * 20)
    lvl2 = CACHE / "level2"
    lvl2.mkdir(parents=True, exist_ok=True)
    _write(lvl2 / "note.txt", "small note\n")
    how = stop_service()
    return "data/cache/level1/big_cache.bin (%.1fMB) を奥のフォルダに作りました／%s" % (
        (lvl / "big_cache.bin").stat().st_size / 1024.0 / 1024.0, how)


def fault_44():
    port = port_of(_cfg())
    wrong = 8080 if port != 8080 else 8081
    text = app_env_text(port).replace("DOJO_PORT=%d" % port,
                                      "DOJO_PORT=%d" % wrong)
    _write(APP_ENV, text)
    _write(QUEUE, "")
    how = stop_service()
    return "① data/app.env の DOJO_PORT を %d にして食い違わせました ② data/queue.txt を空にしました／%s" % (wrong, how)


def fault_45():
    fault_tools_noexec()
    os.chmod(str(BACKUPS), 0o555)
    return "① tools/cleanup.py を 644 ② backups フォルダを 555 にしました"


def fault_46():
    _write(STATE_NOTE, STATE_NOTE_NG)
    fault_todo_many()
    return "① state_note.txt を status=NG ② todo.list を10行にしました"


def fault_47():
    fault_archive_old()
    fault_cache_huge()
    return "① logs/archive に .old 2個 ② data/cache/huge_cache.bin 2.2MB"


def fault_48():
    fault_crlf()
    fault_hidden_rename()
    return "① dojo_secret.txt を CRLF ② .htoken の名前ミス"


def fault_49():
    fault_log_level()
    fault_rogue_worker()
    _write(MAINT_LOCK, "maintenance in progress\nstarted=manual\n")
    return "① log_level を debug ② rogue_worker ③ run/maintenance.lock"


def fault_50():
    fault_tmp_files()
    os.chmod(str(SECRET), 0o000)
    fault_hidden_rename()
    _write(MAINT_LOCK, "maintenance in progress\nstarted=manual\n")
    return "① logs/*.tmp 5個 ② dojo_secret.txt 000 ③ .htoken 名前ミス ④ run/maintenance.lock"


FAULTS = {
    1: fault_service_stopped,
    2: fault_broken_config,
    3: fault_big_log,
    4: fault_secret_permission,
    5: fault_rogue_worker,
    6: fault_bad_port,
    7: fault_logs_missing,
    8: fault_env_noeq,
    9: fault_tmp_files,
    10: fault_worker_pid,
    11: fault_maintenance_lock,
    12: fault_secret_hidden,
    13: fault_config_missing,
    14: fault_crlf,
    15: fault_public_key_moved,
    16: fault_link_broken,
    17: fault_motd_corrupt,
    18: fault_allowlist_line,
    19: fault_state_ng,
    20: fault_queue_empty,
    21: fault_hidden_rename,
    22: fault_tools_noexec,
    23: fault_backups_readonly,
    24: fault_tmp_old,
    25: fault_log_level,
    26: fault_cache_huge,
    27: fault_todo_many,
    28: fault_ready_missing,
    29: fault_archive_old,
    30: fault_private_key_open,
    31: fault_31,
    32: fault_32,
    33: fault_33,
    34: fault_34,
    35: fault_35,
    36: fault_36,
    37: fault_37,
    38: fault_38,
    39: fault_39,
    40: fault_40,
    41: fault_41,
    42: fault_42,
    43: fault_43,
    44: fault_44,
    45: fault_45,
    46: fault_46,
    47: fault_47,
    48: fault_48,
    49: fault_49,
    50: fault_50,
}


def banner(m, detail):
    cat = "応用編" if m.get("category") == "advanced" else "基礎編"
    lines = [
        "",
        "=" * 54,
        " 🚨 事件発生！  [%s] Mission %d：%s %s"
        % (cat, m["id"], m["emoji"], m["name"]),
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
            print("ミッション番号は 1〜%d で指定してください。" % len(MISSIONS))
            return 2
    if mid is None:
        mid = (int(st.get("last_mission") or 0) % len(MISSIONS)) + 1

    m = mission_by_id(mid)
    ensure_baseline()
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
        cat = (("応用編" if m.get("category") == "advanced" else "基礎編")
               if m else "")
        print(" ミッション: ⚠️ [%s] Mission %s「%s」進行中（%s〜）"
              % (cat, active, m["name"] if m else "", st.get("active_started_at")))
    else:
        print(" ミッション: なし（次の事件を出せます）")
    print(" クリア数: %s / %d" % (st.get("cleared_count", 0), len(MISSIONS)))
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
    wpid = worker_pid_alive()
    if wpid:
        print(" ⚠️ worker_guard: PID %s (run/worker.pid)" % wpid)
    if MAINT_LOCK.exists():
        print(" ⚠️ メンテナンスロックあり: %s" % MAINT_LOCK)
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
    cat = "応用編" if m.get("category") == "advanced" else "基礎編"
    print("=" * 54)
    print(" [%s] Mission %s：%s %s" % (cat, active, m["emoji"], m["name"]))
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
    print("── ミッション一覧（全%d問：基礎編1〜30 ＋ 応用編31〜50）──"
          % len(MISSIONS))
    for cat, label in (("basic", "【基礎編】"), ("advanced", "【応用編】")):
        print(label)
        for m in MISSIONS:
            if m.get("category", "basic") == cat:
                print(" Mission %d  %s %s" % (m["id"], m["emoji"], m["name"]))
    print("")
    print(" 次の事件: python3 ~/infra-dojo/dojo.py next")
    print(" 番号を指定: python3 ~/infra-dojo/dojo.py next 31")
    return 0


def cmd_reset(args):
    st = load_state()
    notes = repair_all()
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
