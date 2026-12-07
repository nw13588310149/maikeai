/**
 * 「账号」页签：账号卡片、重新登录（扫码）、授权设置、账号设置、暂停和解绑。
 * 各块各一个文件：卡片 AccountCard、授权面板 GrantsDrawer、扫码界面 LoginFlow、账号设置 AccountSettings。
 * 接口：GET /accounts、PUT /accounts/{id}、POST /accounts/{id}/login|pause|resume|check、DELETE /accounts/{id}。
 */
import { Clock3, Monitor, ShieldCheck } from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { ErrorState, Skeleton, toast } from '@/components/ui/feedback'
import { ConfirmDialog, Sheet } from '@/components/ui/overlay'
import { api } from '@/lib/api'
import { useAccounts, usePlatforms, useRunners } from '@/lib/queries'
import type { Account, AccountPurpose } from '@/lib/types'

import { AccountCard } from './AccountCard'
import { AccountSettingsSheet } from './AccountSettings'
import { CardHead } from './bits'
import { ConnectIntro } from './ConnectIntro'
import { GrantsDrawer } from './GrantsDrawer'
import { LivePanel } from './LivePanel'
import { LoginFlow } from './LoginFlow'
import { purposeOf } from './purpose'
import { accountName, requestRunnerStart, useAccountAction, useStartLogin } from './shared'

