/** 右下角的「演示模式」浮标：重置、跳阶段、模拟第一条发布成功、模拟访谈次数用完。 */

import { STAGE_LABELS, type StageKey } from './model'
import { buildStage, simulateFirstPublish } from './seed'
import { db, save, wipeAll } from './store'

const OPEN_KEY = 'mk_demo_widget_open'
const INK = '#2B2620'
const MUTED = '#8A8176'
const LINE = '#E6E0D6'

function el<K extends keyof HTMLElementTagNameMap>(tag: K, style: Partial<CSSStyleDeclaration> = {}, text = ''): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag)
  Object.assign(node.style, style)
  if (text) node.textContent = text
  return node
}

function button(text: string, onClick: () => void, strong = false): HTMLButtonElement {
  const b = el('button', {
    display: 'block',
    width: '100%',
    textAlign: 'left',
    padding: '6px 8px',
    margin: '0',
    border: `1px solid ${strong ? INK : LINE}`,
    borderRadius: '4px',
    background: strong ? INK : '#fff',
    color: strong ? '#fff' : INK,
    font: 'inherit',
    cursor: 'pointer',
  }, text)
  b.type = 'button'
  b.addEventListener('click', onClick)
  b.addEventListener('mouseenter', () => (b.style.borderColor = INK))
  b.addEventListener('mouseleave', () => (b.style.borderColor = strong ? INK : LINE))
  return b
}

function label(text: string): HTMLDivElement {
  return el('div', { color: MUTED, margin: '10px 0 4px', fontSize: '11px' }, text)
}

function goHome(): void {
  location.href = '/'
}

export function mountWidget(): void {
  if (document.getElementById('mk-demo-widget')) return
  // 手机宽：页面底部是导航、吸底的主按钮和助手的输入框，放哪儿都会压住东西，所以挪到顶栏中间的空位（品牌名和铃铛之间）。
  const narrow = window.matchMedia('(max-width: 1023px)').matches
  const root = el('div', {
    position: 'fixed',
    ...(narrow ? { top: '16px', right: '104px' } : { right: '12px', bottom: '12px' }),
    zIndex: '2147483000',
    font: "12px/1.45 'PingFang SC','Microsoft YaHei',sans-serif",
    color: INK,
  })
  root.id = 'mk-demo-widget'
  // 手机宽度下浮标在页面顶上，会盖住抽屉和弹窗的标题：有弹层开着时先收起来
  const hideUnderOverlay = document.createElement('style')
  hideUnderOverlay.textContent =
    '@media (max-width: 639px) { body:has([role="dialog"]) #mk-demo-widget, body:has([role="alertdialog"]) #mk-demo-widget { display: none !important } }'
  document.head.append(hideUnderOverlay)

  const pill = el('button', {
    display: 'flex',
    alignItems: 'center',
    gap: '6px',
    padding: '4px 9px',
    border: `1px solid ${LINE}`,
    borderRadius: '999px',
    background: 'rgba(255,255,255,.92)',
    color: MUTED,
    font: 'inherit',
    cursor: 'pointer',
    boxShadow: '0 1px 3px rgba(0,0,0,.08)',
  })
  pill.type = 'button'
  pill.title = '演示模式：数据都是模拟的，只存在这个浏览器里'
  const dot = el('span', { width: '6px', height: '6px', borderRadius: '50%', background: '#D9A86C', display: 'inline-block' })
  pill.append(dot, document.createTextNode('演示模式'))

  const panel = el('div', {
    width: '236px',
    padding: '10px 12px 12px',
    border: `1px solid ${LINE}`,
    borderRadius: '6px',
    background: '#fff',
    boxShadow: '0 6px 24px rgba(0,0,0,.12)',
  })

  const setOpen = (open: boolean) => {
    panel.style.display = open ? 'block' : 'none'
    pill.style.display = open ? 'none' : 'flex'
    try {
      localStorage.setItem(OPEN_KEY, open ? '1' : '0')
    } catch {
      /* 隐私模式 */
    }
  }
  pill.addEventListener('click', () => setOpen(true))

  const head = el('div', { display: 'flex', justifyContent: 'space-between', alignItems: 'center' })
  head.append(el('strong', { fontSize: '13px' }, '演示模式'))
  const close = el('button', { border: '0', background: 'none', color: MUTED, cursor: 'pointer', font: 'inherit', padding: '2px 0' }, '收起')
  close.type = 'button'
  close.addEventListener('click', () => setOpen(false))
  head.append(close)

  const d = db()
  const current = el('div', { color: MUTED, marginTop: '2px' }, `当前：${d.stage === 'custom' ? (d.user ? '自己操作中' : '还没登录') : STAGE_LABELS[d.stage]}`)
  const status = el('div', { color: '#22A06B', marginTop: '8px', minHeight: '0' })
  const busy = (text: string) => {
    status.textContent = text
    panel.style.pointerEvents = 'none'
    panel.style.opacity = '.7'
  }

  const stages = el('div', { display: 'grid', gap: '4px' })
  ;(Object.keys(STAGE_LABELS) as StageKey[]).forEach((key) => {
    stages.append(button(STAGE_LABELS[key], () => {
      busy('正在准备数据…')
      void buildStage(key).then(() => {
        try {
          localStorage.setItem('mk_token', `demo.${key}`)
          localStorage.removeItem('mk_guest_token')
        } catch {
          /* 隐私模式 */
        }
        goHome()
      })
    }))
  })

  const publish = button('模拟「第一条内容发布成功」', () => {
    const msg = simulateFirstPublish()
    status.textContent = msg
    if (/发出去了$/.test(msg)) {
      busy(msg)
      setTimeout(() => location.reload(), 700)
    }
  })

  const limitRow = el('label', { display: 'flex', alignItems: 'center', gap: '6px', marginTop: '8px', cursor: 'pointer' })
  const limit = el('input')
  limit.type = 'checkbox'
  limit.checked = d.flags.guestLimit
  limit.addEventListener('change', () => {
    db().flags.guestLimit = limit.checked
    save()
    status.textContent = limit.checked ? '官网访谈再发一句就会提示次数用完' : '官网访谈恢复正常'
  })
  limitRow.append(limit, document.createTextNode('模拟官网访谈次数用完'))

  const reset = button('重置演示数据', () => {
    busy('正在清空…')
    wipeAll()
    goHome()
  }, true)
  reset.style.marginTop = '10px'

  panel.append(head, current, label('跳到某个阶段（会自动登录）'), stages, label('模拟'), publish, limitRow, reset, status)
  root.append(pill, panel)
  document.body.append(root)
  let open = false
  try {
    open = localStorage.getItem(OPEN_KEY) === '1'
  } catch {
    open = false
  }
  setOpen(open)
}
