import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import handler from "../api/depot.js";

const { candidates, discovered, load, normalize, readJSON } = handler.helpers;
const config = JSON.parse(await readFile(new URL("../config/depots.json", import.meta.url)));
const depot = JSON.parse(await readFile(new URL("../tvboxmuti.json", import.meta.url)));
const sample = () => ({
  sites: [{ key: "one", name: "站点一", api: "./js/test.js", ext: { entry: "../ext.json" } },
          { key: "two", name: "站点二", api: "csp_Demo" }],
  lives: [{ name: "电视", url: "./list.txt" }],
  spider: "./jar/fan.txt;md5;abc", parses: [{ url: "https://demo.example/api" }],
});
const base = "https://qist.wyfc.qzz.io/folder/0826.json";
const author = id => config.authors.find(row => row.id === id);

test("multiplex author list is complete, deterministic and distinct", () => {
  const ids = new Set();
  for (const row of config.authors) {
    assert.match(row.id, /^[a-z0-9_-]+$/);
    assert.ok(!ids.has(row.id));
    ids.add(row.id);
    const urls = candidates(row);
    assert.ok(urls.length);
    assert.ok(urls.every(x => x.url.startsWith("https://") && !x.url.includes("?")));
    assert.ok(depot.urls.some(x => x.name === row.name &&
      x.url === "https://tv-bilibili.minifog.org.cn/depot/" + row.id + ".json"));
  }
  assert.equal(depot.urls.length, ids.size + 2);
});

test("site, plugin with md5, nested extension and live paths resolve against the upstream", () => {
  const data = normalize(sample(), base);
  assert.equal(data.spider, "https://qist.wyfc.qzz.io/folder/jar/fan.txt;md5;abc");
  assert.equal(data.sites[0].api, "https://qist.wyfc.qzz.io/folder/js/test.js");
  assert.equal(data.sites[0].ext.entry, "https://qist.wyfc.qzz.io/ext.json");
  assert.equal(data.sites[1].api, "csp_Demo");
  assert.equal(data.lives[0].url, "https://qist.wyfc.qzz.io/folder/list.txt");
});

test("does not forward root secrets, device DNS or proxy controls", () => {
  const data = { ...sample(), token: "example", hosts: ["abc"], proxy: ["unsafe"], doh: ["unsafe"] };
  data.lives.push({ name: "private", url: "https://example.org/a?token=example" });
  const result = normalize(data, base);
  assert.equal(result.lives.length, 1);
  assert.ok(!("hosts" in result || "proxy" in result || "token" in result || "doh" in result));
});

test("invalid or adult config cannot replace a whole author", () => {
  for (const bad of [{ sites: [] }, { urls: [] }, { sites: [{}, {}] },
                     { msg: "失效" }, { warningText: "加群" }, { spider: "http://example.org/x.jar" },
                     { lives: [{ name: "18+" }] }]) {
    assert.throws(() => normalize({ ...sample(), ...bad }, base));
  }
});

test("a new address under the same author is recognized, no arbitrary external origin", async () => {
  const row = author("feimao");
  const url = row.direct[0] + "new/config.json";
  const status = { sources: [{ id: row.feed, ok: true, used_url: url, source_urls: [
    "https://example.org/redirect", "http://127.0.0.1/a", "https://other.net/", row.direct[0]+"?token=x",
    row.direct[0].replace("https://", "https://account@"), "not a URL",
  ] }] };
  assert.deepEqual(discovered(row, status), [url]);
  const result = await load(row, async x => {
    if (x.endsWith("/status.json")) return status;
    if (x === url) return sample();
    throw new Error("old origin unavailable");
  });
  assert.equal(result.spider, row.direct[0] + "new/jar/fan.txt;md5;abc");
});

test("switch between primary, mirror and preserved Qist repository on failure", async () => {
  const row = author("fantaiying");
  const result = await load(row, async u => u.includes("qist.wyfc.qzz.io") ? sample() : { error: "403" });
  assert.equal(result.sites.length, 2);
  assert.match(result.spider, /^https:\/\/qist\.wyfc\.qzz\.io\/jar/);
  await assert.rejects(load(row, async () => { throw new Error("timeout"); }));
});

function response() {
  return {
    headers: {}, setHeader(k, v) { this.headers[k] = v; },
    status(code) { this.code = code; return this; },
    json(body) { this.body = body; }, end() {},
  };
}
test("only fixed IDs work; no arbitrary URL, cookies, query or auth passthrough", async t => {
  const requests = [];
  t.mock.method(globalThis, "fetch", async (target, init) => {
    requests.push([target, init]);
    return Response.json(sample());
  });
  for (const id of ["constructor", "__proto__", "https://example.org", "../a", ["feimao"], "missing"]) {
    const res = response();
    await handler({ method: "GET", query: {id} }, res);
    assert.equal(res.code, 404);
  }
  assert.equal(requests.length, 0);
  const res = response();
  await handler({ method: "GET", query: {id: "fantaiying.json", key: "private-key", url: "file:///etc"},
                  headers: {Cookie: "private-cookie"} }, res);
  assert.equal(res.code, 200);
  assert.ok(!JSON.stringify(requests).includes("private-"));
  assert.equal(requests[0][1].redirect, "error");
  assert.match(res.headers["Vercel-CDN-Cache-Control"], /s-maxage=60/);
  assert.ok(res.body.sites.length);
});
test("oversize content and HTML rejected, no caching on outage", async t => {
  const mock = t.mock.method(globalThis, "fetch", async () => new Response("x".repeat(1100000)));
  await assert.rejects(readJSON("https://example.org"), /size limit/);
  mock.mock.mockImplementation(async () => new Response("<html>sites</html>"));
  const res = response();
  await handler({ method: "GET", query: {id: "feimao"} },res);
  assert.equal(res.code, 502);
  assert.equal(res.headers["Cache-Control"], "no-store");
});

test("single-origin anime depot uses a labelled snapshot only during an outage", async () => {
  const row = author("yingmi");
  const snap = await load(row, async () => { throw new Error("timeout"); });
  assert.match(snap.notice, /备用配置/);
  assert.equal(snap.sites.length, 27);
  assert.equal(snap.sites[0].api, "https://www.yingm.cc/dm/js/drpy2.min.js");
  assert.doesNotMatch(JSON.stringify(snap), /[?&](token|key|password|auth)=/i);
  const fresh = await load(row, async () => sample());
  assert.equal(fresh.notice, undefined);
  assert.equal(fresh.sites.length, 2);
});
