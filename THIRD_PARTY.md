# 第三方依赖与许可证

本产品对外收费，只允许直接依赖下表里的第三方库。新增依赖前先核对 LICENSE 原文并补到这里。

## 新引入的依赖

| 库 | 用途 | 许可证 | 核对方式（2026-11-30） |
|---|---|---|---|
| [patchright-python](https://github.com/Kaliiiiiiiiii-Vinyzu/patchright-python) 1.64.4 | 执行端浏览器自动化 | Apache-2.0 | 本机安装包内的 `patchright-1.64.4.dist-info/licenses/LICENSE` 正文为 Apache License 2.0；包元数据 `License-Expression: Apache-2.0` |
| [aiotieba](https://github.com/lumina37/aiotieba) 4.9.0（M4 才用） | 贴吧搜索、回复、私信 | Unlicense | 仓库 `master` 分支 LICENSE 原文：「free and unencumbered software released into the public domain … for any purpose, commercial or non-commercial」；PyPI `license_expression: Unlicense` |

## 运营工作台新增（2026-12-03）

| 项 | 用途 | 许可证 | 引入方式与核对 |
|---|---|---|---|
| [FFmpeg](https://ffmpeg.org/)（`ffmpeg`、`ffprobe` 可执行文件） | 素材探测、缩略图、视频剪辑合成 | LGPL-2.1+ / GPL-2+（取决于发行版的编译选项） | 不打包、不链接：服务器用系统包管理器安装（Ubuntu `apt install ffmpeg`），程序以独立进程调用命令行。按 [FFmpeg 法律说明](https://ffmpeg.org/legal.html)，以独立进程调用不构成对本产品代码的许可证传染。本次没有核对发行版二进制的具体编译选项；如果以后要把 ffmpeg 随安装包分发，需要改用 LGPL 构建并附带许可证文本 |
| Noto Sans CJK（字体文件） | 封面和字幕里的中文 | SIL Open Font License 1.1 | 不随仓库分发：服务器 `apt install fonts-noto-cjk`，程序按路径读取（`MEDIA_FONT`）。OFL 允许商用和嵌入成品。开发机用系统自带字体，只用于本机调试 |
| 阿里云百炼（DashScope）HTTP 接口 | 对话、配图、配音、文生视频 | 商业服务，按量计费 | 不引入 SDK，用已有的 httpx 直接调 |

没有新增 Python 或前端的第三方库：图片处理用已有的 Pillow，流式返回用 FastAPI 自带的 `StreamingResponse`，前端用 `fetch` 读流。

## 商家端重构新增（2026-12-03 晚）

### 直接依赖（npm）

| 库 | 用途 | 许可证 | 核对方式 |
|---|---|---|---|
| [@xyflow/react](https://github.com/xyflow/xyflow)（React Flow） | 岗位高级模式的画布 | MIT | `npm view` 的 `license` 字段为 MIT；LICENSE 原文待地基任务克隆后核对 |
| [@assistant-ui/react](https://github.com/assistant-ui/assistant-ui)、`@assistant-ui/react-markdown` | 助手页的对话界面（消息列表、输入框、流式 Markdown、停止和重新生成） | MIT | 同上。只用开源库本身，不用它的付费云服务 Assistant Cloud |
| [remark-gfm](https://github.com/remarkjs/remark-gfm) | 助手回复里的 Markdown 表格（契约第 25.2 节要求能显示表格） | MIT | `npm view` 的 `license` 字段为 MIT；地基任务实测不装它表格渲染不出来，2026-12-03 夜由总控补装 |

### 移植代码（拷进本仓库并改写，保留来源和版权声明）

移植的文件在文件头写明来源仓库、提交号、许可证；Apache-2.0 的另外写明「本文件有修改」。来源仓库克隆在 `var/vendor/`，只读，不进构建。

| 来源 | 许可证 | 移植什么 | 状态 |
|---|---|---|---|
| [Open-Generative-AI](https://github.com/Anil-matcha/Open-Generative-AI) | MIT | 图片、视频生成工作台的界面结构（`packages/studio` 的 `ImageStudio`、`VideoStudio`） | LICENSE 原文已核对。已移植分区结构和状态流转到 `web/src/pages/studio/Studio.tsx`、`ParamPanel.tsx`（没有逐行搬，没有带它的厂商地址和模型清单） |
| [open-generative-studio](https://github.com/coolhackboy/open-generative-studio) | MIT | 按模型清单生成参数控件、任务卡片、画廊、放大查看 | LICENSE 原文已核对。已移植到 `web/src/pages/studio/` 的 `ParamPanel.tsx`、`form.ts`、`GenerationCard.tsx`、`Feed.tsx`、`Lightbox.tsx` |
| [comfield](https://github.com/synthetic-ape/comfield) | MIT | 首尾帧、参考图槽位的界面 | LICENSE 原文已核对。已移植槽位三态、拖拽、首尾帧对调到 `web/src/pages/studio/RefSlots.tsx` |
| [Workflow Builder](https://github.com/synergycodes/workflowbuilder) 社区版 | Apache-2.0 | 画布节点卡片和属性面板的做法 | LICENSE 原文已核对；不安装它的 SDK。已移植到 `web/src/pages/team/canvas/` 的 `NodeCard.tsx`（卡片骨架）、`AddEdge.tsx`（连线加中点标签）、`PropertiesPanel.tsx`（只借分区结构），文件头写了来源、许可证和「本文件有修改」 |
| [Magic UI](https://github.com/magicuidesign/magicui) | MIT | 网格底纹、流光描边的纯 CSS 写法 | LICENSE 原文已核对；不引入它依赖的动画库。八个全局类写在 `web/src/styles/index.css` |
| [assistant-ui](https://github.com/assistant-ui/assistant-ui) 的模板源码 | MIT | 助手页的消息列表、输入框、Markdown、对话列表的组件写法 | LICENSE 原文已核对。已移植到 `web/src/pages/assistant/` 的 `runtime.tsx`、`Thread.tsx`、`Composer.tsx`、`MarkdownText.tsx`，`ThreadList.tsx` 参照其结构；去掉了工具调用、推理、语音、分支 |

核对结果由地基任务写进 `var/vendor/README.md`（每个仓库的提交号、LICENSE 第一段原文、是否采用）。核对没通过的项目降级为「只参考做法」。

### 第二阶段执行端可移植（小红书、抖音的页面操作流程）

| 来源 | 许可证 | 用途 |
|---|---|---|
| [xiaohongshu-mcp](https://github.com/xpzouying/xiaohongshu-mcp) | Apache-2.0 | 小红书浏览、搜索、评论、点赞、收藏的页面操作流程（Go，需改写成 Python） |
| [xiaohongshu-skill](https://github.com/DeliciousBuding/xiaohongshu-skill) | Apache-2.0 | 同上的 Python Playwright 写法 |
| [dsh_douyin_tools](https://github.com/kdcadmin/dsh_douyin_tools) | MIT | 抖音刷推荐流、读评论、点赞、评论的页面操作流程 |
| [social-auto-upload](https://github.com/dreammis/social-auto-upload) | MIT | 多平台发布流程、登录态隔离 |

落地情况（2026-12-05）：xiaohongshu-mcp（提交 795641f9，LICENSE 原文已核对为 Apache License 2.0）的流程改写进 `runner/mkrunner/adapters/xhs/` 的 `__init__.py`、`read.py`、`engage.py`、`publish.py`、`parse.py`、`urls.py`；social-auto-upload（提交 ea113097，LICENSE 原文已核对为 MIT）的登录和发布流程改写进 `runner/mkrunner/adapters/douyin/__init__.py`、`publish.py`；dsh_douyin_tools（LICENSE 原文已核对为 MIT）的刷推荐流、点赞、评论流程改写进 `runner/mkrunner/adapters/douyin/engage.py`、`parse.py`、`urls.py`。每个文件头写了来源仓库、提交号、许可证和「本文件有修改」。都只操作页面，没有带任何签名算法或自己构造的平台请求；选择器在真实账号上校准之前，平台开关（第 23.5 节）保持关闭。xiaohongshu-skill 只看了写法，没有拷代码。

这四项的许可证来自仓库页面，第二阶段动手前要核对 LICENSE 原文。可以移植页面操作的流程代码，但下面两条不变：不移植任何签名算法或自己构造平台请求的代码；选择器必须用真实账号重新校准，不能照抄后直接对商家开放。xiaohongshu-mcp、social-auto-upload 因此从下面「只参考做法」一节移到这里。

明确不采用：[yunsur/douyin-mcp](https://github.com/yunsur/douyin-mcp)（MIT，但内置 `a_bogus` 等平台签名算法并模拟浏览器指纹直接调接口，违反本文件最后一条）。

## 提示词中间层新增（2026-12-04）

图片、视频生成之前的提示词中间层是两个 skill 包：`api/ai/skills/packs/image/`、`api/ai/skills/packs/video/`（各一份 `SKILL.md` 加 `references/*.md`），由 `api/ai/skills/` 的运行时读取。包里的文字是按下面几个开源 skill 的做法、针对脉客星球的商家场景重新写的，没有照搬原文，也没有引入它们的代码和依赖；每个包的 `SKILL.md` 文件头写了来源、版权人、提交号和「本文件有修改」。来源仓库克隆在 `var/vendor/skills/`，只读，不进构建。

| 来源 | 许可证 | 借了什么做法 | 用在哪里 |
|---|---|---|---|
| [seedance-2.5-director](https://github.com/HaoXuanAce/seedance-2.5-director)（提交 53e8ee50） | MIT，Copyright (c) 2026 HaoXuanAce and contributors | 导演式的写法顺序（记忆点、主体、变化、分镜、收尾、声音）、按时长定镜头数量、行业场景的拆法、画面不生成字幕和价格文字而是留出位置后期加 | 视频包的主体、`scene-*`、`dialect-seedance` |
| [ai-shortfilm-prompts](https://github.com/jnMetaCode/ai-shortfilm-prompts)（提交 d5f9df16）里 jnMetaCode 原创的方法论部分 | MIT，Copyright (c) 2026 jnMetaCode | 用具体的名词代替空形容词、留一两处真实的不完美、收尾克制 | 视频包和图片包的硬规则 |
| [seedance-video-director](https://github.com/zero2launch/seedance-video-director)（提交 40fd20d4） | MIT，Copyright (c) 2026 nutllwhy | 开场就在动作里、产品动作的受力和因果、食物的真实感 | 视频包的硬规则、`scene-food`、`scene-product` |
| [baoyu-skills](https://github.com/JimLiu/baoyu-skills)（提交 bf1ff076）的 `baoyu-xhs-images` | MIT，Copyright (c) 2026 Jim Liu | 小红书图文的拆法：首图抓人、每张各有分工、整组的光线和主体保持一致 | 图片包的 `inline`、`role-cover`、`role-inner` |
| [gbro-cover-design](https://github.com/pyang5166/gbro-cover-design)（提交 8d1a0a54） | MIT，Copyright (c) 2026 狗哥笔记；部分来自 oh-my-cover-design，Copyright (c) 2026 feitangyuan（MIT） | 封面给标题留位置、抽象主题换成具体的东西、不要发光特效、多写要什么少写不要什么 | 图片包的硬规则、`role-cover` |
| [yy-rednote-img](https://github.com/ivercurry99/yy-rednote-img)（提交 8e0af956） | MIT，Copyright (c) 2026 ivercurry99 | 写的顺序（先构图后装饰）、一个机位三件东西一个表面 | 图片包的主体 |

七个仓库根目录的 LICENSE 原文都核对过，是 MIT（另一个看过没有采用的是 [seedance2.0-prompt-skill](https://github.com/MapleShaw/seedance2.0-prompt-skill)，MIT，写法针对上一代模型）。

明确不用的部分：ai-shortfilm-prompts 的 NOTICE 把仓库分成两部分，jnMetaCode 的原创工作是 MIT，**Mx-Shell 的原创提示词和直播原话版权归原作者、商业使用要先联系本人**。`prompts/` 目录里标注「来源：mx-shell 提示词合集」的提示词原文、案例和引用的原话一律没有用，包里也不出现它们的句子。

## 脉客助手安装包随包分发（2026-12-04）

Windows 安装包 `maike-runner-win-<版本>.zip`（`tools/pack_runner.py` 打出来的）里带着运行环境和执行端的全部依赖，商家的电脑上不用另装 Python。下面这些都是**原样分发、没有改动**，许可证原文随包放在 `LICENSES/` 目录（每个库一个子目录，另有一份 `README.txt` 说明）。

| 随包分发的东西 | 版本 | 许可证 | 来源与核对 |
|---|---|---|---|
| Python 嵌入式发行版（Windows embeddable package, 64-bit） | 3.13.5 | PSF-2.0 | python.org 官方下载；包内 `LICENSE.txt` 原样放进 `LICENSES/Python-3.13.5/` |
| patchright | 1.64.4 | Apache-2.0 | 轮子内 `dist-info/licenses/LICENSE`。它自带 Node.js 运行环境和 Playwright 驱动，两者的许可证和第三方声明在包内 `site-packages\patchright\driver\LICENSE`、`driver\package\ThirdPartyNotices.txt`，原样保留 |
| greenlet | 3.5.6 | MIT AND PSF-2.0 | 轮子元数据 `License-Expression`，两份许可证文本都带 |
| pyee | 14.0.0 | MIT | 轮子元数据与 `licenses/LICENSE` |
| httpx | 0.29.0 | BSD-3-Clause | 同上 |
| httpcore | 1.0.9 | BSD-3-Clause | 同上 |
| h11 | 0.16.0 | MIT | 同上 |
| anyio | 4.16.0 | MIT | 同上 |
| idna | 3.20 | BSD-3-Clause | 同上 |
| certifi | 2026.11.20 | MPL-2.0 | 同上。MPL-2.0 允许原样分发，条件是附带许可证文本并且不改它的文件；我们没有改动，源码就是包里的文件本身 |
| typing_extensions | 4.16.0 | PSF-2.0 | 同上 |

Mac 安装包（0.3.1，`tools/pack_runner_mac.py`）的运行环境不是上表这份 Windows 嵌入式发行版，而是 [python-build-standalone](https://github.com/astral-sh/python-build-standalone) 20261201 的 CPython 3.13.18 install_only，Apple 芯片和 Intel 各一份，原样放进 `runtime/`。CPython 许可证仍是 PSF-2.0，原文在包内 `LICENSES/Python-3.13.18/`。python-build-standalone 项目本身是 MIT，分发的是它打好的安装树，没有改里面的文件；这棵树自带 pip 26.3（MIT），执行端不用它。同一份 `runner/requirements.txt` 解出来的库和上表相同，只有 idna 是 3.21，许可证仍是 BSD-3-Clause。

这张表是按 2026-12-04 打出的 0.2.0 包写的，同一天打 0.3.0 包时核对过，随包的库和版本没有变。0.3.1 的 Windows 包仍是这一套；Mac 包的差别只在上面这一段。**每次打包以包里的 `LICENSES/` 为准**：打包工具按 `runner/requirements.txt` 找齐依赖闭包，从每个轮子的 `dist-info` 里取许可证文本，哪个库找不到许可证就打包失败，不会悄悄漏掉。依赖升级后出现新的库或新的许可证类型时，要回来更新这张表；出现 GPL、AGPL 这类传染性许可证的库不能随包分发。

`runner/licenses/` 里移植来源的许可证（xiaohongshu-mcp、social-auto-upload、dsh_douyin_tools 等）也一起放进包的 `LICENSES/ported-sources/`。

## 沿用自 `product/` 的依赖

版本以 `marketing/requirements.txt` 为准，与 `product/requirements.txt` 相同：FastAPI、Starlette、Uvicorn、Pydantic、SQLAlchemy、Alembic、psycopg、httpx、anyio、cryptography、argon2-cffi、python-multipart、PyYAML、qrcode、Pillow。前端沿用 `product/web`、`product/admin` 的依赖。

这些库的许可证本次没有逐个重新核对原文，对外发布前请过一遍。

## 只参考做法、不引入代码

| 项目 | 许可证 | 参考内容 |
|---|---|---|
| OpenOutreach | Apache-2.0 | 线索判定与话术生成的流程 |
| 火山方舟官方文档：《Doubao Seedance 2.5 系列提示词指南》《Seedream 4.0-5.0 提示词指南》、图片生成接口文档 | 官方公开文档，没有开源许可证 | 模型的行为以它为准：Seedance 的声音、台词、字幕各用什么符号，比例、时长、清晰度由接口参数决定不写进正文，不替用户加戏；Seedream 用自然语言写、中文不超过 300 字、要写的字放进双引号。只按做法写，不抄原文 |
| 火山方舟官方的 Seedance 2.5 提示词优化 skill `sd25-pe`（0.1.1） | 官方公开分发，包里没有许可证文件 | 同上，当作官方指南的补充来对照。只看做法，没有拷任何文字；压缩包放在 `var/vendor/skills/ark-official/` 备查 |

这一项的星数和许可证由调研子模型抓取，没有核对 LICENSE 原文；因为不引入代码，不影响发布。（xiaohongshu-mcp、social-auto-upload 原来也在这里，2026-12-03 晚移到了上面的「第二阶段执行端可移植」。）

## 禁止引入或抄写

| 项目 | 原因 |
|---|---|
| MediaCrawler | 自定义许可证，禁止商用 |
| Spider_XHS、DouYin_Spider | 无 LICENSE，README 声明仅供学习、禁止商业化 |
| DrissionPage | 自定义许可证，未经授权不得商用 |
| creatorhub | 源码公开但禁止用于商业 SaaS |
| nodriver、zendriver、Postiz | AGPL-3.0 |
| undetected-chromedriver | GPL-3.0 |
| browserless | SSPL-1.0 |

另外，适配器不实现、不调用任何平台的签名算法，只操作页面并读取页面自己发出的接口响应。
