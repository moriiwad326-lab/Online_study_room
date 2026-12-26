# Onsta フロントエンド

受験生向け学習記録アプリ **Onsta（オンスタ）** の Web フロントエンドです。

Onsta の特徴は、勉強中の手の動きをカメラでとらえて
**LoC（Level of Concentration：集中度、0〜100）** を推定し、リアルタイムに表示すること。
Web アプリ（`web/`）の一部で、LoC を推定するモデルは別（`../../LoC/`）で動かします。
`../../LoC/server.py` を起動すると学習済みモデルの LoC が表示されます。起動していなければ「推論サーバーに接続できませんでした」と表示し、LoC なしで学習時間だけを計ります（モックの LoC は ver1.2 で廃止）。

- HTML / CSS / Vanilla JavaScript のみ（React などのフレームワーク・ビルドツールなし）
- グラフ描画のみ [Chart.js](https://www.chartjs.org/) を CDN から読み込み
- バーコード読み取りに、ブラウザに BarcodeDetector が無いとき（Windows の Chrome など）だけ
  [ZXing](https://github.com/zxing-js/browser) を CDN から読み込む（読み取りを始めたときに初めて読み込む）
- ハッシュベースの SPA（`#/timeline` など）
- ログインは Google アカウントで、新規登録は招待制（`../main.py`・`../System/` の API）。審査・発表用に、ID とパスワードで入るデモ用アカウントも作れる。ユーザーは SQLite に保存
- 学習記録・いいね・返信・フォロー・通知・メッセージ・招待申請もアプリサーバー（SQLite）に保存
- 記事・目標などはモック JSON

---

## 起動方法（Windows / PowerShell）

カメラ（`getUserMedia`）はセキュアなオリジンでしか使えないため、
**ファイルを直接開くのではなく `localhost` で動かしてください。**

### はじめに：Google ログインの設定（最初の1回）

普段のログインは Google アカウントで行います（例外は[デモ用アカウント](#デモ用アカウント審査発表用)だけ）。先に Google Cloud で OAuth クライアントを作ります。

1. [Google Cloud Console](https://console.cloud.google.com/) でプロジェクトを作り、OAuth 同意画面を設定する。
   スコープは `openid` と `.../auth/userinfo.email` だけで足ります
2. 「認証情報」→「OAuth クライアント ID を作成」→ 種類は **ウェブ アプリケーション**
3. 「承認済みのリダイレクト URI」に次を追加する（`main.py` も起動時に表示します）

   ```
   http://localhost:8000/api/auth/google/callback
   ```

4. 表示されたクライアント ID とシークレットを環境変数に入れる（シークレットはコミットしない）

   ```powershell
   $env:GOOGLE_CLIENT_ID = "xxxx.apps.googleusercontent.com"
   $env:GOOGLE_CLIENT_SECRET = "GOCSPX-xxxx"
   ```

> 同意画面の公開ステータスが「テスト」の間は、Google Cloud 側のテストユーザーに追加した人だけがログインできます。
> Onsta の招待とは別なので、「テスト」のまま使うなら両方に追加してください。

### 招待（新規登録を許す人を決める）

新規登録は招待制です。招待されたメールアドレスの Google アカウントだけが、はじめてのログインで登録されます。
招待の作り方は2つです。

1. サーバー上のコマンドで直接招待する
2. **招待申請**を管理者が Web の「管理」画面（`#/admin`）で承認する。申請は次の2通り
   - 本人の申請：招待されていない Google アカウントでログインしようとすると、ログイン画面に申請フォームが出る
     （申請するメールアドレスは Google が確認したもの。入力はさせない）
   - 紹介：登録済みのユーザーが「もっと見る」→「友だちを招待」から友だちのメールアドレスを申請する

承認してもメールは送られません。申請した人（紹介なら紹介した人に通知が届きます）に伝えてください。

`python -m System.admin` は `web/` で実行します。

```powershell
python -m System.admin invite someone@gmail.com   # 招待する（1回使うと消える）
python -m System.admin uninvite someone@gmail.com # 未使用の招待を取り消す
python -m System.admin list                       # 招待とユーザーの一覧
python -m System.admin grant-admin 1              # ユーザー 1 を管理者にする（Web で招待申請を承認できる）
python -m System.admin revoke-admin 1             # 管理者から外す
```

管理者を決められるのはこのコマンドだけです（Web からは変えられません）。最初に自分を `grant-admin` してください。

メールアドレスは Google アカウントのものと完全に一致させてください（大文字・小文字は区別しません。
Gmail のドットの有無は別のアドレスとして扱います）。一度登録した人は、招待が消えたあとも
Google アカウントの ID（sub）で本人確認してログインできます。

### デモ用アカウント（審査・発表用）

Google アカウントを招待できない人に見せるための共有アカウントです。ID とパスワードを知っていれば誰でも入れ、
普通のユーザーと同じことができます（管理者にはなりません）。ログイン画面の「デモ用アカウントでログイン」から入ります。

```powershell
python -m System.admin create-demo onsta-demo           # 作る。パスワードはこのときだけ表示される
python -m System.admin reset-demo-password onsta-demo   # パスワードを作り直す（ログイン中の人はログアウト）
python -m System.admin disable-demo onsta-demo          # ID/パスワードで入れなくする（データは残る）
```

### パスワード認証だった頃のアカウント

以前のログインID＋パスワードによる登録・ログインは廃止しました（いまパスワードで入れるのはデモ用アカウントだけです）。古い DB は次の起動時（`main.py` か `System.admin` の実行時）に
自動で移行され、**パスワードハッシュと全セッションが削除されます**（元に戻せません）。教材・プロフィールは
ユーザー ID とともに残りますが、Google アカウントと結び付けるまでログインできません。

```powershell
python -m System.admin list                                # 旧アカウントの ID を確認する
python -m System.admin invite someone@gmail.com --user 2   # ID 2 の旧アカウントに結び付ける
```

指定したメールアドレスの人が次にログインすると、そのアカウントに入れます。ログインIDはメール確認をしていなかったので、
ログインIDとメールアドレスが同じ文字列でも自動では結び付けません（他人のアドレスをIDにして作られたアカウントに
本人が入ってしまうのを防ぐため）。**結び付ける相手が本人であることは管理者が確かめてください。**

### 起動

**アプリサーバー**（フロントの配信＋ログイン API）を起動します。ログインに必要なので必ず起動してください。

```powershell
cd C:\Users\morii\develop\Online_Study_Room\web
python main.py
```

ブラウザで <http://localhost:8000/> を開き、「Google でログイン」を押します。
ユーザー情報は `web/System/data/onsta.db`（git 管理外）に保存されます。

**学習済みモデルで LoC も出す場合**は、もう1つのターミナルで推論サーバーを起動します。

```powershell
cd C:\Users\morii\develop\Online_Study_Room
LoC\.venv\Scripts\python.exe LoC\server.py
```

「記録する」→（最初は「教材を追加」）→ 教材 → 「LoC計測を開始」。最初の LoC が出るまで約60秒かかります（その間は「準備中 n/12」と表示）。
カメラは学習データと同じく**机の真上〜斜め上から手元を写す**向きにしてください。
推論サーバーを起動していなければ、接続できなかった旨を表示し、LoC なしで学習時間だけを計り続けます（「再接続」でつなぎ直せます）。

> `index.html` をダブルクリックで開いたり、`python -m http.server` で配信したりすると
> ログイン API が無いため、ログイン画面に「ログイン用のサーバーに接続できません」と表示されます。
> 必ず `python main.py` 越しに開いてください。

停止するときは `Ctrl + C` です。

### スマホ・タブレットから使う（ngrok）

カメラは HTTPS でないと使えないので、[ngrok](https://ngrok.com/) で 8000 番を HTTPS 公開します
（初回だけ `ngrok config add-authtoken <トークン>` が必要）。

Google ログインの戻り先は事前登録が必要なので、URL が変わらない ngrok の固定ドメインを使い、
Google Cloud の「承認済みのリダイレクト URI」に `https://xxxx.ngrok-free.dev/api/auth/google/callback` も追加します。

```powershell
# すべてリポジトリ直下で実行する
# ターミナル1：アプリサーバー（https の公開 URL を渡すと Cookie に Secure も付く）
.\.venv\Scripts\python.exe web\main.py --public-url https://xxxx.ngrok-free.dev

# ターミナル2：推論サーバー（LoC を出す場合）
.\.venv\Scripts\python.exe LoC\server.py

# ターミナル3：公開
ngrok http 8000 --url xxxx.ngrok-free.dev
```

`https://xxxx.ngrok-free.dev` を端末のブラウザで開きます
（無料プランでは最初に ngrok の確認画面が出るので「Visit Site」を押す）。
`--public-url` と違う URL で開いたときは、ログインの開始時に公開 URL へ移動します。

- 公開するのは 8000 番だけです。LoC は `wss://<そのURL>/loc` に接続し、`main.py` が推論サーバー（`localhost:8765`）へ中継します。
  中継はログイン中かつ同じオリジンのページからの接続だけ通します
- ngrok の URL はインターネットから誰でも開けます。使わないときは ngrok を止めてください
- 推論サーバーは複数の端末を同時に計測できます（台数が増えると推定の返りが遅くなることがあります）

---

## 画面一覧

| ルート | 画面 | 内容 |
| --- | --- | --- |
| `#/login` | ログイン | 「Google でログイン」と、折りたたみの「デモ用アカウントでログイン」。招待されたアカウントは初回ログインで登録される。未ログインで他の画面を開くとここへ移動 |
| `#/setup` | マイページの設定 | 初回ログイン時（プロフィール未保存）だけ表示。ニックネームのみ必須、他は任意 |
| `#/timeline` | タイムライン | 「いま勉強中」（自分とフォロー中の人のうち LoC 計測中の人：今の LoC・直近5分の推移・教材・継続時間。5秒ごとに更新。相互フォローの人がプレビューを共有していれば、その静止画。押すと拡大）と、自分とフォロー中の人の学習記録（平均LoC＋スパークライン）。タブ：フォロー／目標（目標はモック） |
| `#/record` | LoC計測 | カテゴリごとの自分の教材一覧（最初は空で追加の案内）、教材を追加、右下に「記録の入力」ボタン。ストップウォッチが動いていれば一番上にその入口 |
| `#/record/add` | 教材を追加 | バーコード（カメラ読み取り／13桁の手入力 → 書名・表紙を検索）か、独自教材（教材名・画像・カテゴリ）で追加 |
| `#/input/<教材ID>?tab=manual\|stopwatch` | 記録の入力 | 全画面。手動入力（教材・日時〔現時刻〕・学習時間・メモ → 右上の「記録」）とストップウォッチ（スタート／一時停止／再開・リセット → 右上の「完了」で計った時間を手動入力へ）。ストップウォッチは localStorage に持つので画面を移っても計り続ける |
| `#/record/<教材ID>` | LoC計測 | カメラプレビューの上に継続時間・現在のLoC・リアルタイム折れ線（区間ごとにLoCの色）を重ねて表示、一時停止／再開／終了、プレビューの共有（相互フォローの人へ静止画）、教材の削除。LoCが0のまま1分（または15未満のまま5分）続くと継続時間を0に戻して止め、30より上に戻ると0から数え直す |
| `#/posts/<記録ID>` | 投稿 | 学習記録1件の詳細と返信欄。返信は木の形で並び、返信への返信もできる。`?reply=<返信ID>` 付き（通知から）ならその返信まで移動する |
| `#/report` | レポート | サマリー、週間の積み上げ棒、教材別の円、日別の平均LoC。タブ：記録／自分 |
| `#/search` | さがす | 検索バー（ニックネームでユーザー検索＋フォロー、自分の教材、記事）、記事一覧 |
| `#/profile` | プロフィール | 登録教材数、フォロー数、登録した教材（押すと LoC計測。教材を追加）、基本情報、自己紹介、タグ、友だちを招待（申請と結果）、保存データの初期化、ログアウト |
| `#/users/<ID>` | ユーザー | 公開プロフィール、フォロー／解除、相互フォローならメッセージへ。タブ：記録／教材（押すと自分の教材に登録）／フォロワー／フォロー中 |
| `#/notifications` | 通知 | フォローされた／いいね・返信が付いた／招待申請が届いた（管理者）／紹介した申請の結果／Onsta の更新のお知らせ。開くと既読になる |
| `#/messages` | メッセージ | やりとりのある相手（最新メッセージ・未読数）と、メッセージを送れる相互フォローの相手 |
| `#/messages/<ID>` | メッセージ | 1対1のやりとり。5秒ごとに新着を取得。相互フォローの相手にだけ送れる |
| `#/admin` | 管理 | 管理者だけ。招待申請の承認・却下。タブ：承認待ち／すべての申請 |
| `#/help?tab=loc\|updates` | LoC とは？ | LoC の説明と AI の仕組み。タブ：LoC のしくみ／更新情報（`js/version.js` の内容） |
| `#/profile/edit` | プロフィール編集 | 初回設定と同じフォームで、あとから変更する |

スマホ幅（〜400px）では、左サイドバーが画面下部のタブバーに切り替わります。
ヘッダーの通知・メッセージのバッジは未読数で、ページを移るたびと30秒ごとに更新します。

---

## ファイル構成

```
static/
  index.html              アプリのシェル（サイドバー・ヘッダー・ページ領域）
  css/
    base.css              CSS変数（配色）、リセット、共通ユーティリティ
    layout.css            サイドバー・ヘッダー・中央カラム・レスポンシブ
    components.css        カード、ボタン、ゲージ、フォームなど部品
  js/
    app.js                ハッシュルーティングと共通レイアウトの描画
    api.js                アプリサーバー（ログイン・教材 API）を呼ぶクライアント
    store.js              mock.json の読み込み、ログイン状態、自分の教材、localStorage、レポート用の集計
    barcode.js            カメラで書籍のバーコードを読む（BarcodeDetector / ZXing）
    locClient.js          LoC 取得クライアント（WebSocket）
    cropper.js            画像を正方形に切り抜くモーダル（プロフィール画像）
    charts.js             Chart.js のラッパー＋自前のゲージ・スパークライン
    version.js            Onsta の版と更新内容（サーバー側の `APP_VERSION` と揃える）
    utils.js              DOM・時刻整形・LoC の色分けなどの小道具
    icons.js              アイコン（すべてインラインSVGで自作）
    pages/
      timeline.js  record.js  input.js（記録の入力）  report.js  search.js  profile.js
      login.js  setup.js  profileForm.js（初回設定と編集で共用）
      materialAdd.js（教材の追加。record.js から呼ぶ）
      user.js  notifications.js  messages.js  admin.js
      post.js（投稿の詳細と返信）  help.js（LoC の説明と更新情報）
      people.js（ユーザーの1行とフォローボタン。さがす・ユーザー・メッセージで共用）
      materialSheet.js（ほかの人の教材の詳細と、自分の教材への登録）
  data/
    mock.json             モックデータ（他ユーザーの投稿とその教材・記事など）
  docs/reference/         デザインの参考資料を置く場所
  README.md
```

### データの持ち方

- `data/mock.json` … 記事・目標など「サーバーから来るはずのもの」
- アプリサーバー（`web/System/data/onsta.db`）… アカウント（Google の ID とメールアドレス、管理者フラグ）、招待、招待申請、
  ログインセッション、プロフィール、カテゴリと教材（画像も）、プロフィール画像、学習記録、いいね、返信、フォロー、通知、メッセージ
- `localStorage`（キー `onsta.v1.u<ユーザーID>`）… 以前の版の学習記録が残っていれば移行に使う。ストップウォッチの状態と、選んだカメラの向きも `localStorage` に持つ

学習記録は以前 `localStorage` に保存していました。ログインしたときに残っていればサーバーへ一度だけ移し、移せたら
`localStorage` からは消します（ブラウザ側の ID で重複を弾くので、何度送っても増えません）。
学習記録を消したいときはプロフィール画面の「保存データを初期化」を押してください（サーバー上の記録も消えます）。

公開範囲：

- 他の人に見せるプロフィールは、ニックネーム・アイコン色・自己紹介・タグ・学年・志望・目標だけ。
  メールアドレス・性別・生まれた年・都道府県は本人にしか見えない
- フォローは承認なしなので、学習記録（教材名・時間・メモ・LoC）はログインしている人なら誰でも見られる
- 教材（教材名・カテゴリ・ISBN）は誰でも見られ、自分の教材として登録できる。教材の画像は、本人とフォロー中の人にだけ見せる
  （登録したときに画像も写るのは、フォロー中の人の教材だけ）
- LoC を計測している間は、その様子（今の LoC・直近5分の LoC・教材名・継続時間）がフォロワーの「いま勉強中」に自動で出る。
  推論サーバーにつながっていないあいだは、LoC は見せない（「LoC計測なし」と出る）
- 計測中に「プレビューを共有」をオンにしたときだけ、カメラ映像の静止画（長いほうの辺が 320px の JPEG、約5秒ごと）が
  相互フォローの人と本人の「いま勉強中」に出る（ver1.3）。片方向のフォローでは見えない。計測を始めるたびにオフに戻り、
  一時停止中は送らない。静止画はアプリサーバーのメモリにだけ置き、共有をやめた・計測を終えた・30秒届かなくなったら捨てる

---

## アプリ API の仕様

実装は `../System/server.py`（HTTP）、`../System/auth.py`（アカウント・招待）、
`../System/google_oauth.py`（Google ログイン）、`../System/admin.py`（招待の CLI）、`../System/materials.py`（教材）、
`../System/books.py`（書誌検索）。リダイレクトするものを除き、リクエスト・レスポンスとも JSON です。

### ログイン

| メソッド | パス | 内容 |
| --- | --- | --- |
| `GET` | `/api/auth/me` | ログイン中のユーザー。未ログインなら 401 |
| `GET` | `/api/auth/google/start` | Google の同意画面へリダイレクトする |
| `GET` | `/api/auth/google/callback` | Google からの戻り先。成功すると `/` へ、失敗すると `/#/login?error=<コード>` へリダイレクトする |
| `POST` | `/api/auth/demo-login` | `{loginId, password}` デモ用アカウントでログインする |
| `POST` | `/api/auth/logout` | ログアウト（Google 自体からはログアウトしない） |
| `PUT` | `/api/me/profile` | `{profile}` を保存（初回設定・編集とも）。保存すると `profileCompleted` が true になる |
| `PUT` / `DELETE` | `/api/me/avatar` | `{image}`（data URL）でプロフィール画像を変える／やめる（色の丸に戻す） |

- ユーザーは `{ id, email, profileCompleted, isAdmin, profile }` の形で返る。`email` は本人にだけ見せる
- エラーは `{ "error": "画面に出せるメッセージ", "field": "nickname" など | null }`
- `error` のコード：`cancelled`（同意画面でキャンセル）／`expired`（期限切れ・別のブラウザからの戻り）／
  `unverified`（メール未確認の Google アカウント）／`not_invited`（招待なし）／`failed`（その他。詳細はサーバーのログ）
- `profile` の項目：`nickname`（必須・20文字）、`avatarColor`、`bio`、`tags`（10個まで）、`grade`、
  `targetSchool`、`examName`、`examDate`（`YYYY-MM-DD`）、`weeklyGoalMinutes`、`gender`、`birthYear`、`prefecture`

セキュリティまわり：

- 普通のユーザーのパスワードは持たない（デモ用アカウントだけは、scrypt でハッシュしたものを DB に持つ）。本人確認は Google に任せ、OpenID Connect の認可コードフロー（PKCE・state・nonce つき）を
  サーバー側で行う。要求するスコープは `openid email` だけで、アクセストークンは保存しない
- state は1回限り（10分で失効）で、ログインを始めたブラウザの Cookie とも照合する（他人のコードを踏ませる攻撃を防ぐ）
- ID トークンは iss・aud・exp・nonce・`email_verified` を検証する。署名の検証は、TLS 越しにトークンエンドポイントから
  直接受け取るので省略している（OpenID Connect Core 3.1.3.7）
- 本人の識別はメールアドレスではなく Google の `sub` で行う（メールアドレスは変わったり再利用されたりする）
- 招待は1回使うと消える。直接の招待と管理者の任命は CLI からだけ。Web では、管理者が招待申請を承認・却下できる
- セッションは `HttpOnly; SameSite=Lax` の Cookie（30日）。DB にはトークンの SHA-256 だけを保存。ログインのたびに作り直す
- 書き込み系は `Content-Type: application/json` 必須（他サイトのフォームから送らせない）
- 公開 URL が `https` なら Cookie に `Secure` を付ける（`--public-url` か環境変数 `ONSTA_PUBLIC_URL`）。
  `localhost` 以外の `http` では起動しない
- サーバーのログには URL のクエリを残さない（認可コードが入るため）
- クライアントシークレットは環境変数でだけ受け取る（コマンド履歴に残さない）

### 教材

| メソッド | パス | 内容 |
| --- | --- | --- |
| `GET` | `/api/materials` | 自分のカテゴリと教材 `{categories, materials}` |
| `POST` | `/api/categories` | `{name, color}` でカテゴリ（教科）を作る。同じ名前は1つだけ |
| `POST` | `/api/materials` | `{title, categoryId, isbn?, image?, coverUrl?}` で教材を追加 |
| `DELETE` | `/api/materials/<id>` | 教材を削除（学習記録は残り「削除した教材」と表示） |
| `POST` | `/api/materials/<id>/copy` | `{categoryId}` ほかの人の教材を自分の教材に登録（画像はフォロー中の人の教材だけ写る。同じ名前の教材があれば 409） |
| `GET` | `/api/materials/<id>/image` | 教材の画像（本人とフォロー中の人だけ取得できる） |
| `GET` | `/api/books/<ISBN>` | バーコードの番号から書名・著者・出版社・表紙URLを検索 |

- カテゴリはユーザーが自分で作る（既定の教科はなし）。教材の追加フォームの中から作れる
- `image` はアップロード画像の data URL。フロントで長辺600pxの JPEG に縮めてから送る（サーバーは2MBまで、JPEG/PNG/WebP/GIF のみ）
- `coverUrl` は書誌検索で見つけた表紙。サーバーがダウンロードして保存する（取りに行くのは openBD / Google Books の画像ホストだけ）
- ISBN は ISBN-13 / ISBN-10（ハイフン可）を受け付け、チェックディジットを検査する。日本の書籍の下段バーコード（192…）は弾く
- 書誌検索は openBD → Google Books の順。Google Books はキーなしだと制限（429）にかかりやすいので、
  使うときは `python main.py --google-books-key <キー>` か環境変数 `GOOGLE_BOOKS_API_KEY` でキーを渡す
- openBD は書名は取れても表紙が無い本が多い。そのときは追加画面で画像を選んでもらう

### 学習記録・いいね・返信・フォロー・通知・メッセージ・招待申請

| メソッド | パス | 内容 |
| --- | --- | --- |
| `GET` | `/api/records` | 自分の学習記録（新しい順） |
| `POST` | `/api/records` | `{materialId, durationMin, memo?, locSeries?, source?, createdAt?}` で記録を追加（自分の教材だけ。source は camera / stopwatch / manual、createdAt は勉強した日時で未来は不可） |
| `POST` | `/api/records/import` | `{records}` localStorage に残っていた記録を取り込む → `{imported, skipped}` |
| `DELETE` | `/api/records` | 自分の学習記録をすべて消す |
| `GET` / `DELETE` | `/api/records/<id>` | 記録（投稿）1件を取得／自分の記録を1件消す |
| `PUT` / `DELETE` | `/api/records/<id>/like` | いいねする／やめる → `{likeCount, liked}` |
| `GET` | `/api/records/<id>/replies` | 投稿への返信（古い順。`parentId` で木になる） |
| `POST` | `/api/records/<id>/replies` | `{body, parentId?}`（500文字まで）で返信する |
| `DELETE` | `/api/replies/<id>` | 返信を消す（書いた本人か投稿者） |
| `GET` | `/api/timeline` | 自分とフォロー中の人の学習記録（最大100件） |
| `GET` | `/api/live` | 自分とフォロー中の人の、いま続いている LoC 計測 |
| `PUT` | `/api/live` | `{materialId, status, elapsedSec, loc, recent, preview?}` 計測中の今の状態（計測画面が約5秒ごとに送る）。`preview` は共有するカメラの静止画（JPEG の data URL、200KB まで）。無ければ共有をやめたことになる |
| `DELETE` | `/api/live` | 計測を終えた（画面を離れた）。届かなくても、30秒更新が無ければ終わったものとみなす |
| `GET` | `/api/live/<ID>/preview` | 共有中のプレビューの静止画（JPEG そのもの）。本人と相互フォローの人だけ（それ以外は 404）。`GET /api/live` の各計測の `previewAt`（見られるときだけ時刻、なければ null）を URL に付けて取る |
| `GET` | `/api/users?q=<文字>` | ニックネームの部分一致でユーザーを探す（自分・初回設定前の人は出ない） |
| `GET` | `/api/users/<id>` | 公開プロフィール＋`followerCount`/`followingCount`＋`isMe`/`isFollowing`/`followsMe`/`canMessage` |
| `GET` | `/api/users/<id>/avatar` | プロフィール画像（画像そのもの） |
| `GET` | `/api/featured-users` | 初回設定でフォローを勧める運営アカウント |
| `GET` | `/api/users/<id>/records` | その人の学習記録（最大50件） |
| `GET` | `/api/users/<id>/materials` | その人の教材（カテゴリ名・色・ISBN つき。画像はフォロー中の人の教材だけ） |
| `GET` | `/api/users/<id>/followers`・`/following` | フォロワー・フォロー中 |
| `PUT` / `DELETE` | `/api/users/<id>/follow` | フォローする（承認なし。相手に通知）／やめる |
| `GET` | `/api/badges` | 未読の数 `{notifications, messages}` |
| `GET` | `/api/notifications` | 通知（新しい順に最大50件） |
| `POST` | `/api/notifications/read` | 通知をすべて既読にする |
| `GET` | `/api/messages` | やりとりのある相手ごとの最新メッセージと未読数 |
| `GET` | `/api/messages/<id>?after=<メッセージID>` | 相手とのメッセージ（相手からの分は既読になる） |
| `POST` | `/api/messages/<id>` | `{body}`（1000文字まで）を送る。相互フォローでないと 403 |
| `GET` / `POST` | `/api/apply` | 招待されていない本人の申請。引換券の Cookie が必要（ログイン不要） |
| `GET` / `POST` | `/api/invite-requests` | 自分が紹介した申請の一覧／`{email, message?}` で友だちを申請（承認待ちは5件まで） |
| `GET` | `/api/admin/invite-requests?status=pending` | 招待申請の一覧（管理者だけ） |
| `POST` | `/api/admin/invite-requests/<id>/approve`・`/reject` | 承認（招待を作る）／却下（管理者だけ） |

- 本人の申請の引換券：招待されていない Google アカウントでログインの戻りに来たとき、Google が確認したメールアドレスを
  DB に30分だけ置き、そのトークンを `onsta_apply` Cookie（`Path=/api/apply`・HttpOnly）で渡す。申請に使うと消える
- 同じメールアドレスの承認待ちの申請は1つだけ。登録済み・招待済みのアドレスは申請できない
- 通知の種類：`follow`／`like`／`reply`／`announcement`（更新のお知らせ）／`invite_request`（管理者あて）／`invite_approved`・`invite_rejected`（紹介した人あて）

テスト（`web/` で）：`python -m pytest System/tests`

---

## LoC API の仕様

フロントは `js/locClient.js` の `LocClient` だけを使い、
推論サーバーとのやりとりを意識しません。

### 本番（WebSocket）

```
接続先: ws://localhost:8765/loc        … localhost で開いたとき（推論サーバーに直接）
        wss://<開いているホスト>/loc   … それ以外（ngrok など。main.py が推論サーバーへ中継）
```

**フロント → サーバー**（カメラフレームを約 5fps で送信）

```json
{ "type": "frame", "timestamp": 1758512345678, "image": "<JPEGのBase64>" }
```

- `image` は `data:image/jpeg;base64,` のヘッダを除いた本体のみ
- 既定では横幅 640px・品質 0.8 の JPEG に縮小して送る

**サーバー → フロント**

```json
{ "type": "loc", "timestamp": 1758512345900, "loc": 73 }
```

```json
{ "type": "warmup", "timestamp": 1758512345900, "remaining": 12, "total": 12, "seconds": 60 }
```

- `warmup` … モデルは直近12サンプル（5秒間隔＝約60秒ぶん）がたまるまで LoC を出せないので、その間の進み具合

- `loc` は 0〜100 の数値
- `type` が `loc` 以外のメッセージ、JSON でないメッセージは無視される

> サーバーは `../../LoC/server.py`。モデルはフロントと同じ 0〜100 の LoC を出すので、そのまま（小数第1位に丸めて）返します。
> 送られてきたフレームのうち推論に使うのは、`timestamp` で5秒（学習時の `--rate`）おきの1枚だけです。
> そのため `LOC_CONFIG.fps` は 0.2 以上なら何でもよく、LoC が届くのも5秒ごとです。

### 設定

`js/locClient.js` の先頭にある `LOC_CONFIG` で変えられます。

主な設定項目：

| キー | 既定値 | 意味 |
| --- | --- | --- |
| `url` | ページの URL から自動 | 推論サーバーの接続先（固定したいときは直接書く） |
| `fps` | `5` | 1秒あたりに送るフレーム数 |
| `frameWidth` | `640` | 送信する JPEG の横幅（px）。小さいと手の検出が落ちる |
| `jpegQuality` | `0.8` | JPEG の品質（0〜1） |
| `connectTimeoutMs` | `4000` | 接続待ちの上限（ms） |

### 接続に失敗したとき

接続できなかった・途中で切れた場合は、計測画面に「推論サーバーに接続できませんでした」と表示します
（モックの LoC は ver1.2 で廃止しました）。学習時間の計測はそのまま続き、LoC が1つも届かなければ
LoC なしの記録になります。「再接続」ボタンで `LocClient.restart()` を呼び、つなぎ直せます。

---

## カメラについて

- 計測開始前に、計測中の映像がデータ（LoC推論AIの学習用データ）として保存されることの説明と同意チェックを表示します
- 同意しないと開始ボタンは押せません
- 計測中はプレビューの表示／非表示を切り替えられます。非表示にすると現在の LoC とグラフも隠れ、継続時間と接続状態だけが残ります
  （映像自体は止めないので LoC は取れ続けます）
- iOS / iPadOS の Safari 対策（ver1.3）：計測画面を表示してから映像をつなぎ、`play()` を明示的に呼びます。
  自動で再生できないとき（省電力モードなど）は「タップして映像を表示」を出します。ほかのアプリから戻ったときは、
  止まった映像を再生し直し、切れたカメラは開き直します（推論サーバーの窓も捨てて推定し直す）
- カメラが使えない場合（不許可・未接続・他アプリが使用中）は、
  **記録の入力**（ストップウォッチ・手動入力。LoC なし）で記録できます
- 画面を離れると、カメラ・タイマー・WebSocket はすべて自動で停止します

---

## デザインについて

- 配色はすべて `css/base.css` の `:root` にまとめています。`--c-primary` を変えると全体の印象が変わります
- ロゴは画像を使わず、テキストと CSS のグラデーションで作っています
- アイコンは `js/icons.js` にインライン SVG として自作したものだけを使っています
- LoC は 3 段階で色分けしています：50以上＝高・緑（`--c-loc-high`）／30〜49＝中（`--c-loc-mid`）／30未満＝低（`--c-loc-low`）。
  境目は `js/utils.js` の `LOC_HIGH_MIN` / `LOC_MID_MIN`
