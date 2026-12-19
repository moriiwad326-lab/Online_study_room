"""ablation_table.md（aggregate.py の出力）から LaTeX の表を2種類作る。

- ablation_convnext.tex : ViT 系の条件を入れない表（6条件）
- ablation_with_vit.tex : ViT 系（凍結 DeiT-Small / DeiT-Small FT）を入れた表（8条件）

各列の最良値は太字にする（その表に載っている条件の中で）。

    python LoC/tools/experiments/20261128_ablation/tables/make_tables.py
    cd LoC/tools/experiments/20261128_ablation/tables && xelatex ablation_convnext.tex && xelatex ablation_with_vit.tex
"""

from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "ablation_table.md"

# md の見出し → (短い名前, 表の行ラベル, ViT 系か)
CONDITIONS = {
    "フル構成（凍結 ConvNeXt + MediaPipe + LSTM 12枚）":
        ("full", r"フル構成（凍結 ConvNeXt + MediaPipe + LSTM 12枚）", False),
    "ConvNeXt 削除（MediaPipe + LSTM）": ("no_image", r"$-$ ConvNeXt（MediaPipe + LSTM）", False),
    "MediaPipe 削除（ConvNeXt + LSTM）": ("no_hand", r"$-$ MediaPipe（ConvNeXt + LSTM）", False),
    "LSTM 前画像 0 枚（seq_len=1）": ("seq1", r"$-$ LSTM 前画像（seq\_len=1）", False),
    "ConvNeXt をファインチューニング（stage 3・4）": ("finetune", r"ConvNeXt を FT（stage 3・4）", False),
    "ConvNeXt → 小型 CNN・スクラッチ学習": ("scratch", r"ConvNeXt → 小型 CNN（スクラッチ学習）", False),
    "凍結 ConvNeXt → 凍結 ViT（DeiT-Small）": ("vit_frozen", r"凍結 ConvNeXt → 凍結 DeiT-Small", True),
    "ViT（DeiT-Small）をファインチューニング（後半 6/12 ブロック）":
        ("vit_finetune", r"DeiT-Small を FT（後半 6/12 ブロック）", True),
}
GROUP = {"full": "基準", "no_image": "除去", "no_hand": "除去", "seq1": "除去",
         "finetune": "追加", "scratch": "追加", "vit_frozen": "置換", "vit_finetune": "置換"}
PRESENCE = {
    "凍結 ConvNeXt（現行 presence.pt）": ("凍結 ConvNeXt（現行）", False),
    "ファインチューニング後の ConvNeXt": ("FT 後の ConvNeXt", False),
    "スクラッチ小型 CNN": ("小型 CNN（スクラッチ）", False),
    "凍結 DeiT-Small（train で学習し直し）": ("凍結 DeiT-Small（train で再学習）", True),
    "ファインチューニング後の DeiT-Small": ("FT 後の DeiT-Small", True),
}


def md_tables(text: str) -> list[list[list[str]]]:
    """md 中の表を、見出し行と区切り行を除いた行のリストとして順に返す。"""
    tables, current = [], []
    for line in text.splitlines():
        if line.startswith("|"):
            current.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif current:
            tables.append(current[2:])
            current = []
    if current:
        tables.append(current[2:])
    return tables


def mean_sd(cell: str) -> tuple[float, float]:
    m, s = cell.split("±")
    return float(m), float(s)


def bold_best(values: list[float], higher_is_better: bool) -> list[bool]:
    best = max(values) if higher_is_better else min(values)
    return [v == best for v in values]


def fmt(text: str, bold: bool) -> str:
    return rf"\textbf{{{text}}}" if bold else text


def fmt_pm(value: tuple[float, float], digits: int, bold: bool) -> str:
    m, s = value
    return fmt(f"{m:.{digits}f}", bold) + rf"{{\scriptsize\,$\pm$\,{s:.{digits}f}}}"


def minus(text: str) -> str:
    """数値の負号を数式のマイナスにする。"""
    return re.sub(r"(?<![\w.])-(?=\d)", "$-$", text)


def ci(cell: str) -> str:
    return minus(cell.replace(", ", ",\\ "))


