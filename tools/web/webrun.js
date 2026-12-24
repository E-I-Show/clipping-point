#!/usr/bin/env node
// ブラウザの実行役。ヘッドレスのChromiumでHTMLを開き、起きたことを集めて、結果をJSONに書く。
// 合否は決めない。決めるのは tools/web_smoke.py。元は spikes/web/tools/webrun.js。
//
//   node tools/web/webrun.js --html FILE --mirror DIR --json FILE
//                            [--init-script JS] [--until REGEX] [--watch-ms N] [--timeout-ms N] [--shot FILE]
//                            [--local-storage PREFIX] [--steps JSON --shot-dir DIR --regions JSON] [--phone 幅x高さ] [--look JSON]
//                            [--reload-init-script JS] [--window 幅x高さ]
//
//   --html FILE      開くHTML。書き換えずに、そのまま file:// で開く
//   --mirror DIR     ランタイムの写し（tools/web/fetch_runtime.py が組み立てた mirror/）
//   --json FILE      結果を書く先
//   --init-script JS ページのどのスクリプトよりも前に実行するJavaScript。値をHTMLの外から渡すのに使う
//                    （例：window.CP_PROBE = {"ticks": 660}; 名前と形は clipping_point/cp_app/web_bridge.py）
//   --until REGEX    この形のコンソールの行が出るまで待つ（完了の合図）
//   --watch-ms N     開始のクリックの後、少なくともこの間は見続ける（既定 0）
//   --timeout-ms N   全体の時間切れ（既定 90000）
//   --shot FILE      最後の画面（canvas）のPNGを保存する
//   --local-storage PREFIX  終わりに、ページの localStorage の、鍵が PREFIX で始まるものを全部読んで、結果に入れる
//                    （localStorage: {prefix, entries: {鍵: 値}, error}。読めなければ entries が null で、error に理由）
//   --steps JSON     開始のクリックの後に、順に行うこと。並びの1つは、どれか：
//                      {"at": ms, "key": 名, "hold": ms}  実物のキーを、hold の間、押して離す（名は、Playwright の keyboard のもの）
//                      {"at": ms, "shot": 名}             画面のPNGを <shot-dir>/<名>.png へ保存し、色の数と、1つ前の絵との違いを数える
//                      {"wait": tick数, "touch": [[指の番号, x, y], …]}  その時に触れている指の全部（ページの画素）。空なら、全部離す。前の手との差から、
//                                                        触れる、動く、離れるの出来事を、ブラウザへ投げる（ページの中で作った偽の出来事ではない）
//                      {"wait": tick数, "tap": [指の番号, x, y]}  ほかの指はそのままで、触れてすぐ離す（2つの出来事を続けて投げるので、間に更新がほとんど入らない）
//                      {"wait": tick数, "look": 名}       --look の要素の、見えているか、置き場所、最初の子の transform を控える
//                    at は、クリックからの時間。その時を過ぎていれば、すぐ行う（遅れた分は、詰めない）。押したままの間に、ほかの手は行えない。
//                    wait は、前の手の後に、アプリの更新が、それだけ進むまで待つ（tick の印 window.CP_PROBE_TICK で見る。印を置かせるには、入力の跡を頼む）。
//                    遅い環境でも、手と手の間に、アプリが必ず更新を回す。touch と tap と look は wait、key と shot は at を使う
//                    結果の steps に、touch と tap と look を行った時の tick の印を、行った順に入れる（{tick, touch か tap か look}）。look の値は、結果の looks に入れる
//                    結果の shots に、撮った順に入れる（{name, t, file, colors, ink, changed}。t は、実際に撮った時の、クリックからの時間。changed は、
//                    --regions の範囲ごとの、1つ前の絵と違う画素の数 {名: 数}。1枚目は null）。エラー表示が出たら、残りは行わない
//   --shot-dir DIR   --steps の絵の置き場（絵を撮る手があるときだけ要る。--regions も）
//   --regions JSON   --steps の絵の違いを数える範囲。{名: [x, y, 幅, 高さ]}（ページの画素。画面の拡大の分を掛けた値）
//   --phone 幅x高さ  スマホの形で開く（この大きさの画面、指で触れる端末。Pyxelが、画面上パッドを出す）。開始も、指で触れる
//   --look JSON      look の手で控える、要素の id の並び
//   --reload-init-script JS  1度目（--steps と --watch-ms まで）を終えたら、同じ文脈（localStorage が残る）で読み直し、2度目の開始のクリックまで行う。この JavaScript は、
//                    2度目にだけ、ページのどのスクリプトよりも前に実行する（空の文字列なら、何も差し込まない）。--steps と --watch-ms は1度目に、--until と
//                    --shot は2度目に効く。結果の promptAt、clickedAt、state、canvas、localStorage は、2度目のもの。1度目のものは、結果の first に入れる
//                    （{promptAt, clickedAt, state, localStorage}。読み直さなければ null）。1度目のエラー表示も、失敗に数え、そのときは読み直さない
//   --window 幅x高さ  窓の大きさ（既定は 960x720）。--phone とは、一緒に使えない
//
// ランタイムへの要求（https://kitao.dev/…）は、ランタイムの写し（--mirror）のファイルで応える。
// そこに無いファイルへの要求と、その外へ出る要求（ほかのホスト、ほかのファイル）は、通さずに失敗として記す。
// 集める失敗の種類（failures[].kind）：
//   no_start_prompt  開始の表示（img#pyxel-prompt）が出ない。ランタイムが読み込めていない
//   unresponsive     ページへの問い合わせが返らない（Pythonが主スレッドを握ったまま、など）
//   error_overlay    Pyxelのエラー表示（#pyxel-error-overlay）がある。Pythonの例外
//   fatal_error      window.pyxelContext.hasFatalError
//   console_error    種類が error のコンソールの行
//   page_error       ページの中の、捕まえられなかった例外
//   outside_mirror   ランタイムの写しの外への要求
//   not_in_mirror    ランタイムの写しに無いファイルへの要求
//   request_failed   読み込みの失敗
//   http_status      400以上の応答
// 完了の合図が出たか（untilAt）と、画面の画素（canvas）は、失敗に数えずに値だけ書く。
// ページが返らないときも、そこまでに集めた分のJSONを書いてから、ブラウザを閉じる（閉じられなければ、そのまま終わる）。
// 終了コード：0＝結果のJSONを書いた、2＝使い方の誤りか、途中で止まった（JSONは書いていない）。
const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const { pathToFileURL } = require("url");
const { chromium } = require("playwright");

