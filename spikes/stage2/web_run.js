// 段2の設計で使った、ブラウザ版の測り（2026-12-26）の、ブラウザを動かす側。ページの中で動くのは web_app.py。
// 使い方：NODE_PATH=$(npm root -g) node spikes/stage2/web_run.js <keys|phone|record> <作業用の、空のディレクトリ>
//   keys    キーを離した合図での選択とダウンロード、ドロップ
//   phone   指を離した合図（画面の真ん中と、画面上パッドの3つの絵の上）
//   record  録画（直近10秒）を持つときの、メモリと、周期と、保存の時間
// ランタイムは、.cache/pyxel_web/mirror の写しから渡す（外へは、つながない）。結果は out.txt。
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [, , mode, work] = process.argv;
const root = path.resolve(__dirname, "../..", ".cache/pyxel_web/mirror/kitao.dev");
const MIME = { ".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm", ".json": "application/json", ".css": "text/css", ".png": "image/png" };
const phone = mode === "phone";

(async () => {
  const code = JSON.stringify(fs.readFileSync(path.join(__dirname, "web_app.py"), "utf8"));
  const page_path = path.resolve(work, `${mode}.html`);
  fs.writeFileSync(page_path, `<!doctype html><script>window.CAPTURE_S=${mode === "record" ? 10 : 0};</script><script src="https://kitao.dev/pyxel/3.0.1/pyxel.js"></script><script>launchPyxel({command:"run",script:${code},gamepad:"enabled"});</script>`);
  const sample = path.resolve(work, "drop me.cpr");
  fs.writeFileSync(sample, Buffer.alloc(5000, 7));
  const browser = await chromium.launch();
  const context = await browser.newContext(phone ? { viewport: { width: 800, height: 380 }, isMobile: true, hasTouch: true } : { viewport: { width: 640, height: 480 } });
  // WebAssembly のメモリの大きさを読めるように、作られたメモリを控える。
  await context.addInitScript(() => {
    const seen = [];
    const note = (made) => {
      const names = (made.instance || made).exports;
      for (const name in names) if (names[name] instanceof WebAssembly.Memory) seen.push(names[name]);
      return made;
    };
    for (const name of ["instantiate", "instantiateStreaming"]) {
      const own = WebAssembly[name];
      WebAssembly[name] = (...args) => own.apply(WebAssembly, args).then(note);
    }
    window.wasmBytes = () => Math.max(0, ...seen.map((memory) => memory.buffer.byteLength));
  });
  await context.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.protocol !== "https:") return route.continue();
    const file = path.join(root, decodeURIComponent(url.pathname));
    if (!fs.existsSync(file)) return route.abort();
    return route.fulfill({ status: 200, body: fs.readFileSync(file), headers: { "content-type": MIME[path.extname(file)] || "application/octet-stream", "access-control-allow-origin": "*" } });
  });
  const page = await context.newPage();
  const lines = [];
  const wait = (ms) => page.waitForTimeout(ms);
  const until = async (name) => {
    for (let i = 0; i < 400 && !lines.some((line) => line.startsWith(`X ${name}`)); i++) await wait(100);
  };
  page.on("console", (message) => {
    if (!message.text().startsWith("X ")) return;
    lines.push(message.text());
    console.log(message.text());
  });
  page.on("download", async (item) => console.log("DOWNLOAD", item.suggestedFilename(), fs.statSync(await item.path()).size));
  page.on("filechooser", async (item) => {
    console.log("CHOOSER");
    await item.setFiles(sample);
  });
  await page.goto(`file://${page_path}`);
  for (let i = 0; i < 40 && !lines.length; i++) {
    await wait(500);
    if (phone) await page.touchscreen.tap(400, 190);
    else await page.mouse.click(320, 240);
  }
  await until("ready");
  if (mode === "record") await until("done");
  if (mode === "keys") {
    for (const [what, hold] of [["open:keyup", 120], ["save:keyup", 3500]]) {
      await page.evaluate((name) => window.arm(name), what);
      await page.keyboard.down("z");
      await wait(hold);
      await page.keyboard.up("z");
      await wait(800);
    }
    for (const bytes of [3000, 4000]) {
      await page.evaluate((size) => {
        const box = new DataTransfer();
        box.items.add(new File([new Uint8Array(size).fill(9)], "my lap.cpr"));
        box.items.add(new File([new Uint8Array(100)], "second.cpr"));
        for (const kind of ["dragenter", "dragover", "drop"]) document.querySelector("#pyxel-screen").dispatchEvent(new DragEvent(kind, { bubbles: true, cancelable: true, dataTransfer: box }));
      }, bytes);
      await wait(800);
    }
  }
  if (phone) {
    const cdp = await context.newCDPSession(page);
    const spots = await page.evaluate(() => [...document.querySelectorAll("[id^=pyxel-gamepad]")].map((item) => {
      const box = item.getBoundingClientRect();
      return [item.id, box.x + box.width * 0.75, box.y + box.height * 0.5];
    }));
    for (const [name, x, y] of [["center", 400, 150], ...spots]) {
      await wait(6000); // 前の操作が「直後」から外れるまで待つ
      console.log("---", name);
      await page.evaluate((what) => window.arm(what), name === "center" ? "open:touchend" : "save:touchend");
      await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
      await wait(150);
      await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
      await wait(800);
    }
  }
  await browser.close();
})();
