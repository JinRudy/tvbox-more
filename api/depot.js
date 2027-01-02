/** Stable public subscriptions. Upstreams are data only: never load a plugin or forward client headers. */
const { authors } = require("../config/depots.json");

const catalog = new Map(authors.map(row => [row.id, row]));
const repo = "https://raw.githubusercontent.com/xycvip/tvbox-ysc-config/main/";
const qist = "https://qist.wyfc.qzz.io/";
const limit = 1024 * 1024;
const blocked = /成人|18\+|情色|🔞|色猫|免费订阅|星链影视|starlink\.fan|防失联/i;

async function readJSON(url) {
  const response = await fetch(url, {
    headers: { "User-Agent": "okhttp/4.12.0", Accept: "application/json,*/*" },
    signal: AbortSignal.timeout(3700),
    redirect: "error",
  });
  if (response.status !== 200 || Number(response.headers.get("content-length")) > limit) {
    await response.body?.cancel();
    throw new Error("bad response");
  }
  const chunks = [];
  let total = 0;
  for await (const chunk of response.body) {
    total += chunk.length;
    if (total > limit) throw new Error("size limit");
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8").replace(/^\uFEFF/, ""));
}

// Consult the rotating address list only for the corresponding author. An untrusted
// feed cannot turn this into a generic HTTP relay or opt a new origin into service.
function discovered(row, status) {
  const current = status?.sources?.find(x => x.id === row.feed && x.ok === true);
  if (!current || !row.direct) return [];
  const origins = new Set(row.direct.map(value => new URL(value).origin));
  const urls = new Set();
  for (const addr of [current.used_url, ...(Array.isArray(current.source_urls) ? current.source_urls : [])]) {
    if (typeof addr !== "string" || addr.length > 250) continue;
    try {
      const parsed = new URL(addr);
      if (parsed.protocol === "http:") parsed.protocol = "https:";
      if (origins.has(parsed.origin) && !parsed.username && !parsed.password && !parsed.search &&
          !parsed.hash && !/99188?\.json/i.test(parsed.pathname)) urls.add(parsed.href);
    } catch { /* skip malformed hints */ }
  }
  return [...urls].slice(0, 3);
}

function candidates(row, status) {
  const sources = [];
  function add(url, base = url) {
    if (!sources.some(entry => entry.url === url)) sources.push({ url, base });
  }
  if (row.feed) {
    // Stable author output follows upstream moves, including changes of host.
    const path = "output/" + row.feed + ".json";
    const base = row.id === "feimao" ? row.direct[0] : undefined;
    add(repo + path, base);
    add("https://cdn.jsdmirror.com/gh/xycvip/tvbox-ysc-config@main/" + path, base);
  }
  for (const url of [...discovered(row, status), ...(row.direct || [])]) add(url);
  if (row.qist) {
    const base = qist + row.qist;
    add("https://raw.githubusercontent.com/qist/tvbox/master/" + row.qist, base);
    add(base);
    add("https://cdn.jsdmirror.com/gh/qist/tvbox@master/" + row.qist, base);
  }
  return sources;
}

function absolute(value, base) {
  if (typeof value === "string" && /^\.\.?\//.test(value)) {
    // Resolve only the path. Preserve TVBox suffixes such as ;md5; and script options.
    const [path, ...suffix] = value.split(";");
    return [new URL(path, base).href, ...suffix].join(";");
  }
  if (Array.isArray(value)) return value.map(x => absolute(x, base));
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, absolute(v, base)]));
  }
  return value;
}

function normalize(data, base) {
  if (!Array.isArray(data?.sites) || data.sites.length < 2 || data.urls || data.msg ||
      data.warningText || blocked.test(JSON.stringify(data)) ||
      !data.sites.every(s => s && s.key && s.name && s.api)) throw new Error("invalid depot");
  // Never allow third-party DNS, system proxy or token configuration to override the family profile.
  const clean = {};
  for (const key of ["sites", "spider", "lives", "parses", "flags", "rules", "ads", "logo",
                     "wallpaper", "danmaku", "ijk", "headers"]) {
    if (data[key] !== undefined) clean[key] = absolute(data[key], base);
  }
  if (typeof clean.spider !== "string") throw new Error("missing plugin");
  clean.spider = clean.spider.replace(/^http:\/\/oss4liview\.moji\.com\//, "https://oss4liview.moji.com/");
  const plugin = new URL(clean.spider.split(";")[0]);
  if (plugin.protocol !== "https:" || plugin.username || plugin.password) throw new Error("invalid plugin");
  clean.spider = [plugin.href, ...clean.spider.split(";").slice(1)].join(";");
  if (clean.lives && !Array.isArray(clean.lives)) throw new Error("bad lives");
  // Do not republish access tokens embedded in third-party live/parse links.
  for (const key of ["lives", "parses"]) {
    if (Array.isArray(clean[key])) clean[key] = clean[key].filter(x =>
      x && !/[?&](?:token|access_token|auth|password|cookie)=[^&#]+/i.test(x.url || ""));
  }
  return clean;
}

async function load(row, read = readJSON) {
  // Start the maintained feed immediately. If it fails, use another mirror or the latest direct address.
  const hints = row.direct && row.feed ? read(repo + "output/status.json").catch(() => null) : null;
  const first = candidates(row)[0];
  async function attempt(entry) {
    return normalize(await read(entry.url), entry.base);
  }
  try { return await attempt(first); } catch { /* invalid or unavailable */ }
  const remaining = candidates(row, await hints).filter(entry => entry.url !== first.url);
  if (!remaining.length) {
    if (row.id === "yingmi") {
      const cached = normalize(require("../config/yingmi-fallback.json"), first.base);
      cached.notice = "动漫城上游暂不可达，使用 2027-01-02 备用配置";
      return cached;
    }
    throw new Error("unavailable");
  }
  return Promise.any(remaining.map(attempt));
}

async function handler(req, res) {
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("X-Content-Type-Options", "nosniff");
  if (req.method === "OPTIONS") return res.status(204).end();
  if (!["GET", "HEAD"].includes(req.method)) return res.status(405).end();
  const id = req.query.id;
  const row = typeof id === "string" && catalog.get(id.replace(/\.json$/, ""));
  if (!row) return res.status(404).json({ msg: "未知仓位" });
  try {
    const data = await load(row);
    res.setHeader("X-Depot-Source", data.notice ? "snapshot" : "upstream");
    res.setHeader("Cache-Control", "public, max-age=0, must-revalidate");
    res.setHeader("Vercel-CDN-Cache-Control", "public, s-maxage=60, stale-if-error=86400");
    if (req.method === "HEAD") return res.status(200).end();
    return res.status(200).json(data);
  } catch {
    res.setHeader("Cache-Control", "no-store");
    return res.status(502).json({ msg: row.name + " 暂时无法更新，请稍后重试或切换仓位" });
  }
}

module.exports = handler;
module.exports.helpers = { candidates, discovered, load, normalize, readJSON };
