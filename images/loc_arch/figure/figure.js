// LoC inference architecture (flat CS block diagram, left -> right).
import * as D from '../engine/cs.js';
export const figure = { width: 183, height: 52, name: 'loc_architecture', format: 'journal' };

const JP = "Arial, 'Yu Gothic', 'Hiragino Sans', Meiryo, sans-serif";
const INK = '#333333', BW = 0.6, AW = 0.7;
const K = {
  img: { fill: '#D9E7F5', dark: '#2B649C' },
  hand: { fill: '#FBE3CB', dark: '#B4600F' },
  tmp: { fill: '#E6DEF3', dark: '#5E4596' },
  ctx: { fill: '#EDEDED', dark: '#6E6E6E' },
};

export default function draw(F, L) {
  const R = F.root;
  const T = (x, y, s, o = {}) => L.text(R, x, y, s, { family: JP, size: 7.5, anchor: 'middle', valign: 'middle', ...o });
  const dim = (x, y, s, k) => T(x, y, s, { size: 6.5, color: k.dark });
  const box = (name, x, y, w, h, label, k, o = {}) =>
    D.box(R, x, y, w, h, { label, fill: k.fill, stroke: INK, width: BW, r: 2.5, size: 7.5, family: JP, color: '#111', F, name, ...o });
  const link = (a, b, o = {}) => D.link(R, a, b, { F, outline: BW, outline0: BW, width: AW, head: 3, relate: true, ...o });

  const yI = 62, yH = 116, yM = 89; // image row, hand row, merged row (centres)

  // ---- per-frame region (drawn first so arrows sit on top) ----
  D.repeatFrame(R, 74, 37, 202, 106, { label: false, fill: '#FAFAFA', stroke: '#9A9A9A', width: 0.5, dash: '2 1.5', r: 5 });
  T(80, 44, 'フレームごと', { anchor: 'start', size: 6.5, color: '#6E6E6E' });

  // ---- input: a stack of camera frames ----
  for (let k = 2; k >= 0; k--) {
    const x = 8 + 5 * k, y = 70 - 5 * k;
    L.rect(R, x, y, 42, 32, { fill: k ? '#E4E4E4' : '#F4F1EA', stroke: INK, width: BW, r: 1.5 });
  }
  // desk-top view glyph on the front frame: notebook + pen
  L.rect(R, 15, 76, 22, 17, { fill: '#FFFFFF', stroke: '#8A8A8A', width: 0.4, r: 0.8 });
  for (let i = 0; i < 4; i++) L.line(R, [18, 80 + 3.3 * i], [34, 80 + 3.3 * i], { stroke: '#B8B8B8', width: 0.35 });
  L.line(R, [33, 91], [44, 83], { stroke: K.hand.dark, width: 1.4, cap: 'round' });
  F.anchor('in', R, 60, 86);
  T(32, 113, 'カメラ画像', {});
  T(32, 123, '5 s ごと', { size: 6.5, color: '#555' });

  // ---- image branch ----
  box('cnx', 92, yI - 11, 72, 22, 'ConvNeXt-Tiny', K.img, { badge: 'snowflake', badgeAt: 'right', badgeSize: 6.5, badgeColor: K.img.dark, labelAt: [0.43, 0.5] });
  box('pi', 196, yI - 9, 42, 18, '射影 MLP', K.img);
  // ---- hand branch ----
  box('mph', 92, yH - 11, 72, 22, 'MediaPipe Hands', K.hand);
  box('ph', 196, yH - 9, 42, 18, '射影 MLP', K.hand);

  // input fan-out to both branches
  D.wire(R, [60, 86], [78, 86], { width: AW, stroke: INK });
  D.fork(R, [78, 86], ['cnx.left', 'mph.left'], { F, order: 'vh', radius: 2, outline: BW, width: AW, head: 3 });
  F.drew('in', 'cnx.left', 'flow'); F.drew('in', 'mph.left', 'flow');

  link('cnx.right', 'pi.left'); dim(185, yI + 6, '768', K.img);
  link('mph.right', 'ph.left'); dim(180, yH + 6, '162', K.hand);

  // concat
  D.opNode(R, 262, yM, 6, { op: '∥', width: BW, stroke: INK, fill: '#FFFFFF', F, name: 'cat' });
  D.elbow(R, 'pi.right', 'cat.top', { F, order: 'hv', outline0: BW, width: AW, head: 3, relate: true });
  D.elbow(R, 'ph.right', 'cat.bottom', { F, order: 'hv', outline0: BW, width: AW, head: 3, relate: true });
  dim(246, yI + 6, '128', K.img);
  dim(246, yH + 6, '64', K.hand);

  // ---- temporal part ----
  box('lstm', 318, yM - 15, 50, 30, 'LSTM\n単方向', K.tmp);
  link('cat.right', 'lstm.left');
  dim(297, yM - 6, '12 × 192', K.tmp);
  T(297, yM + 7, '直近 60 s', { size: 6.5, color: K.tmp.dark });

  box('head', 384, yM - 11, 38, 22, 'MLP\nヘッド', K.tmp);
  link('lstm.right', 'head.left'); dim(376, yM + 6, '256', K.tmp);

  D.opNode(R, 441, yM, 7.5, { op: 'σ', width: BW, stroke: INK, fill: K.tmp.fill, F, name: 'sig' });
  T(441, yM + 14, '× 100', { size: 6.5, color: K.tmp.dark });
  link('head.right', 'sig.left');

  // output
  T(484, yM, '**LoC**', { size: 11, family: JP });
  T(484, yM + 10, '0–100', { size: 6.5, color: '#555' });
  F.anchor('out', R, 468, yM);
  F.anchor('outTop', R, 484, yM - 8);
  link('sig.right', 'out', { outline: 0 });

  // ---- presence gate: bypass that forces LoC = 0 ----
  box('pres', 318, 13, 50, 18, '在席判定', K.ctx);
  D.route(R, [[178, yI], [178, 22], 'pres.left'], { F, width: 0.55, stroke: K.ctx.dark, head: 'fill', headLength: 3, gap1: BW / 2, relFrom: 'cnx.right', relTo: 'pres.left', relate: true });
  L.circle(R, 178, yI, 1.2, { fill: INK });
  D.route(R, ['pres.right', [484, 22], 'outTop'], { F, width: 0.55, stroke: K.ctx.dark, dash: '2 1.2', head: 'fill', headLength: 3, relate: true, kind: 'override' });
  T(425, 16, '不在 60 s → 0', { size: 6.5, color: K.ctx.dark });
}
