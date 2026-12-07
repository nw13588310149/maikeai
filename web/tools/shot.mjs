#!/usr/bin/env node
/**
 * 无界面截图工具（零依赖）：用本机的 Edge / Chrome 打开一个页面，可以先点几下、输入几个字，再截图。
 * 每次运行都是全新的浏览器资料，互不影响，可以多个同时跑。
 *
 * 用法（在 web/ 目录下）：
 *   node tools/shot.mjs --url "http://127.0.0.1:5273/team?demo=review" --out ../var/shots/team.png
 *
 * 参数（动作按书写顺序执行）：
 *   --url <地址>        必填。演示模式下加 ?demo=fresh|built|review|published|expired 可直接登录到那个阶段
 *   --out <文件.png>    必填
 *   --width <n> --height <n>   视口，默认 1440×900
 *   --mobile            手机视口 390×844
 *   --full              截整页（否则只截视口；弹窗用视口截图）
 *   --wait <毫秒>       打开页面后等多久再开始动作，默认 2000
 *   --after <毫秒>      每个动作之后等多久，默认 700
 *   --click <文字|css:选择器>   点第一个看得见的、文字或 aria-label 匹配的按钮/链接/页签；弹窗开着时优先点弹窗里的
 *   --type <目标=>内容>          目标是占位符/aria-label 里的文字，或 css:选择器。例：--type "输入消息=>我开咖啡店"
 *   --key <按键>        Enter / Escape / Tab
 *   --scroll <像素|css:选择器>
 *   --sleep <毫秒>
 *   --eval <JS 表达式>  结果会打印出来
 */
import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'

const argv = process.argv.slice(2)
const opt = { url: '', out: '', width: 1440, height: 900, full: false, mobile: false, wait: 2000, after: 700 }
const actions = []
for (let i = 0; i < argv.length; i++) {
  const a = argv[i]
  const next = () => {
    const v = argv[++i]
    if (v === undefined) fail(`参数 ${a} 缺少值`)
    return v
  }
  if (a === '--url') opt.url = next()
  else if (a === '--out') opt.out = next()
  else if (a === '--width') opt.width = Number(next())
  else if (a === '--height') opt.height = Number(next())
  else if (a === '--wait') opt.wait = Number(next())
  else if (a === '--after') opt.after = Number(next())
  else if (a === '--full') opt.full = true
  else if (a === '--mobile') {
    opt.mobile = true
    opt.width = 390
    opt.height = 844
  } else if (['--click', '--type', '--key', '--scroll', '--sleep', '--eval'].includes(a)) actions.push({ kind: a.slice(2), value: next() })
  else fail(`不认识的参数：${a}`)
}
if (!opt.url || !opt.out) fail('必须有 --url 和 --out')

