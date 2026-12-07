# 脉客星球 · 视觉规范（晴空蓝）

商家端（`web/`）全站只有这一套视觉。写页面之前先读完这一份，再对照下面几个已经做好的文件：

- 官网首页：`web/src/pages/sky/Landing.tsx`、`Sections.tsx`、`SkyChat.tsx`、`ui.tsx`
- 应用外壳（侧栏、页面标题、容器）：`web/src/components/shell/AppShell.tsx`
- 按钮：`web/src/components/ui/button.tsx`
- 弹窗、抽屉、确认框：`web/src/components/ui/overlay.tsx`
- 颜色、投影、动画的定义：`web/tailwind.config.js`；全局类：`web/src/styles/index.css`

## 1. 一句话

白色卡片浮在很浅的蓝灰底色上，右上角有一点天光；全站一种亮蓝，暖橙只表示「轮到你」。大圆角、带蓝调的柔和投影、粗黑标题、Archivo 数字。应用内比官网克制：是每天打开来看结果、点确认的工作界面，不是海报。

## 2. 颜色

每种颜色只管一件事，不要为了好看换着用。

| 名字 | 色值 | 用在哪 |
| --- | --- | --- |
| `brand` | `#1f5eff` | 主按钮、当前选中、链接、图标强调、「团队在干活」 |
| `brand-deep` | `#1647d6` | 主按钮悬停；浅蓝底（`brand-tint`）上的文字 |
| `brand-ink` | `#0b2f9e` | 浅蓝底上需要更深一档的小字 |
| `brand-tint` | `#e4ecff` | 选中项的底、图标底块、蓝色标签的底 |
| `brand-wash` | `#f2f6ff` | 卡片里需要轻轻托一下的区域、助手的气泡 |
| `navy` | `#0e1a33` | 标题和正文 |
| `navy-2` | `#4a5873` | 次要文字 |
| `navy-3` | `#5f6d88` | 说明、占位符、时间这类最弱的文字（已经是能用的最浅文字色，不要再浅） |
| `mist` | `#e3eaf6` | 分割线 |
| `mist-2` | `#c9d5ea` | 轮廓按钮的边、虚线框 |
| `mist-3` | `#7b8cab` | 输入框、勾选框的边（要够 3:1） |
| `ground` | `#f4f7fd` | 应用底色；卡片里的次级色块；行悬停 |
| `ground-2` | `#e9eef8` | 灰色标签的底、骨架屏、进度条的槽 |
| `sun` | `#ff7a1a` | 只做小圆点和图标 |
| `sun-strong` | `#cc4a08` | 白字能压住的橙色实底（数字角标） |
| `sun-deep` | `#b34700` | 橙色文字 |
| `sun-tint` / `sun-wash` | `#fff0e3` / `#fff8f1` | 「轮到你」区域的底 |
| `ok` | `#12a150` | 只做对勾这类图标 |
| `ok-deep` | `#0b6e3a` | 绿色文字 |
| `ok-tint` / `ok-wash` | `#dcf5e6` / `#f0fbf4` | 完成状态的底 |
| `danger` | `#d92d20` | 删除按钮的实底、出错图标 |
| `danger-deep` | `#b42318` | 出错文字 |
| `danger-tint` / `danger-wash` | `#fee4e2` / `#fef3f2` | 出错提示的底 |

对比度：正文和小字都要过 4.5:1。几个容易踩的坑：

- 浅色底（`*-tint`、`*-wash`）上的彩色文字一律用 `*-deep`，不要用本色（`text-brand` 放在 `bg-brand-tint` 上不够）。
- `sun`、`ok` 本色不能当文字色，也不能在上面放白字。橙色实底用 `sun-strong`。
- 白字只放在 `brand`、`brand-deep`、`navy`、`danger`、`sun-strong` 上。

### 颜色的意思（最重要的一条）