export function AccountsPanel({
  detailId,
  onDetail,
  onConnect,
}: {
  /** 地址栏 ?account= 指着的账号：打开它的授权设置 */
  detailId: number | null
  onDetail: (id: number | null) => void
  onConnect: (platform?: string) => void
}) {
  const accountsQ = useAccounts()
  const platformsQ = usePlatforms()
  const runnersQ = useRunners()

  const accounts = useMemo(() => accountsQ.data ?? [], [accountsQ.data])
  const platforms = platformsQ.data ?? []
  const runners = runnersQ.data ?? []

  const [login, setLogin] = useState<{ id: number; jobId: number | null } | null>(null)
  const [loginBusyId, setLoginBusyId] = useState<number | null>(null)
  const [settingsAcc, setSettingsAcc] = useState<Account | null>(null)
  const [pauseAcc, setPauseAcc] = useState<Account | null>(null)
  const [removeAcc, setRemoveAcc] = useState<Account | null>(null)
  const [liveId, setLiveId] = useState<number | null>(null)
  const [startingRunnerId, setStartingRunnerId] = useState<number | null>(null)

  const startLoginMut = useStartLogin()
  const pauseMut = useAccountAction((id: number) => api.post(`/accounts/${id}/pause`, {}), '这个账号先暂停了')
  const resumeMut = useAccountAction((id: number) => api.post(`/accounts/${id}/resume`, {}), '这个账号接着用了')
  const checkMut = useAccountAction((id: number) => api.post(`/accounts/${id}/check`, {}), '已经让脉客助手去检查登录状态，稍后自动更新')
  const removeMut = useAccountAction((id: number) => api.del(`/accounts/${id}`), '账号已解绑')
  const purposeMut = useAccountAction(
    ({ id, purpose }: { id: number; purpose: AccountPurpose }) => api.put<Account>(`/accounts/${id}`, { purpose }),
    '账号用途改好了',
  )

  // 同一个平台的账号挨在一起
  const ordered = useMemo(() => {
    const map = new Map<string, Account[]>()
    for (const acc of accounts) {
      const list = map.get(acc.platform) ?? []
      list.push(acc)
      map.set(acc.platform, list)
    }
    return Array.from(map.values()).flat()
  }, [accounts])

  /** 发起一次登录并打开扫码界面；重新登录、去处理、再试一次都走这里 */
  const startRunner = async (runnerId: number) => {
    if (startingRunnerId !== null) return
    const runner = runners.find((item) => item.id === runnerId)
    setStartingRunnerId(runnerId)
    requestRunnerStart()
    toast(`正在请求打开「${runner?.name || '脉客助手'}」…`)
    let online = false
    try {
      for (let round = 0; round < 12; round += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 1_500))
        const fresh = await runnersQ.refetch()
        if (fresh.data?.some((item) => item.id === runnerId && item.online)) {
          online = true
          break
        }
      }
      if (online) {
        toast.success(`「${runner?.name || '脉客助手'}」已经上线`)
      } else {
        toast.error(`还没有检测到「${runner?.name || '脉客助手'}」上线。请确认这台电脑已安装脉客助手，并允许浏览器打开 maike:// 链接`)
      }
    } finally {
      setStartingRunnerId(null)
    }
  }

  const triggerLogin = async (id: number) => {
    if (loginBusyId !== null) return
    setLoginBusyId(id)
    try {
      const result = await startLoginMut.mutateAsync(id)
      setLogin({ id, jobId: result.job_id })
    } catch {
      // 错误已经由 useStartLogin 统一提示。
    } finally {
      setLoginBusyId(null)
    }
  }

  const loading = accountsQ.isLoading || (accounts.length === 0 && (runnersQ.isLoading || platformsQ.isLoading))
  const detail = detailId !== null ? accounts.find((a) => a.id === detailId) ?? null : null
  const loginAcc = login ? accounts.find((a) => a.id === login.id) : undefined
  const liveAcc = liveId !== null ? accounts.find((a) => a.id === liveId) ?? null : null

  return (
    <div>
      {loading ? (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start" aria-busy="true" aria-label="正在加载账号">
          <div className="space-y-5">
            <AccountSkeleton />
            <AccountSkeleton />
          </div>
          <div className="card hidden space-y-3 p-6 lg:block" aria-hidden>
            <Skeleton className="h-4 w-20" />
            <Skeleton className="h-8 w-24" />
            <Skeleton className="h-3.5 w-full" />
          </div>
        </div>
      ) : accountsQ.isError ? (
        <ErrorState error={accountsQ.error} onRetry={() => accountsQ.refetch()} />
      ) : accounts.length === 0 ? (
        <ConnectIntro platforms={platforms} runnerOnline={runners.some((r) => r.online)} onStart={onConnect} />
      ) : (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start">
          <div className="space-y-5">
            {ordered.map((acc) => (
              <AccountCard
                key={acc.id}
                acc={acc}
                platform={platforms.find((p) => p.code === acc.platform)}
                loginBusy={loginBusyId === acc.id}
                resumeBusy={resumeMut.isPending && resumeMut.variables === acc.id}
                onGrants={() => onDetail(acc.id)}
                onLogin={() => void triggerLogin(acc.id)}
                onWatchLogin={() => setLogin({ id: acc.id, jobId: null })}
                onPause={() => setPauseAcc(acc)}
                onResume={() => resumeMut.mutate(acc.id)}
                onSettings={() => setSettingsAcc(acc)}
                onCheck={() => checkMut.mutate(acc.id)}
                onRemove={() => setRemoveAcc(acc)}
                purposeBusy={purposeMut.isPending && purposeMut.variables?.id === acc.id}
                onPurpose={(purpose) => purposeMut.mutate({ id: acc.id, purpose })}
                onLive={() => setLiveId(acc.id)}
                onStartRunner={acc.runner_id !== null && !acc.runner_online ? () => void startRunner(acc.runner_id as number) : undefined}
                runnerStarting={acc.runner_id !== null && startingRunnerId === acc.runner_id}
              />
            ))}
          </div>

          <aside className="space-y-5">
            <AccountsSummary accounts={accounts} onConnect={onConnect} />
            <section className="card p-5 lg:p-6" aria-labelledby="accounts-trust">
              <h2 id="accounts-trust" className="text-[16px] font-bold leading-6 text-navy">
                账号一直在你自己手里
              </h2>
              <ul className="mt-4 space-y-4">
                <TrustRow icon={<Monitor className="h-[18px] w-[18px]" />} title="都在你自己的电脑上做">
                  登录、发布、互动都由你电脑上的脉客助手完成，登录状态不会传到脉客星球，脉客星球也不保存你的密码。
                </TrustRow>
                <TrustRow icon={<ShieldCheck className="h-[18px] w-[18px]" />} title="没授权的事 AI 不做">
                  每个账号能做什么由你一项一项打开，每项都有每天的上限。新接的账号默认只开发布和回复评论。
                </TrustRow>
                <TrustRow icon={<Clock3 className="h-[18px] w-[18px]" />} title="做过的都有记录">
                  AI 用账号做的每件事都记在
                  <Link to="/accounts?tab=activity" className="font-medium text-brand hover:text-brand-deep">
                    「AI 做了什么」
                  </Link>
                  里，随时能查，也随时能全部暂停。
                </TrustRow>
              </ul>
            </section>
          </aside>
        </div>
      )}

      <Sheet
        open={login !== null}
        onOpenChange={(open) => {
          if (!open) setLogin(null)
        }}
        title={loginAcc?.nickname ? `重新登录「${loginAcc.nickname}」` : '扫码登录'}
        description="登录在你自己的电脑上完成，脉客星球不保存你的密码。"
        className="sm:w-[520px]"
      >
        {login && (
          <LoginFlow
            accountId={login.id}
            jobId={login.jobId}
            starting={loginBusyId === login.id}
            onRetry={() => void triggerLogin(login.id)}
            onSetup={(id) => {
              setLogin(null)
              onDetail(id)
            }}
            onClose={() => setLogin(null)}
          />
        )}
      </Sheet>

      <GrantsDrawer account={detail} loginBusy={loginBusyId === detail?.id} onLogin={(id) => void triggerLogin(id)} onClose={() => onDetail(null)} />

      <LivePanel account={liveAcc} onClose={() => setLiveId(null)} />

      <AccountSettingsSheet account={settingsAcc} platforms={platforms} runners={runners} onClose={() => setSettingsAcc(null)} />

      <ConfirmDialog
        open={pauseAcc !== null}
        onOpenChange={(open) => {
          if (!open) setPauseAcc(null)
        }}
        title={`暂停账号「${accountName(pauseAcc)}」`}
        confirmText="暂停"
        onConfirm={async () => {
          if (!pauseAcc) return
          await pauseMut.mutateAsync(pauseAcc.id)
        }}
      >
        <p>暂停后，AI 不会再用这个账号做任何事：排好的内容不会用它发，也不会用它回复和互动。</p>
        <p className="mt-2">账号还留在这里，授权设置和登录状态都不变，随时可以点「恢复」接着用。</p>
      </ConfirmDialog>

      <ConfirmDialog
        open={removeAcc !== null}
        onOpenChange={(open) => {
          if (!open) setRemoveAcc(null)
        }}
        title={`解绑账号「${accountName(removeAcc)}」`}
        confirmText="解绑"
        danger
        onConfirm={async () => {
          if (!removeAcc) return
          await removeMut.mutateAsync(removeAcc.id)
        }}
      >
        <p>解绑后，AI 不会再用这个账号做任何事，排好的内容不会再用它发，也不会再用它找客户。</p>
        <p className="mt-2">已经发出去的内容和操作记录会留着。以后想再用这个账号，要重新接入并扫码，授权也要重新设置。</p>
      </ConfirmDialog>
    </div>
  )
}

