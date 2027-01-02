/** Periodic, read-only validation of the same updater used by the hosted subscriptions. */
const { authors } = require("../config/depots.json");
const { load } = require("../api/depot.js").helpers;
const fs = require("node:fs");

async function check() {
  const pending = authors.slice();
  const failures = [];
  async function worker() {
    while (pending.length) {
      const row = pending.shift();
      try {
        const data = await load(row);
        if (data.notice) console.log("::warning::" + data.notice);
        console.log(row.name, data.sites.length, "个点播站", data.lives?.length || 0, "组直播");
      } catch {
        failures.push(row.name);
        console.log("::warning::" + row.name + " 本轮上游配置暂不可用，保留固定仓位");
      }
    }
  }
  await Promise.all(Array.from({length: 4}, worker));
  const message = "作者仓配置检查 " + (authors.length - failures.length) + "/" + authors.length +
      "。仅验证 JSON，不运行插件。" + (failures.length ? "待复查：" + failures.join("、") : "");
  console.log(message);
  if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, "\n" + message + "\n");
  if (failures.length === authors.length) process.exitCode = 1;
}

check().catch(() => { console.error("作者仓检查中断"); process.exitCode = 1; });
