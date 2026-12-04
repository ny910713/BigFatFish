// Download the full nekowhale sticker pack (322 animated GIFs) + repo assets.
// Source: github.com/Loping151/dsh-nekowhale-stickers (assets hosted on kiriyuki.com)
// License: Apache-2.0 | CC BY-NC 4.0 (non-commercial, attribution required)
import fs from "node:fs";
import path from "node:path";

const REPO = "Loping151/dsh-nekowhale-stickers";
const BRANCH = "main";
const RAW = `https://raw.githubusercontent.com/${REPO}/${BRANCH}/`;
const SITE = "https://kiriyuki.com";
const ROOT = "E:\\Program\\DSH\\BigFatFish\\SysAtlas\\素材源\\memes\\nekowhale";
const GIF_BASE = "/media/gif";
const UA = { "User-Agent": "nekowhale-stickers (+https://kiriyuki.com)" };
const CONCURRENCY = 4;

const safe = (name) => name.replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_");

async function fetchBuffer(url, attempts = 3) {
  let lastErr = null;
  for (let i = 0; i < attempts; i += 1) {
    try {
      const res = await fetch(url, { headers: UA });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return Buffer.from(await res.arrayBuffer());
    } catch (err) {
      lastErr = err;
      await new Promise((r) => setTimeout(r, 400 * (i + 1)));
    }
  }
  throw lastErr;
}

const manifest = await fetchBuffer(RAW + "meta/nekowhale.json").then((b) => JSON.parse(b.toString("utf8")));
const stickers = manifest.stickers || [];
console.log(`manifest: ${stickers.length} stickers, packs=${(manifest.packs || []).map((p) => p.key).join("/")}`);

// Repo assets (icon + UI screenshots) and the knowledge base itself.
const repoFiles = [
  "icon.webp",
  "client/ui/balance/panel.png",
  "client/ui/balance/parts.png",
  "meta/nekowhale.json",
  "README.md",
  "LICENSE-ASSETS",
];
fs.mkdirSync(path.join(ROOT, "repo"), { recursive: true });
for (const rel of repoFiles) {
  try {
    const buf = await fetchBuffer(RAW + rel);
    const dest = path.join(ROOT, "repo", safe(rel.replaceAll("/", "__")));
    fs.writeFileSync(dest, buf);
    console.log(`repo ok  ${rel}  ${(buf.length / 1024).toFixed(0)} KB`);
  } catch (err) {
    console.log(`repo FAIL ${rel}: ${err.message}`);
  }
}

const index = [];
const failures = [];
let done = 0;
let bytes = 0;

async function downloadOne(entry) {
  const [pack, stem] = String(entry.id).split("/");
  if (!pack || !stem) throw new Error(`bad id ${entry.id}`);
  const fileName = `${safe(stem)}.gif`;
  const dest = path.join(ROOT, "gif", safe(pack), fileName);
  const url = `${SITE}${GIF_BASE}/${encodeURIComponent(pack)}/${encodeURIComponent(stem)}.gif?h=${entry.hash}`;
  fs.mkdirSync(path.dirname(dest), { recursive: true });
  const buf = await fetchBuffer(url);
  fs.writeFileSync(dest, buf);
  return { pack, fileName, size: buf.length, url };
}

const queue = [...stickers];
async function worker(id) {
  while (queue.length) {
    const entry = queue.shift();
    if (!entry) return;
    try {
      const got = await downloadOne(entry);
      bytes += got.size;
      index.push({
        id: entry.id,
        pack: got.pack,
        file: got.fileName,
        local: path.relative(ROOT, path.join(ROOT, "gif", got.pack, got.fileName)).replaceAll("\\", "/"),
        emotion: entry.emotion || "",
        tags: entry.tags || [],
        use: entry.use || "",
        desc: entry.desc || "",
        dir: entry.dir || "",
        en: entry.en || "",
        hash: entry.hash || "",
        bytes: got.size,
      });
    } catch (err) {
      failures.push({ id: entry.id, error: err.message });
    }
    done += 1;
    if (done % 25 === 0 || done === stickers.length) {
      console.log(`progress ${done}/${stickers.length}  ${(bytes / 1024 / 1024).toFixed(1)} MB  failures=${failures.length}`);
    }
  }
}

await Promise.all(Array.from({ length: CONCURRENCY }, (_, i) => worker(i)));

// Retry the ones that failed once more.
if (failures.length) {
  console.log(`retrying ${failures.length} failures...`);
  for (const item of [...failures]) {
    const entry = stickers.find((s) => s.id === item.id);
    if (!entry) continue;
    try {
      const got = await downloadOne(entry);
      bytes += got.size;
      index.push({
        id: entry.id, pack: got.pack, file: got.fileName,
        local: path.relative(ROOT, path.join(ROOT, "gif", got.pack, got.fileName)).replaceAll("\\", "/"),
        emotion: entry.emotion || "", tags: entry.tags || [], use: entry.use || "",
        desc: entry.desc || "", dir: entry.dir || "", en: entry.en || "",
        hash: entry.hash || "", bytes: got.size,
      });
      failures.splice(failures.indexOf(item), 1);
    } catch (err) {
      item.error = err.message;
    }
  }
}

index.sort((a, b) => a.id.localeCompare(b.id, "zh"));
fs.writeFileSync(
  path.join(ROOT, "index.json"),
  JSON.stringify({
    source: `https://github.com/${REPO}`,
    site: SITE,
    license: "Apache-2.0 | CC BY-NC 4.0 (非商用，需署名：B站 @可以叫我云大人 / kiriyuki.com)",
    packs: manifest.packs || [],
    emotions: manifest.emotions || [],
    downloaded_at: new Date().toISOString(),
    count: index.length,
    stickers: index,
  }, null, 2),
);

fs.writeFileSync(
  path.join(ROOT, "README.txt"),
  [
    "大肥鱼 表情包（nekowhale 图包）",
    "",
    `来源：https://github.com/${REPO}`,
    `图片托管：${SITE}`,
    `数量：${index.length} 张 GIF（另有 repo/ 下的图标与界面截图）`,
    "",
    "许可证：Apache-2.0 | CC BY-NC 4.0",
    "  - 仅限非商业使用",
    "  - 需署名：表情包作者 B站 @可以叫我云大人（雾雪）/ kiriyuki.com",
    "",
    "index.json：每张图的 id / 图包 / 文件路径 / 情绪 / 标签 / 使用场景 / 画面描述 / 方向",
    "",
  ].join("\r\n"),
);

console.log(`\nDONE: ${index.length} gifs, ${(bytes / 1024 / 1024).toFixed(1)} MB, failures=${failures.length}`);
if (failures.length) console.log(JSON.stringify(failures, null, 2));
