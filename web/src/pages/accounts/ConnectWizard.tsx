/**
 * 接入账号（/accounts?connect=1，可带 &platform=xhs|douyin）：选平台 → 没装脉客助手的话先装 → 扫码登录。
 * 先让人选平台，不因为没装脉客助手把人挡在门外；装好之后自动往下走。
 * 走到哪一步每次都按真实状态算：有没有在线的脉客助手、有没有登录到一半的账号；中途关掉再打开也一样。
 */
import { useQueryClient } from '@tanstack/react-query'
import { Check, Monitor, XCircle } from 'lucide-react'
import { useMemo, useState } from 'react'

import { Button, LinkButton } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/feedback'
import { NativeSelect } from '@/components/ui/form'
import { Sheet } from '@/components/ui/overlay'
import { api, ApiError } from '@/lib/api'
import { useSite } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { platformName, translateErrorCode } from '@/lib/labels'
import { keys, useAccounts, usePlatforms, useRunners, useWorkspace } from '@/lib/queries'
import type { Account, AccountPurpose, PlatformInfo, Runner } from '@/lib/types'

import { Callout, PlatformMark } from './bits'
import { purposeOf, PurposePicker } from './purpose'
import { resumableAccount } from './connect'
import { PlatformCard } from './ConnectIntro'
import { LoginFlow } from './LoginFlow'
import { RunnerInstall } from './RunnerInstall'
import { DEFAULT_RISK_NOTICE, merchantText, RiskAck } from './shared'

type WizardStep = 'platform' | 'runner' | 'login'

const RAIL: { key: WizardStep; label: string }[] = [
  { key: 'platform', label: '选平台' },
  { key: 'runner', label: '装脉客助手' },
  { key: 'login', label: '扫码登录' },
]

export function ConnectWizard({
  open,
  initialPlatform,
  onClose,
  onSetup,
}: {
  open: boolean
  initialPlatform?: string | null
  onClose: () => void
  /** 登录成功后点「设置 AI 能做什么」 */
  onSetup: (accountId: number) => void
}) {
  const runnersQ = useRunners(open)
  const accountsQ = useAccounts()
  const platformsQ = usePlatforms()

  const loading = runnersQ.isLoading || accountsQ.isLoading || platformsQ.isLoading
  const loadError = runnersQ.error || accountsQ.error || platformsQ.error

  return (
    <Sheet
      open={open}
      onOpenChange={(v) => {
        if (!v) onClose()
      }}
      title="接入账号"
      description="扫码登录，登录在你自己的电脑上完成，脉客星球不保存你的密码。"
      className="sm:w-[600px]"
    >
      {loading ? (
        <div className="space-y-6" aria-busy="true" aria-label="正在看接到哪一步了">
          <div className="flex justify-between gap-6" aria-hidden>
            <Skeleton className="h-8 flex-1 rounded-full" />
            <Skeleton className="h-8 flex-1 rounded-full" />
            <Skeleton className="h-8 flex-1 rounded-full" />
          </div>
          <div className="grid gap-3 sm:grid-cols-2" aria-hidden>
            <Skeleton className="h-28 rounded-2xl" />
            <Skeleton className="h-28 rounded-2xl" />
          </div>
        </div>
      ) : loadError ? (
        <Callout
          tone="danger"
          icon={<XCircle className="h-4 w-4" />}
          title="没取到接入状态"
          action={
            <Button size="sm" variant="outline" onClick={() => void Promise.all([runnersQ.refetch(), accountsQ.refetch(), platformsQ.refetch()])}>
              重试
            </Button>
          }
        >
          {merchantText((loadError as Error).message) || '可能是网络断了一下，点「重试」再来一次。'}
        </Callout>
      ) : (
        <WizardBody
          runners={runnersQ.data ?? []}
          accounts={accountsQ.data ?? []}
          platforms={platformsQ.data ?? []}
          initialPlatform={initialPlatform}
          onClose={onClose}
          onSetup={onSetup}
        />
      )}
    </Sheet>
  )
}