const MIRROR_HOST = "kitao.dev";
const VIEWPORT = { width: 960, height: 720 };
const POLL_MS = 50;
const GIVE_UP_AFTER_FAILURE_MS = 1500; // 開始の表示より前に失敗が出たら、これだけ待って切り上げる
const CHANGE_GAP_MS = 400; // 画面が動いているかを見る、2枚の間
const ASK_TIMEOUT_MS = 10000; // ページへの問い合わせが、これだけ返らなければ「返らない」とみなす。ふつうは数msで返る
const CLOSE_TIMEOUT_MS = 5000; // ブラウザを閉じるのを待つ上限
const MIME = {
  ".js": "text/javascript",
  ".mjs": "text/javascript",
  ".wasm": "application/wasm",
  ".json": "application/json",
  ".zip": "application/zip",
  ".whl": "application/octet-stream",
  ".py": "text/plain; charset=utf-8",
  ".css": "text/css",
  ".png": "image/png",
  ".ico": "image/x-icon",
};

// ページへの問い合わせが、時間の内に返らなかった。
class Unresponsive extends Error {}

// promise が ms の内に終わらなければ、Unresponsive を投げる。
function within(promise, ms, what) {
  promise.catch(() => {}); // 時間切れの後で失敗しても、捕まえられない例外にしない
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Unresponsive(`${what} did not return within ${ms} ms`)), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

function usage(message) {
  console.error(`webrun: ${message}`);
  process.exit(2);
}