function AccountSkeleton() {
  return (
    <div className="card p-5 lg:p-6" aria-hidden>
      <div className="flex items-center gap-3">
        <Skeleton className="h-11 w-11 rounded-full" />
        <div className="flex-1 space-y-2">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-3.5 w-28" />
        </div>
      </div>
      <Skeleton className="mt-4 h-[92px] w-full rounded-xl" />
    </div>
  )
}

function TrustRow({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-tint text-brand" aria-hidden>
        {icon}
      </span>
      <div className="min-w-0">
        <div className="text-[14px] font-semibold leading-[22px] text-navy">{title}</div>
        <p className="mt-0.5 text-[13px] leading-5 text-navy-2">{children}</p>
      </div>
    </li>
  )
}

function AccountsSummary({ accounts, onConnect }: { accounts: Account[]; onConnect: () => void }) {
  const count = (p: AccountPurpose) => accounts.filter((a) => purposeOf(a.purpose) === p).length
  const rows: { label: string; value: number }[] = [
    { label: '运营号', value: count('publish') },
    { label: '获客号', value: count('acquire') },
    { label: '养号', value: count('nurture') },
    { label: '都做', value: count('both') },
  ]
  return (
    <section className="card p-5 lg:p-6" aria-labelledby="accounts-summary">
      <CardHead
        title={<span id="accounts-summary">账号分工</span>}
        action={
          <button type="button" onClick={onConnect} className="text-[13px] font-medium text-brand hover:text-brand-deep">
            再接一个
          </button>
        }
      />
      <div className="mt-4 flex items-baseline gap-1.5">
        <span className="sky-num text-[28px] leading-none text-navy">{accounts.length}</span>
        <span className="text-[14px] leading-none text-navy-3">个账号，不限数量</span>
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-2">
        {rows.map((r) => (
          <div key={r.label} className="rounded-xl bg-ground px-3 py-2.5">
            <dt className="text-[12px] leading-[18px] text-navy-3">{r.label}</dt>
            <dd className="sky-num mt-1 text-[18px] leading-none text-navy">{r.value}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 text-[13px] leading-5 text-navy-2">
        运营号发内容；获客号先看对标账号，再按对你生意的了解到全网把潜在客户找出来；养号去他们的主页点赞、评论。「都做」的号三样都干。在每个账号卡片上随时能改。
      </p>
    </section>
  )
}
