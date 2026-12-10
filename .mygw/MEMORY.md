# 项目记忆库

这是给 AI 看的长期记忆：每次开工前它会先读这里，做完事会往下面追加。你也可以直接改。不要写密钥、密码。

## 项目是什么

脉客星球（maikeai.cn）：给没有专职运营的小商家用的对话式运营营销工具。商家和 AI 聊几句，AI 搭好「策划、创作、你来拍板、发布、获客」五个岗位的工作流，生成图文和视频，定时发到抖音、小红书，在评论区找意向客户并起草回复。发布和互动在商家自己电脑上的执行端（对商家叫「脉客助手」）里、用商家自己登录的账号操作页面完成。

先读哪几份：产品说明 `PRODUCT.md`，视觉规范 `DESIGN.md`，接口和数据以 `docs/契约.md` 为准（30 节），任务怎么拆见 `docs/工作台-实施总图.md`，依赖和许可见 `THIRD_PARTY.md`。文档和脚本里把仓库根目录叫 `marketing/`。

五块：

- `api/`：FastAPI 控制面（Python，SQLAlchemy、Alembic，默认 SQLite）。入口 `uvicorn api.main:app --port 8100`；另有 `api/worker.py`（定时任务）和 `api/media_worker.py`（配图、配音、ffmpeg 合成）。包的依赖方向固定为 `flow → content → mk → 基础`。
- `runner/mkrunner/`：执行端（Python + patchright 操作本机浏览器），适配器有 `fake`、`xhs`、`douyin`；命令是 `python -m mkrunner pair / run / status / probe / debug`。
- `web/`：商家端（Vite 6、React 18、Tailwind 3、TanStack Query），端口 5273，`/api` 代理到 8100；`npm run dev:demo` 是不要后端的演示模式（`web/src/demo/` 在浏览器里模拟接口）。
- `admin/`：管理后台（Vite、React 19、Ant Design 6），端口 5274。
- `tools/`（`check_*.py` 各种检查、`e2e_local.py` 全链路、执行端打包）和 `deploy/`（Linux 一键拉起 `box_up.sh`，Windows、Mac 的执行端安装脚本）。

验证命令（契约第 11 节）：后端 `python -m pytest`，执行端 `cd runner && python -m pytest`，商家端 `cd web && npm run build && npm test`，后台 `cd admin && npm run build`，全链路 `python tools/e2e_local.py`。

现状（2026-12-08）：仓库只有一个提交（Initial commit），远程 `origin` 在 GitHub；另有一个 Orca 的工作树 `C:\Users\Administrator\orca\workspaces\maikeai\anhinga`（分支 `anhinga`，和 main 是同一个提交）。按文档，线上是演示模式（AI 和媒体走内置的模拟实现）；小红书、抖音适配器的代码写完了，但没有一项用真实账号校准通过（`docs/适配器验证记录.md`），平台开关保持关闭。

## 约定