function parseArgs(argv) {
  const opt = { watchMs: 0, timeoutMs: 90000 };
  const names = {
    "--html": "html", "--mirror": "mirror", "--json": "json", "--init-script": "initScript",
    "--until": "until", "--watch-ms": "watchMs", "--timeout-ms": "timeoutMs", "--shot": "shot",
    "--local-storage": "localStorage", "--steps": "steps", "--shot-dir": "shotDir", "--regions": "regions",
    "--phone": "phone", "--look": "look", "--reload-init-script": "reloadInitScript", "--window": "window",
  };
  for (let i = 0; i < argv.length; i += 2) {
    const name = names[argv[i]];
    if (!name || i + 1 >= argv.length) usage(`unknown or incomplete option ${argv[i]}`);
    opt[name] = name.endsWith("Ms") ? Number(argv[i + 1]) : argv[i + 1];
  }
  for (const must of ["html", "mirror", "json"]) if (!opt[must]) usage(`--${must} is required`);
  if (!Number.isFinite(opt.watchMs) || !Number.isFinite(opt.timeoutMs)) usage("--watch-ms and --timeout-ms take numbers");
  if (opt.phone && opt.window) usage("--phone and --window cannot be used together");
  for (const name of ["phone", "window"]) {
    if (!opt[name]) continue;
    const size = /^(\d+)x(\d+)$/.exec(opt[name]);
    if (!size) usage(`--${name} takes WIDTHxHEIGHT`);
    opt[name] = { width: Number(size[1]), height: Number(size[2]) };
  }
  if (opt.steps) {
    try {
      opt.steps = JSON.parse(opt.steps);
      opt.regions = Object.entries(JSON.parse(opt.regions || "null") || {});
      opt.look = JSON.parse(opt.look || "[]");
    } catch (e) {
      usage(`--steps, --regions or --look is not JSON: ${e.message}`);
    }
    const isFinger = (finger) => Array.isArray(finger) && finger.length === 3 && finger.every(Number.isFinite);
    const kinds = {
      shot: (step) => Number.isFinite(step.at) && typeof step.shot === "string",
      key: (step) => Number.isFinite(step.at) && typeof step.key === "string" && Number.isFinite(step.hold),
      touch: (step) => Number.isInteger(step.wait) && Array.isArray(step.touch) && step.touch.every(isFinger),
      tap: (step) => Number.isInteger(step.wait) && isFinger(step.tap),
      look: (step) => Number.isInteger(step.wait) && typeof step.look === "string",
    };
    const good = (step) => {
      const found = step ? Object.keys(kinds).filter((kind) => step[kind] !== undefined) : [];
      return found.length === 1 && kinds[found[0]](step);
    };
    if (!Array.isArray(opt.steps) || !opt.steps.length || !opt.steps.every(good)) usage("--steps takes a list of {at, key, hold}, {at, shot}, {wait, touch}, {wait, tap} or {wait, look}");
    if (opt.steps.some((step) => step.touch || step.tap) && !opt.phone) usage("--steps with touch or tap needs --phone");
    if (opt.steps.some((step) => step.look) && !(Array.isArray(opt.look) && opt.look.length)) usage("--steps with look needs --look [id, ...]");
    const area = ([, box]) => Array.isArray(box) && box.length === 4 && box.every(Number.isInteger);
    if (opt.steps.some((step) => step.shot) && (!opt.shotDir || !opt.regions.length || !opt.regions.every(area))) usage("--steps with shot needs --shot-dir and --regions {name: [x, y, width, height]}");
  }
  return opt;
}

// PNGを別のページで読み、色ごとの画素を数える。いちばん多い色を背景とみなす。
async function countPixels(browser, png) {
  const context = await browser.newContext();
  try {
    const page = await context.newPage();
    return await page.evaluate(async (b64) => {
      const img = new Image();
      img.src = "data:image/png;base64," + b64;
      await img.decode();
      const canvas = document.createElement("canvas");
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      const g = canvas.getContext("2d");
      g.drawImage(img, 0, 0);
      const data = g.getImageData(0, 0, canvas.width, canvas.height).data;
      const counts = new Map();
      for (let i = 0; i < data.length; i += 4) {
        const key = (data[i] << 16) | (data[i + 1] << 8) | data[i + 2];
        counts.set(key, (counts.get(key) || 0) + 1);
      }
      let background = 0;
      let most = 0;
      for (const [key, n] of counts) {
        if (n > most) {
          most = n;
          background = key;
        }
      }
      const total = data.length / 4;
      return {
        shotWidth: canvas.width,
        shotHeight: canvas.height,
        pixels: total,
        colors: counts.size,
        background: "#" + background.toString(16).padStart(6, "0"),
        ink: total - most, // 背景と違う色の画素の数
      };
    }, png.toString("base64"));
  } finally {
    await context.close();
  }
}