def main_table(rows, with_vit: bool) -> str:
    # md の列: 区分, 条件, MAE, gain, ACC±10, macro-F1, 最大MAE, RMSE, Pearson, ΔMAE
    picked = [(CONDITIONS[r[1]], r) for r in rows if with_vit or not CONDITIONS[r[1]][2]]
    columns = [(2, False, 2), (3, True, 2), (4, True, 3), (5, True, 3), (6, False, 2), (7, False, 2), (8, True, 3)]
    values = {c: [mean_sd(r[c]) for _, r in picked] for c, _, _ in columns}
    bold = {c: bold_best([v[0] for v in values[c]], hib) for c, hib, _ in columns}
    lines, previous_group = [], None
    for i, ((name, label, _), r) in enumerate(picked):
        group = GROUP[name]
        if previous_group is not None and group != previous_group:
            lines.append(r"\midrule")
        previous_group = group
        cells = [group, label] + [fmt_pm(values[c][i], d, bold[c][i]) for c, _, d in columns]
        cells.append("---" if r[9] == "—" else minus(r[9]))
        lines.append(" & ".join(cells) + r" \\")
    n = len(picked)
    caption = ("アブレーション実験の結果（test、シード 10 個の平均 $\\pm$ 標準偏差）"
               + ("。ViT 系（DeiT-Small）を含む" if with_vit else "。ViT 系は含まない"))
    return rf"""
\begin{{table}}[htbp]
\centering
\caption{{{caption}}}
\label{{tab:ablation-{'vit' if with_vit else 'convnext'}}}
\small
\begin{{adjustbox}}{{max width=\linewidth}}
\begin{{tabular}}{{llrrrrrrrr}}
\toprule
区分 & 条件 & MAE $\downarrow$ & 基準線との差 $\uparrow$ & ACC$\pm$10 $\uparrow$ & macro-F1 $\uparrow$
  & 動画最大 MAE $\downarrow$ & RMSE $\downarrow$ & Pearson $\uparrow$ & $\Delta$MAE \\
\midrule
{chr(10).join(lines)}
\bottomrule
\end{{tabular}}
\end{{adjustbox}}
\par\smallskip
\begin{{minipage}}{{0.97\linewidth}}\footnotesize
各列の最良値を太字で示す（この表の {n} 条件の中で）。
「基準線との差」は常に平均を出力する基準線の MAE から各条件の MAE を引いた値。
「動画最大 MAE」は test 14 本のうち最も MAE が大きい動画の値。
$\Delta$MAE はフル構成との MAE の差（負なら改善）。FT はファインチューニング。
\end{{minipage}}
\end{{table}}
"""


def bootstrap_table(rows, with_vit: bool) -> str:
    # md の列: 条件, MAE CI, ΔMAE CI, 符号反転割合, ACC±10 CI, ΔACC±10 CI
    lines = []
    for r in rows:
        name, label, is_vit = CONDITIONS[r[0]]
        if is_vit and not with_vit:
            continue
        cells = [label, ci(r[1]), "---" if r[2] == "—" else ci(r[2]),
                 "---" if r[3] == "—" else r[3], ci(r[4]), "---" if r[5] == "—" else ci(r[5])]
        lines.append(" & ".join(cells) + r" \\")
    return rf"""
\begin{{table}}[htbp]
\centering
\caption{{動画単位ブートストラップによる 95\% 信頼区間（test 14 本 $\times$ シード 10 個を重複ありで 10{{,}}000 回選び直し）}}
\small
\begin{{adjustbox}}{{max width=\linewidth}}
\begin{{tabular}}{{lccccc}}
\toprule
条件 & MAE & $\Delta$MAE（対フル） & 符号が逆になる割合 & ACC$\pm$10 & $\Delta$ACC$\pm$10（対フル） \\
\midrule
{chr(10).join(lines)}
\bottomrule
\end{{tabular}}
\end{{adjustbox}}
\par\smallskip
\begin{{minipage}}{{0.97\linewidth}}\footnotesize
動画とシードの選び直しは全条件で共通にしているので、$\Delta$ は対応のある比較。
「符号が逆になる割合」はブートストラップ標本のうち $\Delta$MAE の符号が平均と逆になった割合。
\end{{minipage}}
\end{{table}}
"""


