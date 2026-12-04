// Download every meme image from github.com/yyh-001/dsh-meme into the workspace.
import fs from "node:fs";
import path from "node:path";

const REPO = "yyh-001/dsh-meme";
const BRANCH = "main";
const API = `https://api.github.com/repos/${REPO}/git/trees/${BRANCH}?recursive=1`;
const CDN = `https://cdn.jsdelivr.net/gh/${REPO}@${BRANCH}/`;
const ROOT = "E:\\Program\\DSH\\BigFatFish\\SysAtlas\\素材源\\memes";

const IMAGE = /\.(png|jpe?g|gif|webp|bmp)$/i;

async function get(url, asJson = false) {
  const res = await fetch(url, { headers: { "User-Agent": "dsh-agent" } });
  if (!res.ok) throw new Error(`${res.status} ${url}`);
  return asJson ? res.json() : Buffer.from(await res.arrayBuffer());
}

const tree = await get(API, true);
const blobs = tree.tree.filter((e) => e.type === "blob" && e.path.startsWith("memes/"));
const images = blobs.filter((e) => IMAGE.test(e.path));
const meta = blobs.filter((e) => /\.(json|db)$/i.test(e.path));

console.log(`tree blobs under memes/: ${blobs.length}, images: ${images.length}, meta: ${meta.length}`);

let ok = 0;
let failed = 0;
const failures = [];

for (const entry of [...images, ...meta]) {
  const rel = entry.path.replace(/^memes\//, "").replaceAll("/", path.sep);
  const dest = path.join(ROOT, rel);
  try {
    fs.mkdirSync(path.dirname(dest), { recursive: true });
    const buf = await get(CDN + entry.path);
    fs.writeFileSync(dest, buf);
    ok += 1;
    console.log(`ok   ${rel.padEnd(42)} ${(buf.length / 1024).toFixed(1)} KB`);
  } catch (err) {
    failed += 1;
    failures.push(`${entry.path}: ${err.message}`);
    console.log(`FAIL ${rel}: ${err.message}`);
  }
}

console.log(`\ndone: ${ok} saved, ${failed} failed -> ${ROOT}`);
if (failures.length) console.log(failures.join("\n"));
