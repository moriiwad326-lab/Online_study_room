/**
 * pages/record.js : LoC計測（#/record, #/record/add, #/record/<教材ID>）
 *
 *  #/record            … カテゴリごとの教材カード一覧＋教材の追加・新規記録ボタン
 *  #/record/add        … 教材を追加（バーコード／独自教材。pages/materialAdd.js）
 *  #/record/<教材ID>   … LoC計測モード（カメラ＋リアルタイムLoC）
 *  カメラを使わない記録（ストップウォッチ・手動入力）は #/input（pages/input.js）
 *
 *  教材は最初は1冊もなく、ユーザーが自分で追加する。
 *
 *  計測中に別の画面へ移ろうとすると、app.js が「LoC計測を中断しますか？」と確かめる（shouldConfirmLeave）。
 *  ページを閉じる・再読み込みするときは beforeunload でブラウザ標準の確認を出す。
 *
 *  推論サーバーにつながらない・切れたときは、その旨を出して LoC なしで時間だけ計り続ける
 *  （「再接続」でつなぎ直せる）。LoC が1つも届かなかった計測は LoC なしの記録になる。
 *
 *  iOS / iPadOS の Safari では、video に映像をつないだだけでは再生が始まらず、プレビューが黒いままになる
 *  ことがある（非表示の要素につないだとき・アプリを切り替えて戻ったときなど）。そこで、計測画面を
 *  表示してから映像をつなぎ、play() を明示的に呼ぶ。再生できなければ「タップして映像を表示」を出す。
 *  画面に戻ったときに止まっていれば再生し直し、カメラが切れていれば開き直す（ver1.3）。
 *
 *  「プレビューを共有」をオンにすると、カメラ映像の小さな静止画を「いま勉強中」の状態と一緒に約5秒ごとに
 *  送り、相互フォローの人のタイムラインに出る（ver1.3）。計測を始めるたびにオフから始まり、
 *  一時停止中は送らない。
 */

import { el, esc, formatClock, formatDuration, clampLoc, locLevelClass, toast, openModal, average, thumbHtml } from "../utils.js";
import { icon } from "../icons.js";
import { createRealtimeLocChart } from "../charts.js";
import { LocClient, LOC_STATUS, statusLabel } from "../locClient.js";
import * as store from "../store.js";
import { renderAdd } from "./materialAdd.js";
import { stopwatchBannerHtml } from "./input.js";

export const meta = { title: "LoC計測" };

/* LoC が低い状態が続いたときの自動一時停止（継続時間を 0 に戻して止める） */
const LOW_LOC = 15;              // これを下回ると「集中していない」とみなす
const LOW_LIMIT_SEC = 5 * 60;    // その状態がこれだけ続いたら一時停止する
const ZERO_LIMIT_SEC = 60;       // LoC が 0（席を離れているなど）のままこれだけ続いたら一時停止する
const RESUME_LOC = 30;           // 一時停止後、これより上に戻ったら 0 から数え直す
const LIVE_INTERVAL_MS = 5000;   // フォロワーの「いま勉強中」に今の状態を送る間隔（LoC も約5秒ごとに届く）
const LIVE_RECENT_MAX = 60;      // 「いま勉強中」に見せる直近の LoC の点数（5秒ごとで5分ぶん）
const PREVIEW_MAX_SIDE = 320;    // 共有するプレビューの静止画の長いほうの辺（px）
const PREVIEW_QUALITY = 0.6;     // その JPEG の品質

/*
 * 使うカメラ。最後に選んだものを覚えておく。
 *   user        … 内カメラ（facingMode: "user"）
 *   environment … 外カメラ（facingMode: "environment"。iPhone では広角のメインカメラ）
 *   ultrawide   … 外カメラの超広角。facingMode では選べないので、enumerateDevices の
 *                 ラベル（iPhone の Safari では「背面超広角カメラ」/ "Back Ultra Wide Camera"）
 *                 から探して deviceId で開く
 */
const FACING_KEY = "onsta.cameraFacing";
const FACING_LABEL = { user: "内カメラ", environment: "外カメラ", ultrawide: "超広角カメラ" };
const FACING_ORDER = ["user", "environment", "ultrawide"];
const ULTRA_WIDE_RE = /ultra\s*wide|超広角/i;
const VIDEO_SIZE = { width: { ideal: 1280 }, height: { ideal: 720 } };

function loadFacing() {
  try {
    const saved = localStorage.getItem(FACING_KEY);
    return FACING_ORDER.includes(saved) ? saved : "user";
  } catch {
    return "user";
  }
}

function saveFacing(facing) {
  try { localStorage.setItem(FACING_KEY, facing); } catch { /* 保存できなくても計測は続ける */ }
}

const getVideo = (video) => navigator.mediaDevices.getUserMedia({ video, audio: false });

/**
 * iOS / iPadOS の Safari でカメラ映像をページの中で再生できるようにする。
 * HTML の属性だけでは効かないことがあるので、プロパティでも消音・インライン再生を指定する。
 */
