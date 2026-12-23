#!/usr/bin/env node
/**
 * HyperFrames Cinema Renderer Runner (V6.0)
 * - Tries HyperFrames CLI first if installed
 * - Falls back seamlessly to Deterministic Playwright + GSAP Timeline Capture -> FFmpeg pipe
 * - Muxes _hf_project/master_audio.wav cleanly into final MP4
 */
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";

const PROJECT_DIR = path.resolve("_hf_project");
const META_PATH = path.join(PROJECT_DIR, "meta.json");

if (!fs.existsSync(META_PATH)) {
  console.error("❌ Missing _hf_project/meta.json");
  process.exit(1);
}

const meta = JSON.parse(fs.readFileSync(META_PATH, "utf-8"));
const WIDTH = Number(meta.width || 720);
const HEIGHT = Number(meta.height || 1280);
const FPS = Number(meta.fps || 24);
const TOTAL_DUR = Number(meta.total_duration || 10);
const AUDIO_WAV = path.resolve(meta.audio_wav || path.join(PROJECT_DIR, "master_audio.wav"));
const FINAL_MP4 = path.resolve(meta.final_mp4 || "dharma_hf_out.mp4");
const RAW_MP4 = path.join(PROJECT_DIR, "video_raw.mp4");

function mimeType(fp) {
  const ext = path.extname(fp).toLowerCase();
  const map = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ttf": "font/ttf",
    ".woff2": "font/woff2",
    ".json": "application/json",
  };
  return map[ext] || "application/octet-stream";
}

function startStaticServer(rootDir) {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const urlPath = decodeURIComponent((req.url || "/").split("?")[0]);
      const rel = urlPath === "/" ? "index.html" : urlPath.replace(/^\/+/, "");
      const fp = path.join(rootDir, rel);
      if (!fp.startsWith(rootDir) || !fs.existsSync(fp) || fs.statSync(fp).isDirectory()) {
        res.writeHead(404);
        res.end("Not found");
        return;
      }
      res.writeHead(200, { "Content-Type": mimeType(fp) });
      fs.createReadStream(fp).pipe(res);
    });
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      resolve({ server, port: addr.port });
    });
  });
}

function tryHyperFramesCli() {
  const check = spawnSync("hyperframes", ["--version"], { stdio: "pipe", encoding: "utf-8" });
  if (check.status !== 0) {
    console.log("ℹ️ HyperFrames CLI not found in PATH -> using Built-in Deterministic GSAP Playwright Renderer");
    return false;
  }
  console.log(`🎬 Found HyperFrames CLI (${(check.stdout || "").trim()}) -> running hyperframes render...`);
  const r = spawnSync(
    "hyperframes",
    ["render", PROJECT_DIR, "--output", RAW_MP4, "--fps", String(FPS), "--quality", "high"],
    { stdio: "inherit" }
  );
  if (r.status === 0 && fs.existsSync(RAW_MP4) && fs.statSync(RAW_MP4).size > 20000) {
    console.log("✅ HyperFrames CLI render succeeded!");
    return true;
  }
  console.log("⚠️ HyperFrames CLI render fallback -> switching to Deterministic Playwright GSAP Engine...");
  return false;
}

