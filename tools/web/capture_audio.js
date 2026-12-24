// 出音の大きさを控える。ブラウザ版の煙テスト（tools/web_smoke.py の筋書き tab）が、ページを開く前に差し込む。元は spikes/audio/web2/capture_audio.js。
// Pyxel（SDL）は、混ぜ終わった音を、ScriptProcessorNode の onaudioprocess の中で、出口の入れ物（outputBuffer）へ書く。その関数を包んで、書かれた後に読む。
// 音は、そのまま出口へ流れる（変えない）。画面の更新（requestAnimationFrame）とは別の合図で呼ばれるので、画面の更新が止まっていても、控え続ける。
//
// window.CP_AUDIO_LEVELS に、呼ばれるたびに、[控えた時刻（performance.now()。ms）, 大きさの平均（二乗の平均の平方根）, 山] を足す。
// 大きさは、16ビットの値の単位（いちばん大きい音が 32767）。1回が約23 ms（1,024個。毎秒44,100個）。
// 控えられなければ（ScriptProcessorNode を使わない版に替わった、など）、空のまま。道具は、空なら、合格にしない。
(() => {
  const FULL = 32767;
  const levels = [];
  window.CP_AUDIO_LEVELS = levels;
  const note = (samples) => {
    let sum = 0;
    let peak = 0;
    for (let i = 0; i < samples.length; i += 1) {
      const size = Math.abs(samples[i]);
      sum += size * size;
      if (size > peak) peak = size;
    }
    levels.push([performance.now(), Math.sqrt(sum / samples.length) * FULL, peak * FULL]);
  };
  const original = BaseAudioContext.prototype.createScriptProcessor;
  BaseAudioContext.prototype.createScriptProcessor = function (...args) {
    const node = original.apply(this, args);
    const real = Object.getOwnPropertyDescriptor(ScriptProcessorNode.prototype, "onaudioprocess");
    Object.defineProperty(node, "onaudioprocess", {
      configurable: true,
      get() {
        return real.get.call(node);
      },
      set(fill) {
        real.set.call(node, function (event) {
          fill.call(this, event);
          note(event.outputBuffer.getChannelData(0));
        });
      },
    });
    return node;
  };
})();