| 意思 | 颜色 | 例子 |
| --- | --- | --- |
| 团队在干活、进行中 | 蓝 | 制作中、排期中、正在发布；`pill pill-accent` |
| 轮到你 | 橙 | 等你确认、等你拍板、要你扫码、套餐到期要你续；`pill pill-warning`、侧栏的数字角标 |
| 做完了 | 绿 | 已发布、已连接、在线、已到账；`pill pill-positive` |
| 出问题 | 红 | 失败、掉线、被拒绝；`pill pill-negative` |
| 其他 | 灰 | 草稿、已停用、已过期；`pill` |

- 橙色全站只有「轮到你」一个意思。不要拿它做装饰、做促销标、做普通警告。
- 按钮永远不用橙色。「确认发布」这类轮到你的操作，按钮还是蓝色主按钮；橙色出现在它旁边的标签、圆点、区域底色上。
- 红色只用在真的出错和不可撤销的操作上。表单校验错误是红色。
- 旧代码里的 `restday`（旧版的红色，既当过「轮到你」也当过「出错」）要逐个判断，换成 `sun-*` 或 `danger-*`。`restday` 这个名字改完就删，不要再写。

## 3. 字

- 字体已经全局配好。标题加 `sky-display`（粗黑，900），数字加 `sky-num`（Archivo，等宽数字）。
- 页面标题：用 `PageHeader`（`sky-display text-[26px] leading-9`），每页一个。
- 卡片标题：`text-[16px] font-bold leading-6 text-navy`。
- 需要一句话压住场面的地方（空状态、成功弹窗、助手页的问候）：`sky-display text-[22px] leading-8`，最多到 `text-[30px]`。应用内不用更大的字。
- 正文 `text-[14px] leading-[22px] text-navy`；次要 `text-navy-2`；说明、时间 `text-[13px] text-navy-3`。最小 12px，只给标签和角标用。
- 统计数字：数值 `sky-num text-[28px] leading-none text-navy`，下面的说明 `mt-1.5 text-[13px] text-navy-2`。
- 中文段落限宽用 `max-w-[40em]` 这类 em 宽度，不用 `ch`。
- 标题上方不放小字眉题（那种全大写或灰色的小标签）。不用渐变字。

## 4. 形状和层次

- 圆角：卡片 `rounded-2xl`（16）；弹窗 `rounded-3xl`（24）；输入框、卡片里的色块、菜单项 `rounded-xl`（12）；缩略图、小块 `rounded-lg`（8）；按钮、标签、筛选项、头像 `rounded-full`。
- 卡片：直接写 `card`（白底、16 圆角、柔和投影），内边距 `p-5 lg:p-6`。卡片直接放在底色上。
- 一个元素要么用投影，要么用描边，不要两样都上。`card` 已经有投影，别再加 `border`。
- 卡片里面不再套卡片。卡片里要分区：用 `border-t border-mist` / `divide-y divide-mist` 分行，或者用 `rounded-xl bg-ground p-4`（要强调就 `bg-brand-wash`）做色块。
- 弹窗、抽屉里是白底，分区用 `card-flat`（细线描边、无投影）或上面的色块。
- 投影：`shadow-card`（卡片）、`shadow-float-sm`（悬停抬起、小浮层）、`shadow-float`（需要明显浮起来的东西，比如手机样机旁的小卡片）、`shadow-pop`（弹窗、下拉菜单）、`shadow-cta`（主按钮，组件自带）。
- 不要这些：彩色竖条当强调边（`border-l-4 border-brand` 这种）、毛玻璃、渐变字、渐变按钮、给卡片加彩色大色块头部当装饰、emoji。

## 5. 页面骨架

```tsx
<PageHeader title="内容" subtitle="一句话说清这页是干什么的" actions={<Button>做一条</Button>} />
<div className="space-y-5">
  <section className="card p-5 lg:p-6"> … </section>
  <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]"> … </div>
</div>
```

