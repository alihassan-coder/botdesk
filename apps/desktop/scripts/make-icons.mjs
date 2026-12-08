/**
 * Makes the desktop app's icons and installer pictures from the logo files in docs/design/logo/svg.
 * Run from apps/desktop when the logo changes: `pnpm icons`. The results are checked in:
 *
 *   build/icon.png            1024 px app icon (Windows and Linux; electron-builder makes the rest)
 *   build/icon-mac.png        1024 px with Apple's margin, so it sits right in the Dock (made into .icns)
 *   build/icon.ico            16–256 px, for the .exe, the installer and the uninstaller
 *   build/installerSidebar.bmp, build/uninstallerSidebar.bmp   164 × 314, the installer's welcome and finish pages
 *   build/installerHeader.bmp 150 × 57, the top of the installer's other pages
 *   build/background.png (+ @2x)   the macOS .dmg window
 *   assets/icon.png           256 px window icon
 *   assets/tray.png (+ @2x)   the tray icon on Windows and Linux
 *   assets/trayTemplate.png (+ @2x)   the menu-bar icon on macOS (black; macOS recolours it)
 *   assets/waiting.png (+ @2x)        the dot on the taskbar icon while approvals wait (Windows)
 *
 * It draws in Chrome with Playwright (your installed Chrome, as docs/design/logo/tools/build.mjs does).
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const desktop = join(dirname(fileURLToPath(import.meta.url)), "..");
const logo = join(desktop, "../../docs/design/logo/svg");
const svg = (name) => `data:image/svg+xml;base64,${readFileSync(join(logo, name)).toString("base64")}`;
const sources = {
  appIcon: svg("app-icon.svg"),
  markWhite: svg("mark-white.svg"),
  markInk: svg("mark-ink.svg"),
  wordmarkWhite: svg("wordmark-white.svg"),
  wordmarkInk: svg("wordmark-ink.svg"),
};

const browser = await chromium.launch({ channel: "chrome" });
const page = await browser.newPage();
await page.setContent("<!doctype html><title>icons</title>");

/** Runs `draw(ctx, images, w, h)` (a function, or its source) in the page on a w × h canvas; returns PNG bytes, or raw RGBA for BMPs. */
async function render(width, height, draw, { raw = false } = {}) {
  const out = await page.evaluate(
    async ({ width, height, draw, sources, raw }) => {
      const images = {};
      await Promise.all(
        Object.entries(sources).map(
          ([key, src]) =>
            new Promise((resolve, reject) => {
              const img = new Image();
              img.onload = () => resolve((images[key] = img));
              img.onerror = reject;
              img.src = src;
            }),
        ),
      );
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext("2d");
      ctx.imageSmoothingQuality = "high";
      (0, eval)(`(${draw})`)(ctx, images, width, height);
      if (!raw) return canvas.toDataURL("image/png").split(",")[1];
      const bytes = ctx.getImageData(0, 0, width, height).data;
      let text = "";
      for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      return btoa(text);
    },
    { width, height, draw: String(draw), sources, raw },
  );
  return Buffer.from(out, "base64");
}

/** A 24-bit BMP (what NSIS wants), from RGBA pixels laid on an opaque background. */
function bmp(rgba, width, height) {
  const rowSize = Math.ceil((width * 3) / 4) * 4;
  const file = Buffer.alloc(54 + rowSize * height);
  file.write("BM", 0);
  file.writeUInt32LE(file.length, 2);
  file.writeUInt32LE(54, 10);
  file.writeUInt32LE(40, 14);
  file.writeInt32LE(width, 18);
  file.writeInt32LE(height, 22);
  file.writeUInt16LE(1, 26);
  file.writeUInt16LE(24, 28);
  file.writeUInt32LE(rowSize * height, 34);
  file.writeInt32LE(2835, 38);
  file.writeInt32LE(2835, 42);
  for (let y = 0; y < height; y++) {
    const row = 54 + (height - 1 - y) * rowSize; // BMP rows go bottom-up
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      file[row + x * 3] = rgba[i + 2];
      file[row + x * 3 + 1] = rgba[i + 1];
      file[row + x * 3 + 2] = rgba[i];
    }
  }
  return file;
}

/** An .ico holding PNG images (Windows Vista and later read these). */
function ico(pngs) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(pngs.length, 4);
  let offset = 6 + 16 * pngs.length;
  const entries = pngs.map(({ size, png }) => {
    const entry = Buffer.alloc(16);
    entry.writeUInt8(size >= 256 ? 0 : size, 0);
    entry.writeUInt8(size >= 256 ? 0 : size, 1);
    entry.writeUInt16LE(1, 4);
    entry.writeUInt16LE(32, 6);
    entry.writeUInt32LE(png.length, 8);
    entry.writeUInt32LE(offset, 12);
    offset += png.length;
    return entry;
  });
  return Buffer.concat([header, ...entries, ...pngs.map((p) => p.png)]);
}

const write = (path, bytes) => {
  const file = join(desktop, path);
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, bytes);
  console.log(`${path}  ${bytes.length} bytes`);
};

/* ---- Drawings. Each runs in the page: ctx, images, w, h. Colours from docs/design/logo/README.md. ---- */

