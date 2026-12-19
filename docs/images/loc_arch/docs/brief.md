# Brief

- Mode: design. Format: journal-style figure, 183 mm wide, for the repository README (rendered as SVG).
- Reader: a developer or reviewer reading the README, who knows CNNs/LSTMs but not this repo.
- Takeaway: **5秒おきのカメラ画像1枚ごとに「画像の意味特徴」と「手の特徴」を取り出して圧縮・結合し、直近12枚（60秒）を LSTM でまとめて LoC（0〜100）を回帰する。人が写っていなければ LoC = 0。**
- Key ideas:
  1. 「できるだけ無駄を省いた形」（ユーザーの指定）
  2. 2つの枝: ConvNeXt-Tiny（凍結, 768）と MediaPipe Hands（162）
  3. 各枝の直後に射影MLP（768→128, 162→64）、concat で 192
  4. 直近12フレーム（5 s × 12 = 60 s）の時系列を単方向 LSTM（256）で集約し、MLPヘッド → sigmoid×100
  5. 在席判定: ConvNeXt 特徴から判定し、60秒不在なら LoC = 0（モデルを通さない）
- Must not imply: ConvNeXt が学習されている（本番は凍結）; 双方向 LSTM; 生画像に直接 MLP; VLM（qwen）が推論時に動く（学習ラベル作成のみ）。
- Scope: 推論経路だけ。学習データ作成（VLM ラベリング）・サーバー/WebSocket 構成は README の別図が担う。
- Style: own choice — flat CS block diagram (pastel rounded boxes, thin dark arrows, dimension numbers on arrows), left→right pipeline; colour = one per branch (image blue, hand orange, fused/temporal violet, presence grey).