// 2枚のPNG（同じ大きさ）の、範囲ごとの、違う画素の数 {名: 数}。regions は [[名, [x, y, 幅, 高さ]], …]。
async function countChanged(browser, before, after, regions) {
  const context = await browser.newContext();
  try {
    const page = await context.newPage();
    return await page.evaluate(async ([a, b, areas]) => {
      const read = async (b64) => {
        const img = new Image();
        img.src = "data:image/png;base64," + b64;
        await img.decode();
        const canvas = document.createElement("canvas");
        canvas.width = img.naturalWidth;
        canvas.height = img.naturalHeight;
        const g = canvas.getContext("2d");
        g.drawImage(img, 0, 0);
        return (box) => new Uint32Array(g.getImageData(...box).data.buffer);
      };
      const [first, second] = [await read(a), await read(b)];
      return Object.fromEntries(areas.map(([name, box]) => {
        const [left, right] = [first(box), second(box)];
        let changed = 0;
        for (let i = 0; i < left.length; i += 1) changed += left[i] !== right[i] ? 1 : 0;
        return [name, changed];
      }));
    }, [before.toString("base64"), after.toString("base64"), regions]);
  } finally {
    await context.close();
  }
}

// 指の出来事を投げる口を作る。返す touch() へ、その時に触れている指の全部を渡すと、前との差を投げる（実測：touchEnd には、離す指だけを渡す。
// touchStart と touchMove には、触れている指の全部を渡す。離す指を抜いた touchMove では、離れない）。tap() は、触れてすぐ離す（1つ目の返事を待たずに投げる）。
async function fingersOf(page) {
  const session = await page.context().newCDPSession(page);
  let down = new Map();
  const send = (type, touchPoints) => within(session.send("Input.dispatchTouchEvent", { type, touchPoints }), ASK_TIMEOUT_MS, "Input.dispatchTouchEvent");
  const tap = async ([id, x, y]) => {
    const point = { id, x, y };
    await Promise.all([send("touchStart", [...down.values(), point]), send("touchEnd", [point])]);
  };
  const touch = async (fingers) => {
    const next = new Map(fingers.map(([id, x, y]) => [id, { id, x, y }]));
    const points = [...next.values()];
    const lifted = [...down.values()].filter((point) => !next.has(point.id));
    if (lifted.length) await send("touchEnd", lifted);
    if (points.some((point) => !down.has(point.id))) await send("touchStart", points);
    else if (points.some((point) => point.x !== down.get(point.id).x || point.y !== down.get(point.id).y)) await send("touchMove", points);
    down = next;
  };
  return { touch, tap };
}