def paired_table(rows, with_vit: bool) -> str:
    # md の列: 比べる条件, 基準の条件, 平均ΔMAE, ΔMAE CI, 符号反転割合, ΔACC±10 CI
    lines = []
    for r in rows:
        a, b = CONDITIONS[r[0]], CONDITIONS[r[1]]
        if (a[2] or b[2]) and not with_vit:
            continue
        lines.append(" & ".join([a[1], b[1], minus(r[2]), ci(r[3]), r[4], ci(r[5])]) + r" \\")
    return rf"""
\begin{{table}}[htbp]
\centering
\caption{{対応のある比較（同じブートストラップ標本で「比べる条件 $-$ 基準の条件」）}}
\small
\begin{{adjustbox}}{{max width=\linewidth}}
\begin{{tabular}}{{llcccc}}
\toprule
比べる条件 & 基準の条件 & 平均 $\Delta$MAE & $\Delta$MAE 95\% CI & 符号が逆になる割合 & $\Delta$ACC$\pm$10 95\% CI \\
\midrule
{chr(10).join(lines)}
\bottomrule
\end{{tabular}}
\end{{adjustbox}}
\end{{table}}
"""


def presence_table(rows, with_vit: bool) -> str:
    # md の列: 画像特徴, accuracy, 不在の検出率, 在席→不在の誤り
    picked = [(PRESENCE[r[0]][0], r) for r in rows if with_vit or not PRESENCE[r[0]][1]]
    columns = [(1, True), (2, True), (3, False)]
    values = {c: [mean_sd(r[c]) for _, r in picked] for c, _ in columns}
    bold = {c: bold_best([v[0] for v in values[c]], hib) for c, hib in columns}
    lines = [" & ".join([label] + [fmt_pm(values[c][i], 3, bold[c][i]) for c, _ in columns]) + r" \\"
             for i, (label, _) in enumerate(picked)]
    return rf"""
\begin{{table}}[htbp]
\centering
\caption{{在席判定器（presence）の test 成績（画像特徴ごと、平均 $\pm$ 標準偏差）}}
\small
\begin{{adjustbox}}{{max width=\linewidth}}
\begin{{tabular}}{{lrrr}}
\toprule
画像特徴 & accuracy $\uparrow$ & 不在の検出率 $\uparrow$ & 在席→不在の誤り $\downarrow$ \\
\midrule
{chr(10).join(lines)}
\bottomrule
\end{{tabular}}
\end{{adjustbox}}
\par\smallskip
\begin{{minipage}}{{0.6\linewidth}}\footnotesize
凍結特徴の判定器はシードによらないので標準偏差は 0。各列の最良値を太字で示す。
\end{{minipage}}
\end{{table}}
"""


def document(tables, with_vit: bool) -> str:
    main, presence_rows, boot, paired = tables
    title = "LoC アブレーション実験の結果" + ("（ViT 系を含む）" if with_vit else "（ViT 系を含まない）")
    body = main_table(main, with_vit) + bootstrap_table(boot, with_vit)
    pairs = paired_table(paired, with_vit)
    if "\\\\\n\\bottomrule" in pairs:  # 行が1つ以上あるとき
        body += pairs
    body += presence_table(presence_rows, with_vit)
    return rf"""% make_tables.py が ablation_table.md から生成。手で直さずスクリプトを直すこと。
% XeLaTeX でコンパイルする（LuaLaTeX なら documentclass の xelatex を lualatex に替える）。
\documentclass[xelatex,a4paper,landscape,ja=standard]{{bxjsarticle}}
\geometry{{margin=15mm}}
\usepackage{{booktabs}}
\usepackage{{adjustbox}}
\usepackage{{amsmath}}
\renewcommand{{\arraystretch}}{{1.15}}
\setlength{{\tabcolsep}}{{5pt}}
\pagestyle{{empty}}
\title{{{title}}}
\date{{2026 年 11 月 28 日〜12 月 1 日の実験}}
\begin{{document}}
\maketitle
\thispagestyle{{empty}}
{body}
\end{{document}}
"""


