// Inspect a GitHub repo's tree: image inventory, grouped by directory.
// usage: node tools/inspect_repo.mjs <owner/repo>
const repo = process.argv[2];
if (!repo || !repo.includes("/")) {
  console.error("usage: node tools/inspect_repo.mjs <owner/repo>");
  process.exit(1);
}

const headers = { "User-Agent": "dsh-agent" };
const IMAGE = /\.(png|jpe?g|gif|webp|bmp|avif)$/i;

async function getJson(url) {
  const res = await fetch(url, { headers });
  if (!res.ok) throw new Error(`${res.status} ${url}`);
  return res.json();
}

const meta = await getJson(`https://api.github.com/repos/${repo}`);
const branch = meta.default_branch || "main";
console.log(`repo: ${repo}  branch: ${branch}  size: ${meta.size} KB  desc: ${meta.description || "-"}`);

const tree = await getJson(
  `https://api.github.com/repos/${repo}/git/trees/${branch}?recursive=1`,
);
const blobs = tree.tree.filter((e) => e.type === "blob");
const images = blobs.filter((e) => IMAGE.test(e.path));

console.log(`files: ${blobs.length}  images: ${images.length}  truncated: ${tree.truncated}`);

const byExt = {};
const byDir = {};
let bytes = 0;
for (const img of images) {
  const ext = img.path.split(".").pop().toLowerCase();
  byExt[ext] = (byExt[ext] || 0) + 1;
  const dir = img.path.includes("/") ? img.path.slice(0, img.path.lastIndexOf("/")) : "(root)";
  byDir[dir] = (byDir[dir] || 0) + 1;
  bytes += img.size || 0;
}
console.log("by extension:", byExt);
console.log(`image bytes: ${(bytes / 1024 / 1024).toFixed(2)} MB`);
console.log("by directory:");
for (const [dir, count] of Object.entries(byDir).sort((a, b) => b[1] - a[1]).slice(0, 40)) {
  console.log(`  ${String(count).padStart(4)}  ${dir}`);
}
console.log("sample images:");
for (const img of images.slice(0, 12)) {
  console.log(`  ${img.path}  ${((img.size || 0) / 1024).toFixed(1)} KB`);
}