// --steps の並びを、順に行う。時は、開始のクリックからの時間（at）か、前の手からの更新の数（wait）。撮った絵は、数えるのを後に回す（数えている間に、次の手が
// 遅れないように）。
async function takeSteps(browser, page, opt, result, env) {
  const { now, ask, deadline } = env;
  const since = () => now() - result.clickedAt;
  const readTick = () => ask(() => window.CP_PROBE_TICK ?? null, null);
  const fingers = opt.steps.some((step) => step.touch || step.tap) ? await fingersOf(page) : null;
  const shots = [];
  let lastTick = 0;
  for (const step of opt.steps) {
    let tick = null;
    if (step.wait === undefined) {
      while (since() < step.at) await page.waitForTimeout(Math.min(POLL_MS, step.at - since()));
    } else {
      for (tick = await readTick(); (tick === null || tick < lastTick + step.wait) && Date.now() < deadline; tick = await readTick()) {
        if (await ask(() => !!document.getElementById("pyxel-error-overlay"), false)) break;
        await page.waitForTimeout(POLL_MS / 5);
      }
    }
    if (await ask(() => !!document.getElementById("pyxel-error-overlay"), false)) break;
    if (step.key !== undefined) {
      await within(page.keyboard.down(step.key), ASK_TIMEOUT_MS, "page.keyboard.down");
      await page.waitForTimeout(step.hold);
      await within(page.keyboard.up(step.key), ASK_TIMEOUT_MS, "page.keyboard.up");
    } else if (step.touch !== undefined) {
      await fingers.touch(step.touch);
    } else if (step.tap !== undefined) {
      await fingers.tap(step.tap);
    } else if (step.look !== undefined) {
      const elements = await ask(
        (ids) => Object.fromEntries(ids.map((id) => {
          const element = document.getElementById(id);
          if (!element) return [id, null];
          const { left, top, width, height } = element.getBoundingClientRect();
          return [id, { visible: getComputedStyle(element).visibility === "visible", box: [left, top, width, height], child: element.firstElementChild ? element.firstElementChild.style.transform : null }];
        })),
        {},
        opt.look,
      );
      result.looks.push({ name: step.look, elements });
    } else {
      shots.push({ name: step.shot, t: since(), png: await within(page.screenshot(), ASK_TIMEOUT_MS, "page.screenshot") });
    }
    if (tick !== null) {
      lastTick = (await readTick()) ?? tick; // 手を行った後の印。次の手は、ここから数える
      const { wait, ...what } = step;
      result.steps.push({ tick: lastTick, ...what });
    }
  }
  if (!shots.length) return;
  fs.mkdirSync(path.resolve(opt.shotDir), { recursive: true });
  for (const [index, { name, t, png }] of shots.entries()) {
    const file = path.join(path.resolve(opt.shotDir), `${name}.png`);
    fs.writeFileSync(file, png);
    const { colors, ink } = await countPixels(browser, png);
    const changed = index === 0 ? null : await countChanged(browser, shots[index - 1].png, png, opt.regions);
    result.shots.push({ name, t, file, colors, ink, changed });
  }
}

// 開いた（か、読み直した）ページの、開始の表示を待って、クリックする。続けて、頼まれた手（steps が真なら）を行い、見続ける長さ（watchMs）が過ぎ、until の
// 行が出るまで待つ。終わりに、エラー表示と、ランタイムの状態を控える。音のために、クリックの前はアプリが動かない。
async function startAndWatch(browser, page, opt, result, env, { steps, watchMs, until }) {
  const { now, ask, deadline, fail } = env;
  let firstFailureAt = null;
  while (Date.now() < deadline) {
    if (await ask(() => !!document.querySelector("img#pyxel-prompt"), false)) {
      result.promptAt = now();
      break;
    }
    if (result.failures.length && firstFailureAt === null) firstFailureAt = Date.now();
    if (firstFailureAt !== null && Date.now() - firstFailureAt >= GIVE_UP_AFTER_FAILURE_MS) break;
    await page.waitForTimeout(POLL_MS);
  }
  if (result.promptAt === null) {
    fail("no_start_prompt", "img#pyxel-prompt did not appear");
  } else {
    const { width, height } = opt.phone || opt.window || VIEWPORT;
    if (opt.phone) await within(page.touchscreen.tap(width / 2, height / 2), ASK_TIMEOUT_MS, "page.touchscreen.tap");
    else await within(page.mouse.click(width / 2, height / 2), ASK_TIMEOUT_MS, "page.mouse.click");
    result.clickedAt = now();
    if (steps) await takeSteps(browser, page, opt, result, { now, ask, deadline });
    while (Date.now() < deadline) {
      const watched = now() - result.clickedAt >= watchMs;
      if (watched && (!until || result.untilAt !== null)) break;
      // Pythonの例外が出たら、この先は何も起きない。
      if (await ask(() => !!document.getElementById("pyxel-error-overlay"), false)) break;
      await page.waitForTimeout(POLL_MS);
    }
    await page.waitForTimeout(300); // エラー表示は、標準エラーの行を100 msまとめてから出る
  }

  result.state = await ask(
    () => {
      const overlay = document.getElementById("pyxel-error-overlay");
      const context = window.pyxelContext;
      return {
        overlayText: overlay ? overlay.textContent : null,
        hasFatalError: !!(context && context.hasFatalError),
        initialized: !!(context && context.initialized),
      };
    },
    { evalError: true },
  );
  if (result.state.overlayText) fail("error_overlay", result.state.overlayText);
  if (result.state.hasFatalError) fail("fatal_error", "window.pyxelContext.hasFatalError is true");
}