# 表1だけの PDF で使う行ラベル（除去は「〜 除去」、FT は書き下す）
TABLE1_LABELS = {
    "no_image": r"ConvNeXt 除去（MediaPipe + LSTM）",
    "no_hand": r"MediaPipe 除去（ConvNeXt + LSTM）",
    "seq1": r"LSTM 過去フレーム除去（seq\_len=1）",
    "finetune": r"ConvNeXt をファインチューニング（stage 3・4 のみ）",
    "vit_frozen": r"凍結 ConvNeXt → 凍結 ViT",
    "vit_finetune": r"ViT をファインチューニング（後半 6/12 ブロックのみ）",
}
# 表1では、小型 CNN（ConvNeXt を置き換えたモデル）を「置換」に、ConvNeXt の FT を「FT」に入れる
TABLE1_GROUPS = {"scratch": "置換", "finetune": "FT"}


def table1_only(rows, with_vit: bool) -> str:
    """表1だけの PDF 用。題名・注記なし、評価項目は Loss（=MAE）・ACC（=ACC±10）・F1（=macro-F1）。
    Loss の欄の括弧内に動画最大 Loss（動画ごとの最大 MAE の平均）を入れる。
    PDF は表の大きさに切り詰める（preview パッケージ）。"""
    picked = [(CONDITIONS[r[1]], r) for r in rows if with_vit or not CONDITIONS[r[1]][2]]
    # md の列番号, 大きいほど良いか, 小数桁
    columns = [(2, False, 2), (4, True, 3), (5, True, 3), (6, False, 2)]
    values = {c: [mean_sd(r[c]) for _, r in picked] for c, _, _ in columns}
    # ViT 系を含む表1は太字にしない（最良がすべて ViT の行になり、そこだけ目立つため）
    bold = {c: [False] * len(picked) if with_vit else bold_best([v[0] for v in values[c]], hib)
            for c, hib, _ in columns}
    lines, previous_group = [], None
    for i, ((name, label, _), _r) in enumerate(picked):
        group = TABLE1_GROUPS.get(name, GROUP[name])
        if previous_group is not None and group != previous_group:
            lines.append(r"\midrule")
        previous_group = group
        label = TABLE1_LABELS.get(name, label)
        worst = fmt(f"{values[6][i][0]:.2f}", bold[6][i])
        loss = fmt_pm(values[2][i], 2, bold[2][i]) + f"（{worst}）"
        cells = [group, label, loss] + [fmt_pm(values[c][i], d, bold[c][i]) for c, _, d in columns[1:3]]
        lines.append(" & ".join(cells) + r" \\")
    return rf"""% make_tables.py が ablation_table.md から生成。手で直さずスクリプトを直すこと。
% XeLaTeX でコンパイルする。
\documentclass[xelatex,a4paper,landscape,ja=standard]{{bxjsarticle}}
\usepackage{{booktabs}}
\usepackage{{amsmath}}
\usepackage[active,tightpage]{{preview}}
\setlength{{\PreviewBorder}}{{4pt}}
\renewcommand{{\arraystretch}}{{1.15}}
\setlength{{\tabcolsep}}{{6pt}}
\pagestyle{{empty}}
\begin{{document}}
\begin{{preview}}
\small
\begin{{tabular}}{{llrrr}}
\toprule
区分 & 条件 & Loss（動画最大 Loss） $\downarrow$ & ACC $\uparrow$ & F1 $\uparrow$ \\
\midrule
{chr(10).join(lines)}
\bottomrule
\end{{tabular}}
\end{{preview}}
\end{{document}}
"""


def main() -> None:
    tables = md_tables(SOURCE.read_text(encoding="utf-8"))
    assert len(tables) == 4, f"表の数が想定と違う: {len(tables)}"
    for with_vit, name in [(False, "ablation_convnext.tex"), (True, "ablation_with_vit.tex")]:
        (HERE / name).write_text(document(tables, with_vit), encoding="utf-8")
        print("wrote", HERE / name)
    for with_vit, name in [(False, "table1_convnext.tex"), (True, "table1_with_vit.tex")]:
        (HERE / name).write_text(table1_only(tables[0], with_vit), encoding="utf-8")
        print("wrote", HERE / name)


if __name__ == "__main__":
    main()