- （例如：接口统一放 src/api，提交信息用中文）
- 2026-12-08 硬约束（`PRODUCT.md`、契约）：界面和文案不出现 emoji；只用 `THIRD_PARTY.md` 列出的依赖，新增前先核对 LICENSE 原文并登记；适配器只操作页面，不实现也不调用平台的签名算法；写操作（发布、评论、私信）失败不自动重试，确认不了的记「不确定」交给人核对；不编造用户数、好评、案例，不做假倒计时和假进度条。
- 2026-12-08 对外用语：说「团队」「岗位」，不说「工作流节点」（团队页的高级模式除外）；「见面礼」「执行端 / 脉客助手」「战报」是固定叫法。说话像同事汇报工作，短句、具体，不用营销腔。
- 2026-12-08 商家端的视觉只有 `DESIGN.md` 这一套（晴空蓝），写页面前先读；正文字号不小于 14px。
- 2026-12-08 真实平台的每项能力，要在 `docs/适配器验证记录.md` 登记「通过」（真实账号真做过并人工确认）以后，才能在管理后台打开对应开关。
- 2026-12-08 工作区里不是我改的改动不还原；会丢改动或数据的操作先说清会丢什么、等用户同意。
- 2026-12-09 封号风险的提示分档，规则全在 `web/src/pages/accounts/risk.ts`：浏览、点赞、收藏是「风险较低」，私信「风险中等」，关注、评论「风险较高」。每个账号第一次开主动互动时弹一次完整说明；之后低风险的不再弹窗，只在那一行下面提醒一句；中、高风险的弹一个只讲这一项的短确认。话要说实：写明「严重时会限制甚至封禁账号」「没办法保证不被限制」，不写「安全」「不会封号」。接口没变，第一次开某一项仍然带 `risk_ack`（契约第 28 节）。
- 2026-12-09 被平台限流（`rate_limited`）或限制（`account_restricted`）的账号用红色，和「没登录」的橙色分开；按钮叫什么、先带人去哪，统一由 `web/src/pages/accounts/shared.tsx` 的 `riskPlan` 决定，别在各个组件里各写一套。
- 2026-12-09 用真实账号测试的规矩：先只读（接口只发 GET；看页面时用 `.mygw/tasks/cdp.mjs` 的 `READONLY=1` 把修改类请求拦下）；执行端只用 `python -m mkrunner probe`（只核对页面元素）和 `debug <平台> <方法> --dry-run`（走到提交前停下截图）。会真的发内容、发回复的主循环（`mkrunner run`）和改线上设置，要用户明确点头才做。用户给的账号密码只用来登录，不写进任何文件；登录凭证用完就退出登录并删掉。
- 2026-12-09 获客回复的三条规则（契约第 31 节）：先回哪些由 `engage.engage_order` 定（空 = 先找到的先回，`newest`，`score`），逻辑在 `api/mk/engage_order.py`，起草和派发共用；「互动时间范围」派发时也认，时间外的已批准回复留着不发；联系方式仍然一律拦，只有商家自己写在引导话里的网址放行、记一条提醒（命中种类 `own_link`），界面上要写明「更容易被删、被限流，严重时会限制账号」。这两项设置只管「获客号回复线索评论」，不管养号互动和回复自己作品下的评论。
- 2026-12-09 账号被平台拦过（验证码、限流、受限）之后 3 天是减量期，每种动作的每天上限自动减半（`api/mk/limits.py` 的 `warmup_cap`，契约第 32 节）；没发出去的回复可以「再发一次」，结果不确定的不行（契约第 33 节）；回复顺序的默认值是「评论越新越先回」；平台能力表只写执行端真的实现了的（抖音没有私信）。
- 2026-12-09 改了接口或规则就同步改 `docs/契约.md`；线上的代码和工作区里那批没提交的改动大体一致（线上获客任务已经有时间段那几个字段），但本地新改的东西要用户自己部署才会在线上生效，我没有服务器的权限。

## 做过的事

