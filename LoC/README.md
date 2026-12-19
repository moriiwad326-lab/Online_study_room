# LoC（Level of Concentration）集中度推定モデル

勉強中の手元をカメラで写した映像から、学習者の集中度 **LoC（0〜100）** を推定するモデルと、その学習データを作るパイプライン一式です。学習アプリ **Onsta** の「LoC計測」画面は、ここの `server.py` が出す推定値を表示しています（アプリ全体はリポジトリ直下の [README](../README.md) を参照）。

## 目次

- [概要](#概要)
- [ディレクトリ構成](#ディレクトリ構成)
- [モデルのアーキテクチャ](#モデルのアーキテクチャ)
- [データ作成パイプライン](#データ作成パイプライン)
- [セットアップ](#セットアップ)
- [使い方](#使い方)
- [テスト](#テスト)
- [現在の状況と既知の課題](#現在の状況と既知の課題)
- [技術選定メモ](#技術選定メモ)

## 概要

- **入力**: 5秒おきのカメラ画像の直近12枚（= 60秒）。カメラは**机の真上〜斜め上から手元を写す**向きが前提です（学習データがすべてこの画角のため）。
- **出力**: 0〜100 の回帰値。「普通」= 50 が軸。
- **モデル**: ConvNeXt-Tiny（画像の意味特徴, 768次元）と MediaPipe Hands（手の形・位置・動き, 162次元）を射影MLPで圧縮して結合し、単方向LSTM → MLPヘッドで回帰します。
- **教師データ**: 人手ではなく、ローカルの VLM（Ollama の `qwen3.5:9b`）に「段階」と「観測できる属性」を判定させ、決まった式で LoC に合成します。
- **在席判定**: 人が60秒写っていなければ、モデルを通さず LoC = 0 にします（`presence.py`）。
- **データ量**（2026-12-19 時点）: train 46本・約23,600フレーム、test 14本・約6,100フレーム。うち `rec_*` は Onsta の計測中に `server.py` が録画した動画です。

## ディレクトリ構成

```
LoC/
├── server.py                   # Onsta 用の推論サーバー（WebSocket。複数接続を同時に計測）。本番の systemd がこのパスで起動する
├── paths.py                    # checkpoints/・datasets/・recordings/ などの置き場所
├── requirements.txt
│
├── models/                     # モデルの定義
│   ├── core.py                 # LoCModel（①〜⑧を結線したモデル本体）
│   ├── presence.py             # 在席判定器（不在が60秒続いたら LoC = 0）
│   ├── ConvNeXT/image_feature_extractor.py # ImageFeatureExtractor（分類ヘッドなし・768次元）、ファインチューニング用の backbone
│   ├── MediaPipe_Hands/hand_feature_extractor.py # HandFeatureExtractor（162次元の手特徴）
│   ├── LSTM/LSTM.py            # SimpleLSTM（core.py が使う）。サイン波PoCは make_sine_dataset() に隔離
│   └── MLP/projection.py       # ProjectionMLP（Linear+LayerNorm+GELU+Dropout。③④）
│
├── training/                   # 学習・評価
│   ├── dataset.py              # features.npz + labels.csv → 時系列窓データセット（分割方式・ラベル平滑化）
│   ├── train.py                # 学習（凍結 ConvNeXt の特徴で。datasets/train で学習 → datasets/test で評価）
│   ├── finetune.py             # ConvNeXt の後半ステージまで含めたファインチューニング（本番の重み）
│   ├── evaluate.py             # チェックポイントを datasets/test で評価。--cv で train 内の交差検証
│   └── metrics.py              # 評価指標（MAE / RMSE / R² / ACC / ACC±10 / macro-F1 / 混同行列）
│
├── inference/                  # リアルタイム推論
│   ├── infer.py                # LoCEngine / LoCSession / LoCPredictor
│   ├── recorder.py             # 計測中の映像と推定値を recordings/ に保存
│   └── terminal_monitor.py     # ターミナルでのライブ表示（ASCII プレビュー + ゲージ）
│
├── poc/                        # 旧PoC（LoC 本体からは使わない）
│   ├── MediaPipe_Hands.sample.py # MediaPipe Hands の Webカメラ手検出デモ
│   ├── LSTM_train.py           # サイン波PoCの学習ループ
│   ├── MLP_classifier*.py      # 2値分類
│   └── ConvNeXT/               # tiny_model.py（1000クラスの生ロジット）・finetune.py（料理画像256クラス分類）
│
├── tools/                      # データ作成パイプライン
│   ├── convert_frame_from_video.py # 動画 → 秒間隔のフレーム画像（回転メタデータを反映して正立）
│   ├── qwen3_5.py              # Ollama 経由で qwen3.5 に段階・属性を判定させる
│   ├── loc_rubric.py           # 属性スキーマと LoC の合成ルール（Ollama 不要）
│   ├── convert_LoC_from_frame.py # フレーム群 → attributes.jsonl → labels.csv
│   ├── dataset_creation.py     # 上記をまとめて実行
│   ├── build_features.py       # フレーム → features.npz（ConvNeXt 768 + Hands 162）
│   ├── build_frame_cache.py    # ファインチューニング用の 224px 画像キャッシュ（pixels.npy）
│   ├── split_dataset.py        # datasets/train ↔ test の振り分け（TEST_VIDEOS で固定）
│   ├── compare_gold.py         # 人手のゴールド集合（gold/gold.csv）とラベルの一致度
│   ├── try_forward.py          # forward の動作確認
│   ├── gold/gold.csv           # 人手のゴールド集合（60フレーム・3本）
│   └── experiments/            # 実験ごとのログと集計スクリプト（<日付>_<名前>/。ラベリングのログは git 管理外）
│
├── tests/                      # pytest（pytest tests で実行）
│
├── datasets/                   # (git 管理外) train/<動画名>/, test/<動画名>/
│                               #   フレーム画像・attributes.jsonl・labels.csv・features.npz
├── checkpoints/                # (git 管理外) loc_model.pt, loc_model_ft.pt, presence.pt など
├── recordings/                 # (git 管理外) server.py の録画 <yyyymmdd>/<HHMMSS>.mp4 / .csv
└── cache/                      # (git 管理外) ファインチューニング用の画像キャッシュ
```

## モデルのアーキテクチャ

直近の連続フレームから、現在の集中度を **0〜100 の回帰値**で出します。画像の「意味情報（何をしているか）」と「手の運動情報（ペンを動かしている / スマホを触っているなど）」を別々に取り出し、**それぞれ射影MLPで低次元に圧縮してから** concat、LSTM で時系列方向に統合して MLP ヘッドで回帰します。

①②（特徴抽出）は学習前に `tools/build_features.py` でキャッシュするので、`LoCModel.forward` が受け取るのは生画像ではなく**特徴ベクトルの時系列** `(B, T, 768)` / `(B, T, 162)` です。生フレームからの推定は `infer.py` の `LoCEngine` / `LoCSession` が担います。

```mermaid
flowchart LR
    F["カメラ映像\n(5秒おき × 12枚)"]

    F --> CN["① ConvNeXt-Tiny (freeze / 後半のみ学習)\n分類層を除去し特徴量のみ取得\n→ 768次元"]
    F --> MP["② MediaPipe Hands\n相対座標(x,y,z) + 絶対位置 + サイズ\n+ 検出フラグ + フレーム間差分\n→ 162次元"]

    CN --> PI["③ 画像側 射影MLP\nLinear+LayerNorm+GELU+Dropout\n768 → 128"]
    MP --> PH["④ 手側 射影MLP\n162 → 128 → 64"]

    PI --> CAT["⑤ Concat\n128 + 64 = 192次元"]
    PH --> CAT

    CAT --> LSTM["⑥ LSTM (単方向)\n192 → hidden 256\n最終ステップのみ使用"]
    LSTM --> HEAD["⑦ MLP回帰ヘッド\n256 → 64 → 1"]
    HEAD --> OUT["⑧ sigmoid×100\n→ LoC (0〜100)"]
```

| # | コンポーネント | 役割 | 次元 | 実装 |
|---|---|---|---|---|
| ① | ConvNeXt-Tiny | 画像の意味ベクトル（分類ヘッドを外し `pooler_output` を使う）。まず freeze して特徴を事前キャッシュし、そのあと後半ステージだけファインチューニングする | →768 | `models/ConvNeXT/image_feature_extractor.py`, `tools/build_features.py` |
| ② | MediaPipe Hands | 手指21関節点から形・位置・動きの特徴 | →162 | `models/MediaPipe_Hands/hand_feature_extractor.py` |
| ③ | 画像側 射影MLP | 768次元を LoC 向けの空間へ適応させ、②との次元不均衡を是正 | 768→128 | `models/MLP/projection.py`, `models/core.py` |
| ④ | 手側 射影MLP | 指の開き具合・相対配置など非線形な関係を抽象化 | 162→128→64 | 同上 |
| ⑤ | Concat | ③④を結合 | 192 | `models/core.py` |
| ⑥ | LSTM | 時系列の集約。**単方向**・最終タイムステップのみ | 192→256 | `models/LSTM/LSTM.py`（`SimpleLSTM`） |
| ⑦ | MLP回帰ヘッド | 隠れ状態をスカラーへ | 256→64→1 | `SimpleLSTM.fc`（256→64）+ `LoCModel.head`（64→1） |
| ⑧ | 出力レンジ制約 | `sigmoid(x) * 100` で 0〜100 に収める | 1 | `models/core.py`（`LOC_MIN` / `LOC_MAX`） |

`train.py` の学習対象は射影MLP + LSTM + ヘッドの約60万パラメータです。`finetune.py` では ConvNeXt の後半ステージ（stage 3・4）も学習します。アブレーション用に `LoCModel(use_image=False)` / `use_hand=False` で片方の枝を外せます（`train.py --no-image` / `--no-hand`）。

**②手指特徴（162次元）の内訳** — 片手81次元のブロックを Left / Right の順に並べます。

| オフセット | 次元 | 名称 | 内容 |
|---|---|---|---|
| `[0:60]` | 60 | `rel` | landmark 1〜20 の手首基準の相対座標 (x, y, z)。手のサイズで正規化し、アスペクト比を補正済み |
| `[60:62]` | 2 | `wrist_xy` | 手首（landmark 0）の絶対位置 (x, y) |
| `[62:63]` | 1 | `scale` | 手のサイズ（手首→中指付け根）。カメラからの距離の代理量 |
| `[63:64]` | 1 | `flag` | 検出フラグ（検出 = 1.0 / 未検出 = 0.0） |
| `[64:66]` | 2 | `wrist_vel` | 手首の絶対位置のフレーム間差分（手全体の移動） |
| `[66:81]` | 15 | `tip_vel` | 指先5点の相対座標のフレーム間差分（指の動き） |

### 設計上の意思決定

**各枝の直後に射影MLPを置く（③④）**

- **次元不均衡の是正**: そのまま concat すると `768 : 162 ≒ 5 : 1` で、手の運動特徴が画像特徴に埋もれます。`768→128` / `162→64` に射影すれば `2 : 1` になります。
- **ドメイン適応**: ConvNeXt-Tiny の768次元は ImageNet 1000クラス識別のための特徴空間です。freeze して使うなら、これを「集中度」の軸へ射影し直す層が要ります。
- **副次効果**: LSTM の入力が 930→192 次元に下がり、LSTM のパラメータも約122万→約46万になります。

**画像入力の直後にはMLPを置かない**

224×224×3 = 150,528次元の生ピクセルに全結合を掛けると、隠れ層512でも約7,700万パラメータになり、ConvNeXt-Tiny 本体（約2,800万）を大きく上回ります。全結合は画素の空間的な近さも壊します。入力側でやるべきなのは前処理（リサイズ・正規化・データ拡張）です。

**手特徴（②）は射影MLPより先に特徴設計を直した**

当初の84次元（21点 × (x, y) × 両手の生座標）には、MLP を重ねても取り戻せない情報の欠落がありました。

1. **検出フラグ** — 未検出を0埋めしていたため、「両手が画面左上端にある」状態と区別できなかった。
2. **z座標** — 奥行きは「机に手を置いている / 顔を触っている」の判別に効く。
3. **手首基準の相対座標** — 平行移動とカメラ距離に不変な形状表現にした（`tests/test_hand_feature_extractor.py` で検証）。手の位置そのものも手がかりなので `wrist_xy` / `scale` は別に残す。
4. **フレーム間差分** — 「動かしている」の本質は差分。手ごとの移動（`wrist_vel`）と指の動き（`tip_vel`）を分け、「筆記・タイピング」と「手ごと動かしている」を区別できる。

実装上の注意:

- **速度計算はステートフル** — `HandFeatureExtractor` は直前フレームを覚えています。別の動画に移るときは `reset()` を呼んでください。推論サーバーでは接続（`LoCSession`）ごとに持ちます。
- **未検出フレームとの差分は取らない** — 手が現れた瞬間に巨大な偽の速度が立つのを避けるため、両フレームで検出されたときだけ差分を取ります。
- **アスペクト比の補正** — MediaPipe の x は幅、y は高さで正規化されているので、相対座標の計算時に x と z へ幅/高さを掛けて等方にしています。

**出力レンジと損失関数**

`sigmoid(x) * 100` で出力を 0〜100 に収めます。損失は **Huber（`SmoothL1Loss(beta=10)`）** です。属性の加減点ほど（10点以内）の誤差は二乗で詰め、段階の取り違え（20点以上）は外れ値として線形に扱います。ラベルは VLM の自動生成でノイズを含むためです。`labels.csv` の `LoC = -1`（判定不能）の行は学習から除外します。

**LSTMは単方向**

リアルタイム推論では未来のフレームを見られないので、bidirectional にはしません。

### 学習の進め方

データは VLM の自動ラベルで、動画は60本ほどです。この規模で「ConvNeXt 全体のファインチューニング + 各所にMLP」は容量過多なので、次の順で進めています。

1. **ConvNeXt を freeze** し、全フレームの768次元特徴を `features.npz` にキャッシュする（`build_features.py`）。
2. 射影MLP + LSTM + ヘッドだけを学習する（`train.py`）。
3. 2 の重みから始めて、ConvNeXt の後半ステージだけを低い学習率で動かす（`finetune.py`。[現在の本番の重み](#現在の状況と既知の課題)はこれ）。

## データ作成パイプライン

教師データは、人手のラベリングの代わりにローカルの VLM（Ollama 経由の qwen3.5）に判定させて作ります。

```mermaid
flowchart LR
    V["学習動画\n(tools/input/*.mp4, *.MOV)\nサーバー録画 rec_*"] -->|"convert_frame_from_video.py\n--rate 秒おきに正立で切り出し"| F["フレーム画像\ndatasets/train/<動画名>/<秒>.jpg"]
    F -->|"convert_LoC_from_frame.py\nqwen3.5 へ3コール"| A["attributes.jsonl\n(段階 + 属性の生データ)"]
    A -->|"loc_rubric.compose_loc()\n段階 + 加点 − 減点"| L["labels.csv\n(frame, LoC[0-100])"]
    F -->|"build_features.py\nConvNeXt(768) + Hands(162)"| N["features.npz"]
    V -.->|"dataset_creation.py が\n切り出し〜ラベリングを一括実行"| L
    N -.->|"dataset.py / train.py"| M["LoCModel の学習"]
    L -.-> M
```

### 集中度を直接聞かず、観測できる属性を経由する

初期版は「集中度を1〜5で答えて」と VLM に丸投げしていましたが、ラベルの76%が3と4に集中し、隣接フレーム（入力の95%が共通）で45%もラベルが変わる（分散の約6割が独立ノイズ）状態でした。判定基準の多く（突っ伏し・頬杖・視線）が、手元を写した画角にはそもそも写っていないものでした。

そこで現在は、**qwen には具体的な行動で定義した5段階を画像だけから選ばせ、段階の中の細かい位置は観測できる属性から決まった式で加減点する**2段構えにしています。

```
-60/-30/-10/-5/0秒の5枚 --qwen(段階コール)--> 段階 10 / 30 / 50 / 70 / 90
                                                     +
60秒前と現在 / 現在の1枚 --qwen(属性2コール)--> 属性 --> 加点 +10 / 減点 −25
                                                     ↓
                               compose_loc() --> LoC (0〜100 でクリップ)
                                                     ↓
                     attributes.jsonl（段階と属性の一次データ）→ labels.csv（派生物。再生成できる）
```

5枚のフレームは、60秒ぶん（12フレーム）のうち直前に寄せて選んでいます（オフセット `-12, -6, -2, -1, 0`）。この分解には次の利点があります。

1. **合成ルールを変えても再推論が要らない**（`--recompose` で `labels.csv` だけ作り直せる）。
2. **属性ごとに検証できる**（ゴールド集合と突き合わせて、どの判定が壊れているか分かる）。
3. **補助タスクに使える**（属性を同時に予測させる正則化。未実装）。

### 段階の定義（`qwen3_5.LEVEL_PROMPT`）

| 段階 | 状態 | 判断理由 |
|---|---|---|
| 90 | 極めて高い集中（フロー状態） | ペン先やタイピングなどの学習行動が一定のペースで途切れなく続いている。暗記や黙読で手が止まっていても、手遊びなどの無駄な動きが一切ない |
| 70 | 90 と 50 の中間 | 画像に応じて qwen が選ぶ |
| 50 | 普通（**軸**） | ペン回し・髪や顔を触る・机を指で叩くなどの手遊びが散見される。作業ペースにムラがある |
| 30 | 50 と 10 の中間 | 画像に応じて qwen が選ぶ |
| 10 | 退出・居眠り | 人がまったく写っていない。スマートフォンを両手で操作している。突っ伏している。両手がフレームアウトしている |

プロンプトでは次のことを明示しています。

- まず**人（手・腕・頭・上半身のどれか）が写っているか**を確認し、無人なら必ず 10。90 と 70 は人が写っていて学習行動が見えるときだけ。
- 迷ったら 50 を基準にし、はっきりした根拠があるときだけ上下に動かす。
- PC・タブレットでの学習（タイピング・スタイラス・画面の教材を見ている）は紙と同じ学習行動として扱い、PC・タブレットをスマートフォンと見なさない。
- 真上からの画角での突っ伏しの見え方（頭頂部・後頭部が大きく写り、顔も手も見えない）。突っ伏しは他にどんな様子があっても 10。

`--samples N` のときは段階の中央値を取ります。端を 0 / 100 ではなく 10 / 90 にしているのは、端の段階にも加減点の余地を残すためです。

### 属性スキーマ

すべての属性は **`not_visible`** を取れます。加点は観測できた証拠だけで正規化し、減点は観測できて当てはまった項目だけで付けるので、画角が違っても加減点のスケールが揃います。

| 属性 | 値 | 役割 |
|---|---|---|
| `person_visible` | true / false | 人の体の一部が写っているか。**不在ルール**に使う |
| `hands_in_frame` | 0 / 1 / 2 | 離席の検出 |
| `phone` | absent / on_desk / in_hand | 最も強い非学習シグナル |
| `pen_held` | true / false | 筆記の準備状態 |
| `pen_tip_on_paper` | true / false | 筆記そのもの |
| `hand_on_material` | true / false | 読書・思考中の関与 |
| `writing_increased` | true / false | **学習が進んだ唯一の直接証拠**（60秒前との比較） |
| `page_turned` | true / false | 学習の進行 |
| `material_open` | true / false | 学習セッションの成立 |
| `device_in_use` | none / pc / tablet | 筆記以外の学習形態 |
| `head_posture` | upright / propped / down | 上半身が写るときのみ |

視線（`gaze`）は、現在の画角では判定できないので入れていません。

### LoCの合成ルール（`tools/loc_rubric.py`）

```
LoC = clamp(段階 + 10 × min(COREの充足率 + BONUS, 1) − 25 × min(NEGATIVEの合計, 1), 0, 100)
```

加点は最大 **+10**、減点は最大 **−25**（`MAX_BONUS` / `MAX_PENALTY`）。重みは 1 を満幅とする単位です。

- **CORE**（観測できたものの重みで正規化）: `writing_increased` 0.8 / `pen_tip_on_paper` 0.5 / `pen_held` 0.2 / `hand_on_material` 0.2 / `head_posture=upright` 0.3
- **BONUS**（在れば加点、無くても減点しない）: `device_in_use` +0.2 / `page_turned` +0.1 / 両手 +0.05
- **NEGATIVE**（当てはまった重みの合計、上限1）: `phone=in_hand` −1.0 / 突っ伏し −1.0 / 離席 −0.8 / 止まっている −0.6 / 教材もデバイスも無い −0.5 / `phone=on_desk` −0.5 / `head_posture=propped` −0.4

**突っ伏し**は「`head_posture=down` で、しかもペン・教材への接触・端末の操作のどれも見えない」ときだけです（`_is_slumped`）。正面・斜めから撮ったサーバー録画では、下を向いてノートに書いている普通の姿勢にも qwen が `down` を付け（段階 50〜90 の評価点の30%、うち97%で学習行動も観測）、満幅の減点がそのまま効くと LoC が平均7点下がっていたためです（11/18 に変更）。本当の突っ伏しは段階判定がほぼ 10 にします。

幅は IMG_7411 で次の5通りを比べて決めました。

| 方式 | LoC の平均 / 中央値 | 値の種類（122評価点） | 隣接評価点の差 | 問題 |
|---|---|---|---|---|
| v4: 0/20/40/70/100, 減点のみ −20 | 59.6 / 70.0 | 11 | 11.0 | 段階の値ちょうどに固まる |
| v5: 10/30/50/70/90, ±10 | 70.3 / 76.5 | 37 | 9.4 | 筆記中のスマホ操作が加点で打ち消される |
| v6: 同, ±20 | 75.9 / 82.9 | 38 | 12.6 | 上に固まる |
| v7: 同, 減点のみ −25 | 61.9 / 70.0 | 9 | 8.7 | 段階の値に固まる |
| **v8: 同, +10 / −25** | **68.6 / 76.5** | **37** | 10.9 | — |

- **加点は小さく**: 段階の間隔（20）の半分に留め、加点で隣の段階を追い越さないようにする。加点を無くすとラベルが段階の値に固まって連続値の教師にならない。
- **減点は大きく**: 強い非集中の証拠が1つあれば1つ下の段階より低くなる。NEGATIVE は正規化しない（正規化すると項目が多いほど1つあたりが薄まる）。
- **加点と減点は別々に上限を掛けてから足す**（混ぜてから切り詰めると、筆記の証拠でスマホ操作の減点が打ち消される）。
- スマホ操作・離席は LoC を決め打ちするゲートではなく、**qwen の段階判定を優先**して強い減点として効かせるだけ。属性は1枚の静止画からの判定で、5枚を見た段階判定より誤りやすいため。
- **PC・タブレットでの学習を不利にしない**: 端末を使っているときは紙の CORE を分母から外し、「止まっている」「教材もデバイスも無い」「離席」も当てはまらないようにする。

#### 不在ルール: 人が60秒写っていなければ 0

`person_visible` が直近12フレーム（60秒 = LSTM の窓と同じ長さ）すべて false なら、LoC を 0 に固定します（`loc_rubric.force_absent_to_zero`。補間の後に適用）。推論時も同じルールを効かせるため、`person_visible` を教師にした在席判定器（`presence.py`）が12フレーム連続の不在を検出したら、モデルを通さず 0 を返します。

MediaPipe Hands の検出フラグを使わないのは、真上からの画角では書いている最中の手でも約半分を見逃すからです（手のフラグで判定すると、勉強中を含む窓の24%が「12フレーム手が無い」になる）。

`attributes.jsonl` の各行には `schema_version`（現在 5）・`level`・`level_reason`・`attributes` が入ります。古いスキーマの行は合成に使わず、再開時に評価し直します。`MAX_BONUS` / `MAX_PENALTY` や重みは合成だけの値なので、変えても `schema_version` は上げず `--recompose` で作り直します。

### なぜ属性を2回に分けて聞くのか

属性をまとめて1回で聞くと、`writing_increased` が8フレーム中8回とも false になりました（目視では明らかに書き込みが増えている）。2枚だけ見せて「書き込みは増えたか」だけを聞くと正しく true を返します。そこで質問を分けています。

1. **進捗コール**: 60秒前と現在の2枚で、時間方向の変化だけを聞く（`writing_increased` / `page_turned`）。「**既定は false。はっきり確認できる場合のみ true**」と明示（素直に聞くと96%が true になり、離席で2枚が同一でも true を返した）。
2. **状態コール**: 現在の1枚で、その瞬間の静的な事実を聞く（残りの属性）。

## セットアップ

```powershell
cd LoC
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

- `requirements.txt` にはデータ作成（`opencv-python`, `mediapipe`）・モデル（`torch`, `torchvision`, `transformers`）・ラベリング（`ollama`）・推論サーバー（`websockets`）・テスト（`pytest`）が入っています。
- ラベリングには、ローカルで [Ollama](https://ollama.com/) を起動し `qwen3.5:9b` を pull しておく必要があります。
- `mediapipe` は Python 3.12 以前向けの配布しかないので、`torch` と同居させるには 3.11 系の仮想環境を使ってください。
- **GPU**: `train.py` / `finetune.py` / `build_features.py` / `server.py` は `cuda` が使えれば自動で使います。Windows の仮想環境の `torch` が CPU 版のときは、学習・特徴抽出は WSL などの CUDA 環境で実行します（ラベリングは Windows 側の Ollama で動きます）。

## 使い方

コマンドはリポジトリ直下から実行する前提です。

### 1. 動画からフレームを切り出す

```bash
python LoC/tools/convert_frame_from_video.py <動画ファイル or ディレクトリ> --rate 5
```

- 出力は `LoC/datasets/train/<動画名>/<秒>.jpg`（`--output LoC/datasets/test` で test 側）。
- スマホの動画の回転メタデータ（90/180/270°）を反映し、**正立**で切り出します（`CAP_PROP_ORIENTATION_AUTO`）。推論時のカメラ画像と向きを揃えるためです。

### 2. ラベル（labels.csv）を作る

```bash
# 10秒おき（--stride 2）に評価し、間は線形補間する。Ollama + qwen3.5 が必要
python LoC/tools/convert_LoC_from_frame.py LoC/datasets/train/<動画名> --stride 2

# 合成ルールを変えたとき: 再推論せず attributes.jsonl から labels.csv を作り直す
python LoC/tools/convert_LoC_from_frame.py LoC/datasets/train/<動画名> --recompose

# Ollama なしの動作確認
python LoC/tools/convert_LoC_from_frame.py LoC/datasets/train/<動画名> --simulate
```

- `--stride N`: Nフレームおきに評価して間を補間（コストが 1/N）。
- `--samples N`: N回サンプリングして属性ごとに多数決、段階は中央値。割れた属性は `not_visible`。
- `--interval`: 切り出し間隔（秒、既定5）。プロンプトで「何秒前の画像か」を伝えるのに使います。
- 1件ごとに追記するので、**中断しても同じコマンドで再開**できます。

切り出しとラベリングはまとめても実行できます。

```bash
python LoC/tools/dataset_creation.py <動画ファイル or ディレクトリ> --rate 5 --stride 2
python LoC/tools/dataset_creation.py <動画> --output LoC/datasets/test --rate 5 --stride 2   # test 用
python LoC/tools/dataset_creation.py LoC/tools/input --rate 5 --stride 2 --reuse-frames      # ラベルだけ付け直す
```

**サーバー録画を学習データにする**: `server.py` が保存した `recordings/<yyyymmdd>/<HHMMSS>.mp4`（5fps・640px）を `rec_<yyyymmdd>_<HHMMSS>.mp4` という名前にして上と同じく通します。

### 3. 特徴をキャッシュする

```bash
python LoC/tools/build_features.py --batch-size 16          # train・test の全動画
python LoC/tools/build_features.py LoC/datasets/train/<動画名>   # 1本だけ
```

各動画ディレクトリに `features.npz`（`frames`, `image`(N×768), `hand`(N×162)）を書き出します。動画ごとに `HandFeatureExtractor.reset()` を挟みます。

### 4. train / test に振り分ける

```bash
python LoC/tools/split_dataset.py            # TEST_VIDEOS の動画を test/ へ、それ以外を train/ へ
python LoC/tools/split_dataset.py --dry-run
```

test の14本は `split_dataset.TEST_VIDEOS` で固定しています（手元撮影の8本 + サーバー録画の6本。LoC の平均・分散・分布が train とほぼ同じで、行数が約2割になる組み合わせ）。test は最終評価専用で、エポック選択にも使いません。同じ動画が別名で2つあると train と test にまたがってリークするので、重複は事前に消してください。

### 5. 学習する

```bash
python LoC/training/train.py --split video --label-smooth 5 --seq-len 12 --epochs 50 \
    --val-videos IMG_7631,IMG_7632,IMG_7643,IMG_7657,rec_20261104_230717,rec_20261111_223224,rec_20261116_181117,rec_20261117_220759
```

- `datasets/train/` で学習し、終わるとベストエポックの重みで `datasets/test/` を評価します（`--no-test` で省略）。チェックポイントは `LoC/checkpoints/loc_model.pt`。
- `--split video`（既定）: **動画単位**で train / val を分けます。ConvNeXt の特徴は背景や人物を強くエンコードするので、同じ動画が両側に入ると「誰のどの部屋か」で当てられてしまいます。`tail` は動画ごとに末尾を val に回す旧挙動（リークあり）。
- `--val-videos`: val に回す動画を明示します。**手元撮影とサーバー録画を混ぜて指定してください**。省略すると名前順で最後の動画が val になり、すべて `rec_*` に偏ります。
- `--label-smooth 5`: ラベル系列に中央値フィルタ（奇数。1で無効）。集中が切れた瞬間のステップを保ったままスパイクを削ります。
- `--no-image` / `--no-hand`: 片方の特徴だけで学習（アブレーション）。`--seed` で初期化とミニバッチ順を固定します。
- 損失は Huber、最適化は Adam（weight decay 1e-4）。毎エポック、学習ラベルの平均を出すだけの予測器の MAE（`baseline_MAE`）を併記します。

### 6. 在席判定器を学習する

```bash
python LoC/models/presence.py   # datasets/train で学習し、datasets/test で accuracy・不在の検出率を表示
```

`attributes.jsonl` の `person_visible` を教師に、ConvNeXt 特徴へロジスティック回帰を載せて `LoC/checkpoints/presence.pt` に保存します。凍結 ConvNeXt の重みで推論するときに使い、このファイルが無いと 0 固定は無効になります。ファインチューニングした重みには専用の在席判定器が同梱されるので、`presence.pt` は使いません。

### 7. test で評価する

```bash
python LoC/training/evaluate.py                                           # checkpoints/loc_model.pt を datasets/test で
python LoC/training/evaluate.py --json LoC/checkpoints/test_metrics.json  # JSON でも保存
python LoC/training/evaluate.py --cv --label-smooth 5 --epochs 20         # train 内の leave-one-video-out
```

| 指標 | 意味 |
|---|---|
| MAE / RMSE | 予測と正解（0〜100）の平均絶対誤差 / 二乗平均平方根誤差 |
| R² / Pearson | 正解のばらつきの説明率 / 相関 |
| ACC（5クラス） | 0–20 / 20–40 / 40–60 / 60–80 / 80–100 の正解率（段階を当てられたか） |
| ACC±10 | \|予測 − 正解\| ≤ 10 の割合 |
| macro-F1・混同行列 | クラスの偏りに引っ張られない見方 |
| baseline | 学習ラベルの平均を出すだけの予測器。これを下回らなければ入力を使えていない |

動画ごとの MAE・ACC も表示します。

### 8. ConvNeXt をファインチューニングする

```bash
# 推論と同じ前処理まで済ませた 224px の uint8 画像キャッシュを作る（--verify で features.npz と突き合わせ）
python LoC/tools/build_frame_cache.py --cache-dir ~/loc_cache/frames --workers 8 --verify
# 凍結モデル（checkpoints/loc_model.pt）から始めて、ConvNeXt の stage 3・4 にも勾配を流す
python LoC/training/finetune.py --cache-dir ~/loc_cache/frames --export-dir ~/loc_cache/features_ft
```

- ヘッドは `--init`（既定 `loc_model.pt`）から初期化し、backbone の学習率はヘッドより2桁小さくします（`--backbone-lr 2e-5` / `--head-lr 2e-4`）。
- 1サンプルは連続する `seq_len + W - 1` フレームのチャンクで、そこから W 本の窓を作ります。画像の拡張はチャンク単位で同じものをかけます。
- 学習後、train / test の特徴を `--export-dir` に書き出し直し、在席判定器も新しい特徴で学習し直して同じチェックポイント（`checkpoints/loc_model_ft.pt`）に入れます。`infer.py` はチェックポイントに ConvNeXt の重みと在席判定器が入っていればそれを使います。
- ファインチューニングしたチェックポイントを `evaluate.py` で測るときは、`--test` に書き出した特徴（例 `~/loc_cache/features_ft/test`）を渡してください。
- 本番に入れるときは、`loc_model_ft.pt` を推論サーバーの `LoC/checkpoints/loc_model.pt` に置き換えてサービスを再起動します（元の重みは別名で残しておく）。
- 比較用に、ConvNeXt 以外の backbone も学習できます。どちらもアブレーション専用で、`infer.py` / `server.py` では読めません。
  - `--backbone scratch_cnn`: 小さな CNN をゼロから学習する。
  - `--backbone vit --train-stages 6`: ViT（DeiT-Small）の後半6ブロックを学習する。`--init` には凍結 DeiT 特徴で学習したヘッド、`--init-features` にはその特徴の書き出し先を渡す（手順は `tools/experiments/20261128_ablation/run_ablation.sh`）。

### 9. 推定する

**Onsta から使う（推論サーバー）**

```bash
python LoC/server.py    # ws://localhost:8765/loc。画面の配信と /loc の中継は Web アプリ（web/main.py）が行う
```

- フロントは約5fpsでフレームを送り、サーバーは撮影時刻で `--interval` 秒（既定5。学習時の `--rate` と揃える）ごとに1枚を推論に使います。最初の LoC が出るまで約60秒（`warmup` メッセージで残りを返す）。
- 複数の接続を同時に計測できます。モデルは全接続で共有し、窓・手の速度・在席の履歴は接続ごとの `LoCSession` に分けます。
- 計測中のフレームは `LoC/recordings/<yyyymmdd>/<HHMMSS>.mp4` に、推定値は同名の `.csv` に保存します（`--record-dir` で変更）。
- プロトコルは [`web/static/README.md`](../web/static/README.md) の「LoC API の仕様」を参照。

**手元で試す**

```bash
python LoC/inference/infer.py --source 0 --interval 5            # Webカメラ
python LoC/inference/infer.py --source video.mp4 --no-display    # 動画ファイル
python LoC/inference/terminal_monitor.py                         # ターミナルにASCIIプレビュー・ゲージ・推移
python LoC/tools/try_forward.py --frames LoC/datasets/test/<動画名> --checkpoint LoC/checkpoints/loc_model.pt
```

`--interval` は**学習データの `--rate` に合わせて**ください。手の速度特徴はフレーム間隔に依存します。

### 部品ごとの CLI

```bash
python LoC/models/ConvNeXT/image_feature_extractor.py <画像> --output feature.npy        # 768次元
python LoC/models/MediaPipe_Hands/hand_feature_extractor.py <画像> --output features.npy  # 162次元（単一画像では速度は0）
python LoC/poc/MediaPipe_Hands.sample.py                                           # 手検出デモ（q / Esc で終了）
```

## テスト

```bash
cd LoC
pytest tests
```

`LoC/` で引数なしの `pytest` を実行すると `tools/experiments/` の集計スクリプトまで拾ってしまうので、`tests` を指定してください。10ファイル・121件です（`torch` が無い環境ではモデル関係がスキップされます）。

| ファイル | 内容 |
|---|---|
| `test_core_model.py` | 出力の形と値域（0〜100）、③〜⑦の次元、単方向・最終ステップのみ、両枝に勾配が流れる |
| `test_loc_dataset.py` | 窓の切り出し（過去側・動画をまたがない）、`-1` と未ラベル行の除外、分割、中央値フィルタ |
| `test_loc_rubric.py` | 属性・段階の正規化、加減点の範囲とクリップ、スマホ操作が加点で打ち消されない、端末学習を減点しない、`not_visible` に対する頑健さ |
| `test_hand_feature_extractor.py` | 特徴レイアウト、未検出時の0埋めとフラグ、相対座標の不変性、速度特徴 |
| `test_presence.py` | 在席判定器と、不在が窓いっぱい続いたときの 0 固定 |
| `test_metrics.py` | 評価指標 |
| `test_multi_session.py` | 複数接続の同時計測で、接続ごとの状態が混ざらない |
| `test_recorder.py` | 録画（隙間の埋め方・サイズの違うフレーム） |
| `test_finetune.py` | ファインチューニングの backbone（後半ステージだけ学習・凍結時の出力一致・チャンクの forward）と ViT の backbone、同梱の在席判定器 |
| `test_dataset_creation.py` | `dataset_creation` の設定の組み立て |

## 現在の状況と既知の課題

2026-12-19 時点。

### 精度（test 14本・6,128サンプル）

| モデル | MAE ↓ | RMSE | R² | Pearson | ACC | ACC±10 | macro-F1 |
|---|---|---|---|---|---|---|---|
| 平均を出すだけ（baseline） | 18.65 | — | — | — | 0.300 | — | — |
| サーバー録画を入れる前（〜11/17） | 14.50 | 20.03 | 0.309 | 0.653 | 0.490 | 0.478 | — |
| 凍結 ConvNeXt（ver1.3 公開時の本番。11/18〜11/28） | 13.46 | 19.17 | 0.367 | 0.663 | 0.538 | 0.530 | 0.417 |
| **ConvNeXt のファインチューニング（現行の本番。11/28〜）** | **13.25** | 18.78 | 0.393 | 0.678 | 0.516 | 0.523 | 0.416 |

- **評価のぶれが大きい**: 同じ設定で3回学習し直すと test MAE が ±0.5 ほど動きます。動画ごとの差も大きく、IMG_7636 だけで MAE が数点動きます。1回の比較で改善を主張しないでください。上の表の差（−0.2）だけではこの幅の中ですが、10シードの比較ではファインチューニングが安定して良くなっています（下のアブレーション）。
- **在席判定は一長一短**: 本番の重みに同梱した在席判定器は、以前の `presence.pt` と比べて「在席→不在」の誤りが 0.097 → 0.070 に減った一方、不在の検出率は 0.885 → 0.683 に下がりました。席を外しても LoC が 0 にならないことが増えるので、しきい値（現在 0.5）の調整が課題です。
- 過学習が主なボトルネックです（ファインチューニングでも凍結モデルでも、train MAE と val MAE の開きが大きい）。

### アブレーション（2026-11-28）

構成要素を1つずつ外したり置き換えたりして、それぞれの寄与を測りました。各条件を10シード（0〜9）で学習し、test 14本（6,128窓）での**平均 ± 標準偏差**を示します。test と検証動画はすべての条件で同じです。seq_len=1 と 12 で窓とラベルが一致することも確認しています。スクリプトとログは `tools/experiments/20261128_ablation/` にあります（`run_ablation.sh` → `aggregate.py`。RMSE などを含む全結果は [`ablation_table.md`](tools/experiments/20261128_ablation/ablation_table.md)）。

| 区分 | 条件 | test MAE ↓ | baseline との差 ↑ | ACC±10 ↑ | macro-F1 ↑ | 動画ごとの最大 MAE ↓ | ΔMAE（対フル） |
|---|---|---|---|---|---|---|---|
| 基準 | フル構成（凍結 ConvNeXt + MediaPipe + LSTM 12枚） | 14.27 ± 0.55 | 4.37 ± 0.55 | 0.522 ± 0.016 | 0.393 ± 0.017 | 28.72 ± 4.06 | — |
| 対照 | ConvNeXt を外す（MediaPipe + LSTM） | 16.29 ± 0.29 | 2.36 ± 0.29 | 0.448 ± 0.013 | 0.278 ± 0.042 | 26.27 ± 1.67 | +2.01 |
| 対照 | MediaPipe を外す（ConvNeXt + LSTM） | 15.33 ± 0.62 | 3.32 ± 0.62 | 0.484 ± 0.016 | 0.362 ± 0.022 | 33.80 ± 6.40 | +1.06 |
| 対照 | 過去のフレームを使わない（seq_len=1） | 15.37 ± 0.33 | 3.28 ± 0.33 | 0.474 ± 0.011 | 0.334 ± 0.015 | 35.14 ± 4.61 | +1.09 |
| 追加 | ConvNeXt をファインチューニング（stage 3・4） | 13.51 ± 0.57 | 5.14 ± 0.57 | 0.540 ± 0.018 | 0.409 ± 0.008 | 25.47 ± 1.84 | −0.76 |
| 追加 | ConvNeXt → 小型 CNN（約56万パラメータ）をスクラッチ学習 | 15.69 ± 0.75 | 2.96 ± 0.75 | 0.508 ± 0.011 | 0.361 ± 0.010 | 36.62 ± 5.20 | +1.42 |
| 置換 | 凍結 ConvNeXt → 凍結 ViT（DeiT-Small、約22M） | 14.03 ± 0.61 | 4.62 ± 0.61 | 0.512 ± 0.020 | 0.398 ± 0.009 | 26.50 ± 2.73 | −0.25 |
| 置換 | ViT（DeiT-Small）をファインチューニング（後半 6/12 ブロック） | 12.80 ± 0.68 | 5.85 ± 0.68 | 0.548 ± 0.026 | 0.421 ± 0.019 | 22.64 ± 1.54 | −1.48 |

test が14本しかないので、動画とシードを重複ありで選び直すブートストラップ（10,000回）で、差の95%信頼区間も出しました。**0 をまたぐ区間は、動画の選び方しだいで差が逆転しうる**という意味です。

| 比べる条件 − 基準の条件 | ΔMAE の95%信頼区間 | 0 をまたがない |
|---|---|---|
| ConvNeXt を外す − フル | [−0.50, 4.64] | |
| MediaPipe を外す − フル | [−1.48, 4.46] | |
| 過去のフレームを使わない − フル | [−1.28, 3.61] | |
| スクラッチ小型 CNN − フル | [−1.93, 5.29] | |
| **ConvNeXt のファインチューニング − フル** | **[−1.67, −0.14]** | ○ |
| 凍結 ViT − フル | [−1.24, 0.99] | |
| ViT のファインチューニング − フル | [−3.18, 0.29] | |
| **ViT のファインチューニング − 凍結 ViT** | **[−2.49, −0.25]** | ○ |
| ViT のファインチューニング − ConvNeXt のファインチューニング | [−1.91, 0.71] | |

在席判定器（test の評価フレーム 3,075件）:

| 画像特徴 | accuracy | 不在の検出率 ↑ | 在席→不在の誤り ↓ |
|---|---|---|---|
| 凍結 ConvNeXt（`presence.pt`） | 0.885 | 0.887 | 0.116 |
| ファインチューニング後の ConvNeXt | 0.901 ± 0.008 | 0.718 ± 0.049 | 0.065 ± 0.011 |
| スクラッチ小型 CNN | 0.843 ± 0.021 | 0.725 ± 0.103 | 0.135 ± 0.027 |
| 凍結 ViT | 0.901 | 0.688 | 0.060 |
| ファインチューニング後の ViT | 0.903 ± 0.011 | 0.630 ± 0.051 | 0.047 ± 0.013 |

分かったこと:

- **ファインチューニングの効果は確かです**。ConvNeXt では10シード中8つで凍結モデルより良くなり（残り2つは差なし）、動画のばらつきを含めても差が残ります。ViT でも、10シードすべてで凍結 ViT より良くなりました。
- **画像特徴・手の特徴・過去のフレームは、平均ではどれも効いています**（外すと +2.0 / +1.1 / +1.1）。最も大きいのは ConvNeXt の画像特徴で、外すと macro-F1 も 0.39 → 0.28 に落ちます。ただし信頼区間は 0 をまたぐので、test の動画を増やさないと断言はできません。
- **平均が最も良いのは ViT のファインチューニングです**（12.80）。ConvNeXt のファインチューニングとの差は、はっきりしたものではありません。不在の検出率は全条件で最も低く、本番に入れるには `infer.py` の対応も必要です。
- **ファインチューニングすると、在席判定は「在席→不在」の誤りが減り、不在の見逃しが増えます**（ConvNeXt・ViT とも）。
- 最も外れる動画は、多くの条件で IMG_7636 か rec_20261113_222606 です（手の特徴を外したときは IMG_7394 も）。

### データ

- **動画の向き**: 以前の `features.npz` には、OpenCV の既定の違いで横倒し・上下逆さまのまま切り出した動画が混ざっていました。11/21 に9本を正立で作り直し、切り出しは回転メタデータを必ず反映するようにしました（ラベルは付け直していません。qwen の試験で、向きはラベルを偏らせないと確認済み）。作り直した後は `build_frame_cache.py --verify` で確認してください。
- **ゴールド集合**: `tools/gold/gold.csv` に人手のラベル60フレーム（3本）。v8 のラベルで MAE 13.8、`person_visible` の一致率 96.7%。属性ごとの一致を測るにはまだ小さいです。
- **ラベリング**: `--stride 2`・`--samples 1` で生成。`--samples 3`（属性ごとの多数決）は未適用で、`writing_increased` の判定揺れに効くと見込んでいます。
- **カメラの画角**: 学習データはすべて机の真上〜斜め上から手元を写したものです。Onsta では前面・背面（超広角も）のカメラを選べますが、正面から顔を写すとこの前提から外れます。アプリ側でも手元を写すよう案内しています。

### 未実装

- 学習率スケジューラ、早期終了、特徴レベルのデータ拡張、属性を補助タスクにするマルチタスク学習。
- フレーム間隔の正規化: 手の速度特徴は1フレーム前との差分なので、`--rate`（学習）と `--interval`（推論）を揃える運用です。`features.npz` に間隔のメタデータはありません。
- 顔・視線・頭部姿勢の特徴（MediaPipe Face Mesh / Pose）。今の画角では顔がほとんど写らないので、入れるなら先に画角を変える必要があります。

### 旧PoC

`poc/` の `ConvNeXT/tiny_model.py`・`ConvNeXT/finetune.py`（料理画像の分類）・`LSTM_train.py`・`MLP_classifier*.py`・`MediaPipe_Hands.sample.py` は、参考用に残している旧PoCで、LoC モデルからは使っていません。

## 技術選定メモ

- **時系列モデル**: RNN → LSTM → Transformer の順で検討し、**LSTM** を採用。リアルタイム推論を前提に、単方向・最終タイムステップ出力。Transformer は将来の候補。
- **手指特徴**: 生の関節座標（84次元）から、相対座標・絶対位置・サイズ・検出フラグ・速度に分けた162次元へ再設計。射影MLPでは取り戻せない情報の欠落を、特徴設計の側で解消した。
- **MLPの挿入位置**: 「画像入力直後 / MediaPipe 後 / ConvNeXt 後」を検討し、後の2箇所のみ採用（[設計上の意思決定](#設計上の意思決定)）。
- **ラベリング**: 集中度の総合判断を VLM に丸投げせず、段階 + 観測できる属性の加減点に分解（[データ作成パイプライン](#データ作成パイプライン)）。
- **学習戦略**: データ量に対して容量が過大にならないよう、ConvNeXt を凍結して特徴をキャッシュし、ヘッド側だけを学習するところから始めた。そのあと後半ステージのファインチューニングで改善を確認し、本番に採用した。
