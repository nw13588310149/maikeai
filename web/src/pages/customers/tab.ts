/** 客户页的页签放在地址栏：`/leads?tab=leads|drafts|sent`，默认 leads（契约第 22.3 节）。 */

export type CustomerTab = 'leads' | 'drafts' | 'sent'

export const CUSTOMER_TABS: { value: CustomerTab; label: string }[] = [
  { value: 'leads', label: '意向客户' },
  { value: 'drafts', label: '等你确认' },
  { value: 'sent', label: '已发送' },
]

/** 地址栏 → 页签。没有或认不出时回到默认的「意向客户」。 */
export function parseCustomerTab(params: URLSearchParams): CustomerTab {
  const raw = (params.get('tab') || '').trim().toLowerCase()
  return CUSTOMER_TABS.some((tab) => tab.value === raw) ? (raw as CustomerTab) : 'leads'
}

/** 切换页签时的地址栏参数：只留页签本身，上一个页签的筛选条件不带过去；默认页签不写进地址栏。 */
export function customerTabParams(tab: CustomerTab): URLSearchParams {
  const next = new URLSearchParams()
  if (tab !== 'leads') next.set('tab', tab)
  return next
}

/** 面板写自己的筛选条件时保留当前页签，空值不写。 */
export function panelParams(
  prev: URLSearchParams,
  entries: Record<string, string | number | null | undefined>,
): URLSearchParams {
  const next = new URLSearchParams()
  const tab = prev.get('tab')
  if (tab) next.set('tab', tab)
  for (const [key, value] of Object.entries(entries)) {
    if (value === null || value === undefined || value === '') continue
    next.set(key, String(value))
  }
  return next
}