// localStorage の中身（鍵が prefix で始まるもの）。合否は決めない（値を照らすのは tools/web_smoke.py）。
function readStorage(ask, prefix) {
  return ask(
    (head) => {
      try {
        const entries = {};
        for (let i = 0; i < window.localStorage.length; i += 1) {
          const key = window.localStorage.key(i);
          if (key !== null && key.startsWith(head)) entries[key] = window.localStorage.getItem(key);
        }
        return { prefix: head, entries, error: null };
      } catch (e) {
        return { prefix: head, entries: null, error: String(e) }; // localStorage に触れると例外になる文書
      }
    },
    { prefix, entries: null, error: "page.evaluate failed" },
    prefix,
  );
}

// ページを開いて、開始のクリックから最後の画面までを進める。頼まれていれば、途中で1度、読み直す。ページが返らなければ Unresponsive を投げる。
async function drive(browser, page, opt, result, env) {
  const { untilRe, pageUrl } = env;
  // ページの中で fn を実行する（arg は、fn へ渡す値）。返らなければ Unresponsive。ほかの失敗（ページの切り替わりなど）は fallback を返す。
  const ask = (fn, fallback, arg) =>
    within(page.evaluate(fn, arg), ASK_TIMEOUT_MS, "page.evaluate").catch((e) => {
      if (e instanceof Unresponsive) throw e;
      return fallback;
    });
  const again = opt.reloadInitScript !== undefined;
  const whole = { steps: !!opt.steps, watchMs: opt.watchMs, until: untilRe !== null };

  await page.goto(pageUrl, { waitUntil: "load", timeout: opt.timeoutMs });
  await startAndWatch(browser, page, opt, result, { ...env, ask }, again ? { ...whole, until: false } : whole);
  if (again && result.clickedAt !== null && !result.state.overlayText) {
    const { promptAt, clickedAt, state } = result;
    result.first = { promptAt, clickedAt, state, localStorage: opt.localStorage ? await readStorage(ask, opt.localStorage) : null };
    Object.assign(result, { promptAt: null, clickedAt: null, state: null });
    if (opt.reloadInitScript) await page.context().addInitScript(opt.reloadInitScript);
    await page.reload({ waitUntil: "load", timeout: opt.timeoutMs });
    await startAndWatch(browser, page, opt, result, { ...env, ask }, { steps: false, watchMs: 0, until: untilRe !== null });
  }

  // 画面（canvas）の画素。ページの中からは読めない（WebGLの絵は残らない）ので、スクリーンショットを数える。
  const box = await ask(() => {
    const canvas = document.querySelector("canvas#canvas");
    if (!canvas) return null;
    const r = canvas.getBoundingClientRect();
    return { x: r.x, y: r.y, width: r.width, height: r.height, pixelWidth: canvas.width, pixelHeight: canvas.height };
  }, null);
  if (box && box.width >= 1 && box.height >= 1) {
    const clip = { x: box.x, y: box.y, width: box.width, height: box.height };
    const first = await within(page.screenshot({ clip }), ASK_TIMEOUT_MS, "page.screenshot");
    await page.waitForTimeout(CHANGE_GAP_MS);
    const png = await within(page.screenshot({ clip }), ASK_TIMEOUT_MS, "page.screenshot");
    if (opt.shot) {
      fs.mkdirSync(path.dirname(path.resolve(opt.shot)), { recursive: true });
      fs.writeFileSync(opt.shot, png);
    }
    result.canvas = { ...box, ...(await countPixels(browser, png)), changed: !first.equals(png), changeGapMs: CHANGE_GAP_MS };
  }

  // localStorage の中身。頼まれたときだけ読む。
  if (opt.localStorage) result.localStorage = await readStorage(ask, opt.localStorage);
}

