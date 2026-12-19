// LoC inference architecture in the style of the Transformer figure (bottom -> top).
import * as D from '../engine/cs.js';
export const figure = { width: 100, height: 126, name: 'loc_architecture_tf', format: 'journal' };

const INK = '#1A1A1A', BW = 0.9, AW = 0.8;
const COL = {
  embed: '#FCE0E1',  // feature extractors (like "Embedding")
  ff: '#C3E7F5',     // MLPs (like "Feed Forward")
  attn: '#FDDCB3',   // temporal mixing (like "Attention")
  out: '#D3EBCF',    // output squashing (like "Softmax")
  side: '#DDDDF2',   // presence gate (like "Linear")
  frame: '#F2F2F2',
};

export default function draw(F, L) {
  const R = F.root;
  const T = (x, y, s, o = {}) => L.text(R, x, y, s, { size: 7.5, anchor: 'middle', valign: 'middle', color: INK, ...o });
  const dim = (x, y, s, anchor) => T(x, y, s, { size: 6.5, anchor, color: '#555' });
  const box = (name, cx, y, w, h, label, fill, o = {}) =>
    D.box(R, cx - w / 2, y, w, h, { label, fill, stroke: INK, width: BW, r: 2.5, size: 7.5, color: INK, F, name, ...o });
  const lk = { F, outline: BW, outline0: BW, width: AW, head: 3.4, relate: true };

  const cx = 130, xl = 85, xr = 175;

  // ---- per-frame block, repeated for each of the last 12 frames ----
  D.repeatFrame(R, 30, 150, 200, 128, { label: false, fill: COL.frame, stroke: INK, width: BW, r: 6 });
  const conn = L.group(R, { part: 'connectors' });

  box('hand', xl, 236, 80, 22, 'MediaPipe Hands', COL.embed);
  box('cnx', xr, 236, 80, 22, 'ConvNeXt-Tiny', COL.embed);
  box('pH', xl, 186, 80, 18, 'Projection MLP', COL.ff);
  box('pI', xr, 186, 80, 18, 'Projection MLP', COL.ff);
  D.opNode(R, cx, 166, 5.5, { op: '+', width: BW, stroke: INK, fill: '#FFFFFF', F, name: 'cat' });
  T(cx, 177, 'Concat', { size: 6.5, color: '#555' });

  // input and fan-out
  // the 12 input frames (dataset rec_20261116_055030, 1385-1440 s, 5 s apart), oldest left:
  // the first three and the last three, with an ellipsis for the six in between
  const tw = 26, tg = 4, th = tw * 320 / 180, slot = 32, ty = 294;
  const x0 = cx - (6 * tw + 4 * tg + slot) / 2;
  const xs = [0, 1, 2].map(k => x0 + k * (tw + tg)).concat([0, 1, 2].map(k => x0 + 3 * tw + 2 * tg + slot + k * (tw + tg)));
  [0, 1, 2, 9, 10, 11].forEach((f, k) => {
    L.image(R, `/figure/art/f${String(f).padStart(2, '0')}.jpg`, xs[k], ty, tw, { pxw: 180, pxh: 320 });
    L.rect(R, xs[k], ty, tw, th, { fill: 'none', stroke: INK, width: 0.4 });
  });
  D.ellipsis(R, cx, ty + th / 2, { n: 3, r: 1.3, gap: 4.5, dir: 'h', fill: INK });
  const xEnd = xs[5] + tw;
  L.brace(R, [x0, ty - 3], [xEnd, ty - 3], { depth: 5, side: -1, stroke: INK, width: AW });
  T(xs[0] + tw / 2, ty + th + 8, 't − 55 s', { size: 6.5, color: '#555' });
  T(xs[5] + tw / 2, ty + th + 8, 't', { size: 6.5, color: '#555' });
  T(cx, ty + th + 8, '12 frames, every 5 s');
  D.wire(conn, [cx, ty - 8], [cx, 268], { width: AW, stroke: INK });
  F.anchor('in', R, cx, 268);
  D.fork(conn, [cx, 268], ['hand.bottom', 'cnx.bottom'], { F, order: 'hv', radius: 3, outline: BW, width: AW, head: 3.4 });
  F.drew('in', 'hand.bottom', 'flow'); F.drew('in', 'cnx.bottom', 'flow');

  D.link(conn, 'hand.top', 'pH.bottom', lk); dim(xl - 4, 220, '162', 'end');
  D.link(conn, 'cnx.top', 'pI.bottom', lk); dim(xr - 4, 220, '768', 'end');
  D.elbow(conn, 'pH.top', 'cat.left', { ...lk, order: 'vh', outline: 0, radius: 3 }); dim(xl - 4, 176, '64', 'end');
  D.elbow(conn, 'pI.top', 'cat.right', { ...lk, order: 'vh', outline: 0, radius: 3 }); dim(xr + 4, 176, '128', 'start');

  // ---- temporal part ----
  box('lstm', cx, 90, 80, 28, 'LSTM\n(unidirectional)', COL.attn);
  D.link(conn, 'cat.top', 'lstm.bottom', { ...lk, outline0: 0 });
  dim(cx + 5, 134, '12 × 192', 'start');
  dim(cx + 5, 143, '(last 60 s)', 'start');

  box('head', cx, 60, 70, 16, 'MLP Head', COL.ff);
  D.link(conn, 'lstm.top', 'head.bottom', lk); dim(cx + 5, 83, '256', 'start');

  box('sig', cx, 34, 70, 14, 'Sigmoid × 100', COL.out);
  D.link(conn, 'head.top', 'sig.bottom', lk);

  T(cx, 11, 'LoC', { size: 9 });
  T(cx, 21, '(0–100)', { size: 7 });
  F.anchor('out', R, cx, 26.5);
  D.link(conn, 'sig.top', 'out', { ...lk, outline: 0 });

  // ---- presence gate: forces LoC = 0 when nobody is seen for 60 s ----
  box('pres', 245, 88, 56, 24, 'Presence\nGate', COL.side);
  L.circle(R, xr, 224, 1.3, { fill: INK });
  D.route(conn, [[xr, 224], [245, 224], 'pres.bottom'], { F, width: AW, stroke: INK, head: 'fill', headLength: 3.4, gap1: BW / 2, radius: 3, relFrom: 'cnx.top', relTo: 'pres.bottom', relate: true });
  F.anchor('outR', R, 148, 11);
  D.route(conn, ['pres.top', [245, 11], 'outR'], { F, width: AW, stroke: INK, dash: '2.4 1.6', head: 'fill', headLength: 3.4, radius: 3, relate: true, kind: 'override' });
  T(240, 47, 'absent', { size: 6.5, anchor: 'end', color: '#555' });
  T(240, 56, '60 s → 0', { size: 6.5, anchor: 'end', color: '#555' });
}