const appIcon = (ctx, images, w, h) => ctx.drawImage(images.appIcon, 0, 0, w, h);

// Apple's icon grid: the rounded square is 824 of 1024, centred, with a soft shadow under it.
const macIcon = (ctx, images, w) => {
  const s = w / 1024;
  ctx.shadowColor = "rgba(14, 14, 20, 0.28)";
  ctx.shadowBlur = 24 * s;
  ctx.shadowOffsetY = 10 * s;
  ctx.drawImage(images.appIcon, 100 * s, 100 * s, 824 * s, 824 * s);
};

const markOnly = (key) =>
  `(ctx, images, w, h) => { const img = images.${key}; const pad = w * 0.06; const scale = Math.min((w - 2 * pad) / img.width, (h - 2 * pad) / img.height); const dw = img.width * scale, dh = img.height * scale; ctx.drawImage(img, (w - dw) / 2, (h - dh) / 2, dw, dh); }`;

// The waiting dot: white with an Ultramarine ring, so it shows on the Ultramarine icon and on any taskbar.
const waitingDot = (ctx, images, w) => {
  const r = w / 2;
  ctx.fillStyle = "#3B30FF";
  ctx.beginPath();
  ctx.arc(r, r, r, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#FFFFFF";
  ctx.beginPath();
  ctx.arc(r, r, r * 0.62, 0, Math.PI * 2);
  ctx.fill();
};

// Installer sidebar: Ultramarine, the white wordmark at the top, a large faint mark running off the corner.
const sidebar = (ctx, images, w, h) => {
  ctx.fillStyle = "#3B30FF";
  ctx.fillRect(0, 0, w, h);
  const mark = images.markWhite;
  const mw = w * 1.15;
  const mh = (mark.height / mark.width) * mw;
  ctx.globalAlpha = 0.13;
  ctx.drawImage(mark, w - mw * 0.72, h - mh * 0.78, mw, mh);
  ctx.globalAlpha = 1;
  const word = images.wordmarkWhite;
  const ww = w - 2 * 22;
  ctx.drawImage(word, 22, 34, ww, (word.height / word.width) * ww);
};

// Installer header: the white wordmark on Ultramarine.
const header = (ctx, images, w, h) => {
  ctx.fillStyle = "#3B30FF";
  ctx.fillRect(0, 0, w, h);
  const word = images.wordmarkWhite;
  const ww = w * 0.72;
  const wh = (word.height / word.width) * ww;
  ctx.drawImage(word, (w - ww) / 2, (h - wh) / 2, ww, wh);
};

// The .dmg window (540 × 380 points): an Ultramarine band with the wordmark; below it, on a light
// ground where Finder's dark icon labels stay readable, an arrow from the app to Applications.
const dmg = (ctx, images, w, h) => {
  const s = w / 540;
  ctx.fillStyle = "#F6F6FB";
  ctx.fillRect(0, 0, w, h);
  ctx.fillStyle = "#3B30FF";
  ctx.fillRect(0, 0, w, 118 * s);
  const word = images.wordmarkWhite;
  const ww = 170 * s;
  const wh = (word.height / word.width) * ww;
  ctx.drawImage(word, (w - ww) / 2, (118 * s - wh) / 2, ww, wh);
  // The arrow between the two icons (they sit at x 140 and 400, y 240).
  ctx.strokeStyle = "#3B30FF";
  ctx.fillStyle = "#3B30FF";
  ctx.lineWidth = 5 * s;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(222 * s, 240 * s);
  ctx.lineTo(306 * s, 240 * s);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(320 * s, 240 * s);
  ctx.lineTo(302 * s, 229 * s);
  ctx.lineTo(302 * s, 251 * s);
  ctx.closePath();
  ctx.fill();
};

/* ---- Files ---- */

write("build/icon.png", await render(1024, 1024, appIcon));
write("build/icon-mac.png", await render(1024, 1024, macIcon));
const icoSizes = [16, 24, 32, 48, 64, 128, 256];
write("build/icon.ico", ico(await Promise.all(icoSizes.map(async (size) => ({ size, png: await render(size, size, appIcon) })))));

const sidebarPixels = await render(164, 314, sidebar, { raw: true });
write("build/installerSidebar.bmp", bmp(sidebarPixels, 164, 314));
write("build/uninstallerSidebar.bmp", bmp(sidebarPixels, 164, 314));
write("build/installerHeader.bmp", bmp(await render(150, 57, header, { raw: true }), 150, 57));
write("build/background.png", await render(540, 380, dmg));
write("build/background@2x.png", await render(1080, 760, dmg));

write("assets/icon.png", await render(256, 256, appIcon));
write("assets/tray.png", await render(16, 16, appIcon));
write("assets/tray@2x.png", await render(32, 32, appIcon));
write("assets/trayTemplate.png", await render(16, 16, markOnly("markInk")));
write("assets/trayTemplate@2x.png", await render(32, 32, markOnly("markInk")));
write("assets/waiting.png", await render(16, 16, waitingDot));
write("assets/waiting@2x.png", await render(32, 32, waitingDot));

await browser.close();
