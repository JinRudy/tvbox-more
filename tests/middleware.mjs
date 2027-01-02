import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { onRequest } from "../functions/_middleware.js";

const host = "https://tv.example";
const secret = "fixture-only +?#";
const query = "?key=" + encodeURIComponent(secret);
const depot = JSON.parse(await readFile(new URL("../tvboxmuti.json", import.meta.url)));

function handle(path, { enabled = true, method = "GET", next = () => Response.json(depot) } = {}) {
  return onRequest({
    request: new Request(host + path, { method }),
    env: enabled ? { AUTH_KEY: secret } : {},
    next,
  });
}

test("private root and both children require a valid key", async () => {
  for (const path of ["/", "/tvboxmuti.json", "/tvboxvod.json", "/tvboxbackup.json"]) {
    for (const suffix of ["", "?key=wrong"]) {
      const res = await handle(path + suffix, { next: () => assert.fail("should reject before reading") });
      assert.equal(res.status, 403);
      assert.match(res.headers.get("Cache-Control"), /no-store/);
      assert.doesNotMatch(await res.text(), /fixture-only/);
    }
  }
});

test("valid key follows both same-origin children only", async () => {
  const res = await handle("/tvboxmuti.json" + query);
  assert.equal(res.status, 200);
  assert.match(res.headers.get("Cache-Control"), /no-store/);
  const data = await res.json();
  assert.deepEqual(data.lives, depot.lives);
  assert.equal(data.urls.length, depot.urls.length);
  assert.deepEqual(data.urls.slice(2), depot.urls.slice(2));
  assert.ok(data.urls.length > 2);
  assert.doesNotMatch(JSON.stringify(data.urls.slice(2)), /fixture-only|key=/);
  for (const [i, item] of data.urls.slice(0, 2).entries()) {
    const url = new URL(item.url);
    assert.equal(url.origin, host);
    assert.equal(url.pathname, ["/tvboxvod.json", "/tvboxbackup.json"][i]);
    assert.deepEqual([...url.searchParams], [["key", secret]]);
    const child = await handle(url.pathname + url.search, {
      next: async () => new Response(await readFile(new URL(".." + url.pathname, import.meta.url))),
    });
    assert.equal(child.status, 200);
    assert.match(child.headers.get("Cache-Control"), /no-store/);
    assert.ok((await child.json()).sites.length);
  }
});

test("external destinations, query tricks and broken JSON cannot receive the key", async () => {
  for (const url of ["https://other.example/tvboxvod.json", "//other.example/tvboxbackup.json",
    "./tvboxvod.json?next=elsewhere", "./../tvboxvod.json", "./tvboxvod.json.bak",
    "https://tv-bilibili.minifog.org.cn/depot/x.json?key=bad", "https://tv-bilibili.minifog.org.cn/depot/../tvboxvod.json"]) {
    const res = await handle("/tvboxmuti.json" + query, { next: () => Response.json({urls: [{url}]}) });
    assert.equal(res.status, 502);
    assert.doesNotMatch(await res.text(), /fixture-only/);
  }
  assert.equal((await handle("/tvboxmuti.json" + query, { next: () => new Response("{") })).status, 502);
});

test("public deployment, live, HEAD and preflight", async () => {
  assert.deepEqual(await (await handle("/tvboxmuti.json", { enabled: false })).json(), depot);
  assert.equal(await (await handle("/tvboxlive.txt", { next: () => new Response("live") })).text(), "live");
  assert.equal((await handle("/tvboxmuti.json", {method: "OPTIONS"})).status, 200);
  const res = await handle("/tvboxmuti.json" + query, { method: "HEAD", next: () => new Response(null) });
  assert.equal(res.status, 200);
  assert.equal(res.body, null);
});