function prepareVideo(video) {
  video.muted = true;
  video.defaultMuted = true;
  video.autoplay = true;
  video.playsInline = true;
  video.setAttribute("muted", "");
  video.setAttribute("playsinline", "");
  video.setAttribute("webkit-playsinline", "");
}
const stopStream = (stream) => stream.getTracks().forEach((track) => track.stop());

/** 超広角カメラを探す。ラベルはカメラの許可を得るまで空なので、許可前は見つからない */
async function findUltraWide() {
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    return devices.find((d) => d.kind === "videoinput" && ULTRA_WIDE_RE.test(d.label)) || null;
  } catch {
    return null;
  }
}

/**
 * 指定したカメラを開く。ideal 指定なので、外カメラの無い PC などでは使えるカメラが開く。
 * 超広角が無い端末で ultrawide を選んだときは、普通の外カメラで開く。
 * @returns {Promise<{stream: MediaStream, facing: string}>} facing は実際に開いたカメラ
 *          （ブラウザが向きを教えてくれないときは要求した向き）
 */
async function openCamera(facing) {
  if (facing === "ultrawide") {
    // 許可済みならラベルが読めるので直接開く。未許可ならまず外カメラを開いて許可をもらう
    let ultra = await findUltraWide();
    if (ultra) return { stream: await getVideo({ deviceId: { exact: ultra.deviceId }, ...VIDEO_SIZE }), facing };

    const stream = await getVideo({ facingMode: { ideal: "environment" }, ...VIDEO_SIZE });
    ultra = await findUltraWide();
    if (!ultra) return { stream, facing: actualFacing(stream, "environment") };
    if (stream.getVideoTracks()[0]?.getSettings().deviceId === ultra.deviceId) return { stream, facing };
    stopStream(stream); // 2台同時に開けない端末が多いので、先に閉じる
    return { stream: await getVideo({ deviceId: { exact: ultra.deviceId }, ...VIDEO_SIZE }), facing };
  }

  const stream = await getVideo({ facingMode: { ideal: facing }, ...VIDEO_SIZE });
  return { stream, facing: actualFacing(stream, facing) };
}

function actualFacing(stream, requested) {
  const actual = stream.getVideoTracks()[0]?.getSettings().facingMode;
  return actual === "user" || actual === "environment" ? actual : requested;
}

/** この端末で切り替えられるカメラの一覧（計測中の切替ボタン用）。カメラの許可を得たあとに呼ぶ */
async function availableFacings() {
  try {
    const cams = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput");
    if (cams.length < 2) return [];
    const ultra = cams.some((d) => ULTRA_WIDE_RE.test(d.label));
    return ultra ? FACING_ORDER : ["user", "environment"];
  } catch {
    return [];
  }
}

/* 自動一時停止の理由ごとの案内 */
const AUTO_PAUSE_MESSAGE = {
  zero: `LoCが0の状態が${ZERO_LIMIT_SEC / 60}分続いたため、計測を一時停止しています。`,
  low: `LoCが${LOW_LOC}未満の状態が${LOW_LIMIT_SEC / 60}分続いたため、計測を一時停止しています。`,
};

export async function render(ctx) {
  // add なら教材の追加、教材IDが付いていれば計測画面、なければ一覧画面
  if (ctx.param === "add") return renderAdd(ctx);
  return ctx.param ? renderMeasure(ctx) : renderList(ctx);
}

/* =========================================================
   1. 教材一覧
   ========================================================= */

function renderList(ctx) {
  const groups = store.getMaterialsBySubject();
  const count = store.getMaterials().length;

  const node = el(`
    <div>
      <div class="notice loc-intro">
        ${icon("loc", 20)}
        <div>
          <div class="u-bold">教材を選んで LoC計測を始めましょう</div>
          <div class="u-small u-muted">カメラで手元を写し、AI が集中度（LoC）を 0〜100 で推定します。
            <a class="link-btn" href="#/help">LoC とは？</a></div>
        </div>
      </div>
      <div class="u-spread" style="margin-bottom:14px">
        <span class="u-small u-weak">${count ? `${count}冊の教材` : ""}</span>
        <a class="btn btn--ghost btn--sm" href="#/record/add">${icon("plus", 16)}教材を追加</a>
      </div>
    </div>
  `);
  // ストップウォッチが動いていれば、記録の入力に戻る入口を一番上に出す
  const banner = stopwatchBannerHtml();
  if (banner) node.prepend(el(banner));

  // 教材がまだ無いときは追加の案内だけを出す
  if (count === 0) {
    node.appendChild(el(`
      <section class="card empty-state">
        <div class="empty-state__icon">${icon("book", 30)}</div>
        <h2 class="empty-state__title">まだ教材がありません</h2>
        <p class="u-muted">使っている参考書や問題集を追加して、教材ごとに学習を記録しましょう。</p>
        <div class="empty-state__actions">
          <a class="btn" href="#/record/add">${icon("camera", 18)}バーコードで追加</a>
          <a class="btn btn--ghost" href="#/record/add?tab=custom">${icon("book", 18)}独自教材を追加</a>
        </div>
      </section>
    `));
    return { node };
  }

  groups.forEach((group) => {
    const section = el(`
      <section class="section">
        <div class="section__head">
          <span class="subject-chip" style="--chip-color:${group.color}">${esc(group.name)}</span>
          <span class="u-small u-weak">${group.materials.length}冊</span>
        </div>
        <div class="grid-auto"></div>
      </section>
    `);

    const grid = section.querySelector(".grid-auto");
    group.materials.forEach((m) => {
      grid.appendChild(el(`
        <a class="material-card" href="#/record/${m.id}">
          ${thumbHtml(m, "thumb--sm")}
          <div>
            <div class="material-card__title">${esc(m.title)}</div>
            <div class="material-card__meta">${esc(group.name)}</div>
          </div>
        </a>
      `));
    });

    node.appendChild(section);
  });

  // 右下のフローティングボタン（カメラを使わずにストップウォッチ・手動入力で記録する）
  node.appendChild(el(`<a class="fab" href="#/input">${icon("clock", 20)}記録の入力</a>`));

  return { node };
}