function WizardBody({
  runners,
  accounts,
  platforms,
  initialPlatform,
  onClose,
  onSetup,
}: {
  runners: Runner[]
  accounts: Account[]
  platforms: PlatformInfo[]
  initialPlatform?: string | null
  onClose: () => void
  onSetup: (accountId: number) => void
}) {
  const qc = useQueryClient()
  const { data: ws } = useWorkspace()
  const { data: site } = useSite()
  const open = useMemo(() => platforms.filter((p) => p.enabled), [platforms])
  const soon = platforms.filter((p) => !p.enabled)

  // 中途关掉再打开：有正在等扫码的账号就直接回到二维码
  const [resume] = useState(() => accounts.find((a) => a.state === 'login_pending' && open.some((p) => p.code === a.platform)) ?? null)
  const [platform, setPlatform] = useState<string | null>(() => resume?.platform ?? (initialPlatform && open.some((p) => p.code === initialPlatform) ? initialPlatform : null))
  const [login, setLogin] = useState<{ id: number; jobId: number | null } | null>(() => (resume ? { id: resume.id, jobId: null } : null))
  const [runnerId, setRunnerId] = useState('')
  const [ack, setAck] = useState(false)
  const [busy, setBusy] = useState(false)
  const [purpose, setPurpose] = useState<AccountPurpose>('both')
  const [error, setError] = useState<{ text: string } | null>(null)

  const online = runners.filter((r) => r.online)
  const runner = online.find((r) => String(r.id) === runnerId) ?? online[0]
  const riskAcked = Boolean(ws?.risk_acked)
  const sub = ws?.subscription
  const expired = !!sub && !sub.active
  const pName = platform ? platforms.find((p) => p.code === platform)?.name || platformName(platform) : ''
  const step: WizardStep = login ? 'login' : !platform ? 'platform' : online.length === 0 ? 'runner' : 'login'

  const begin = async () => {
    setError(null)
    if (!platform) return
    if (!runner) {
      setError({ text: '脉客助手刚刚离线了。打开电脑上的脉客助手，连上后再登录。' })
      return
    }
    if (!riskAcked && !ack) {
      setError({ text: '第一次接入账号，请先看完并勾选风险告知。' })
      return
    }
    setBusy(true)
    try {
      let acc = resumableAccount(accounts, platform)
      if (acc && acc.state === 'login_pending') {
        setLogin({ id: acc.id, jobId: null })
        return
      }
      if (acc && (!acc.runner_id || !acc.runner_online || (runnerId && acc.runner_id !== runner.id) || purposeOf(acc.purpose) !== purpose)) {
        acc = await api.put<Account>(`/accounts/${acc.id}`, { runner_id: runner.id, purpose })
      }
      if (!acc) {
        acc = await api.post<Account>('/accounts', { platform, runtime: 'local', runner_id: runner.id, purpose, risk_ack: !riskAcked ? true : undefined })
      }
      const job = await api.post<{ job_id: number }>(`/accounts/${acc.id}/login`, {})
      setLogin({ id: acc.id, jobId: job.job_id })
      void qc.invalidateQueries({ queryKey: [...keys.accounts] })
      void qc.invalidateQueries({ queryKey: [...keys.workspace] })
    } catch (e) {
      if (e instanceof ApiError) {
        // 套餐到期由全局统一提示并带去套餐页
        if (e.code === 'subscription_required') return
        const offline = e.code === 'runner_offline'
        setError({
          text: offline
            ? `「${runner.name}」上的脉客助手现在不在线。${runner.os && /mac/i.test(runner.os) ? '打开那台 Mac，在「应用程序」里的「脉客助手」文件夹打开「状态」，再点一次。' : '打开那台电脑上的脉客助手。Windows 在开始菜单里，Mac 在「应用程序」的「脉客助手」文件夹里。再点一次。'}`
            : merchantText(e.message || translateErrorCode(e.code)),
        })
      } else {
        setError({ text: '没能开始登录，请稍后再试。' })
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-6">
      <StepRail current={step} platformDone={!!platform} runnerDone={online.length > 0} />

      {step === 'platform' && (
        <section aria-labelledby="connect-platform">
          <h3 id="connect-platform" className="sky-display text-[22px] leading-8 text-navy">
            要登录哪个平台的账号
          </h3>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {open.map((p) => (
              <PlatformCard key={p.code} platform={p} count={accounts.filter((a) => a.platform === p.code).length} onPick={() => setPlatform(p.code)} />
            ))}
          </div>
          {open.length === 0 && <p className="mt-2 text-[14px] leading-[22px] text-navy-2">现在还没有开放的平台。开放之后这里就能选。</p>}
          {soon.length > 0 && <p className="mt-3 text-[13px] leading-5 text-navy-3">{soon.map((p) => p.name).join('、')}即将支持。</p>}
        </section>
      )}

      {step === 'runner' && (
        <section aria-labelledby="connect-runner">
          <h3 id="connect-runner" className="sky-display text-[22px] leading-8 text-navy">
            还差一步：在电脑上装脉客助手
          </h3>
          <p className="mt-1.5 text-[14px] leading-[22px] text-navy-2">
            {pName}账号是在你自己的电脑上登录的，发布和互动也由这台电脑上的脉客助手完成，登录状态不会传到脉客星球。选一台平时开着的 Windows 或 Mac，装好之后这里会自动往下走，接着扫码。
          </p>
          {runners.length > 0 && (
            <Callout tone="turn" className="mt-4" icon={<Monitor className="h-4 w-4" />}>
              你配对过的「{runners.map((r) => r.name).join('」「')}」现在离线。打开那台电脑上的脉客助手也可以，连上后这里会自动往下走。
            </Callout>
          )}
          <div className="mt-5">
            <RunnerInstall active />
          </div>
          <div className="mt-4 flex justify-start">
            <Button variant="ghost" size="sm" onClick={() => setPlatform(null)}>
              换个平台
            </Button>
          </div>
        </section>
      )}

      {step === 'login' && !login && platform && (
        <section aria-labelledby="connect-ready">
          <div className="flex items-center gap-3">
            <PlatformMark code={platform} size={40} />
            <h3 id="connect-ready" className="sky-display min-w-0 text-[22px] leading-8 text-navy">
              登录{pName}账号
            </h3>
          </div>
          <p className="mt-2 text-[14px] leading-[22px] text-navy-2">
            点开始后，「{runner?.name}」上的脉客助手会打开{pName}的登录页，二维码直接显示在这里，用手机扫一下就行。
          </p>
          <div className="mt-4 space-y-4">
            {online.length > 1 && (
              <div>
                <div className="mb-1.5 text-[13px] font-medium text-navy">在哪台电脑上登录</div>
                <NativeSelect aria-label="在哪台电脑上登录" value={String(runner?.id ?? '')} onChange={setRunnerId} options={online.map((r) => ({ value: String(r.id), label: r.name }))} />
              </div>
            )}
            {expired ? (
              <Callout
                tone="turn"
                action={
                  <LinkButton to="/plan" size="sm" variant="outline">
                    去续费
                  </LinkButton>
                }
              >
                套餐到期了，现在接不了新账号。续费后回到这里接着登录。
              </Callout>
            ) : (
              <>
                <PurposePicker value={purpose} onChange={setPurpose} />
                {!riskAcked && <RiskAck notice={site?.risk?.notice || DEFAULT_RISK_NOTICE} checked={ack} onChange={setAck} />}
              </>
            )}
            {error && (
              <Callout tone="danger" icon={<XCircle className="h-4 w-4" />}>
                {error.text}
              </Callout>
            )}
            <div className="flex flex-wrap justify-end gap-2">
              <Button variant="outline" size="lg" disabled={busy} onClick={() => setPlatform(null)}>
                换个平台
              </Button>
              <Button size="lg" loading={busy} disabled={expired} onClick={() => void begin()}>
                开始扫码登录
              </Button>
            </div>
          </div>
        </section>
      )}

      {login && (
        <section aria-label={`登录${pName}账号`}>
          <LoginFlow accountId={login.id} jobId={login.jobId} starting={busy} onRetry={() => void begin()} onSetup={onSetup} onClose={onClose} />
          {error && (
            <Callout tone="danger" className="mt-4" icon={<XCircle className="h-4 w-4" />}>
              {error.text}
            </Callout>
          )}
        </section>
      )}
    </div>
  )
}

/** 步骤条：做完的打绿勾，当前这一步是蓝色，后面的是灰色。已经装好脉客助手时第二步直接是绿勾。 */
function StepRail({ current, platformDone, runnerDone }: { current: WizardStep; platformDone: boolean; runnerDone: boolean }) {
  const doneOf: Record<WizardStep, boolean> = { platform: platformDone, runner: runnerDone && current !== 'runner', login: false }
  return (
    <ol className="flex pt-1" aria-label="接入进度">
      {RAIL.map((s, i) => {
        const now = s.key === current
        const done = !now && doneOf[s.key]
        return (
          <li key={s.key} className="relative flex min-w-0 flex-1 flex-col items-center text-center" aria-current={now ? 'step' : undefined}>
            {i > 0 && <span className={cn('absolute right-1/2 top-[15px] h-0.5 w-full', done || now ? 'bg-ok' : 'bg-mist-2')} aria-hidden />}
            <span
              className={cn(
                'sky-num relative flex h-8 w-8 items-center justify-center rounded-full text-[14px] ring-4 ring-white',
                done ? 'bg-ok-tint text-ok' : now ? 'bg-brand text-white' : 'bg-ground-2 text-navy-3',
              )}
            >
              {done ? <Check className="h-4 w-4" strokeWidth={3} aria-hidden /> : i + 1}
            </span>
            <span className={cn('mt-2 px-1 text-[13px] leading-5', now ? 'font-semibold text-navy' : done ? 'text-navy-2' : 'text-navy-3')}>
              <span className="sr-only">
                第 {i + 1} 步{done ? '（已完成）' : now ? '（现在这一步）' : ''}：
              </span>
              {s.label}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
