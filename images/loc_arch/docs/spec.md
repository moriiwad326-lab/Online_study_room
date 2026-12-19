# Spec

**Structure:** pipeline (left → right = data flow and time order). One panel, no panel letter: a single README figure.

**Concepts considered**
- A. Flat pipeline: frame stack → two per-frame branches in a dashed "フレームごと" region → concat → LSTM → head → LoC, presence gate as a dashed bypass to the output. 5-s takeaway: yes; faithful; draws the state (dims on arrows); explains. **Kept.**
- B. Unrolled LSTM over 12 time steps with per-step feature columns. Shows time better (P1) but triples the marks; conflicts with the user's "無駄を省く". Dropped.

**Takeaway:** see brief.
**Size:** 183 mm × 62 mm
**Hero:** none, a software pipeline with no physical object (route=flat).

## Components
| Component | Label | Look | Source |
|---|---|---|---|
| input | カメラ画像 / 5 s ごと | 3 offset frame tiles (stack = sequence), small desk/notebook glyph | draw (L.rect) |
| ConvNeXt | ConvNeXt-Tiny + snowflake | blue pastel box | draw (D.box, badge snowflake) |
| Hands | MediaPipe Hands | orange pastel box | draw (D.box) |
| proj ×2 | 射影 MLP | smaller boxes, branch colour | D.box |
| concat | ∥ | op node | D.opNode |
| per-frame region | フレームごと | dashed rounded frame | D.repeatFrame label:false |
| LSTM | LSTM / 単方向 | violet box | D.box |
| head | MLP ヘッド | violet box | D.box |
| sigmoid | σ × 100 | op node text | D.opNode |
| output | LoC 0–100 | bold text with gauge bar | draw |
| presence | 在席判定 | grey box, dashed bypass | D.box, D.route dashed |

## Relations
| From | To | Kind | Drawn as |
|---|---|---|---|
| input | ConvNeXt, Hands | flow | D.link |
| ConvNeXt→proj→concat; Hands→proj→concat | flow | D.link with dims |
| concat → LSTM | flow, 12 × 192 | D.link |
| LSTM → head → σ → LoC | flow | D.link |
| ConvNeXt → presence → LoC | override | dashed grey route |

## Conventions
- Blue = image branch, orange = hand branch, violet = temporal/fused, grey = presence/context. Dimension numbers in the branch colour, 5 pt.

## Negative constraints
- No training-only parts (VLM, labels, loss). No "fine-tune" flame on ConvNeXt.