/* =========================================================
   2. 計測画面
   ========================================================= */

function renderMeasure(ctx) {
  const material = store.getMaterial(ctx.param);

  // 消した教材や他の人の教材の URL を開いたとき
  if (material.missing || !store.getMaterials().some((m) => m.id === material.id)) {
    return {
      node: el(`
        <div>
          <a class="u-small u-muted" href="#/record">&larr; 教材一覧にもどる</a>
          <div class="empty">この教材は見つかりませんでした</div>
        </div>`),
    };
  }

  const node = el(`
    <div>
      <a class="u-small u-muted" href="#/record">&larr; 教材一覧にもどる</a>

      <!-- 教材の情報 -->
      <section class="card" style="margin-top:10px">
        <div class="u-row" style="gap:12px">
          ${thumbHtml(material, "thumb--sm")}
          <div style="flex:1;min-width:0">
            <div class="u-bold">${esc(material.title)}</div>
            <div class="u-small u-weak">${esc(material.subjectName)}${material.isbn ? `　ISBN ${esc(material.isbn)}` : ""}</div>
          </div>
          <button class="btn btn--ghost btn--sm" type="button" data-act="delete-material">削除</button>
        </div>
      </section>

      <!-- 開始前：カメラ利用の説明と同意 -->
      <section class="card" data-view="intro">
        <h2 class="card__title">LoC計測モード</h2>
        <p class="u-small u-muted" style="margin-bottom:10px">
          Webカメラで手の動きをとらえ、集中度（LoC：0〜100）をリアルタイムに推定します。
        </p>
        <div class="notice" style="margin-bottom:12px">
          <strong>計測中の映像はデータとして保存されます。</strong><br>
          LoC推論AIの学習用データとして保存されます。
          第三者への提供は行いません。計測はいつでも停止できます。
        </div>
        <label class="checkbox" style="margin-bottom:12px">
          <input type="checkbox" data-consent>
          <span>上記の内容を理解し、カメラの使用に同意します</span>
        </label>
        <div class="field__label">使うカメラ</div>
        <div class="segmented" role="radiogroup" aria-label="使うカメラ" style="max-width:420px">
          <button class="segmented__item" type="button" role="radio" data-facing="user">内カメラ</button>
          <button class="segmented__item" type="button" role="radio" data-facing="environment">外カメラ</button>
          <button class="segmented__item" type="button" role="radio" data-facing="ultrawide">超広角</button>
        </div>
        <p class="u-small u-weak" style="margin:-4px 0 12px">
          机の手元が写るものを選んでください。計測中にも切り替えられます（スマホ・タブレットなど、カメラが2台以上ある端末）。
          超広角は iPhone など背面に超広角カメラがある端末で使えます。無い端末では普通の外カメラになります。
        </p>
        <div class="u-row" style="flex-wrap:wrap">
          <button class="btn" type="button" data-act="start" disabled>${icon("camera", 18)}LoC計測を開始</button>
          <a class="btn btn--ghost" href="#/input/${material.id}">${icon("clock", 18)}カメラを使わず記録</a>
        </div>
        <div data-intro-error style="margin-top:12px"></div>
      </section>

      <!-- 計測中：カメラ映像の上に継続時間・LoC・推移を重ねる -->
      <section class="card u-hidden" data-view="measure">
        <h2 class="card__title">計測中</h2>

        <div class="stage" data-camera>
          <video playsinline webkit-playsinline muted autoplay data-video></video>
          <div class="stage__off u-hidden" data-camera-off>プレビュー・LoC 非表示中</div>
          <button class="stage__tap u-hidden" type="button" data-tap-play>
            ${icon("play", 28)}<span>タップして映像を表示</span>
          </button>

          <div class="stage__top">
            <div>
              <div class="stage__label">継続時間</div>
              <div class="stage__timer tabular" data-timer>00:00:00</div>
              <div class="stage__sub tabular">合計 <span data-total>00:00:00</span></div>
            </div>
            <div class="stage__badges">
              <span class="status" data-status>待機中</span>
              <span class="status status--share u-hidden" data-share-badge>${icon("share", 14)}共有中</span>
            </div>
          </div>

          <div class="stage__bottom">
            <div class="stage__chart"><canvas data-loc-chart></canvas></div>
            <div class="stage__loc">
              <div class="stage__label">現在のLoC</div>
              <div class="stage__loc-num loc-color is-loc-mid tabular" data-loc-num>--</div>
              <div class="stage__sub u-hidden" data-loc-warmup></div>
            </div>
          </div>
        </div>

        <div class="u-row" style="margin-top:12px;flex-wrap:wrap">
          <button class="btn btn--ghost" type="button" data-act="pause">${icon("pause", 18)}一時停止</button>
          <button class="btn btn--danger" type="button" data-act="finish">${icon("stop", 18)}終了して記録</button>
          <div class="u-row" style="margin-left:auto;gap:8px;flex-wrap:wrap">
            <button class="btn btn--ghost btn--sm" type="button" data-act="toggle-share" aria-pressed="false">
              ${icon("share", 16)}<span>プレビューを共有</span>
            </button>
            <button class="btn btn--ghost btn--sm u-hidden" type="button" data-act="switch-camera">
              ${icon("camera", 16)}<span>外カメラに切替</span>
            </button>
            <button class="btn btn--ghost btn--sm" type="button" data-act="toggle-preview">
              ${icon("eyeOff", 16)}<span>プレビューとLoCを隠す</span>
            </button>
          </div>
        </div>
        <div class="notice notice--warn u-hidden" data-auto-paused style="margin-top:12px"></div>
        <div data-measure-error style="margin-top:12px"></div>
      </section>
    </div>
  `);

  /* ---- 画面の状態 ---- */
  const state = {
    elapsedSec: 0,      // 継続時間。一時停止中は増えず、自動一時停止でリセットされる
    totalSec: 0,        // 記録する学習時間。一時停止中は増えない
    paused: false,      // 手動の一時停止（終了確認中も含む）
    autoPaused: false,  // LoC が低い／0 の状態が続いたことによる一時停止
    lastLoc: null,      // 直近に受け取った LoC
    lowSec: 0,          // LoC が LOW_LOC 未満のまま経過した秒数
    zeroSec: 0,         // LoC が 0 のまま経過した秒数
    running: false,
    locSamples: [],     // 受け取った LoC をすべて残し、終了時の平均に使う
    stream: null,       // カメラの MediaStream
    facing: loadFacing(), // 使うカメラ（"user" 内カメラ / "environment" 外カメラ / "ultrawide" 超広角）
    facings: [],        // 計測中に切り替えられるカメラ（切替ボタンはこの順に回す）
    switching: false,   // カメラの切り替え中
    client: null,       // LocClient
    chart: null,        // リアルタイム折れ線
    timer: null,        // 1秒ごとのタイマー
    locStatus: null,    // LocClient の接続状態（LOC_STATUS）
    liveLoc: null,      // 推論サーバーから受け取った直近の LoC（切れたら null に戻す）
    liveRecent: [],     // フォロワーに見せる直近の LoC（最大 LIVE_RECENT_MAX 点）
    liveTimer: null,    // 「いま勉強中」を送るタイマー
    playWatch: null,    // 映像が止まっていないか見張るタイマー（iOS 対策）
    sharePreview: false, // 相互フォローの人にプレビューの静止画を見せる（計測ごとにオフから始める）
    previewCanvas: null, // 共有する静止画を描く canvas
  };

  /* ---- 要素の取り出し ---- */
  const q = (sel) => node.querySelector(sel);
  const introView = q('[data-view="intro"]');
  const measureView = q('[data-view="measure"]');
  const video = q("[data-video]");
  const locNum = q("[data-loc-num]");
  const timerEl = q("[data-timer]");
  const statusEl = q("[data-status]");
  const warmupEl = q("[data-loc-warmup]");
  const totalEl = q("[data-total]");
  const autoPausedEl = q("[data-auto-paused]");
  const tapPlayBtn = q("[data-tap-play]");
  const shareBadge = q("[data-share-badge]");
  prepareVideo(video);

  /* ---- 同意チェックで開始ボタンを有効化 ---- */
  const consent = q("[data-consent]");
  const startBtn = q('[data-act="start"]');
  consent.addEventListener("change", () => { startBtn.disabled = !consent.checked; });

  /* ---- 使うカメラの選択（開始前） ---- */
  const facingBtns = node.querySelectorAll("[data-facing]");
  function renderFacingChoice() {
    facingBtns.forEach((btn) => {
      const on = btn.dataset.facing === state.facing;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-checked", String(on));
    });
  }
  facingBtns.forEach((btn) => btn.addEventListener("click", () => {
    state.facing = btn.dataset.facing;
    saveFacing(state.facing);
    renderFacingChoice();
  }));
  renderFacingChoice();

  /** 切替ボタンで次に開くカメラ */
  function nextFacing() {
    const list = state.facings.length ? state.facings : ["user", "environment"];
    const i = list.indexOf(state.facing);
    return list[(i + 1) % list.length];
  }

  function renderSwitchLabel() {
    switchBtn.querySelector("span").textContent = `${FACING_LABEL[nextFacing()]}に切替`;
  }

  /**
   * カメラの映像を画面に出す。外カメラは鏡写しにしない（内カメラだけ鏡のように見せる）。
   * 計測画面を表示してから呼ぶ（iOS は表示されていない video を再生しないことがある）。
   */
  function showStream(stream, facing) {
    state.stream = stream;
    state.facing = facing;
    video.srcObject = stream;
    video.classList.toggle("is-rear", facing !== "user");
    renderSwitchLabel();
    // iOS では一時的に映像が止まる（ほかのアプリがカメラを使った等）と mute が来る。戻ったら再生し直す
    stream.getVideoTracks().forEach((track) => {
      track.addEventListener("unmute", () => { if (state.stream === stream) playVideo(); });
      track.addEventListener("ended", () => { if (state.stream === stream) recoverCamera(); });
    });
    playVideo();
  }

  /** video を再生する。自動で再生できなかったら（iOS の省電力モードなど）タップで再生してもらう */
  async function playVideo() {
    if (!state.stream) return;
    try {
      await video.play();
      tapPlayBtn.classList.add("u-hidden");
    } catch (err) {
      // 別の srcObject に替えたことで中断された（AbortError）ときは、次の play() に任せる
      if (err.name !== "AbortError") tapPlayBtn.classList.remove("u-hidden");
    }
  }
  tapPlayBtn.addEventListener("click", () => playVideo());

  /**
   * カメラを開き直す（ほかの画面・アプリから戻ったらカメラが切れていたとき）。
   * 映るものが同じとは限らないので、推論サーバーの窓も捨てて推定し直す。
   */
  let recovering = false;
  async function recoverCamera() {
    if (!state.running || recovering || state.switching || document.visibilityState !== "visible") return;
    recovering = true;
    try {
      const { stream, facing } = await openCamera(state.facing);
      if (!state.running) {
        stopStream(stream);
        return;
      }
      if (state.stream) stopStream(state.stream);
      showStream(stream, facing);
      resetLocDisplay();
      state.client?.restart();
    } catch (err) {
      toast(`カメラを起動し直せませんでした（${err.name}）。「終了して記録」で記録を保存できます`);
    } finally {
      recovering = false;
    }
  }

  /** 画面に戻ってきたとき、止まった映像を再生し直し、切れたカメラを開き直す */
  function onVisibilityChange() {
    if (!state.running || document.visibilityState !== "visible") return;
    const track = state.stream?.getVideoTracks()[0];
    if (!track || track.readyState === "ended") recoverCamera();
    else if (video.paused) playVideo();
  }

  function resetLocDisplay() {
    state.lastLoc = null;
    locNum.textContent = "--";
    locNum.className = "stage__loc-num loc-color is-loc-mid tabular";
  }

  /* ---- 教材の削除（学習記録は残し、教材名は「削除した教材」になる） ---- */
  q('[data-act="delete-material"]').addEventListener("click", async () => {
    const ok = await openModal({
      title: "この教材を削除しますか？",
      okLabel: "削除する",
      bodyHtml: `<p class="u-muted">「${esc(material.title)}」を教材一覧から削除します。
        これまでの学習記録は残りますが、教材名は「削除した教材」と表示されます。</p>`,
    });
    if (!ok) return;
    try {
      await store.deleteMaterial(material.id);
      toast("教材を削除しました");
      location.hash = "#/record";
    } catch (err) {
      toast(err.message);
    }
  });

  /* ---- 計測開始 ---- */
  startBtn.addEventListener("click", async () => {
    startBtn.disabled = true;

    // 1) カメラを起動する。失敗したら手動記録にフォールバックする。
    let opened;
    const requested = state.facing;
    try {
      opened = await openCamera(requested);
    } catch (err) {
      showIntroError(err);
      startBtn.disabled = false;
      return;
    }

    // 2) 画面を計測中に切り替えてから、映像をつないで再生する（iOS で黒いままにならないように）
    introView.classList.add("u-hidden");
    measureView.classList.remove("u-hidden");
    state.running = true;
    showStream(opened.stream, opened.facing);
    if (requested === "ultrawide" && opened.facing !== "ultrawide") {
      toast("超広角カメラが見つからなかったため、外カメラで計測します");
    }
    // カメラが2台以上ある端末だけ、計測中の切替ボタンを出す
    availableFacings().then((list) => {
      state.facings = list;
      switchBtn.classList.toggle("u-hidden", list.length < 2);
      renderSwitchLabel();
    });
    document.addEventListener("visibilitychange", onVisibilityChange);

    // 3) リアルタイムグラフを用意する（直近5分ぶん＝1秒×300点）
    state.chart = createRealtimeLocChart(q("[data-loc-chart]"), { maxPoints: 300, overlay: true });

    // 4) 推論サーバーにつないで LoC の取得を始める（つながらなくても時間は計り続ける）
    state.client = new LocClient({
      onLoc: ({ loc }) => {
        if (state.paused) return;
        const v = clampLoc(loc);
        state.lastLoc = v;
        warmupEl.classList.add("u-hidden");

        // 自動一時停止中も LoC は受け取り続け、戻ったら再開する
        if (state.autoPaused && v > RESUME_LOC) setAutoPaused(false);
        // 一時停止中の LoC は学習中のものではないので平均には入れない
        if (!state.autoPaused) state.locSamples.push(v);

        locNum.textContent = v;
        locNum.className = `stage__loc-num loc-color tabular ${locLevelClass(v)}`;
        state.chart.push(v, formatClock(state.totalSec));

        // フォロワーの「いま勉強中」に見せる LoC
        state.liveLoc = v;
        state.liveRecent.push(v);
        if (state.liveRecent.length > LIVE_RECENT_MAX) state.liveRecent.shift();
      },
      onStatus: (status, detail) => updateStatus(status, detail),
      // 推論サーバーは直近の映像が一定量たまるまで LoC を出せないので、その間の進み具合を出す
      onWarmup: ({ remaining, total, seconds }) => {
        if (remaining <= 0) return;
        warmupEl.textContent = `準備中 ${total - remaining}/${total}（最初のLoCまで約${seconds}秒）`;
        warmupEl.classList.remove("u-hidden");
      },
    });
    state.client.start({ video });

    // フォロワーのタイムラインの「いま勉強中」に、今の状態を送り続ける
    sendLive();
    state.liveTimer = setInterval(sendLive, LIVE_INTERVAL_MS);
    window.addEventListener("pagehide", store.endLive);
    // タブを閉じる・再読み込み・別のサイトへ移るときに、ブラウザの確認を出す
    window.addEventListener("beforeunload", confirmUnload);

    // 5) 経過時間のカウント
    state.timer = setInterval(() => {
      if (state.paused || state.autoPaused) return;

      // LoC が 0 または低いまま一定時間たったら、継続時間をリセットして一時停止する
      const loc = state.lastLoc;
      state.zeroSec = loc === 0 ? state.zeroSec + 1 : 0;
      state.lowSec = loc !== null && loc < LOW_LOC ? state.lowSec + 1 : 0;
      if (state.zeroSec >= ZERO_LIMIT_SEC) {
        setAutoPaused(true, "zero");
        return;
      }
      if (state.lowSec >= LOW_LIMIT_SEC) {
        setAutoPaused(true, "low");
        return;
      }

      state.elapsedSec += 1;
      state.totalSec += 1;
      renderTimers();
    }, 1000);
    // 映像が止まっていたら再生し直す（一時停止中も。タップを待っているときは何度も試さない）
    state.playWatch = setInterval(() => {
      if (state.switching || recovering) return; // カメラを開き直している途中
      if (video.paused && tapPlayBtn.classList.contains("u-hidden") && document.visibilityState === "visible") {
        playVideo();
      }
    }, 1000);
  });

  /** LoC による自動一時停止の切り替え（reason: "zero" | "low"） */
  function setAutoPaused(on, reason) {
    state.autoPaused = on;
    state.lowSec = 0;
    state.zeroSec = 0;
    if (on) {
      state.elapsedSec = 0;
      autoPausedEl.innerHTML = `${AUTO_PAUSE_MESSAGE[reason]}<br>
        LoCが${RESUME_LOC}より上に戻ると、継続時間を0から数え直します。`;
    }
    autoPausedEl.classList.toggle("u-hidden", !on);
    renderTimers();
  }

  /** 「いま勉強中」に出す今の状態を送る（失敗しても計測は続ける） */
  function sendLive() {
    if (!state.running) return;
    // 推論サーバーにつながっていないあいだは LoC なし（タイムラインには「LoC計測なし」と出る）
    const noLoc = state.locStatus !== LOC_STATUS.LIVE;
    let status = "studying";
    if (state.paused || state.autoPaused) status = "paused";
    else if (!noLoc && state.liveLoc === null) status = "warmup";
    store.updateLive({
      materialId: Number(material.id),
      status,
      elapsedSec: state.elapsedSec,
      loc: noLoc ? null : state.liveLoc,
      recent: noLoc ? [] : state.liveRecent,
      // 共有していない・一時停止中は送らない（送らなければサーバーは前の静止画を捨てる）
      preview: state.sharePreview && !state.paused ? capturePreview() : null,
    }).catch((err) => console.warn("[record] いま勉強中の状態を送れませんでした", err));
  }

  /** 共有するプレビューの静止画（JPEG の data URL）。映像がまだ来ていなければ null */
  function capturePreview() {
    if (video.readyState < 2 || !video.videoWidth) return null;
    const scale = Math.min(1, PREVIEW_MAX_SIDE / Math.max(video.videoWidth, video.videoHeight));
    const width = Math.round(video.videoWidth * scale);
    const height = Math.round(video.videoHeight * scale);
    if (!state.previewCanvas) state.previewCanvas = document.createElement("canvas");
    const canvas = state.previewCanvas;
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    // 内カメラは本人の画面と同じく鏡写しにする
    if (state.facing === "user") {
      ctx.translate(width, 0);
      ctx.scale(-1, 1);
    }
    ctx.drawImage(video, 0, 0, width, height);
    return canvas.toDataURL("image/jpeg", PREVIEW_QUALITY);
  }

  /* ---- プレビューの共有（相互フォローの人の「いま勉強中」に静止画を出す） ---- */
  const shareBtn = q('[data-act="toggle-share"]');
  function renderShare() {
    shareBtn.setAttribute("aria-pressed", String(state.sharePreview));
    shareBtn.classList.toggle("is-active", state.sharePreview);
    shareBtn.querySelector("span").textContent = state.sharePreview ? "共有をやめる" : "プレビューを共有";
    shareBadge.classList.toggle("u-hidden", !state.sharePreview);
  }
  shareBtn.addEventListener("click", async () => {
    if (!state.sharePreview) {
      const ok = await openModal({
        title: "プレビューを共有しますか？",
        okLabel: "共有する",
        bodyHtml: `<p class="u-muted">相互フォローの人のタイムライン「いま勉強中」に、カメラの映像を約5秒ごとの静止画で表示します。</p>
          <ul class="u-small u-muted share-terms">
            <li>見られるのは、あなたと相互にフォローしている人だけです</li>
            <li>この計測のあいだだけ共有します。いつでも「共有をやめる」で止められます</li>
            <li>一時停止中は共有しません</li>
            <li>共有した静止画は保存されず、計測を終えると見られなくなります</li>
          </ul>`,
      });
      if (!ok || !state.running) return;
    }
    state.sharePreview = !state.sharePreview;
    renderShare();
    sendLive(); // すぐに反映する（やめたときは、次の送信を待たずに静止画を消す）
    toast(state.sharePreview ? "プレビューの共有を始めました" : "プレビューの共有をやめました");
  });

  function renderTimers() {
    timerEl.textContent = formatClock(state.elapsedSec);
    totalEl.textContent = formatClock(state.totalSec);
  }

  /* ---- 一時停止・再開 ---- */
  const pauseBtn = q('[data-act="pause"]');
  pauseBtn.addEventListener("click", () => {
    state.paused = !state.paused;
    if (state.paused) {
      state.client?.pause();
      pauseBtn.innerHTML = `${icon("play", 18)}再開`;
    } else {
      state.client?.resume();
      pauseBtn.innerHTML = `${icon("pause", 18)}一時停止`;
    }
    if (state.sharePreview) sendLive(); // 一時停止中の映像は共有しない（すぐに消す）
  });

  /* ---- カメラの切り替え（計測中） ---- */
  const switchBtn = q('[data-act="switch-camera"]');
  switchBtn.addEventListener("click", async () => {
    if (state.switching || !state.stream) return;
    state.switching = true;
    switchBtn.disabled = true;

    const prev = state.facing;
    const next = nextFacing();
    // 2台同時に開けない端末が多いので、先に今のカメラを閉じる
    stopStream(state.stream);
    try {
      const { stream, facing } = await openCamera(next);
      if (!state.running) {
        stream.getTracks().forEach((track) => track.stop()); // 切り替え中に計測が終わった
        return;
      }
      showStream(stream, facing);
      saveFacing(facing);
      // 写っている場所が変わるので、推論サーバーの窓を捨てて最初から推定し直す
      resetLocDisplay();
      state.client?.restart();
      toast(`${FACING_LABEL[facing]}に切り替えました`);
    } catch (err) {
      // 切り替えられなかったら元のカメラに戻す
      toast(`${FACING_LABEL[next]}を起動できませんでした（${err.name}）`);
      try {
        const { stream, facing } = await openCamera(prev);
        if (state.running) showStream(stream, facing);
        else stream.getTracks().forEach((track) => track.stop());
      } catch {
        toast("カメラを起動できませんでした。計測を終了して記録してください");
      }
    } finally {
      state.switching = false;
      switchBtn.disabled = false;
    }
  });

  /* ---- プレビューの表示切り替え ---- */
  const previewBtn = q('[data-act="toggle-preview"]');
  previewBtn.addEventListener("click", () => {
    // 映像自体は止めない（止めると LoC が取れなくなるため）。映像・現在の LoC・グラフの見た目だけ隠す。
    const hidden = q("[data-camera]").classList.toggle("is-hidden");
    q("[data-camera-off]").classList.toggle("u-hidden", !hidden);
    previewBtn.innerHTML = hidden
      ? `${icon("eye", 16)}<span>プレビューとLoCを表示</span>`
      : `${icon("eyeOff", 16)}<span>プレビューとLoCを隠す</span>`;
  });

  /* ---- 終了して記録 ---- */
  q('[data-act="finish"]').addEventListener("click", async () => {
    state.paused = true;
    state.client?.pause();

    const durationMin = Math.max(1, Math.round(state.totalSec / 60));
    const avgLoc = state.locSamples.length ? Math.round(average(state.locSamples)) : null;

    const ok = await openModal({
      title: "この内容で記録しますか？",
      okLabel: "記録する",
      bodyHtml: `
        <div class="info-list" style="margin-bottom:12px">
          <div class="info-list__row"><span class="info-list__key">教材</span><span>${esc(material.title)}</span></div>
          <div class="info-list__row"><span class="info-list__key">学習時間</span><span>${formatDuration(durationMin)}</span></div>
          <div class="info-list__row"><span class="info-list__key">平均LoC</span><span>${avgLoc ?? "なし（推論サーバーに接続できなかったため）"}</span></div>
        </div>
        <div class="field">
          <label class="field__label" for="fin-memo">メモ（任意）</label>
          <textarea class="textarea" id="fin-memo" maxlength="200" placeholder="今日やったこと、気づいたことなど"></textarea>
        </div>`,
      onMount(root) {
        root.querySelector('[data-act="ok"]').addEventListener("click", () => {
          state.memo = root.querySelector("#fin-memo").value.trim();
        });
      },
    });

    if (!ok) {
      // キャンセルしたら計測を続ける
      state.paused = false;
      state.client?.resume();
      return;
    }

    try {
      await store.addRecord({
        materialId: material.id,
        durationMin,
        memo: state.memo || "",
        // グラフが重くならないよう、保存する LoC は最大60点に間引く
        locSeries: thin(state.locSamples, 60),
        source: "camera",
      });
    } catch (err) {
      // 計測の内容は捨てずに一時停止のままにして、もう一度「終了」で保存し直せるようにする
      toast(`記録を保存できませんでした（もう一度「終了」を押してください）：${err.message}`);
      return;
    }

    cleanup();
    toast("記録を保存しました");
    location.hash = "#/timeline";
  });

  /* ---- 表示の更新まわり ---- */

  function updateStatus(status, detail) {
    state.locStatus = status;
    statusEl.textContent = statusLabel(status);
    statusEl.className = "status";
    if (status === LOC_STATUS.LIVE) statusEl.classList.add("status--live");
    if (status === LOC_STATUS.ERROR) statusEl.classList.add("status--error");
    if (status !== LOC_STATUS.LIVE) warmupEl.classList.add("u-hidden");

    const box = q("[data-measure-error]");
    if (status === LOC_STATUS.ERROR) {
      // 届かなくなった LoC を出し続けない（自動一時停止の判定にも使わない）
      state.lastLoc = null;
      state.liveLoc = null;
      state.liveRecent = [];
      locNum.textContent = "--";
      locNum.className = "stage__loc-num loc-color is-loc-mid tabular";
      box.innerHTML = `
        <div class="notice notice--error" role="alert">
          <strong>推論サーバーに接続できませんでした。</strong>${detail && !detail.startsWith("推論サーバーに接続できません") ? `（${esc(detail)}）` : ""}<br>
          LoC は推定されませんが、学習時間の計測は続けています。このまま「終了して記録」すると LoC なしで記録されます。
        </div>`;
      const btn = el(`<button class="btn btn--sm" type="button" style="margin-top:8px">${icon("loc", 16)}再接続</button>`);
      btn.addEventListener("click", () => {
        if (!state.running) return;
        box.innerHTML = "";
        state.client?.restart();
      });
      box.appendChild(btn);
    } else if (status === LOC_STATUS.LIVE) {
      box.innerHTML = "";
    }
  }

  /** カメラが使えなかったときの案内 */
  function showIntroError(err) {
    const reason = {
      NotAllowedError: "カメラの使用が許可されませんでした。",
      NotFoundError: "カメラが見つかりませんでした。",
      NotReadableError: "カメラが他のアプリで使用中の可能性があります。",
    }[err.name] || `カメラを起動できませんでした（${err.name}）。`;

    const box = q("[data-intro-error]");
    box.innerHTML = `
      <div class="notice notice--warn">
        ${esc(reason)}<br>
        カメラを使わずに、ストップウォッチや手動入力で記録することもできます。
      </div>`;
    box.appendChild(el(`<a class="btn btn--sm" href="#/input/${material.id}" style="margin-top:8px">
      ${icon("clock", 16)}ストップウォッチ・手動入力で記録する</a>`));
  }

  /** 計測中にページを離れようとしたとき（文言はブラウザが決めるので変えられない） */
  function confirmUnload(e) {
    if (!state.running) return;
    e.preventDefault();
    e.returnValue = "";  // 古いブラウザ向け
  }

  /** タイマー・カメラ・WebSocket をすべて止める */
  function cleanup() {
    if (state.running) store.endLive();
    state.running = false;
    clearInterval(state.timer);
    clearInterval(state.liveTimer);
    clearInterval(state.playWatch);
    window.removeEventListener("pagehide", store.endLive);
    window.removeEventListener("beforeunload", confirmUnload);
    document.removeEventListener("visibilitychange", onVisibilityChange);
    state.client?.stop();
    state.chart?.destroy();
    state.stream?.getTracks().forEach((track) => track.stop());
    state.stream = null;
  }

  // 計測中は、アプリの中で別の画面へ移る前に確かめてもらう（app.js）
  return { node, destroy: cleanup, shouldConfirmLeave: () => state.running };
}

/**
 * 配列を最大 max 個に間引く（等間隔に抜き出す）。
 * 例: 600点の計測結果 -> 60点のスパークライン用データ
 */
function thin(values, max) {
  if (values.length <= max) return values;
  const step = values.length / max;
  const out = [];
  for (let i = 0; i < max; i++) out.push(values[Math.floor(i * step)]);
  return out;
}