- 页面容器由外壳给（最宽 1240，左右留白已有），页面自己不要再套容器、不要再铺白底。
- 卡片之间、栅格之间统一 `gap-5` / `space-y-5`。卡片内部的块间距 16 或 20。
- 每一屏只有一个主按钮（`primary`）。其余用 `outline`、`ghost`、`secondary`。
- 卡片头：左边标题（可带一个数字或标签），右边最多一个小操作（`size="sm"` 的 `outline` / `ghost` 按钮，或 `text-[13px] font-medium text-brand hover:text-brand-deep` 的文字链接）。
- 列表行：`flex items-center gap-3 py-3.5`，外层 `divide-y divide-mist`。整行可点时加 `-mx-2 rounded-xl px-2 hover:bg-ground`。
- 图标：lucide，16 到 20，默认 `text-navy-3`。要强调时放进底块：`flex h-10 w-10 items-center justify-center rounded-xl bg-brand-tint text-brand`。
- 岗位头像统一用 `RoleAvatar`（`@/components/studio/RoleAvatar`）。
- 需要展示「发出去长什么样」时，用官网的手机样机：`Phone`、`NoteScreen`、`VideoScreen`（`@/pages/sky/ui`，只引用，不改）。

### 页签和筛选

- 页面级页签（切换整块内容）：用 `components/ui/controls` 里的 `Tabs`。样子是一条浅灰胶囊槽里的分段：槽 `inline-flex rounded-full bg-ground-2 p-1`，项 `h-8 rounded-full px-4 text-[14px] text-navy-2`，选中 `bg-white font-semibold text-navy shadow-sm`。
- 状态筛选（同一个列表按状态过滤）：一排胶囊。未选 `h-8 rounded-full bg-white px-3.5 text-[13px] text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy`，选中 `bg-brand-tint font-semibold text-brand-deep ring-0`。数量跟在文字后面，用 `sky-num`。

### 表单

- 一律用 `components/ui/form`、`components/ui/controls` 里的组件，不要手写 `<input>` 样式。
- 输入框的样子：高 40、`rounded-xl`、`border border-mist-3`、白底；聚焦 `border-brand` 加 `ring-4 ring-brand/12`；出错 `border-danger`，下面一行 `text-[12px] text-danger-deep` 说清楚哪里不对、怎么改。
- 标签在输入框上方，`text-[13px] font-medium text-navy`；说明文字 `text-[12px] text-navy-3`。
- 表单页的保存按钮在表单下方靠右；设置类的开关改了立即生效并给一条轻提示。

### 表格

- `mk-table` 放在 `card` 里，外面包一层 `overflow-x-auto`。数字列加 `num-col`。
- 手机上表格放不下时改成一行一块的列表，不要让页面横向滚动。

### 弹窗和抽屉

- 只用 `Sheet`（居中弹窗，手机上是底部弹层）、`Drawer`（右侧抽屉，需要保留列表上下文时用）、`ConfirmDialog` / `useConfirm`（二次确认）。不要自己拼遮罩。
- 标题用一句大白话说清楚要干什么（「加一个选题」「删除这条素材」），不要写「提示」「确认」。
- 底部按钮靠右：左边 `outline` 的「取消」，右边一个主按钮，主按钮的字就是这个动作（「保存」「删除」「去付款」），不要写「确定」。
- 删除、停用这类操作：`danger`，正文说清楚会失去什么、能不能恢复。
- 弹窗里的内容超过一屏时只有中间滚动，标题和按钮不动（组件已经处理好）。
- 关掉弹窗的三种方式都要好使：右上角的叉、点遮罩、按 Esc。提交中不允许关。
- 弹窗里做成了一件事，要么直接关掉并给一条 toast，要么在弹窗里换成结果，不要停在原样。

### 空、加载、出错

- 空状态用 `EmptyState`（`components/ui/feedback`）：一个浅蓝底块图标、一句标题、一句说明、一个主按钮。要说下一步做什么，不要只说「暂无数据」。
- 加载用骨架块（`skeleton`），形状和加载完的内容对得上。整页加载不用转圈。
- 出错用 `ErrorState`：说人话，给「重试」。
- 操作结果用 toast（`components/ui/feedback`）。

## 6. 动效

- 悬停、按下：150 到 220 毫秒，按钮组件自带 `pressable`。
- 弹窗、抽屉的入场已经在组件里。
- 结果出现的那一下（定位卡生成、第一条发出去）可以用一次 `animate-sky-rise`，一页最多一处。
- 列表不要逐条飞入，数字不要滚动计数，不做来回晃的装饰动画。系统开了「减少动态效果」时全局已经关掉动画。