function fail(msg) {
  console.error(`shot: ${msg}`)
  process.exit(2)
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

const BROWSERS = [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
]
const exe = process.env.SHOT_BROWSER || BROWSERS.find((p) => existsSync(p))
if (!exe) fail('没找到 Edge 或 Chrome，可以用环境变量 SHOT_BROWSER 指定浏览器路径')

const profile = mkdtempSync(join(tmpdir(), 'mk-shot-'))
const child = spawn(
  exe,
  [
    '--headless=new',
    '--remote-debugging-port=0',
    `--user-data-dir=${profile}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-gpu',
    '--hide-scrollbars',
    '--disable-extensions',
    '--force-device-scale-factor=1',
    `--window-size=${opt.width},${opt.height}`,
    'about:blank',
  ],
  { stdio: 'ignore' },
)

let ws
let done = false
async function cleanup(code) {
  if (done) return
  done = true
  try {
    ws?.close()
  } catch {
    /* 忽略 */
  }
  try {
    child.kill()
  } catch {
    /* 忽略 */
  }
  await sleep(300)
  try {
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 })
  } catch {
    /* 临时目录删不掉不影响结果 */
  }
  process.exit(code)
}
const killer = setTimeout(() => {
  console.error('shot: 超过 90 秒，放弃')
  void cleanup(1)
}, 90_000)

async function connect() {
  const portFile = join(profile, 'DevToolsActivePort')
  for (let i = 0; i < 100 && !existsSync(portFile); i++) await sleep(100)
  if (!existsSync(portFile)) throw new Error('浏览器没有启动起来')
  const port = readFileSync(portFile, 'utf8').split('\n')[0].trim()
  let target
  for (let i = 0; i < 50 && !target; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()
      target = list.find((t) => t.type === 'page')
    } catch {
      /* 还没好 */
    }
    if (!target) await sleep(100)
  }
  if (!target) throw new Error('没找到页面标签')
  ws = new WebSocket(target.webSocketDebuggerUrl)
  await new Promise((res, rej) => {
    ws.addEventListener('open', res, { once: true })
    ws.addEventListener('error', () => rej(new Error('连不上浏览器')), { once: true })
  })
}

let seq = 0
const pending = new Map()
const listeners = new Map()
const problems = []

function send(method, params = {}) {
  const id = ++seq
  ws.send(JSON.stringify({ id, method, params }))
  return new Promise((res, rej) => pending.set(id, { res, rej, method }))
}
function once(event, timeout = 20_000) {
  return new Promise((res) => {
    const t = setTimeout(res, timeout)
    listeners.set(event, (p) => {
      clearTimeout(t)
      listeners.delete(event)
      res(p)
    })
  })
}

async function evaluate(expression) {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text)
  return r.result?.value
}

/** 在页面里找到目标元素，滚进视口，返回它的中心点。 */
const FIND = `(q, kind) => {
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' }
  const norm = (t) => (t || '').replace(/\\s+/g, '')
  let el = null
  if (q.startsWith('css:')) {
    el = [...document.querySelectorAll(q.slice(4))].find(vis) || null
  } else {
    const sel = kind === 'type'
      ? 'input, textarea, [contenteditable=true]'
      : 'button, a, [role=button], [role=tab], [role=menuitem], [role=option], [role=switch], [role=checkbox], [role=radio], summary, label'
    let all = [...document.querySelectorAll(sel)].filter(vis)
    const dialogs = [...document.querySelectorAll('[role=dialog], [role=alertdialog], [data-radix-popper-content-wrapper]')].filter(vis)
    const top = dialogs[dialogs.length - 1]
    if (top) { const inside = all.filter((e) => top.contains(e)); if (inside.length) all = inside.concat(all.filter((e) => !top.contains(e))) }
    const want = norm(q)
    const text = (e) => kind === 'type'
      ? [e.getAttribute('placeholder'), e.getAttribute('aria-label'), e.getAttribute('name'), e.id && document.querySelector('label[for="' + e.id + '"]')?.textContent].map(norm)
      : [e.textContent, e.getAttribute('aria-label'), e.getAttribute('title')].map(norm)
    el = all.find((e) => text(e).some((t) => t === want)) || all.find((e) => text(e).some((t) => t && t.includes(want))) || null
  }
  if (!el) return null
  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' })
  const r = el.getBoundingClientRect()
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 }
}`

async function clickAt(pt) {
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: pt.x, y: pt.y })
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: pt.x, y: pt.y, button: 'left', clickCount: 1 })
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: pt.x, y: pt.y, button: 'left', clickCount: 1 })
}

const KEYS = {
  Enter: { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r' },
  Escape: { key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 },
  Tab: { key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 },
}

async function run() {
  await connect()
  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id) {
      const p = pending.get(msg.id)
      if (!p) return
      pending.delete(msg.id)
      if (msg.error) p.rej(new Error(`${p.method}: ${msg.error.message}`))
      else p.res(msg.result)
      return
    }
    if (msg.method === 'Runtime.exceptionThrown') {
      const d = msg.params.exceptionDetails
      problems.push(`页面报错：${d.exception?.description?.split('\n')[0] || d.text}`)
    } else if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') {
      problems.push(`控制台错误：${msg.params.entry.text} ${msg.params.entry.url || ''}`.trim())
    } else if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
      const text = msg.params.args.map((a) => a.value ?? a.description ?? '').join(' ')
      problems.push(`console.error：${text.slice(0, 300)}`)
    }
    listeners.get(msg.method)?.(msg.params)
  })

  await send('Page.enable')
  await send('Runtime.enable')
  await send('Log.enable')
  await send('Emulation.setDeviceMetricsOverride', { width: opt.width, height: opt.height, deviceScaleFactor: 1, mobile: opt.mobile })
  if (opt.mobile) await send('Emulation.setTouchEmulationEnabled', { enabled: true })

  const loaded = once('Page.loadEventFired')
  await send('Page.navigate', { url: opt.url })
  await loaded
  await sleep(opt.wait)

  for (const act of actions) {
    if (act.kind === 'sleep') {
      await sleep(Number(act.value))
      continue
    }
    if (act.kind === 'eval') {
      const v = await evaluate(act.value)
      console.log(`eval → ${typeof v === 'string' ? v : JSON.stringify(v)}`)
    } else if (act.kind === 'scroll') {
      if (/^\d+$/.test(act.value)) await evaluate(`window.scrollTo({ top: ${act.value}, behavior: 'instant' })`)
      else {
        const pt = await evaluate(`(${FIND})(${JSON.stringify(act.value)}, 'click')`)
        if (!pt) problems.push(`没找到要滚动到的目标：${act.value}`)
      }
    } else if (act.kind === 'key') {
      const k = KEYS[act.value]
      if (!k) problems.push(`不支持的按键：${act.value}`)
      else {
        await send('Input.dispatchKeyEvent', { type: 'keyDown', ...k })
        await send('Input.dispatchKeyEvent', { type: 'keyUp', ...k })
      }
    } else if (act.kind === 'click') {
      const pt = await evaluate(`(${FIND})(${JSON.stringify(act.value)}, 'click')`)
      if (!pt) problems.push(`没找到要点的目标：${act.value}`)
      else await clickAt(pt)
    } else if (act.kind === 'type') {
      const cut = act.value.indexOf('=>')
      if (cut < 0) problems.push(`--type 的格式是 目标=>内容：${act.value}`)
      else {
        const target = act.value.slice(0, cut)
        const text = act.value.slice(cut + 2)
        const pt = await evaluate(`(${FIND})(${JSON.stringify(target)}, 'type')`)
        if (!pt) problems.push(`没找到要输入的目标：${target}`)
        else {
          await clickAt(pt)
          await sleep(120)
          await send('Input.insertText', { text })
        }
      }
    }
    await sleep(opt.after)
  }

  let clip
  if (opt.full) {
    const m = await send('Page.getLayoutMetrics')
    const size = m.cssContentSize || m.contentSize
    clip = { x: 0, y: 0, width: opt.width, height: Math.min(Math.ceil(size.height), 12_000), scale: 1 }
  }
  const shot = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: !!clip, ...(clip ? { clip } : {}) })
  const out = resolve(opt.out)
  mkdirSync(dirname(out), { recursive: true })
  writeFileSync(out, Buffer.from(shot.data, 'base64'))
  const finalUrl = await evaluate('location.pathname + location.search')
  console.log(`已保存：${out}（${opt.width}×${clip ? clip.height : opt.height}，当前地址 ${finalUrl}）`)
  if (problems.length) {
    console.log('注意：')
    for (const p of [...new Set(problems)].slice(0, 12)) console.log(`  - ${p}`)
  }
}

run()
  .then(() => {
    clearTimeout(killer)
    return cleanup(0)
  })
  .catch((e) => {
    clearTimeout(killer)
    console.error(`shot: ${e.message}`)
    return cleanup(1)
  })
