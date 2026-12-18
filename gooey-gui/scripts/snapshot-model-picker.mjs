// Saves gooey.ai's "Choose a model" catalog, and its maker icons, for the offline talk.
//   node scripts/snapshot-model-picker.mjs
import { createHash } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";

const SOURCE = "https://gooey.ai/__/llm-models/picker/";
const ICONS_DIR = "public/talk-assets/model-icons";
const ICONS_URL = "/talk-assets/model-icons";
const OUT = "app/components/BeyondAccuracyTalk/model-picker-options.json";

await main();

async function main() {
  const response = await fetch(SOURCE, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ selected: null }),
  });
  if (!response.ok) throw new Error(`${SOURCE}: ${response.status}`);
  const options = await response.json();
  await mkdir(ICONS_DIR, { recursive: true });
  const icons = new Map();
  for (const option of options) {
    if (!option.icon_url) continue;
    if (!icons.has(option.icon_url)) {
      icons.set(option.icon_url, await saveIcon(option.icon_url));
    }
    option.icon_url = icons.get(option.icon_url);
  }
  const snapshot = {
    source: SOURCE,
    fetched_at: new Date().toISOString(),
    options,
  };
  await writeFile(OUT, JSON.stringify(snapshot, null, 1) + "\n");
  console.log(`${options.length} models, ${icons.size} icons → ${OUT}`);
}

async function saveIcon(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url}: ${response.status}`);
  const body = Buffer.from(await response.arrayBuffer());
  const name = `${createHash("sha256").update(url).digest("hex").slice(0, 12)}.${extension(response)}`;
  await writeFile(`${ICONS_DIR}/${name}`, body);
  return `${ICONS_URL}/${name}`;
}

function extension(response) {
  const type = response.headers.get("content-type") || "";
  if (type.includes("svg")) return "svg";
  if (type.includes("webp")) return "webp";
  if (type.includes("jpeg")) return "jpg";
  if (type.includes("icon")) return "ico";
  return "png";
}