## 7. 手机

- 390 宽不能出现横向滚动。一行放不下就换行或改成上下排。
- 可点的东西至少 44×44（视觉小的加 `hit`）。
- 底部有 58 高的导航条。贴底的操作条要让开它：`bottom-[calc(var(--tabbar-h)+var(--safe-bottom))] lg:bottom-0`。

## 8. 文案（来自 PRODUCT.md，硬性）

- 像靠谱的同事汇报工作：短句、具体、说人话。不用营销腔，不堆感叹号。
- 界面和文案里不出现 emoji。
- 不编造用户数、好评、案例、倒计时。为了说明而写的内容标「示例」；演示模式的产出标「演示」。
- 价格不写死，来自接口。
- 术语：团队、岗位、见面礼、战报；本地执行端对商家叫「脉客助手」。不说工作流、节点、赋能、闭环。
- 出错提示说清楚发生了什么、该怎么办。

## 9. 自查

改完一个页面，过一遍：

1. 这一屏的主按钮是不是只有一个，是不是蓝色。
2. 橙色是不是只出现在「轮到你」的地方。
3. 有没有卡片套卡片、描边加投影、彩色竖条、渐变字、emoji。
4. 浅色底上的彩色字是不是用了 `-deep`。
5. 1440 宽和 390 宽各看一眼：有没有孤字、挤压、横向滚动、被底部导航挡住的按钮。
6. 每个弹窗点开看一眼：标题、按钮文字、取消、Esc、提交后的去向。
7. 文件里搜不到这些旧名字：`restday`、`workday`、`ink`、`paper`、`wall`、`wash`（单独的）、`line`（色名）、`cal-num`、`perf`、`tear`、`stacked`、`rounded-tag`、`rounded-ctl`、`rounded-page`。

## 10. 登录、注册、协议页（唯一的例外）

这三页是「进门」的地方，用一整屏天空和磨砂面板，做法参照 iOS。第 4 节说的「不用磨砂玻璃」在这里不适用，其他页面不要学。

- 背景：`.auth-sky`（蓝色渐变、右上一团暖光、底下几团慢慢飘的云），纯 CSS，没有图片。
- 面板：`.auth-glass`（半透明白 + 背景模糊），圆角 32，宽 440（协议页 720）。不支持背景模糊的浏览器自动换成几乎不透明的白。
- 面板顶上是分段控件「登录｜注册」，两页共用一个外框（`AuthShell`），切换时只换表单。
- 表单是分组列表：几行输入装在一个圆角 16 的容器里，行间一条细线，标签在左，输入框没有边框、字号 16。聚焦的行整行变白并出现蓝色内描边。出错的句子统一写在分组下面。
- 主按钮高 52、字号 16，一屏只有一个。
- 宽屏两边漂着四个小组件（`.auth-tile`），内容是示例，每块都标「示例」，对读屏隐藏；1280 以下不显示。
- 天空上的字只有白色品牌名和面板里的深色字，面板外不放正文。
- 动效：云慢慢飘、小组件轻轻浮动、鼠标移动时小组件有一点前后错位；系统开了「减少动态效果」全部停掉。
- 用到的零件都在 `web/src/pages/auth/AuthLayout.tsx`：`AuthShell`、`AuthReader`、`AuthTitle`、`AuthForm`、`AuthGroup`、`AuthRow`、`AuthInput`、`AuthAlert`。

## 11. 科技元素（只用在 AI 干活的地方）

整体还是浅色晴空蓝。科技感来自四样东西：细网格、蓝色光晕、流光描边、等宽小字。它们表达的是「这里是 AI 在算、在画、在跑」，不是装饰，所以只出现在下面四处，其他页面不要用：