- （日期）做了什么、结果怎样
- 2026-12-08 队员接手：读了 `PRODUCT.md`、`THIRD_PARTY.md`、`docs/` 下的实施总图、走查记录、岗位能力规范、适配器验证记录，看了目录结构和没提交的改动，跑了 web 的类型检查和测试（23 个文件 231 条全过）。只填了这份记忆库，别的文件没动。`docs/契约.md` 只看了章节目录，没有通读。
- 2026-12-08 接手时工作区里有别人留下、没提交的改动（22 个文件有改动，5 个新文件），是两件事：一是客户页按时间范围和意向分筛线索、获客岗位「只互动某个时间段内的」（`api/mk/time_filter.py`、`api/flow/workflow.py`、`web/src/lib/timeRange.ts`、`LeadsPanel.tsx`、`RoleEditors.tsx` 等）；二是执行端碰到验证码或短信验证时暂停、把浏览器窗口弹到最前面等人处理（`runner/mkrunner/browser.py`、`live.py`、`jobs.py`、`adapters/base.py` 和两个平台的适配器）。不是我改的，没有动。
- 2026-12-09 装环境：Python 3.13.17（python.org 官方安装包，只装给当前用户，在 `%LOCALAPPDATA%\Programs\Python\Python313`）；项目根目录下建了 `.venv`（不进 git），装了 `requirements-dev.txt` 和 `runner/requirements-dev.txt`；`admin/` 用 `npm ci` 装了依赖；ffmpeg n9.1（GitHub 上 FFmpeg-Builds 的 win64-gpl 版，带 libx264）放在 `%LOCALAPPDATA%\Programs\ffmpeg\bin`，已经加进当前用户的 PATH。测试都用 `.venv\Scripts\python.exe -m pytest` 跑（执行端要先 `cd runner`，约 10 分钟，会真的起本机 Chrome）。
- 2026-12-09 装完跑的基线（工作区带着别人没提交的改动）：后端 307 过、1 失败；`api/ai/tests` 加 `api/media/tests` 全过（装了 ffmpeg 以后没有跳过的）；执行端 242 过、2 失败；商家端类型检查、测试、打包都过；后台打包过；`tools/e2e_local.py` 全链路通过（48 秒）。3 条失败见「踩过的坑」。
- 2026-12-09 商家端账号页的弹窗和封号风险提示（走查记录第三轮 Z19 到 Z22，只改了 web，接口没变）：风险提醒分档，不再每开一项弹一遍几乎一样的长说明；「主动互动」标题下随时能点开整段风险说明；平台要验证时只弹一个窗口列出所有在等的账号、带剩余时间，关掉后刷新页面不再弹，账号卡片上一直有提示；被限流、被限制的账号用红色，按钮改成「调低每天上限」「歇够了，确认状态」「确认状态」。新文件 `web/src/pages/accounts/risk.ts`、`web/src/lib/verify.ts`，改了 `GrantsDrawer.tsx`、`AccountCard.tsx`、`shared.tsx`、`components/shell/VerifyAlert.tsx`。执行端那边（浏览器窗口什么时候弹出来、验证码怎么等人）没动，那是别人没提交的改动，而且要真实账号才能验证。没有提交。
- 2026-12-09 用用户的线上账号做了真实测试（走查记录第四轮 Z23 到 Z25），全程没有真的发出内容、没改线上设置。线上工作区：一个小红书号（本机账号目录 9，运营号）、一个抖音号（目录 11，获客号），都在这台电脑的脉客助手上（配对到 maikeai.cn，数据目录 `%APPDATA%\Maike`，打包版装在 `%LOCALAPPDATA%\Maike\runner`）。修了三件：小红书图文发不出去（「上传图文」标签有一份在屏幕外，点了没反应，`runner/mkrunner/adapters/xhs/publish.py`，真实页面上演练到发布前通过）；脉客助手离线时账号页不再写「AI 正在干活」（`AutomationBar.tsx`、`shared.tsx` 的 `workState`）；助手页步骤列表标识重复（`Chat.tsx`）。没修的问题列在走查记录第四轮末尾（抖音搜索页元素配置失效、抖音私信能授权但执行端不支持、浏览器窗口反复弹出等）。源码里的修改要重新打包安装脉客助手、网页要重新部署才会在线上生效，都还没做。
- 2026-12-09 按用户要求做了获客回复的三项改动（走查记录第五轮 Z26 到 Z28）：先回哪些评论；发送时也认互动时间范围；引导话里的自家网址放行只提醒。后端、网页、演示模式（只加了顺序这一项）、测试、契约都改了；顺手把 `test_nurture_loop.py` 里那条一直失败的测试的期望值补齐。后端全部测试、商家端 263 条测试都过。没有提交，没有部署。用户要的「我这个账号改成带 jinhangyun.cn、不带二维码图」还没在线上账号上改：线上旧检查会把网址当禁止内容，要等线上更新后再改（团队页获客设置：引导话改成带网址的，默认附图去掉），线上已批准的 358 条旧回复也要那时批量改。
- 2026-12-09 按用户要求以测试的身份排查了一轮，只提问题、没改代码。清单共 20 条，存在 `.mygw/tasks/qa-list.md`（不进 git），等用户按编号确认后再改。商家端各页的地址以 `web/src/App.tsx` 的路由为准：客户页是 `/leads`，不是 `/customers`。
- 2026-12-09 用户确认「全部修改，修改完后部署上线」。20 条改了 18 条（走查记录第六轮 Z29 到 Z46，契约第 32 到 34 节），逐条状态在 `.mygw/tasks/qa-progress.md`。没改的两条（小红书进作者主页、扫码时找不到二维码）要用户在场用真实账号复现。部署还没做：这台电脑没有配置服务器连接，项目里只有在服务器上跑的 `deploy/box_up.sh`，要用户给服务器地址和登录方式（写进他电脑上的 ssh 主机配置，不要记在这里）。
- 2026-12-09 这几轮的改动已提交并推送到 GitHub（提交人沿用首次提交的身份，这台电脑没配 git 的姓名邮箱）。脉客助手版本号升到 0.4.3 并打好了 Windows 包：`python tools/pack_runner.py --python-embed <嵌入式 Python 3.13.5 的 zip> --wheels <依赖包目录> --server https://maikeai.cn --verify`，产物在 `var/dist/`（不进 git）。两样输入在 `.mygw/tasks/pack/`，依赖包用 `pip download -r runner/requirements.txt --only-binary=:all: --platform win_amd64 --python-version 3.13.5` 下。还没传到服务器、没在这台电脑上重装。
- 2026-12-09 已上线。服务器是阿里云上的一台 Linux，项目在 `/opt/maike`（不是 git 仓库，文件属于 maike 用户，Python 3.12），systemd 服务是 maike-api、maike-worker、maike-media、maike-runner、maike-fakesite，Caddy 把 maikeai.cn 转到 127.0.0.1:8100，网页用的是 `web/dist`，脉客助手安装包和 `runner-latest.json` 在 `var/dist`。上线做法：本机 `npm run build` 后把 api、runner/mkrunner、web/dist 打成压缩包传上去，服务器上先备份代码和数据库到 `var/backup/`，再 rsync、重启四个服务、查健康，脚本留在 `.mygw/tasks/remote/deploy.sh`。登录用的是用户在网页终端里授权的一把专用钥匙（在用户电脑的 .ssh 目录里，叫 maikeai_deploy）。版本信息文件里 Mac 的两项要保留，Mac 包这次没重打，还是 0.4.2。
- 2026-12-09 线上账号已按用户要求改好：引导话换成带 jinhangyun.cn 的、去掉默认附图，358 条已批准的旧回复批量改了文案并去掉图（原文备份在 `.mygw/tasks/`）。用户电脑上的脉客助手还是 0.4.2、没开：一开就会开始真发，要用户点头。
- 2026-12-10 用户要求所有 AI 生图、生视频改走聚合站 kdaiapi（https://kdaiapi.com，文档 https://kdaiapi.com/reference）。新文件 `api/media/kdai.py`、`api/media/tests/test_kdai.py`；型号带斜杠的走聚合站，内置模型清单 `DEFAULT_GEN_MODELS` 全换成聚合站的 6 个（Seedream 5.5、Nano Banana 2、GPT Image 2、万相 3.0、Seedance 2.5、可灵 3.0 Pro）；后台媒体设置加了聚合站地址和密钥；契约第 20 节已补。每个型号的参数按 `GET /api/models/{型号}` 核对过。后端全部测试过，后台打包过，规则和风格检查和改动前一样（都是原来就有的问题）。聚合站的 API 密钥还没填（环境变量和后台都没有），没有真调过一次。没有提交，没有部署。用户给的聚合站登录账号密码不要记在这里。
- 2026-12-10 去掉火山方舟官方媒体调用（删除 `api/media/ark.py`、`api/media/tests/test_ark.py`，移除配置、后端接口和后台 `Media.tsx` 中的 `ark_*` 字段，Seed 系列全走聚合站 kdaiapi；旧库残留的 `doubao-*` 默认型号在 `mediacfg.py` 自动回退默认万相）。同步按支付宝开放平台「即刻收直连模式（`alipay.aipay.nowpaydirect.*`）」官方 snake_case 协议修正 `api/payments/alipay_vibe.py`（`out_product_id` 默认 `DIRECT_1d6b6dc2c4973641b5d080fc62d78a45`、`external_buyer_id`、`out_request_no`、`sku_id`、`amount`、`capability_status`、`charging_options`、`purchase_qr_code`/`purchase_url`、`consume_status`），并在 `GET /orders/{no}` 增加收银台轮询自动查单核销、后台「测试连接」真实调 `charge.query` 回显商品状态与档位。后端全量 pytest、admin 构建、web 构建和 260 条测试全过。尚未提交和部署。

