// タブが隠れた形を作る。ブラウザ版の煙テスト（tools/web_smoke.py の筋書き tab）が、ページを開く前に、capture_audio.js の後ろに差し込む。
// ヘッドレスのブラウザでは、本物のタブを隠せない（どのページも、いつも見えている扱い）ので、アプリから見える所だけを、同じにする：
//   document.hidden と visibilityState を差し替え、document へ visibilitychange、window へ pagehide の合図を投げる
//   画面の更新（requestAnimationFrame）を止める。もう予約してある1回も、止めている間は、溜めておく（溜めないと、その1回の中で、Pyxelが、自分で音を
//   止めてしまい、アプリが止め忘れていても、無音になる）
// 予定は、先に置かれた window.CP_HIDE_TAB = {tick, ms}：tick の印（CP_PROBE_TICK）が tick になったら隠し、ms の後に戻す。
// 戻すときに、コンソールへ1行出す（合否は決めない）：
//   CP_HIDDEN_TAB {"hide_tick": 隠れた時の tick の印, "show_tick": 戻した時の tick の印, "hidden_ms": 隠れていた長さ, "kept": 溜めた、画面の更新の数,
//                  "levels": [[隠れた時からの ms, 大きさの平均, 山], …]}
//   kept が0なら、画面の更新を止められていない（隠している間に、Pyxelが、自分で更新と音を止めるので、tick の印だけでは分からない）。
//   levels は、隠れる 500 ms 前から、戻すまでの、出音の大きさ（capture_audio.js の控え）。
(() => {
  const BEFORE_MS = 500;
  const plan = window.CP_HIDE_TAB;
  const later = window.requestAnimationFrame.bind(window);
  let tick = 0;
  let hidden = false;
  let stopped = false;
  let kept = [];
  let started = false;

  window.requestAnimationFrame = (draw) => later((time) => (stopped ? kept.push(draw) : draw(time)));
  Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => (hidden ? "hidden" : "visible") });

  const hide = () => {
    const at = performance.now();
    const hideTick = tick;
    hidden = true;
    document.dispatchEvent(new Event("visibilitychange"));
    window.dispatchEvent(new Event("pagehide"));
    setTimeout(() => {
      const levels = window.CP_AUDIO_LEVELS.filter(([time]) => time >= at - BEFORE_MS).map(([time, rms, peak]) => [
        Math.round(time - at), Math.round(rms), Math.round(peak),
      ]);
      const line = { hide_tick: hideTick, show_tick: tick, hidden_ms: Math.round(performance.now() - at), kept: kept.length, levels };
      console.log(`CP_HIDDEN_TAB ${JSON.stringify(line)}`);
      hidden = false;
      document.dispatchEvent(new Event("visibilitychange"));
      stopped = false;
      const draws = kept;
      kept = [];
      for (const draw of draws) later(draw);
    }, plan.ms);
  };
  // アプリが、更新のたびに置く。更新の途中なので、ここでは画面の更新を止めるだけにして、合図は、Pythonが戻った後に投げる。
  Object.defineProperty(window, "CP_PROBE_TICK", {
    configurable: true,
    get: () => tick,
    set(value) {
      tick = value;
      if (!started && value >= plan.tick) {
        started = true;
        stopped = true;
        setTimeout(hide, 0);
      }
    },
  });
})();