async function renderWithPlaywrightDeterministic() {
  const { chromium } = await import("playwright");
  const { server, port } = await startStaticServer(PROJECT_DIR);
  const url = `http://127.0.0.1:${port}/index.html`;

  const browser = await chromium.launch({
    headless: true,
    args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"],
  });

  try {
    const context = await browser.newContext({
      viewport: { width: WIDTH, height: HEIGHT },
      deviceScaleFactor: 1,
    });
    const page = await context.newPage();
    page.on("pageerror", (e) => console.error("❌ Page JS Error:", e.message));

    await page.addInitScript(() => {
      window.__HYPERFRAMES__ = true;
    });

    console.log(`🌐 Loading HyperFrames stage: ${url} (${WIDTH}x${HEIGHT} @ ${FPS}fps, ${TOTAL_DUR.toFixed(2)}s)`);
    await page.goto(url, { waitUntil: "networkidle", timeout: 60000 });
    await page.evaluate(async () => {
      if (document.fonts && document.fonts.ready) {
        await document.fonts.ready;
      }
      const imgs = Array.from(document.querySelectorAll("img"));
      await Promise.all(
        imgs.map((img) =>
          img.complete
            ? img.decode().catch(() => {})
            : new Promise((res) => {
                img.onload = () => img.decode().catch(() => {}).finally(res);
                img.onerror = res;
              })
        )
      );
    });

    const hasTl = await page.evaluate(() => Boolean(window.__timelines && window.__timelines["ep_stage"]));
    if (!hasTl) {
      throw new Error('Missing window.__timelines["ep_stage"] in _hf_project/index.html');
    }

    const totalFrames = Math.max(1, Math.ceil(TOTAL_DUR * FPS));
    const ff = spawn(
      "ffmpeg",
      [
        "-y", "-v", "error",
        "-f", "image2pipe", "-vcodec", "mjpeg", "-framerate", String(FPS),
        "-i", "-",
        "-c:v", "libx264", "-preset", "fast", "-crf", "23", "-vf", `scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,setdar=${WIDTH >= HEIGHT ? "16/9" : "9/16"}`, "-pix_fmt", "yuv420p",
        RAW_MP4,
      ],
      { stdio: ["pipe", "inherit", "inherit"] }
    );

    const ffDone = new Promise((resolve, reject) => {
      ff.on("error", reject);
      ff.on("close", (code) => (code === 0 ? resolve() : reject(new Error(`ffmpeg exited ${code}`))));
    });

    const t0 = Date.now();
    for (let fi = 0; fi < totalFrames; fi++) {
      const t = Math.min(TOTAL_DUR, fi / FPS);
      await page.evaluate((sec) => {
        window.__timelines["ep_stage"].pause(sec, false);
      }, t);
      const buf = await page.screenshot({ type: "jpeg", quality: 85 });
      if (!ff.stdin.write(buf)) {
        await new Promise((r) => ff.stdin.once("drain", r));
      }
      if ((fi + 1) % 150 === 0 || fi === totalFrames - 1) {
        const pct = Math.round(((fi + 1) / totalFrames) * 100);
        const secElapsed = ((Date.now() - t0) / 1000).toFixed(1);
        console.log(`🎞️ Rendered ${fi + 1}/${totalFrames} frames (${pct}%) in ${secElapsed}s`);
      }
    }

    ff.stdin.end();
    await ffDone;
  } finally {
    await browser.close();
    server.close();
  }
}

function muxAudio() {
  console.log(`🔊 Muxing master audio -> ${FINAL_MP4}`);
  const r = spawnSync(
    "ffmpeg",
    [
      "-y", "-v", "error",
      "-i", RAW_MP4,
      "-i", AUDIO_WAV,
      "-map", "0:v:0", "-map", "1:a:0",
      "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
      "-shortest", "-movflags", "+faststart",
      FINAL_MP4,
    ],
    { stdio: "inherit" }
  );
  if (r.status !== 0 || !fs.existsSync(FINAL_MP4)) {
    throw new Error("FFmpeg audio mux failed");
  }
  const mb = (fs.statSync(FINAL_MP4).size / 1048576).toFixed(1);
  console.log(`✅ Done HyperFrames V6.0: ${FINAL_MP4} (${mb} MB | ${TOTAL_DUR.toFixed(1)}s)`);
}

async function run() {
  const okCli = tryHyperFramesCli();
  if (!okCli) {
    await renderWithPlaywrightDeterministic();
  }
  muxAudio();
}

run().catch((err) => {
  console.error("❌ HyperFrames Runner Error:", err);
  process.exit(1);
});
