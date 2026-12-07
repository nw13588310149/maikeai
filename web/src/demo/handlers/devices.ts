/**
 * 平台、执行端、配对码、安装包下载、平台账号（契约第 4 节「执行端」「平台账号」、第 24.6 节），
 * 以及在网页里扫码登录的各个阶段（契约第 28.3 节）。
 *
 * 扫码登录在演示里怎么走（按真实时间，刷新页面接着走）：
 *   正在打开登录页 约 2 秒 → 二维码出来 → 约 6 秒后当作已扫码 → 约 3 秒后当作手机上点了确认 → 登录好了。
 *   抖音演示「两个面扫两次」（契约第 23.2 节）：第一张码是创作面，确认后再出一张浏览面的码；小红书只扫一次。
 *   二维码是画出来的示意图（中间写着「演示」，扫不出东西），有效期 1 分钟，过期约 3 秒后换一张新的。
 *   选的脉客助手不在线时不创建任务（runner_offline）；扫码途中它掉线了，这次登录记为失败。
 *
 * 演示时想看平时等不到的几种情况，在页面地址上加一个参数再开始登录（只在演示模式里有用）：
 *   ?qr=slow  先不扫码：第一张码放到过期，能看到它换新，约 75 秒后才当作已扫码
 *   ?qr=none  回传不了二维码：界面退回「到那台电脑上扫码」的说法
 *   ?qr=fail  一直没人扫：约 8 秒后这次登录超时失败
 */

import type { AccountPurpose, LoginQr } from '../../lib/types'
import { iso, MINUTE, rand } from '../clock'
import { fail, json, notFound, num, ok, str } from '../http'
import type { AccountRec, DemoDB, LoginRec } from '../model'
import { on } from '../router'
import { demoLive } from '../live'
import { registerTick } from '../sim'
import { db, nextId } from '../store'
import { accountDetail, accountOut, PLATFORMS, runnerOut } from '../views'

on('GET', '/platforms', () => json(PLATFORMS))

const purposeOf = (v: unknown): AccountPurpose => (v === 'publish' || v === 'acquire' || v === 'nurture' ? v : 'both')

// ───────── 执行端 ─────────

on('GET', '/runners', () => {
  const d = db()
  return json(d.runners.filter((r) => !r.revoked).map((r) => runnerOut(r, d)))
})

