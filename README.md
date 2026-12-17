# 🛠️ インフラ特訓道場 (infra-dojo)

ラズパイの中に作る「特訓専用アプリ」です。わざと小さな障害（事件）を起こして、
SSHでログを読み、原因を突き止め、コマンドで直す練習をします。
Python 標準ライブラリだけで動き、ポート 8099 の Web モニターが付いています。

## 5つのミッション

| # | 事件 | 学べること |
|---|------|------------|
| 1 | サービスが停止した | `systemctl status` / `start` |
| 2 | 設定ファイルがこわれた | `journalctl` でログを読む → `nano` で直す → `json.tool` |
| 3 | ログが増えすぎて容量オーバー | `du` / `ls -lh` で犯人さがし → `rm` |
| 4 | 秘密ファイルの権限エラー | `ls -l` でパーミッションを読む → `chmod` |
| 5 | 邪魔な裏プロセス | `ps aux` / `grep` → `kill PID` |

`dojo.py next` を実行するたびに 1 → 2 → 3 → 4 → 5 → 1 … と進みます（番号指定も可）。
事件は `~/infra-dojo` の中だけで完結し、ほかのサービスやOSの設定には触りません。

## インストール（ラズパイで）

```bash
git clone https://github.com/ocw2026/infra-dojo.git ~/infra-dojo
sudo python3 ~/infra-dojo/setup.py
```

画面: `http://<ラズパイのIP>:8099/`
くわしい手順は [install.txt](install.txt)、コマンド集と解説は [manual.txt](manual.txt) を見てください。

## 使い方

```bash
python3 ~/infra-dojo/dojo.py next     # 次の事件を起こす
python3 ~/infra-dojo/dojo.py hint     # ヒントを見る（ネタバレ注意）
python3 ~/infra-dojo/dojo.py status   # いまの状態
python3 ~/infra-dojo/dojo.py reset    # 事件を取り消して片付ける
python3 ~/infra-dojo/selftest.py      # 自動テスト（本番には触らず /tmp で動く）
```

## ファイル構成

| ファイル | 役割 |
|----------|------|
| `server.py` | 道場の Web サーバー（ポート 8099） |
| `dojo.py` | 事件を起こす指令室 |
| `missions.py` | ミッションの定義と共通部品 |
| `rogue_worker.py` | ミッション5の「裏プロセス」（sleep するだけ） |
| `setup.py` | systemd 登録（`sudo` で1回だけ） |
| `selftest.py` | 自動テスト |
| `config.json` | 設定（`host` / `port` / `max_logs_mb`） |
| `install.txt` / `manual.txt` | インストール手順 / マニュアル |

実行時に `state.json`、`logs/`、`run/`、`data/` が作られます（`.gitignore` 済み）。

## 取り外し

```bash
sudo python3 ~/infra-dojo/setup.py --uninstall
rm -rf ~/infra-dojo
```