async function main() {
  const opt = parseArgs(process.argv.slice(2));
  const t0 = Date.now();
  const now = () => Date.now() - t0;
  const htmlPath = path.resolve(opt.html);
  const mirrorRoot = path.resolve(opt.mirror);
  const hostRoot = path.join(mirrorRoot, MIRROR_HOST);
  const pageUrl = pathToFileURL(htmlPath).href;
  const result = {
    html: htmlPath,
    htmlSha256: crypto.createHash("sha256").update(fs.readFileSync(htmlPath)).digest("hex"),
    url: pageUrl,
    mirror: mirrorRoot,
    initScript: opt.initScript || null,
    until: opt.until || null,
    watchMs: opt.watchMs,
    timeoutMs: opt.timeoutMs,
    console: [],
    failures: [],
    requests: [],
    first: null,
    promptAt: null,
    clickedAt: null,
    untilAt: null,
    state: null,
    canvas: null,
    shots: [],
    steps: [],
    looks: [],
    localStorage: null,
    elapsedMs: null,
  };
  const fail = (kind, detail) => result.failures.push({ t: now(), kind, detail: String(detail).slice(0, 4000) });
  const deadline = t0 + opt.timeoutMs;
  const untilRe = opt.until ? new RegExp(opt.until) : null;

  const browser = await chromium.launch();
  const closeBrowser = () => within(browser.close(), CLOSE_TIMEOUT_MS, "browser.close").catch(() => {});
  try {
    const context = await browser.newContext(opt.phone ? { viewport: opt.phone, isMobile: true, hasTouch: true } : { viewport: opt.window || VIEWPORT });
    if (opt.initScript) await context.addInitScript(opt.initScript);
    const refused = new Set(); // ここで通さなかった要求。読み込みの失敗として二重に数えない
    await context.route("**/*", async (route) => {
      const url = route.request().url();
      if (url === pageUrl || url.startsWith("data:") || url.startsWith("blob:")) return route.continue();
      let target = null;
      try {
        const u = new URL(url);
        if (u.protocol === "https:" && u.hostname === MIRROR_HOST) target = path.join(hostRoot, decodeURIComponent(u.pathname));
      } catch (e) {
        target = null;
      }
      if (target === null) {
        refused.add(url);
        fail("outside_mirror", url);
        return route.abort();
      }
      const inside = path.resolve(target).startsWith(hostRoot + path.sep);
      if (!inside || !fs.existsSync(target) || !fs.statSync(target).isFile()) {
        refused.add(url);
        fail("not_in_mirror", url);
        return route.abort();
      }
      result.requests.push({ t: now(), url: url.slice(0, 300), served: path.relative(mirrorRoot, target) });
      // 開くページは file://（origin が null）なので、どこからでも読めるように応える。
      return route.fulfill({
        status: 200,
        body: fs.readFileSync(target),
        headers: { "content-type": MIME[path.extname(target)] || "application/octet-stream", "access-control-allow-origin": "*" },
      });
    });

    const page = await context.newPage();
    page.on("console", (msg) => {
      const entry = { t: now(), type: msg.type(), text: msg.text() };
      result.console.push(entry);
      if (entry.type === "error") fail("console_error", entry.text);
      if (untilRe && result.untilAt === null && untilRe.test(entry.text)) result.untilAt = entry.t;
    });
    page.on("pageerror", (err) => fail("page_error", err && err.stack ? err.stack : err));
    page.on("requestfailed", (req) => {
      if (!refused.has(req.url())) fail("request_failed", `${req.url().slice(0, 300)} ${req.failure() ? req.failure().errorText : ""}`);
    });
    page.on("response", (res) => {
      if (res.status() >= 400) fail("http_status", `${res.status()} ${res.url().slice(0, 300)}`);
    });

    try {
      await drive(browser, page, opt, result, { now, deadline, untilRe, fail, pageUrl });
    } catch (e) {
      if (!(e instanceof Unresponsive)) throw e;
      fail("unresponsive", e.message); // 集めた分は、下でJSONに書く
    }
  } catch (e) {
    await closeBrowser();
    throw e;
  }
  // 先にJSONを書く。ページが返らないときは、ブラウザを閉じるのも返らないことがある。
  result.elapsedMs = now();
  fs.mkdirSync(path.dirname(path.resolve(opt.json)), { recursive: true });
  fs.writeFileSync(opt.json, JSON.stringify(result, null, 1));
  console.log(
    `webrun: wrote ${opt.json} elapsed_ms=${result.elapsedMs} failures=${result.failures.length} ` +
      `until_at=${result.untilAt} canvas_ink=${result.canvas ? result.canvas.ink : null}`,
  );
  await closeBrowser();
  process.exit(0); // 閉じられなかったブラウザを待たない
}

main().catch((e) => {
  console.error("webrun: stopped:", e);
  process.exit(2);
});
