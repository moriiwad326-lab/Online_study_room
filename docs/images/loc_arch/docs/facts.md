# Facts (source of every on-figure string)

Sources: `LoC/README.md` (モデルのアーキテクチャ), `LoC/inference/infer.py` (LoCSession.push), `LoC/models/presence.py`.

| On-figure string | Source |
|---|---|
| "カメラ画像" / "5 s ごと" / "直近 12 枚 = 60 s" | README 概要「5秒おきのカメラ画像の直近12枚（= 60秒）」; infer.py `--interval` default 5.0, seq_len 12 |
| "ConvNeXt-Tiny" / "凍結" | README ①「freeze して特徴を事前キャッシュ」 |
| "MediaPipe Hands" | README ② |
| "768", "162" | README ①② dims |
| "射影 MLP", "128", "64" | README ③④ 768→128, 162→128→64 |
| "concat", "192" | README ⑤ 128+64=192 |
| "LSTM" / "単方向" / "256" | README ⑥ 単方向, hidden 256, 最終ステップのみ |
| "MLP ヘッド" | README ⑦ 256→64→1 |
| "σ × 100" | README ⑧ sigmoid×100 |
| "LoC" / "0–100" | README 出力 |
| "在席判定" | presence.py: ConvNeXt 768 特徴上のロジスティック回帰 |
| "不在 60 s → 0" | infer.py: absent → return LOC_MIN (0) before the model; presence over 12 frames |
| "フレームごと" | infer.py push(): features are extracted per frame then buffered |
| "12 × 192" | buffer of seq_len=12 feature vectors fed as (1, T, ·) |
| "LSTM単方向" (box label "LSTM\n単方向") | README ⑥ 単方向 |
| "直近 60 s" | README 概要「直近12枚（= 60秒）」 |

## figure_tf.js (Transformer-style version, English labels)
| On-figure string | Source |
|---|---|
| "Camera Frame", "(every 5 s)" | README 概要 |
| "12×", "12 × 192", "(last 60 s)" | seq_len 12, interval 5 s |
| "MediaPipe Hands", "ConvNeXt-Tiny", "162", "768" | README ①② |
| "Projection MLP", "64", "128", "Concat" | README ③④⑤ |
| "LSTM\n(unidirectional)", "LSTM(unidirectional)", "256" | README ⑥ |
| "MLP Head" | README ⑦ |
| "Sigmoid × 100" | README ⑧ |
| "LoC", "(0–100)" | README 出力 |
| "Presence\nGate", "PresenceGate", "absent", "60 s → 0" | presence.py / infer.py |
| "Camera Frame(every 5 s)" | as above |
| input frames (6 of the 12 shown: f00–f02, f09–f11, ellipsis between) | fetch: LoC/datasets/train/rec_20261116_055030/{1385..1440 step 5}.jpg, resized to 180 px → figure/art/f00–f11.jpg (top view, no face) |
| "12 frames, every 5 s", "t − 55 s", "t" | seq_len 12 × interval 5 s |