on('POST', '/runners/pair-codes', () => {
  const d = db()
  const raw = Array.from({ length: 8 }, () => 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'[rand(0, 31)]).join('')
  const code = { code: `${raw.slice(0, 4)}-${raw.slice(4)}`, created_at: Date.now(), expires_at: iso(Date.now() + 10 * MINUTE), used: false }
  // 同一时间只留一个有效的码，演示里它会在几秒后被「执行端」用掉
  d.pairCodes = d.pairCodes.filter((c) => c.used).concat(code)
  return json({ code: code.code, expires_at: code.expires_at, server_url: typeof location !== 'undefined' ? location.origin : 'https://maike.example' })
})

on('PUT', '/runners/:id', ({ params, body }) => {
  const d = db()
  const r = d.runners.find((x) => x.id === num(params.id) && !x.revoked)
  if (!r) notFound('执行端')
  const name = str(body.name).trim()
  if (!name) fail(400, 'invalid', '起个名字吧', { name: '起个名字吧' })
  r!.name = name.slice(0, 60)
  return json(runnerOut(r!, d))
})

on('DELETE', '/runners/:id', ({ params }) => {
  const d = db()
  const r = d.runners.find((x) => x.id === num(params.id) && !x.revoked)
  if (!r) notFound('执行端')
  r!.revoked = true
  r!.online = false
  for (const a of d.accounts) {
    if (a.runner_id !== r!.id || a.state === 'removed') continue
    a.runner_id = null
    a.state = 'need_login'
    a.status_note = '所在的电脑已移除，换一台电脑重新登录'
  }
  return ok()
}, { always: true })

const INSTALLER_NOTE = '这是脉客星球的演示环境，不提供真实的安装包。\r\n正式环境里这里会下载「脉客助手」：Windows 一份，Mac 按芯片分 Apple 芯片版和 Intel 版。\r\n演示里创建配对码几秒后，执行端会自动显示为在线。\r\n'

// 版本、大小、校验值照 2026-12-04 打出的 0.3.1 真安装包（var/dist/runner-latest.json）写，不是随手编的；
// 正式环境里这些由后端读 runner-latest.json 给出。演示里点下载拿到的仍然只是上面那段说明。
on('GET', '/runners/download', () => {
  const file = `data:text/plain;charset=utf-8,${encodeURIComponent(INSTALLER_NOTE)}`
  return json({
    windows_url: file,
    version: '0.3.1',
    notes: '',
    size: 50_599_949,
    sha256: '119256b44fea7123f584450c578c69f41dc8e22b4c4c68a4f9f627d805cad550',
    mac: [
      { arch: 'arm64', url: file, size: 70_013_766, sha256: '3b28f33b86344ef962c5ef754ff8e045bb0a622203098cf29a406fff9716eef5' },
      { arch: 'x64', url: file, size: 71_128_689, sha256: 'ad56f996a963af33f160a7044ebe0b8fa58cea2d2c087a2906b2c6d794a173e4' },
    ],
  })
})

// ───────── 平台账号 ─────────

function findAccount(id: string): AccountRec {
  const a = db().accounts.find((x) => x.id === num(id) && x.state !== 'removed')
  if (!a) notFound('账号')
  return a!
}

on('GET', '/accounts', () => {
  const d = db()
  return json(d.accounts.filter((a) => a.state !== 'removed').map((a) => accountOut(a, d)))
})

on('GET', '/accounts/:id', ({ params }) => json(accountDetail(findAccount(params.id))))

on('POST', '/accounts', ({ body }) => {
  const d = db()
  const platform = str(body.platform, 'xhs')
  const p = PLATFORMS.find((x) => x.code === platform)
  if (!p || !p.enabled) fail(400, 'platform_disabled', '这个平台还不支持')
  const runnerId = num(body.runner_id)
  const runner = d.runners.find((r) => r.id === runnerId && !r.revoked)
  if (!runner) fail(400, 'runner_required', '先选一台装了脉客助手的电脑', { runner_id: '先选一台装了脉客助手的电脑' })
  if (!d.workspace.risk_acked && body.risk_ack !== true) fail(400, 'risk_ack_required', '首次添加平台账号，请先阅读并同意风险告知')
  d.workspace.risk_acked = true
  const a: AccountRec = {
    id: nextId('account'),
    platform,
    runner_id: runner!.id,
    label: str(body.label).trim().slice(0, 60) || null,
    purpose: purposeOf(body.purpose),
    platform_uid: null,
    nickname: null,
    state: 'new',
    status_note: null,
    risk_code: null,
    mode: 'review',
    limits_custom: null,
    created_at: iso(),
    last_action_at: null,
    login: null,
  }
  d.accounts.push(a)
  return json(accountOut(a, d))
})

on('PUT', '/accounts/:id', ({ params, body }) => {
  const d = db()
  const a = findAccount(params.id)
  if (body.label !== undefined) a.label = body.label == null ? null : str(body.label).slice(0, 60) || null
  if (body.mode === 'auto' || body.mode === 'review') a.mode = body.mode
  if (body.purpose !== undefined) a.purpose = purposeOf(body.purpose)
  if (body.runner_id !== undefined && body.runner_id !== null) {
    const r = d.runners.find((x) => x.id === num(body.runner_id) && !x.revoked)
    if (!r) fail(400, 'invalid', '这台电脑不存在')
    a.runner_id = r!.id
  }
  if (body.limits && typeof body.limits === 'object') a.limits_custom = { ...(a.limits_custom ?? {}), ...(body.limits as object) }
  return json(accountOut(a, d))
})

// ───────── 实时查看（契约第 30.3 节）：演示里是一段写好的示例动作，没有页面画面 ─────────

on('GET', '/accounts/:id/live', ({ params, query }) => json(demoLive(findAccount(params.id), db(), Math.max(0, num(query.get('after'))))))

on('GET', '/accounts/:id/live/frame', () => fail(404, 'not_found', '还没有画面'))

on('POST', '/accounts/:id/window', ({ params, body }) => {
  const a = findAccount(params.id)
  const out: { show_window?: boolean; mute_audio?: boolean } = {}
  if (body.show !== undefined) {
    a.show_window = body.show === true
    out.show_window = !!a.show_window
  }
  if (body.mute !== undefined) {
    a.mute_audio = body.mute === true
    out.mute_audio = !!a.mute_audio
  }
  if (out.show_window === undefined && out.mute_audio === undefined) fail(400, 'bad_request', '没有要改的内容')
  return json(out)
}, { always: true })

// ───────── 扫码登录的各个阶段（契约第 28.3 节） ─────────

const OPEN_MS = 2_000
const SCAN_AFTER_MS = 6_000
const SLOW_SCAN_AFTER_MS = 75_000
const CONFIRM_MS = 3_000
const QR_TTL_MS = 60_000
/** 二维码过期后，脉客助手重新截一张回传要的时间 */
const QR_RENEW_LAG_MS = 3_000

type Surface = LoginQr['surface']
type QrMode = 'normal' | 'slow' | 'none' | 'fail'

/** 一次登录的安排：什么时候开始、要扫哪几个面、演示哪种情况。记在登录任务的 extra.plan 里 */
interface LoginPlan {
  t0: number
  surfaces: Surface[]
  mode: QrMode
}

/** 抖音演示两个面各扫一次；小红书演示扫一次就都登上了 */
const surfacesOf = (platform: string): Surface[] => (platform === 'douyin' ? ['creator', 'web'] : ['creator'])

function qrModeFromPage(): QrMode {
  if (typeof location === 'undefined') return 'normal'
  const v = new URLSearchParams(location.search).get('qr')
  return v === 'slow' || v === 'none' || v === 'fail' ? v : 'normal'
}

/** 第 i 个面的码出来之后，隔多久当作已扫码。慢的那种只慢第一张，免得整个登录拖太久 */
const scanAfter = (plan: LoginPlan, i: number) => (plan.mode === 'slow' && i === 0 ? SLOW_SCAN_AFTER_MS : SCAN_AFTER_MS)

function planTotalMs(plan: LoginPlan): number {
  return OPEN_MS + plan.surfaces.reduce((sum, _s, i) => sum + scanAfter(plan, i) + CONFIRM_MS, 0)
}

/** 画一张看起来像二维码的方块图，中间写「演示」。每个 seed 一张固定的图；不是真码，扫不出东西 */
function demoQrImage(seed: number): string {
  const N = 29
  const cell = 8
  const pad = 12
  const size = N * cell + pad * 2
  let x = (seed * 2654435761) >>> 0
  const next = () => {
    x ^= x << 13
    x >>>= 0
    x ^= x >>> 17
    x ^= x << 5
    x >>>= 0
    return x
  }
  const inFinder = (r: number, c: number) => (r < 8 && c < 8) || (r < 8 && c >= N - 8) || (r >= N - 8 && c < 8)
  const inLabel = (r: number, c: number) => r >= 11 && r <= 17 && c >= 8 && c <= 20
  let cells = ''
  for (let r = 0; r < N; r++) {
    for (let c = 0; c < N; c++) {
      if (inFinder(r, c) || inLabel(r, c)) continue
      if (next() % 100 < 47) cells += `<rect x="${pad + c * cell}" y="${pad + r * cell}" width="${cell}" height="${cell}"/>`
    }
  }
  const finder = (r: number, c: number) => {
    const fx = pad + c * cell
    const fy = pad + r * cell
    return `<rect x="${fx}" y="${fy}" width="${cell * 7}" height="${cell * 7}"/><rect x="${fx + cell}" y="${fy + cell}" width="${cell * 5}" height="${cell * 5}" fill="#fff"/><rect x="${fx + cell * 2}" y="${fy + cell * 2}" width="${cell * 3}" height="${cell * 3}"/>`
  }
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}">
  <rect width="${size}" height="${size}" fill="#fff"/>
  <g fill="#0E1A33">${cells}${finder(0, 0)}${finder(0, N - 7)}${finder(N - 7, 0)}</g>
  <rect x="${pad + 8 * cell + 2}" y="${pad + 11 * cell + 2}" width="${13 * cell - 4}" height="${7 * cell - 4}" rx="10" fill="#1F5EFF"/>
  <text x="${size / 2}" y="${pad + 14.5 * cell + 9}" text-anchor="middle" font-family="'PingFang SC','Microsoft YaHei','Noto Sans SC',sans-serif" font-size="26" font-weight="700" fill="#fff">演示</text>
</svg>`
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}

function planOf(login: LoginRec): LoginPlan | null {
  const p = login.extra?.plan
  return p && typeof p === 'object' ? (p as LoginPlan) : null
}

function failLogin(a: AccountRec, login: LoginRec, code: string, message: string): void {
  login.status = 'failed'
  login.error_code = code
  login.error = message
  login.stage = 'failed'
  login.qr = null
  // 登过的账号退回「要重新登录」，从没登上过的退回「还没登录」
  a.state = a.nickname ? 'need_login' : 'new'
  a.status_note = a.nickname ? '上次登录没完成，重新扫码就能接着用' : null
}

/**
 * 把每个正在进行的登录任务推进到现在该在的阶段。
 * 登录完成那一下（账号变成可用、补上昵称）由 sim.ts 按 done_at 处理，这里只管完成之前的阶段和二维码。
 */
function advanceLogins(d: DemoDB, now: number): void {
  for (const a of d.accounts) {
    const login = a.login
    if (!login || a.state !== 'login_pending' || (login.status !== 'queued' && login.status !== 'leased')) continue
    const plan = planOf(login)
    if (!plan) continue
    const runner = d.runners.find((r) => r.id === a.runner_id && !r.revoked)
    if (!runner?.online) {
      failLogin(a, login, 'network', '登录到一半，那台电脑上的脉客助手掉线了')
      continue
    }
    let t = plan.t0 + OPEN_MS
    if (now < t) {
      login.stage = 'opening'
      login.qr = null
      continue
    }
    login.status = 'leased'
    for (let i = 0; i < plan.surfaces.length; i++) {
      const scanAt = t + scanAfter(plan, i)
      if (now < scanAt) {
        login.stage = 'qr'
        if (plan.mode === 'none') {
          login.qr = null
        } else {
          // 第几张码：每张有效 1 分钟，过期后隔几秒才换上新的，这几秒里界面看到的是一张过期的码
          const gen = Math.floor((now - t) / (QR_TTL_MS + QR_RENEW_LAG_MS))
          const shownAt = t + gen * (QR_TTL_MS + QR_RENEW_LAG_MS)
          login.qr = { image: demoQrImage(login.job_id * 100 + i * 10 + gen + 1), surface: plan.surfaces[i], expires_at: iso(shownAt + QR_TTL_MS) }
        }
        break
      }
      if (plan.mode === 'fail') {
        failLogin(a, login, 'timeout', '二维码出来之后一直没有人扫')
        break
      }
      if (now < scanAt + CONFIRM_MS) {
        login.stage = 'scanned'
        login.qr = null
        break
      }
      t = scanAt + CONFIRM_MS
    }
  }
}

registerTick(advanceLogins)

on('POST', '/accounts/:id/login', ({ params }) => {
  const d = db()
  const a = findAccount(params.id)
  const runner = d.runners.find((r) => r.id === a.runner_id && !r.revoked)
  if (!runner?.online) fail(400, 'runner_offline', '执行端不在线，请先在电脑上打开执行端')
  const jobId = nextId('job')
  const plan: LoginPlan = { t0: Date.now(), surfaces: surfacesOf(a.platform), mode: qrModeFromPage() }
  a.state = 'login_pending'
  a.status_note = '等你扫码'
  // done_at 是整个登录走完的时间点，到点由 sim.ts 把账号变成可用；之前的阶段由上面的 advanceLogins 推进。
  // 演示超时失败的那种永远走不完，done_at 放到很久以后，免得 sim.ts 抢先把它记成登录成功
  const doneAt = plan.mode === 'fail' ? plan.t0 + 24 * 60 * MINUTE : plan.t0 + planTotalMs(plan)
  a.login = { job_id: jobId, status: 'queued', error_code: null, error: null, done_at: doneAt, stage: 'opening', qr: null, extra: { plan } }
  return json({ job_id: jobId, remote_session_id: null })
})

on('POST', '/accounts/:id/pause', ({ params }) => {
  const a = findAccount(params.id)
  if (a.state === 'active') a.state = 'paused'
  return json(accountOut(a))
}, { always: true })

on('POST', '/accounts/:id/resume', ({ params }) => {
  const a = findAccount(params.id)
  if (a.state === 'paused') a.state = 'active'
  return json(accountOut(a))
})

on('POST', '/accounts/:id/check', ({ params }) => {
  const a = findAccount(params.id)
  return json({ job_id: nextId('job'), state: a.state })
})

on('DELETE', '/accounts/:id', ({ params }) => {
  const a = findAccount(params.id)
  a.state = 'removed'
  const d = db()
  d.publications.filter((p) => p.account_id === a.id && (p.state === 'scheduled' || p.state === 'queued')).forEach((p) => (p.state = 'cancelled'))
  return ok()
}, { always: true })
