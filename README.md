# Online Study Room / Onsta

受験生向けの学習記録アプリ **Onsta（オンスタ）** と、その中核になる集中度推定モデル **LoC（Level of Concentration）** のリポジトリです。

Onsta では、勉強中の手元をカメラで写すと、AI がその映像から集中度を **0〜100** で推定してリアルタイムに表示します。記録はタイムラインでフォロー中の人と共有でき、計測中の人は「いま勉強中」に LoC の推移とともに並びます。

現在の版は **ver1.3**（2026-11）です。

## 目次

- [全体の構成](#全体の構成)
- [リポジトリ構成](#リポジトリ構成)
- [主な機能](#主な機能)
- [起動方法](#起動方法)
- [本番環境](#本番環境)
- [テスト](#テスト)
- [現在の状況](#現在の状況)
- [更新履歴](#更新履歴)

## 全体の構成

```mermaid
flowchart LR
    B["ブラウザ\n(web/static/ のフロント)"]
    A["アプリサーバー\nweb/main.py + web/System/\n:8000"]
    DB[("SQLite\nweb/System/data/onsta.db")]
    G["Google\n(OpenID Connect)"]
    L["推論サーバー\nLoC/server.py\n:8765 (GPU)"]
    R[("録画\nLoC/recordings/")]

    B -- "HTTP: 画面・API" --> A
    B -- "WebSocket /loc\nカメラ画像 約5fps" --> A
    A -- "/loc を中継\n(--loc-upstream)" --> L
    L -- "LoC 0〜100" --> A
    A --- DB
    A -- "ログイン" --> G
    L --- R
```

| 部分 | 場所 | 役割 |
|---|---|---|
| フロントエンド | `web/static/` | HTML / CSS / Vanilla JS のハッシュ SPA（ビルドなし）。カメラ映像を推論サーバーへ送り、LoC を重ねて表示する。詳細は [web/static/README.md](web/static/README.md) |
| アプリサーバー | `web/main.py`, `web/System/` | フロントの配信と JSON API。Google ログイン（招待制）とデモ用アカウント、教材・学習記録・フォロー・通知・メッセージ・いいね・返信・「いま勉強中」・招待申請。**Python 標準ライブラリだけ**で動き、データは SQLite に保存する。`/loc` の WebSocket を推論サーバーへ中継するので、公開するのは 8000 番だけでよい |
| LoC モデル | `LoC/` | ConvNeXt-Tiny + MediaPipe Hands + LSTM の集中度回帰モデル、VLM（qwen3.5）による学習データの自動ラベリング、学習・評価、推論サーバー。詳細は [LoC/README.md](LoC/README.md) |

推論サーバーが動いていなくても、アプリは「推論サーバーに接続できませんでした」と表示して、LoC なしで学習時間だけを計ります。

## リポジトリ構成

`web/`（アプリ）と `LoC/`（推論）は互いのコードを import せず、`/loc` の WebSocket だけでつながります。

```
Online_Study_Room/
├── web/                    # Web アプリ（画面・API。標準ライブラリだけで動く）
│   ├── main.py             # 起動スクリプト（http://localhost:8000/）
│   ├── System/             # アプリサーバー本体
│   │   ├── server.py           # HTTP サーバー・API のルーティング・/loc の中継
│   │   ├── auth.py             # アカウントとセッション（Cookie。DB には SHA-256 のみ保存）
│   │   ├── google_oauth.py     # Google ログイン（認可コードフロー + PKCE）
│   │   ├── invites.py          # 招待申請（本人の申請・紹介）
│   │   ├── admin.py            # 招待・管理者を操作する CLI（python -m System.admin）
│   │   ├── materials.py        # 教材とカテゴリ（画像は BLOB）
│   │   ├── books.py            # バーコード（ISBN）から書名・表紙を検索（openBD → Google Books）
│   │   ├── records.py          # 学習記録（LoC計測・ストップウォッチ・手動入力）
│   │   ├── posts.py            # いいね・返信
│   │   ├── social.py           # フォロー・通知・メッセージ
│   │   ├── live.py             # 「いま勉強中」とプレビューの共有
│   │   ├── announcements.py    # 版（APP_VERSION）と更新のお知らせ
│   │   ├── db.py               # SQLite の接続
│   │   ├── tests/              # pytest
│   │   └── data/               # (git 管理外) onsta.db
│   └── static/             # フロントエンド（index.html, css/, js/, js/pages/）
├── LoC/                    # 集中度推定モデルと推論サーバー（構成は LoC/README.md）
├── docs/images/            # 図
└── main.py                 # web/main.py を呼ぶだけの入口（本番の systemd が使う）
```

## 主な機能

画面ごとの詳細は [web/static/README.md の画面一覧](web/static/README.md#画面一覧) を参照してください。

- **LoC計測**: 教材を選んでカメラを向けると、継続時間・現在の LoC・推移の折れ線をプレビューに重ねて表示します。最初の LoC が出るまで約60秒。前面・背面（超広角も）のカメラを選べます。カメラは**机の真上〜斜め上から手元を写す**向きにします（学習データと同じ画角）。
- **ほかの記録の仕方**: ストップウォッチと手動入力（日時を選べる）。
- **教材**: バーコード読み取り（または13桁の手入力）で書名・表紙を検索して追加、独自教材も作れる。ほかの人の教材を自分の教材に登録できる。
- **タイムライン**: 自分とフォロー中の人の学習記録（平均 LoC とスパークライン）、いいね・返信。「いま勉強中」には計測中の人の LoC と直近5分の推移、相互フォローの人が共有したプレビューの静止画。
- **レポート**: 週間の積み上げ棒、教材別の円、日別の平均 LoC。
- **つながり**: フォロー（承認なし）、通知、相互フォロー同士の1対1メッセージ、ユーザー検索。
- **アカウント**: Google ログイン・新規登録は招待制（審査・発表用に、ID とパスワードで入るデモ用アカウントも作れる）。登録済みユーザーの紹介や本人の申請を、管理者が Web（`#/admin`）で承認できる。

## 起動方法

手順の詳細（Google Cloud での OAuth クライアントの作り方、招待、ngrok でのスマホからの利用）は [web/static/README.md](web/static/README.md#起動方法windows--powershell) にあります。ここでは最小限だけ書きます。

### 1. アプリサーバー

```powershell
cd web
$env:GOOGLE_CLIENT_ID = "xxxx.apps.googleusercontent.com"
$env:GOOGLE_CLIENT_SECRET = "GOCSPX-xxxx"

python -m System.admin invite you@gmail.com   # 自分を招待する
python main.py                                # → http://localhost:8000/ を開いて Google でログイン
python -m System.admin list                   # 自分のユーザー ID を確認して
python -m System.admin grant-admin 1          # 管理者にする（Web で招待申請を承認できる）
```

- Google Cloud の「承認済みのリダイレクト URI」に `http://localhost:8000/api/auth/google/callback` を登録しておきます。
- 主なオプション: `--public-url https://...`（公開 URL。https なら Cookie に Secure が付く。環境変数 `ONSTA_PUBLIC_URL` でも可）、`--loc-upstream host:port`（推論サーバーの場所。既定 `localhost:8765`）、`--google-books-key`（バーコード検索で Google Books も使う）、`--db`。
- 新しい版で初めて起動すると、全ユーザーに更新のお知らせが届きます。

### 2. 推論サーバー（LoC を出す場合）

```powershell
# 別のターミナルで、リポジトリ直下から
cd LoC
pip install -r requirements.txt      # torch / transformers / mediapipe / websockets など（Python 3.11 系）
cd ..
LoC\.venv\Scripts\python.exe LoC\server.py
```

- 学習済みの重み `LoC/checkpoints/loc_model.pt` が必要です（git 管理外）。凍結 ConvNeXt の重みを使うときは、在席判定器 `LoC/checkpoints/presence.pt` も必要です（ファインチューニングした重みには同梱）。作り方は [LoC/README.md](LoC/README.md#使い方)。
- GPU があれば自動で使います。複数の端末を同時に計測できます。
- 計測中の映像と推定値は `LoC/recordings/` に保存され、学習データに追加できます。

### スマホ・タブレットから

カメラは HTTPS でないと使えないので、8000 番を HTTPS で公開します（ngrok の固定ドメインなど）。公開 URL を `main.py --public-url` に渡し、Google Cloud のリダイレクト URI にも登録してください。LoC は `wss://<公開URL>/loc` からアプリサーバー経由で推論サーバーに届くので、推論サーバー自体は公開しません。

## 本番環境

本番は2台に分かれ、どちらも systemd のサービスとして常駐しています（手で起動しない）。

- **アプリサーバー**: クラウドの Linux サーバーで直下の `main.py`（`web/main.py` を呼ぶだけの入口）を動かし、前段の Caddy が HTTPS を終端して `127.0.0.1:8000` へリバースプロキシします。Google のクライアント情報と公開 URL は環境ファイルで渡します。デプロイは `git pull` → サービスの再起動。
- **推論サーバー**: GPU のある PC（WSL）で `LoC/server.py` を動かします。アプリサーバーとは VPN（Tailscale）でつなぎ、`main.py --loc-upstream <推論サーバーのホスト>:8765` で中継先を指定します。
- 重み（`.pt`）は git 管理外なので、新しい重みは推論サーバーの `LoC/checkpoints/` に直接置き換えてからサービスを再起動します。

## テスト

```bash
(cd web && python -m pytest System)   # アプリサーバー
(cd LoC && pytest tests)              # LoC（LoC/ では tests を指定する）
```

アプリサーバーのテストは、認証・Google ログイン・招待・教材・記録・いいね/返信・フォロー/通知/メッセージ・「いま勉強中」・`/loc` の中継・ver1.2 / 1.3 の機能を、実際に HTTP サーバーを立てて検証します。LoC のテストの内訳は [LoC/README.md](LoC/README.md#テスト) を参照してください。

## 現在の状況

2026-12-19 時点。

- **アプリ**: ver1.3 を本番で運用中。記事・目標の画面はまだモック（`web/static/data/mock.json`）です。
- **LoC の精度**: 本番は、ConvNeXt の後半ステージまでファインチューニングした重みです（11/28 に投入）。test 14本で MAE **13.25**（学習ラベルの平均を出すだけの baseline は 18.65）、5段階の正解率 0.516。投入前の凍結 ConvNeXt（ver1.3 公開時）は MAE 13.46 でした。人がいないことの検出率は、以前の 0.885 から 0.683 に下がっています。
- **アブレーション**（各条件10シード）: test MAE はフル構成で 14.27。ConvNeXt の画像特徴を外すと +2.0、手の特徴を外すと +1.1、過去のフレームを使わないと +1.1 悪化し、ConvNeXt をファインチューニングすると −0.8 改善しました。ただし test は14本だけで、動画の選び方によるばらつきまで含めると、フル構成との差がはっきりしているのはファインチューニングだけです。
- **次の候補**: ConvNeXt を ViT（DeiT-Small）に置き換えてファインチューニングすると MAE 12.80 で、平均では最良でした。ConvNeXt のファインチューニングとの差ははっきりせず、推論サーバーも ViT に対応していないので、本番には入れていません。
- **学習データ**: train 46本・test 14本。学習データの動画の向きを正立にそろえ直しました（11/21）。
- 詳しい精度・データ・既知の課題は [LoC/README.md の「現在の状況と既知の課題」](LoC/README.md#現在の状況と既知の課題) にあります。

## 更新履歴

| 版 | 主な内容 |
|---|---|
| 1.3 | サーバー録画を加えて LoC を学習し直し（下を向いて書いているときに低く出にくくなった）、iPhone・iPad でプレビューが黒いままになる不具合の修正、計測中のプレビューを相互フォローの人に共有 |
| 1.2 | ストップウォッチと手動入力、ほかの人の教材の登録、プロフィール画像の範囲選択、LoC の色分けの変更、推論サーバーにつながらないときの表示（モックの LoC を廃止） |
| 1.1 | プロフィール画像、返信、いいねの通知、投稿の削除、「？」ページでの LoC の説明 |
| 1.0 | 公開（Google ログイン・招待制、教材、LoC計測、タイムライン、フォロー・通知・メッセージ） |

アプリ内の更新情報は `web/static/js/version.js`、サーバー側の版は `web/System/announcements.py` の `APP_VERSION` にあり、版を上げるときは両方を変えます。
