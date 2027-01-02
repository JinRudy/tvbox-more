/** Cloudflare Pages 私有入口。GitHub 静态文件始终只含相对路径。 */
const children = new Set(["./tvboxvod.json", "./tvboxbackup.json"]);
const headers = {
  "Access-Control-Allow-Origin": "*",
  "Cache-Control": "private, no-store",
  "Referrer-Policy": "no-referrer",
};

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  if (request.method === "OPTIONS") {
    return new Response(null, {
      headers: {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
        "Access-Control-Allow-Headers": "*",
        "Access-Control-Max-Age": "86400",
      },
    });
  }
  const expected = (env.AUTH_KEY || "").trim();
  const protectedPath = url.pathname.endsWith(".json") || url.pathname === "/";
  if (!expected || !protectedPath) return context.next();

  const provided = (url.searchParams.get("key") || "").trim();
  if (provided !== expected) {
    return Response.json({ code: 403, error: "Private TVBox configuration requires a valid key." },
                         { status: 403, headers });
  }

  const response = await context.next();
  if (url.pathname !== "/tvboxmuti.json" || request.method !== "GET" || response.status !== 200) {
    const copy = new Response(response.body, response);
    for (const [name, value] of Object.entries(headers)) copy.headers.set(name, value);
    return copy;
  }

  try {
    const data = await response.json();
    // 只有两个自建文件允许继承密钥。公开作者仓必须使用固定的公开路径。
    if (!Array.isArray(data.urls) || data.urls.length === 0) throw new Error();
    for (const item of data.urls) {
      if (typeof item.url !== "string") throw new Error();
      if (/^https:\/\/tv-bilibili\.minifog\.org\.cn\/depot\/[a-z0-9_-]+\.json$/.test(item.url)) continue;
      if (!children.has(item.url)) throw new Error();
      const child = new URL(item.url, url);
      child.searchParams.set("key", provided);
      item.url = child.href;
    }
    return Response.json(data, { headers });
  } catch {
    return Response.json({ code: 502, error: "Invalid TVBox depot" }, { status: 502, headers });
  }
}
