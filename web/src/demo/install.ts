/** 演示模式入口：main.tsx 在 VITE_DEMO=1 时动态引入并调用 installDemo()，再渲染页面。 */

import { installIntercept } from './intercept'
import { STAGE_LABELS, type StageKey } from './model'
import { buildStage } from './seed'
import { wipeAll } from './store'
import { mountWidget } from './widget'

/** 把地址里的 demo 参数去掉，免得刷新时重复执行。 */
function dropDemoParam(params: URLSearchParams) {
  params.delete('demo')
  const qs = params.toString()
  history.replaceState(null, '', `${location.pathname}${qs ? `?${qs}` : ''}${location.hash}`)
}

export async function installDemo(): Promise<void> {
  const params = new URLSearchParams(location.search)
  const cmd = params.get('demo')
  if (cmd === 'reset') {
    wipeAll()
    dropDemoParam(params)
  }
  installIntercept()
  // 地址加 ?demo=fresh|built|review|published|expired：直接跳到那个阶段并登录（方便直接打开某一页看效果）
  if (cmd && cmd in STAGE_LABELS) {
    await buildStage(cmd as StageKey)
    try {
      localStorage.setItem('mk_token', `demo.${cmd}`)
      localStorage.removeItem('mk_guest_token')
    } catch {
      /* 隐私模式 */
    }
    dropDemoParam(params)
  }
  if (document.body) mountWidget()
  else document.addEventListener('DOMContentLoaded', mountWidget, { once: true })
  console.info('[演示] 演示模式已开启：/api/v1/* 由浏览器里的模拟数据应答。地址加 ?demo=reset 可以清空重来。')
}
