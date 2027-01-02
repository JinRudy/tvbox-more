# TVBox 家庭点播、作者多仓与直播

## 电视只填这一个地址

```text
https://tv-bilibili.minifog.org.cn/tvboxmuti.json
```

在 FongMi 的配置页导入后先打开「无水 · 家庭直连」，在配置列表切换到备用仓或第三方整仓。原来只导入了两个仓的设备需要重新导入一次上面的总地址。第三方仓保留各自的站点、解析器和直播项，不把几百个站混进首页。仅在主仓切换站点看不到其他作者，请切换配置。新增仓位时，已将目录展开保存的客户端仍需刷新或重新导入总地址。

- 自建主仓和备用仓只用家宽验证过的原生 JSON 接口，不依赖第三方 JAR。总目录和两个自建仓都附有自建直播、饭太硬的虎牙和斗鱼列表、肥猫综合电视和高天电视精选。
- 作者整仓包括饭太硬综合、0826、增强 0821、PG 0825、肥猫、王二小、潇洒、摸鱼儿、嗷呜、菜妮丝、小马、高天系列、动漫城、鹏九、L 佬、TSQ。包含多个变体，站点有重复。只在信任相应作者时切换，客户端可能下载并运行其 JAR、脚本或调用第三方解析。请仅访问有权使用的内容，不向外仓提供私人凭据。
- GitHub Raw 备选总入口为 `https://raw.githubusercontent.com/JinRudy/tvbox-more/main/tvboxmuti.json`。两个自建仓相对于目录加载，作者仓统一使用上述 Vercel 域名。公开地址不接收私有密钥。

### 作者仓如何更新

`config/depots.json` 管理仓位和入口。每个作者仓固定使用 `/depot/<id>.json`。服务端在打开或刷新该仓时请求上游，成功响应设置 60 秒 CDN 缓存。上游更新、镜像同步、网络和客户端缓存均会影响实际生效时间。这不是后台强制推送到电视。

`api/depot.js` 使用 xycvip/tvbox-ysc-config 的分仓输出和地址清单、qist/tvbox 及已检查的来源。它跟随维护项目输出更新，主入口失效后尝试同仓候补。换址清单仅允许同作者已登记域名，不能通过请求传入任意目标。新域名若没有被维护项目收录，需要由仓库维护者补录。服务不会自行执行第三方代码或解密封装。相对资源按对应上游补全，忽略根级代理、DNS、hosts 等配置，并过滤明显的成人标记和带凭据的直播链接。这不等于对第三方代码或全部内容做过安全审计。

Actions 会检查各个完整 JSON，某个上游暂时不可用时保留固定入口。全部候补失效且边缘缓存不可用时，该仓返回 502，请暂时切到其他仓。作者仓仅检查配置结构，不代表其中每个站点、频道均能播放。

如果客户端不识别多仓相对路径，或者多仓加载慢，可把对应子仓直接作为点播配置，少下载一次文件。

| 用途 | 公开地址 |
| --- | --- |
| 主仓 | `https://raw.githubusercontent.com/JinRudy/tvbox-more/main/tvboxvod.json` |
| 备用 | `https://raw.githubusercontent.com/JinRudy/tvbox-more/main/tvboxbackup.json` |
| 原有直播 | `https://tvbox.wushui.fun/tvboxlive.txt` |

如果本地宽带访问 GitHub Raw 不稳定，可下载单个子仓 JSON 导入，或将三个 JSON 保持文件名放在同一目录供客户端访问。本地文件需要手动更新，不能把电脑文件路径当作电视网址。

**私有部署**　Cloudflare Pages 启用 `AUTH_KEY` 后，应沿用带密钥的私有入口。中间件只会给同目录的两个子仓传递密钥，不会附加到直播或第三方接口。未授权的 JSON 请求应返回 403。GitHub 上的静态配置是公开的，切勿把真实密钥、Cookie、Token 写进仓库、日志或第三方代理地址。私有域名的鉴权不保护 GitHub 上的公开文件。

## 自建站点筛选与更新