## 踩过的坑

- （日期）什么问题、怎么解决的
- 2026-12-08 这台电脑原来没有能用的 Python（`python` 只是应用商店的占位程序），`admin/` 也没装依赖。12-09 已经装好，用法见「做过的事」里 12-09 装环境那条。
- 2026-12-08 PowerShell 里要写 `npm.cmd`（直接敲 `npm` 会被执行策略拦住）。
- 2026-12-08 `web/src/pages/customers/timeRange.ts`（和它的测试）只被自己的测试引用，页面用的是内容几乎一样的 `web/src/lib/timeRange.ts`：像是同一件事做了两遍留下的。两份都是没提交的新文件，接着做这一块之前先问清留哪份。
- 2026-12-09 `winget` 在这台电脑上打不开软件源（0x8a15000f），装东西只能去官方地址下安装包。Python 3.13.18 没有 Windows 安装包，装的是 3.13.17。ffmpeg 要用带 libx264 的 GPL 版（`api/media/edit.py` 用 libx264 编码），LGPL 版不行；gyan.dev 的下载在这里很慢，GitHub 的能下。
- 2026-12-09 刚装好的 ffmpeg 要新开的终端才认得（PATH 是新加的）；在旧终端里跑媒体测试，先把 `%LOCALAPPDATA%\Programs\ffmpeg\bin` 临时加到 `$env:Path` 前面，不然合成相关的用例会被跳过。
- 2026-12-09 基线里 3 条失败，都不是账号页这次的改动引起的：`api/tests/test_nurture_loop.py::test_workflow_settings_reach_the_campaign` 和 `runner/tests/test_live.py::test_runner_reports_what_each_account_is_doing` 在干净的 HEAD 上能过，是那批没提交的改动带来的（前一条是获客任务的选项里多了时间段的三个字段，测试没跟着改）；`runner/tests/test_engage_browser.py::test_like_favorite_follow` 在干净的 HEAD 上也失败（60 秒内没上报结果），原因没查。
- 2026-12-09 `web/src/demo/automation.demo.test.ts` 里「按时间产生活动记录」相关的 3 条，在半夜 0 点前后一两分钟跑会失败，过了就好，和改动无关。
- 2026-12-09 演示模式做不出「平台要验证」「被限流」这两种状态：走查时是在浏览器里改接口返回模拟出来的（`.mygw/tasks/` 下的 `cdp.mjs` 和 `s1.json` 到 `s5.json`，不进 git）。
- 2026-12-09 小红书创作平台的发布页会把同一个标签放好几份，排第一的那份在屏幕外（坐标是负的），按「第一个看得见的」去点会点空；图文和视频的文件选择框类名一样，要看 accept 来分。核对工具 probe 对「点了才出现」的元素只会报「静止时本来就看不到」，查这类问题要用 `debug ... --dry-run` 走一遍，或者照 `.mygw/tasks/inspect_xhs_publish.py` 那样借 `run_debug` 的 `prepare` 把页面结构打出来。
- 2026-12-09 这台电脑 PowerShell 禁止运行 `.ps1` 脚本；`Set-Content -Encoding UTF8` 写出的文件带 BOM，Node 的 `JSON.parse` 会报错；5283 端口被 QQ 占着，起服务前先查端口，记进程号前先确认那个进程真是自己起的。
- 2026-12-09 项目里绝大多数文件是 CRLF 换行，用工具改完要检查有没有混进只有 LF 的行。
- 2026-12-09 商家端要支持旧版 Safari（iOS 13 起），正则里不能用「向后查看」`(?<!...)`，会在加载时直接报错；用一个不捕获的组吃掉前一个字符来代替。
- 2026-12-09 团队页的下拉选项 `NativeSelect` 不是原生的 `<select>`，走查脚本里要按按钮上的字去点；获客设置里的引导话、附图要先打开「获客号顺手回复评论」才看得到。
- 2026-12-10 ffmpeg 不在 `%LOCALAPPDATA%\Programs\ffmpeg\bin` 了（整个目录没了，PATH 里也找不到），媒体合成相关的约 40 条用例会被跳过。要重装就照 12-09 装环境那条去 GitHub 下 win64-gpl 版。
- 2026-12-10 `tools/check_rules.py`（ingest、sched、api、admin 四组缺用例）和 `tools/check_style.py`（76 个文件 376 处行宽超标）在干净的 HEAD 上就不过，判断改动有没有带进新问题要和 HEAD 比数；`tools/check_parity.py` 要上一级目录里有 `product` 文件夹，这台电脑上没有，跑不了。
- 2026-12-10 支付宝开放平台网关（`openapi.alipay.com/gateway.do`）在 URL 未带 `?charset=utf-8` 时会以 `text/html;charset=GBK` 编码返回并按 GBK 字节流加签，若响应节点含中文（如 `charge.query` 里的档位名称）直接用 UTF-8 验签必报验签失败。已在 `api/payments/alipay.py` 的 `_call` 中同时加上 URL `?charset=utf-8` 并在 `_verify_node` 按响应实际编码兼容验签。
