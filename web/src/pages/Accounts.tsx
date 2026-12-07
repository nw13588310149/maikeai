/**
 * 账号（/accounts）：账号接好了吗、AI 能用它做什么、AI 用它做过什么。
 * 地址栏（契约第 22.3、25.1 节）：
 *   tab=activity「AI 做了什么」/ tab=runners「脉客助手」，不带就是「账号」；
 *   account={id}：在「账号」页签是打开这个账号的授权设置，在「AI 做了什么」页签是只看这个账号的记录；
 *   connect=1（可带 platform=xhs|douyin）打开接入向导。
 * 刷新、分享、后退都按地址栏还原。
 */
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button } from '@/components/ui/button'
import { Tabs } from '@/components/ui/controls'
import { Pill } from '@/components/ui/data'
import { useAccounts, useWorkspace } from '@/lib/queries'
import { AccountsPanel } from '@/pages/accounts/AccountsPanel'
import { ActivityPanel } from '@/pages/accounts/ActivityPanel'
import { AutomationBar } from '@/pages/accounts/AutomationBar'
import { ConnectWizard } from '@/pages/accounts/ConnectWizard'
import { RunnersPanel } from '@/pages/accounts/RunnersPanel'
import { IS_DEMO } from '@/pages/accounts/shared'

type Tab = 'accounts' | 'activity' | 'runners'

/** 要你动手的账号：还没登录、等你扫码、登录过期、被平台拦了 */
const NEED_YOU = ['new', 'login_pending', 'need_login', 'risk_paused']

export default function Accounts() {
  const [params, setParams] = useSearchParams()
  const raw = params.get('tab')
  const tab: Tab = raw === 'runners' || raw === 'activity' ? raw : 'accounts'
  const connectOpen = params.get('connect') === '1'
  const accountParam = Number(params.get('account'))
  const accountId = Number.isInteger(accountParam) && accountParam > 0 ? accountParam : null

  const [addRunnerOpen, setAddRunnerOpen] = useState(false)

  const { data: accounts } = useAccounts()
  const needYou = (accounts ?? []).filter((a) => NEED_YOU.includes(a.state)).length
  const hasAccounts = (accounts?.length ?? 0) > 0
  const { data: ws } = useWorkspace()
  const expired = !!ws?.subscription && !ws.subscription.active

  /** 改地址栏里的几个参数：值为 null 就去掉。切页签用替换，其余留在历史里（后退能关掉弹窗） */
  const patch = (changes: Record<string, string | null>, replace = false) => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        for (const [key, value] of Object.entries(changes)) {
          if (value === null) next.delete(key)
          else next.set(key, value)
        }
        return next
      },
      { replace },
    )
  }

  const openConnect = (platform?: string) => patch({ connect: '1', platform: platform ?? null })
  const closeConnect = () => patch({ connect: null, platform: null })

  return (
    <div>
      <PageHeader
        title="账号"
        subtitle="小红书、抖音账号在这里登录。AI 能用账号做什么由你定，做过的每件事都有记录。"
        actions={
          // 一个账号都没有时，登录入口直接摆在下面的空状态里。有账号等你扫码时主按钮让给卡片上的「去扫码」；
          // 在另外两个页签里、套餐到期时（这一屏最要紧的是顶上的续费），它也用次级样式
          hasAccounts ? (
            <Button variant={needYou > 0 || tab !== 'accounts' || expired ? 'outline' : 'primary'} icon={<Plus className="h-4 w-4" />} onClick={() => openConnect()}>
              接入账号
            </Button>
          ) : undefined
        }
      />

      {hasAccounts && <AutomationBar className="mb-5" />}

      <Tabs
        value={tab}
        onChange={(v) => {
          setAddRunnerOpen(false)
          // 换页签时 account 的意思变了（授权设置 / 筛选），一起清掉
          patch({ tab: v === 'accounts' ? null : v, account: null }, true)
        }}
        items={[
          {
            value: 'accounts',
            label: '账号',
            badge:
              needYou > 0 ? (
                <span
                  className="sky-num inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-sun-tint px-1.5 text-[12px] leading-none text-sun-deep"
                  aria-label={`${needYou} 个账号等你处理`}
                >
                  {needYou}
                </span>
              ) : undefined,
          },
          { value: 'activity', label: 'AI 做了什么', badge: IS_DEMO ? <Pill>演示数据</Pill> : undefined },
          { value: 'runners', label: '脉客助手' },
        ]}
        className="mb-5"
      />

      {tab === 'accounts' && <AccountsPanel detailId={accountId} onDetail={(id) => patch({ account: id === null ? null : String(id) })} onConnect={openConnect} />}
      {tab === 'activity' && <ActivityPanel accountId={accountId} onAccountChange={(id) => patch({ account: id === null ? null : String(id) }, true)} />}
      {tab === 'runners' && <RunnersPanel addOpen={addRunnerOpen} onAddOpenChange={setAddRunnerOpen} onConnect={openConnect} />}

      <ConnectWizard
        open={connectOpen}
        initialPlatform={params.get('platform')}
        onClose={closeConnect}
        onSetup={(id) => patch({ connect: null, platform: null, tab: null, account: String(id) })}
      />
    </div>
  )
}
