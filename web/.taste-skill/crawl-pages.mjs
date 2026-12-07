import { mkdirSync, writeFileSync } from 'node:fs'
import { resolve, join } from 'node:path'
import { Browser, sleep } from 'file:///C:/Users/Administrator/.codex/skills/design-taste-frontend/scripts/lib/cdp.mjs'

const BASE = 'http://127.0.0.1:5273'
const OUT = resolve('.taste-skill/pages')
mkdirSync(OUT, { recursive: true })

const LOGGED_IN_ROUTES = [
  { slug: '01-overview', path: '/' },
  { slug: '02-leads', path: '/leads' },
  { slug: '03-review', path: '/review' },
  { slug: '04-actions', path: '/actions' },
  { slug: '05-campaigns', path: '/campaigns' },
  { slug: '06-campaign-new', path: '/campaigns/new' },
  { slug: '07-campaign-detail', path: '/campaigns/1' },
  { slug: '08-products', path: '/products' },
  { slug: '09-product-new', path: '/products/new' },
  { slug: '10-product-edit', path: '/products/1/edit' },
  { slug: '11-accounts', path: '/accounts' },
  { slug: '12-runners', path: '/runners' },
  { slug: '13-blacklist', path: '/blacklist' },
  { slug: '14-plan', path: '/plan' },
  { slug: '15-settings', path: '/settings' },
  { slug: '16-orders', path: '/orders' },
  { slug: '17-order-detail', path: '/orders/MK202611190018' },
  { slug: '18-cashier', path: '/pay/MK202611300099' },
  { slug: '19-mock-pay', path: '/pay/mock/MK202611300099' },
  { slug: '20-wallet', path: '/wallet' },
  { slug: '21-recharge', path: '/wallet/recharge' },
  { slug: '22-redeem', path: '/redeem' },
  { slug: '23-agent', path: '/agent' },
  { slug: '24-messages', path: '/messages' },
  { slug: '25-devices', path: '/me/devices' },
  { slug: '26-security', path: '/me/security' },
  { slug: '27-help', path: '/help' },
  { slug: '28-not-found', path: '/does-not-exist' },
]

const PUBLIC_ROUTES = [
  { slug: '29-landing', path: '/welcome' },
  { slug: '30-login', path: '/login' },
  { slug: '31-register', path: '/register' },
  { slug: '32-agreement', path: '/agreement/user' },
]

const browser = await Browser.launch()
const results = []

async function runBatch(routes, loggedOut) {
  for (const vp of [
    { label: 'desktop', width: 1440, height: 900, mobile: false },
    { label: 'mobile', width: 390, height: 844, mobile: true },
  ]) {
    const page = await browser.newPage({ width: vp.width, height: vp.height, dsf: 1, mobile: vp.mobile })
    const errors = []
    browser.on(page.sessionId, 'Runtime.consoleAPICalled', (e) => {
      if (e.type === 'error') errors.push('console.error: ' + e.args.map((a) => a.value ?? a.description).join(' '))
    })
    browser.on(page.sessionId, 'Runtime.exceptionThrown', (e) => {
      errors.push('exception: ' + (e.exceptionDetails?.exception?.description || e.exceptionDetails?.text))
    })

    // First visit origin to configure auth state
    await page.goto(BASE + '/welcome', { timeoutMs: 45000, settleMs: 1200 })
    await page.eval(
      (out) => {
        if (out) {
          localStorage.removeItem('mk_token')
          sessionStorage.setItem('mk_mock_logged_out', '1')
        } else {
          sessionStorage.removeItem('mk_mock_logged_out')
          localStorage.setItem('mk_token', 'mock-demo-token')
        }
      },
      loggedOut,
    )

    for (const r of routes) {
      errors.length = 0
      await page.goto(BASE + r.path, { timeoutMs: 45000, settleMs: 700 })
      // Wait up to 4s for lazy chunk & mock API data to settle
      for (let i = 0; i < 12; i++) {
        const ready = await page.eval(() => {
          const text = (document.body.innerText || '').trim()
          const h1 = document.querySelector('h1')?.textContent?.trim() || ''
          return text.length > 20 && (h1.length > 0 || text.includes('页面不存在'))
        })
        if (ready) break
        await sleep(300)
      }
      await sleep(350)
      const info = await page.eval(() => {
        const h1 = document.querySelector('h1')?.textContent?.trim() || ''
        const textLen = (document.body.innerText || '').trim().length
        const overflow = document.documentElement.scrollWidth - window.innerWidth
        const hasForbidden = /水世界|托管|游戏号|risk_paused|uncertain|\brunner\b|\blease\b/i.test(document.body.innerText || '')
        return { url: location.pathname, h1, textLen, overflow, hasForbidden }
      })
      const shotPath = join(OUT, `${r.slug}-${vp.label}.jpg`)
      await page.screenshot({ path: shotPath, quality: 78 })
      const row = { slug: r.slug, path: r.path, vp: vp.label, ...info, errors: [...errors], shot: shotPath }
      results.push(row)
      const status = row.errors.length || row.textLen < 20 || row.overflow > 2 || row.hasForbidden ? 'ISSUE' : 'OK'
      console.log(`[${status}] ${vp.label.padEnd(7)} ${r.path.padEnd(24)} h1="${info.h1}" len=${info.textLen} ov=${info.overflow} err=${row.errors.length} forb=${info.hasForbidden}`)
      if (row.errors.length) console.log('   ERRORS:', row.errors.join(' | '))
    }
    await page.close()
  }
}

try {
  await runBatch(LOGGED_IN_ROUTES, false)
  await runBatch(PUBLIC_ROUTES, true)
  writeFileSync(join(OUT, 'summary.json'), JSON.stringify(results, null, 2))
} finally {
  await browser.close()
}