| 地方 | 可以用什么 |
| --- | --- |
| 助手页（`/`） | 对话区背景的网格和光晕；输入框的流光描边（只在 AI 正在回复时转）；步骤、用量的等宽小字 |
| 生成工作台（`/content/studio`） | 结果区背景的网格；生成中的占位块用扫光；参数值用等宽小字 |
| 岗位画布（团队页的高级模式） | 画布底的点阵；正在运行的节点一圈流光；节点上的类型和参数用等宽小字 |
| 总览页的战报区 | 一块光晕做底；数字用 `sky-num` |

全局类（定义在 `web/src/styles/index.css`，只用这些，不要自己写新的渐变和发光）：

| 类 | 样子 | 规矩 |
| --- | --- | --- |
| `tech-grid` | 24px 的细线网格，线色是 `mist` 的一半透明度，四周用径向遮罩淡出 | 一屏只铺一块，放在内容后面，上面不直接压正文（正文要在白卡片或气泡里） |
| `tech-dots` | 16px 间距的小圆点底纹 | 只给画布用 |
| `tech-glow` | 一团 `brand` 色的径向光晕，最高 16% 透明度 | 一屏最多两团，纯装饰，`aria-hidden`，不挡点击 |
| `tech-beam` | 元素外沿一圈转动的蓝色流光（`brand` 到 `#6ea8ff` 的锥形渐变） | **只表示「AI 此刻正在干活」**：正在回复的输入框、正在生成的结果块、正在运行的节点。一屏同时最多一处在转；事情做完立刻停 |
| `tech-scan` | 从左到右扫过的一道浅蓝光 | 只给生成中的占位块用，代替普通骨架屏 |
| `tech-panel` | 白底、16 圆角、一圈 `mist` 细线、没有投影 | 工具面板（参数栏、属性面板、会话列表）用它，比 `card` 更利落。它是描边，所以不要再加投影 |
| `tech-mono` | `font-mono`、12px、字距略紧、`navy-3` | 只给机器味的小字用：模型名、参数值、编号、耗时、额度。不用在句子上 |
| `tech-pulse` | 8px 圆点加一圈向外扩散的涟漪 | 表示「在线、正在跑」，颜色跟状态走（蓝在干活、绿在线） |

硬规矩：

- 颜色不变：只有这一种蓝。不加紫色、青色霓虹，不做深色界面，不用渐变字，不用渐变按钮。橙色仍然只表示「轮到你」。
- 第 4 节的「不用毛玻璃」在这四处同样有效。
- 光晕和网格上面的文字照样要过 4.5:1。
- 动的东西只有 `tech-beam`、`tech-scan`、`tech-pulse` 三种，系统开了「减少动态效果」时全部静止（流光变成一圈静态的蓝色细描边）。
- 手机上去掉 `tech-glow`，网格保留。
- 第 3 节、第 5 节的字号、卡片、按钮、弹窗规矩在这四处照旧。每屏一个主按钮。

### 这四处新增的版式

- **助手页**：左边会话列表（`tech-panel`，宽 260，手机上收进抽屉），右边对话。助手的回复不放气泡，直接排在页面上，按 Markdown 渲染，最宽 `44em`；用户的话是右对齐的 `brand` 气泡。输入框在底部居中，最宽 760，`rounded-3xl`、白底、`shadow-float-sm`，里面左边是附件按钮，右边是发送（回复中变成停止）。空对话时中间一句 `sky-display` 的问候和四个建议。
- **生成工作台**：左边参数栏（`tech-panel`，宽 380），右边结果区。参数栏从上到下：图片或视频的分段、模式、提示词、参考图、模型、比例、其余参数、底部固定的生成按钮（按钮上写这次用多少额度）。结果区按天分组，每条任务一行：左边是这次的提示词和参数小字，右边是结果缩略图。手机上参数栏在上、结果在下。
- **画布**：占满团队页内容区的一个 `tech-panel`，高 560；节点是 220 宽的白色小卡片（类型图标、名称、一行参数摘要、状态点），连线是 `mist-3` 色的平滑折线，选中的节点描 `brand`。右侧属性面板宽 340，手机上是底部弹层。锁定的节点右上角一个小锁，悬停说明为什么不能关。
- **总览页**：第一屏回答三件事，今天最该做的一件事、团队今天做了什么、有什么等你。