1. `config/candidates.json` 独立保存候选站和首选分类，按优先级排列。原生 API 限定为不同域名，候选失败不会被永久删除。来源包括原自建站和旧目录中 Qist 的原生站。第三方整仓单独列出，不会进入自建站点列表。
2. `scripts/discover.py` 从已知上游提取尚未收录的 HTTPS 原生接口，在任务日志中列出。新地址需要审核后加入候选池并实测。工具只读 JSON，不加载上游脚本。
3. 家宽复测检查 DNS、TCP、TLS、首页、首选分类、搜索与详情。分类首项的更新时间必须在最近七天内。对搜索结果的首集和分类首项的末集分别检查 HLS 清单及开头、中间各一个 TS 分片，每个最多读取 16 KiB。两个搜索样本都通过、且所有指定的交叉 DNS 测试都通过才更新 `config/home_verified.json`。记录只含日期和站点配置摘要，不记录家庭 IP。更改站点配置后原记录失效。
4. GitHub Actions 每天 UTC 04:00 和 16:00 计划运行。对候选池重新检测，失败时换关键词复查。仅发布已有家宽记录且本轮通过的站点。连续两次失败的站本轮不发布，恢复后可自动回归。若所有在用站点的目录、搜索、详情都正常，但至少两个且至少半数在用站点连续两次仅在媒体阶段返回 403/404，云端会明确标记“播放未确认”，整组只读保留上次家宽验证的配置，不把受限结果算作通过。家庭本地验证不放宽要求。家宽记录超过 14 天时提醒复测，云端不会自行刷新家宽记录。
5. 主仓按顺序最多取 3 个站，至少留 1 个不同域名给备用仓。总数少于 2 个或不足上次家宽验证数的一半时，整组保留上一版并报错。直播单独验收，失败的文件组不会阻止另一组发布。文件未变化时不会生成空提交。

静态 JSON 只存接口，实际节目列表由各站即时返回。云端网络与家庭宽带的可达性可能不同。抽样不能证明完整播放、硬件解码或所有运营商均可用。未能确认的加密分片不会自动入选。分类仅影响客户端展示，**不能代替家长控制**，不保证搜索结果、首页推荐和广告适合儿童。

## 本地维护

使用 Python 3.10+ 和 Node.js 24。默认检查只需标准库，显式指定 DNS 时另需 dnspython。在仓库根目录执行。

```sh
# 离线测试
python3 -m unittest discover tests
node --test tests/*.mjs

# 在线检查所有作者仓的配置，不执行插件
node scripts/check_depots.cjs

# 查看新接口与复测预览，不写配置
python3 scripts/discover.py
python3 scripts/generate.py

# 家宽验证并写入记录、主仓、备用仓和目录。请在真实直连网络下运行
python3 scripts/generate.py --record-home

# 或在 macOS 虚拟网卡环境指定实际网卡和家庭路由器，追加其他 DNS 做交叉验证
python3 -m pip install dnspython
python3 scripts/generate.py --record-home --interface en0 --dns 192.168.1.1 --dns 223.5.5.5 --dns 114.114.114.114

# 使用已保存的家宽记录复测并生成点播，或只构建直播
python3 scripts/generate.py --publish
python3 scripts/run_all_cleaners.py --only live
```

重复指定 DNS 时，第一组执行完整测试，后续每一组再验证一次搜索与近期剧集。macOS 指定网卡后，显式 DNS 查询和 HTTPS 请求都会绑定该网卡。不会修改系统设置。家宽验证命令仅更新本地文件。检查差异和测试结果后将候选池、记录和三个 JSON 一起提交。Actions 中手动选择 `check` 仅检查，`vod`、`live`、`all` 分别发布对应文件组。推送到 main 会运行只读检查。

## 直播维护

原直播仍用 `tvboxlive.txt`，主仓和备用仓都保留 `lives`。现有代理、直播分组及 B 站动态直播地址不变。B 站频道需保留以下请求头格式，实际可用性取决于房间开播和上游响应。

```text
https://tv-bilibili.minifog.org.cn/bili/6#User-Agent=Mozilla/5.0&Referer=https://live.bilibili.com/
```
