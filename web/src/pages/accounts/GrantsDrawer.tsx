/**
 * 一个账号的授权设置（/accounts?account={id}）：AI 能用它做什么、日常互动、最近做过什么。
 * 八个动作分三组，每个一行：名称、一句话说 AI 会做什么、开关；打开后可以改每天最多几次和方式。
 * 每次改动直接保存（PUT /accounts/{id}/grants），失败就退回原样并说明。
 * 把没开过的动作打开时要过风险提醒，怎么提醒见 risk.ts：整段说明每个账号只弹一次，之后风险较低的不再弹窗（在那一行下面提示），
 * 风险更高的每项再单独提醒一次。「主动互动」那一组的标题下面随时能点开整段说明再看。
 * 日常互动那一块有自己的保存按钮，见 RoutineSection.tsx。
 */
import { useQueryClient } from '@tanstack/react-query'
import { Check, Monitor, ShieldAlert } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { Button, LinkButton } from '@/components/ui/button'
import { Segmented, Stepper, Switch } from '@/components/ui/controls'
import { Avatar, Pill } from '@/components/ui/data'
import { Empty, Notice, Skeleton, Spinner, toast } from '@/components/ui/feedback'
import { Drawer, Sheet, useConfirm } from '@/components/ui/overlay'
import { api, ApiError, NOT_OPEN_TEXT } from '@/lib/api'
import {
  ACTION_DESC,
  ACTION_GROUPS,
  ACTION_NAMES,
  ACTION_ORDER,
  ACTION_UNITS,
  GRANT_MODE_NAMES,
  TEXT_ACTIONS,
  useAccountToday,
  useActivities,
  useSaveGrants,
  type ActionKey,
  type Activity,
  type Grant,
  type GrantMode,
  type GrantPatch,
  type Grants,
} from '@/lib/automation'
import { cn } from '@/lib/cn'
import { dateOnly } from '@/lib/format'
import { platformName } from '@/lib/labels'
import { keys, useWorkspace } from '@/lib/queries'
import { stageOf } from '@/lib/studio'
import { useWorkflow } from '@/lib/studioQueries'
import type { Account } from '@/lib/types'

import { ActivityRow, ShotSheet } from './ActivityItem'
import { Callout, PlatformTag } from './bits'
import { FOCUS_RISK, inlineRiskHint, RISK_LEVEL_NAMES, RISK_LEVEL_NOTES, riskLadder, riskLevel, riskPromptFor } from './risk'
import { RoutineSection } from './RoutineSection'
import { ACTION_ICONS, accountName, accountStatus, errorText, IS_DEMO, riskPlan, sentence } from './shared'

export function GrantsDrawer({
  account,
  loginBusy,
  onLogin,
  onClose,
}: {
  /** 列表里最新的这个账号；为空时抽屉关着 */
  account: Account | null
  loginBusy: boolean
  onLogin: (id: number) => void
  onClose: () => void
}) {
  return (
    <Drawer
      open={account !== null}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title="AI 能用这个账号做什么"
      description="默认保守：没打开的动作 AI 不会做。每一项都可以随时关掉。"
      widthClass="sm:w-[640px]"
    >
      {account && <GrantsBody key={account.id} account={account} loginBusy={loginBusy} onLogin={onLogin} onClose={onClose} />}
    </Drawer>
  )
}

type Patch = Partial<Record<ActionKey, GrantPatch>>
type SaveState = 'idle' | 'saving' | 'saved' | 'error'

function GrantsBody({ account, loginBusy, onLogin, onClose }: { account: Account; loginBusy: boolean; onLogin: (id: number) => void; onClose: () => void }) {
  const qc = useQueryClient()
  const { data: ws } = useWorkspace()
  const { data: wf } = useWorkflow()
  const saveMut = useSaveGrants()
  const confirm = useConfirm()
  const today = useAccountToday(account.id, true)
  const recentQ = useActivities({ account_id: account.id, size: 5 }, true, 5_000)
  const [overlay, setOverlay] = useState<Patch>({})
  const [saveState, setSaveState] = useState<SaveState>('idle')
  const [shot, setShot] = useState<Activity | null>(null)
  // 这次打开抽屉期间、没弹窗就直接打开的那几项：在各自那一行下面提示一句风险
  const [justOn, setJustOn] = useState<ActionKey[]>([])
  const [riskInfo, setRiskInfo] = useState(false)
  // 每天上限连着点加减时，停手 600 毫秒再提交；抽屉关掉时把还没提交的补交上
  const pending = useRef<Patch>({})
  const timer = useRef<number | null>(null)

  const st = accountStatus(account)
  const name = accountName(account)
  const pName = platformName(account.platform)
  const expired = !!ws?.subscription && !ws.subscription.active
  const server: Grants = account.grants ?? {}
  const grantOf = (a: ActionKey): Grant | undefined => (server[a] ? { ...server[a]!, ...overlay[a] } : undefined)
  const effective = Object.fromEntries(ACTION_ORDER.filter((a) => server[a]).map((a) => [a, grantOf(a)!])) as Grants
  const reviewMode = stageOf(wf, 'review')?.mode

  /** 一次提交有了结果，把它对应的临时值拿掉；提交期间又改过的那一项（值已经不一样了）留着，等它自己那次提交 */
  const dropOverlay = (patch: Patch) =>
    setOverlay((o) => {
      const next: Patch = {}
      for (const a of Object.keys(o) as ActionKey[]) {
        const sent = patch[a] as Record<string, unknown> | undefined
        const rest = Object.fromEntries(Object.entries(o[a] ?? {}).filter(([field, value]) => !sent || !(field in sent) || sent[field] !== value))
        if (Object.keys(rest).length) next[a] = rest
      }
      return next
    })

  /** 第一次打开一个动作时的风险提醒，返回要不要接着打开。不用弹窗的那几种情况直接放行（见 risk.ts） */
  const askRisk = async (action: ActionKey): Promise<boolean> => {
    const prompt = riskPromptFor(action, server)
    const daily = grantOf(action)?.daily ?? 0
    if (prompt === 'full') {
      return confirm.ask({
        title: `打开「${ACTION_NAMES[action]}」之前，先看一下风险`,
        confirmText: '我知道了，打开',
        body: <FullRisk accountName={name} grants={server} action={action} daily={daily} once />,
      })
    }
    if (prompt === 'focus') {
      return confirm.ask({
        title: `「${ACTION_NAMES[action]}」风险更高，打开前再确认一下`,
        confirmText: '我知道了，打开',
        body: <FocusRisk action={action} daily={daily} />,
      })
    }
    return true
  }

  const commit = async (patch: Patch, riskAck = false): Promise<boolean> => {
    setSaveState('saving')
    try {
      await saveMut.mutateAsync({ accountId: account.id, grants: patch, riskAck })
      setSaveState('saved')
      return true
    } catch (e) {
      // 服务端认为这是第一次打开：补一次风险确认再提交
      const first = (Object.keys(patch) as ActionKey[]).find((a) => patch[a]?.enabled)
      if (e instanceof ApiError && e.code === 'risk_ack_required' && !riskAck && first) {
        if (await askRisk(first)) return await commit(patch, true)
        setSaveState('idle')
        return false
      }
      setSaveState('error')
      // 套餐到期由全局统一提示并带去套餐页
      if (!(e instanceof ApiError && e.code === 'subscription_required')) toast.error(`没保存上，已经退回原样。${errorText(e)}`)
      return false
    } finally {
      dropOverlay(patch)
    }
  }

  const flushDaily = () => {
    if (timer.current) window.clearTimeout(timer.current)
    timer.current = null
    const patch = pending.current
    pending.current = {}
    return Object.keys(patch).length ? patch : null
  }

  useEffect(
    () => () => {
      const patch = flushDaily()
      if (!patch) return
      void api
        .put(`/accounts/${account.id}/grants`, { grants: patch })
        .catch(() => undefined)
        .finally(() => void qc.invalidateQueries({ queryKey: [...keys.accounts] }))
    },
    // 只在抽屉关掉（或换账号）时执行
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  )

  const toggle = async (action: ActionKey, on: boolean) => {
    const g = server[action]
    if (!g) return
    const first = on && !g.granted_at
    // 没弹窗就放行的（这个账号看过整段说明、这一项风险较低），打开后在这一行下面提示一句
    const quiet = first && riskPromptFor(action, server) === 'inline'
    if (first && !(await askRisk(action))) return
    setOverlay((o) => ({ ...o, [action]: { ...o[action], enabled: on } }))
    const ok = await commit({ [action]: { enabled: on } }, first)
    if (ok && quiet) setJustOn((list) => (list.includes(action) ? list : [...list, action]))
    if (!on) setJustOn((list) => list.filter((a) => a !== action))
    if (ok && action === 'browse' && !on && account.routine?.enabled) toast('浏览关掉了，日常互动也跟着停了')
  }

  const setDaily = (action: ActionKey, daily: number) => {
    setOverlay((o) => ({ ...o, [action]: { ...o[action], daily } }))
    pending.current = { ...pending.current, [action]: { daily } }
    if (timer.current) window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => {
      const patch = flushDaily()
      if (patch) void commit(patch)
    }, 600)
  }

  const setMode = async (action: ActionKey, mode: GrantMode) => {
    if (mode === 'auto') {
      const yes = await confirm.ask({
        title: `「${ACTION_NAMES[action]}」改成检查通过就直接发`,
        confirmText: '改成直接发',
        body: (
          <>
            <p>改了之后，这类文字不再经过你，检查通过就用「{name}」发出去。</p>
            <p className="mt-2">系统仍会拦下违禁词和联系方式，但 AI 偶尔会答非所问，发得太勤也可能被平台限流。有一样不拦：你写在回复引导话里的自家网址，它会跟着每条回复自动发出去，而带网址的评论更容易被删、被限流。新号建议先用「每条先给我看」。随时可以改回来。</p>
          </>
        ),
      })
      if (!yes) return
    }
    setOverlay((o) => ({ ...o, [action]: { ...o[action], mode } }))
    await commit({ [action]: { mode } })
  }

  const setInbox = async (on: boolean) => {
    setOverlay((o) => ({ ...o, reply: { ...o.reply, inbox: on } }))
    if ((await commit({ reply: { inbox: on } })) && on) toast('打开了。要用到网页版，如果网页版没登录，账号会提示你重新登录扫码')
  }

  const anyOn = ACTION_ORDER.some((a) => grantOf(a)?.enabled)
  const closeAll = async () => {
    const yes = await confirm.ask({
      title: '把这个账号的 AI 授权全部关掉',
      confirmText: '全部关掉',
      body: (
        <>
          <p>关掉后，AI 不会再用「{name}」发布、回复和互动，排好的内容到点也不会用它发。</p>
          <p className="mt-2">每一项的上限和方式会留着，之后可以一项一项再打开。</p>
        </>
      ),
    })
    if (!yes) return
    const patch: Patch = Object.fromEntries(ACTION_ORDER.filter((a) => server[a]?.enabled).map((a) => [a, { enabled: false }]))
    if (!Object.keys(patch).length) return
    setOverlay((o) => ({ ...o, ...patch }))
    if (await commit(patch)) toast.success('这个账号的 AI 授权全部关掉了')
  }

  const usedOf = (a: ActionKey): number | undefined => {
    if (a === 'publish') return account.used_today.publish ?? today.used.publish
    if (a === 'reply' || a === 'comment' || a === 'dm') return Math.max(account.used_today[a], today.used[a] ?? 0)
    return today.ready ? today.used[a] ?? 0 : undefined
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl bg-ground p-4">
        <div className="flex min-w-0 flex-1 basis-[14em] items-center gap-3">
          <Avatar name={name} src={account.avatar_url} size={44} />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="min-w-0 truncate text-[16px] font-bold leading-6 text-navy">{name}</span>
              <Pill tone={st.tone}>{st.label}</Pill>
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[13px] leading-5 text-navy-2">
              <PlatformTag code={account.platform} name={pName} />
              <span aria-hidden>·</span>
              <span className="inline-flex items-center gap-1">
                <Monitor className="h-3.5 w-3.5 text-navy-3" aria-hidden />
                {account.runner_name ? `在「${account.runner_name}」上${account.runner_online ? '' : '（离线）'}` : '还没选电脑'}
              </span>
            </div>
          </div>
        </div>
        {(st.needsAction || account.state === 'login_pending') && account.runner_id && (
          <Button size="sm" loading={loginBusy} disabled={!account.runner_online} onClick={() => onLogin(account.id)}>
            {account.state === 'risk_paused' ? riskPlan(account.risk_code).loginLabel : account.state === 'need_login' ? '重新登录' : '去扫码'}
          </Button>
        )}
      </div>

      {st.needsAction && (
        <Callout tone={account.state === 'risk_paused' && riskPlan(account.risk_code).serious ? 'danger' : 'turn'}>
          {sentence(st.guide)}在那之前，下面打开的动作 AI 都做不了。
        </Callout>
      )}
      {account.state === 'paused' && <Callout>{st.guide}</Callout>}
      {expired && (
        <Notice
          kind="warning"
          action={
            <LinkButton to="/plan" size="sm" variant="outline">
              去续费
            </LinkButton>
          }
        >
          套餐到期了，团队停着，这里的设置暂时改不了。续费后可以接着改。
        </Notice>
      )}

      {!account.grants ? (
        <Empty tone="neutral" title={NOT_OPEN_TEXT} desc="按动作授权的功能上线后，这里可以一项一项决定 AI 能用这个账号做什么。" />
      ) : (
        <>
          <section aria-labelledby="grants-title">
            <div className="flex items-center justify-between gap-3">
              <h3 id="grants-title" className="text-[16px] font-bold leading-6 text-navy">
                能做的事
              </h3>
              <SaveHint state={saveState} />
            </div>
            <div className="mt-3 space-y-4">
              {ACTION_GROUPS.map((group) => (
                <div key={group.key} className="card-flat px-4">
                  <div className="border-b border-mist py-3">
                    <div className="text-[14px] font-semibold leading-[22px] text-navy">{group.title}</div>
                    <p className="text-[13px] leading-5 text-navy-3">
                      {group.note}
                      {group.key === 'engage' && (
                        <>
                          开得越多、上限越高，被平台限流的可能越大。
                          <button type="button" className="whitespace-nowrap font-medium text-brand hover:text-brand-deep" onClick={() => setRiskInfo(true)}>
                            看风险说明
                          </button>
                        </>
                      )}
                    </p>
                  </div>
                  <ul className="divide-y divide-mist">
                    {group.actions.map((action) => (
                      <GrantRow
                        key={action}
                        action={action}
                        grant={grantOf(action)}
                        cap={account.grant_caps?.[action]}
                        used={usedOf(action)}
                        platformName={pName}
                        disabled={expired}
                        hint={justOn.includes(action) && grantOf(action)?.enabled ? inlineRiskHint(action, grantOf(action)?.daily ?? 0) : undefined}
                        onToggle={(on) => void toggle(action, on)}
                        onDaily={(n) => setDaily(action, n)}
                        onMode={(m) => void setMode(action, m)}
                        extra={
                          action === 'reply' && grantOf('reply')?.inbox !== undefined ? (
                            <InboxToggle on={!!grantOf('reply')?.inbox} disabled={expired} onChange={(on) => void setInbox(on)} />
                          ) : action === 'publish' && grantOf('publish')?.enabled ? (
                            <p className="text-[13px] leading-5 text-navy-2">
                              发之前要不要你确认，由团队里的「你来拍板」决定
                              {reviewMode ? `，现在是「${reviewMode === 'auto' ? '做好就直接发' : '每条先给你看'}」` : ''}。
                              <Link to="/team?role=reviewer" className="whitespace-nowrap font-medium text-brand hover:text-brand-deep">
                                去团队里改
                              </Link>
                            </p>
                          ) : undefined
                        }
                      />
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </section>

          <div className="border-t border-mist pt-6">
            <RoutineSection account={account} grants={effective} readOnly={expired} />
          </div>

          <section className="border-t border-mist pt-6" aria-labelledby="recent-title">
            <div className="flex items-center justify-between gap-3">
              <h3 id="recent-title" className="flex items-center gap-2 text-[16px] font-bold leading-6 text-navy">
                最近的 AI 操作
                {IS_DEMO && <Pill>演示数据</Pill>}
              </h3>
              <Link to={`/accounts?tab=activity&account=${account.id}`} onClick={onClose} className="shrink-0 text-[13px] font-medium text-brand hover:text-brand-deep">
                看全部
              </Link>
            </div>
            {recentQ.isLoading ? (
              <div className="mt-3 space-y-2" aria-hidden>
                <Skeleton className="h-12 w-full rounded-xl" />
                <Skeleton className="h-12 w-full rounded-xl" />
              </div>
            ) : recentQ.isError ? (
              <p className="mt-2 text-[13px] leading-5 text-navy-2">{errorText(recentQ.error)}</p>
            ) : (recentQ.data?.items.length ?? 0) === 0 ? (
              <p className="mt-2 text-[13px] leading-5 text-navy-2">还没有记录。AI 用这个账号做的每件事都会记在这里。</p>
            ) : (
              <ul className="mt-1 divide-y divide-mist">
                {recentQ.data!.items.map((a) => (
                  <ActivityRow key={a.id} activity={a} onShot={setShot} />
                ))}
              </ul>
            )}
          </section>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-mist pt-5">
            <p className="min-w-0 flex-1 basis-[14em] text-[13px] leading-5 text-navy-3">想让 AI 完全不碰这个账号，可以一次全部关掉。</p>
            <Button variant="outline" size="sm" disabled={!anyOn || expired} onClick={() => void closeAll()}>
              全部关掉
            </Button>
          </div>
        </>
      )}

      {confirm.node}
      <Sheet
        open={riskInfo}
        onOpenChange={setRiskInfo}
        title="让 AI 用账号主动互动，有什么风险"
        footer={
          <div className="flex justify-end">
            <Button onClick={() => setRiskInfo(false)}>知道了</Button>
          </div>
        }
      >
        <div className="text-[14px] leading-[22px] text-navy-2">
          <FullRisk accountName={name} grants={server} />
        </div>
      </Sheet>
      <ShotSheet activity={shot} onClose={() => setShot(null)} />
    </div>
  )
}

function SaveHint({ state }: { state: SaveState }) {
  if (state === 'idle') return <span className="text-[12px] leading-[18px] text-navy-3">改了就生效，不用点保存</span>
  return (
    <span className="inline-flex items-center gap-1.5 text-[12px] leading-[18px] text-navy-2" role="status" aria-live="polite">
      {state === 'saving' && (
        <>
          <Spinner className="h-3.5 w-3.5" label="正在保存" />
          正在保存
        </>
      )}
      {state === 'saved' && (
        <>
          <Check className="h-3.5 w-3.5 text-ok" strokeWidth={3} aria-hidden />
          已保存
        </>
      )}
      {state === 'error' && <span className="text-danger-deep">没保存上，已退回原样</span>}
    </span>
  )
}

function GrantRow({
  action,
  grant,
  cap,
  used,
  platformName: pName,
  disabled,
  hint,
  onToggle,
  onDaily,
  onMode,
  extra,
}: {
  action: ActionKey
  /** 平台不支持这个动作时为空：这一行照样列出来，只是不可用 */
  grant: Grant | undefined
  cap: { max: number; default: number } | undefined
  used: number | undefined
  platformName: string
  disabled: boolean
  /** 刚刚没弹窗就打开的，在这一行下面提示的那句风险 */
  hint?: string
  onToggle: (on: boolean) => void
  onDaily: (n: number) => void
  onMode: (m: GrantMode) => void
  extra?: ReactNode
}) {
  const Icon = ACTION_ICONS[action]
  const unit = ACTION_UNITS[action]
  const on = !!grant?.enabled
  const level = riskLevel(action)
  const high = level === 'high'
  return (
    <li className="py-3.5">
      <div className="flex items-start gap-3">
        <span className={cn('mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl', on ? 'bg-brand-tint text-brand' : 'bg-ground-2 text-navy-3')} aria-hidden>
          <Icon className="h-[18px] w-[18px]" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className={cn('text-[15px] font-semibold leading-6', grant ? 'text-navy' : 'text-navy-3')}>{ACTION_NAMES[action]}</span>
            {grant && level && <Pill>{RISK_LEVEL_NAMES[level]}</Pill>}
            {!grant && <Pill>{pName}不支持</Pill>}
          </div>
          <p className="mt-0.5 text-[13px] leading-5 text-navy-2">
            {grant ? ACTION_DESC[action] : `${pName}上没有这项功能，所以这里打不开。`}
            {grant && high && (action === 'follow' ? '平台对自动关注管得很严。' : '平台对自动评论管得很严。')}
          </p>
          {on && grant?.granted_at && <p className="num mt-0.5 text-[12px] leading-[18px] text-navy-3">{dateOnly(grant.granted_at)} 授权</p>}
        </div>
        {grant && <Switch label={ACTION_NAMES[action]} checked={on} disabled={disabled} onChange={onToggle} />}
      </div>

      {on && grant && (
        <div className="mt-3 space-y-3 rounded-xl bg-ground p-3 sm:ml-12">
          {hint && (
            <p className="text-[13px] leading-5 text-navy" role="status">
              {hint}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <span className="text-[13px] font-medium leading-5 text-navy">每天最多</span>
            <Stepper
              label={`${ACTION_NAMES[action]}每天最多`}
              suffix={unit}
              value={grant.daily}
              min={cap?.default === 0 ? 0 : 1}
              max={cap?.max ?? Math.max(grant.daily, 1)}
              disabled={disabled}
              onChange={onDaily}
            />
            <span className="num text-[13px] leading-5 text-navy-2">
              {cap ? `上限 ${cap.max} ${unit}` : ''}
              {used !== undefined ? `${cap ? ' · ' : ''}今天已用 ${used} ${unit}` : ''}
            </span>
          </div>
          {grant.daily === 0 && <p className="text-[13px] leading-5 text-sun-deep">现在是 0 {unit}，等于不做。往上调才会开始。</p>}
          {TEXT_ACTIONS.includes(action) && grant.mode && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <span className="text-[13px] font-medium leading-5 text-navy">方式</span>
              <Segmented value={grant.mode} onChange={onMode} options={[{ value: 'review', label: GRANT_MODE_NAMES.review }, { value: 'auto', label: GRANT_MODE_NAMES.auto }]} />
              {grant.mode === 'review' && (
                <span className="text-[13px] leading-5 text-navy-2">
                  草稿在
                  <Link to="/leads?tab=drafts" className="font-medium text-brand hover:text-brand-deep">
                    客户 → 等你确认
                  </Link>
                </span>
              )}
            </div>
          )}
          {extra}
        </div>
      )}
    </li>
  )
}

/** 「回复评论」下面的一项：也回复别人在我作品下的新评论。 */
function InboxToggle({ on, disabled, onChange }: { on: boolean; disabled: boolean; onChange: (on: boolean) => void }) {
  return (
    <div className="flex items-start gap-3 border-t border-mist pt-3">
      <div className="min-w-0 flex-1">
        <div className="text-[13px] font-medium leading-5 text-navy">也回复我作品下的新评论</div>
        <p className="mt-0.5 text-[13px] leading-5 text-navy-2">
          每 10 分钟看一次通知里的新评论，AI 以作者的口吻回复，方式跟上面一样。这一项不算进每天最多，两次之间仍隔几分钟；平台一有限制的迹象，账号会自动停下并告诉你。
        </p>
      </div>
      <Switch label="也回复我作品下的新评论" checked={on} disabled={disabled} onChange={onChange} />
    </div>
  )
}

/**
 * 整段风险说明：每个账号第一次打开默认关着的动作时弹一次，之后可以从「主动互动」的标题下面随时点开再看。
 * 只说做得到的：不承诺不被限制。action 是这次要打开的那一项（只是查看时没有）。
 */
function FullRisk({ accountName: name, grants, action, daily, once }: { accountName: string; grants: Grants; action?: ActionKey; daily?: number; once?: boolean }) {
  const ladder = riskLadder(grants)
  return (
    <div className="space-y-3">
      <p>
        打开后，AI 会用「{name}」真的去操作。平台不欢迎自动操作，做得太勤可能被限流，严重时会限制甚至封禁账号。脉客星球能做的是降低风险，没办法保证不被限制。
      </p>
      {ladder.length > 0 && (
        <div>
          <p className="font-medium text-navy">各个动作的风险不一样：</p>
          <ul className="mt-1.5 space-y-2">
            {ladder.map((row) => (
              <li key={row.level} className="flex items-start gap-2.5">
                <Pill className="mt-px shrink-0">{RISK_LEVEL_NAMES[row.level]}</Pill>
                <span className="min-w-0">
                  <span className="font-medium text-navy">{row.names.join('、')}</span>：{RISK_LEVEL_NOTES[row.level]}。
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <p className="font-medium text-navy">脉客星球这样降低风险：</p>
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          <li>
            每个动作每天有上限
            {action && daily !== undefined ? `，${ACTION_NAMES[action]}现在是 ${daily} ${ACTION_UNITS[action]}` : ''}
            ，你可以再调低
          </li>
          <li>两次之间的间隔是随机的，不会一口气连着做</li>
          <li>只在你设的时段里做，新号头 7 天自动减量</li>
          <li>写出来的文字默认每条先给你看，你确认了才发</li>
          <li>一旦发现平台有限制的迹象，这个账号会自动停下来，并且告诉你</li>
        </ul>
      </div>
      {once && (
        <p className="flex items-start gap-2 rounded-xl bg-ground px-3 py-2.5 text-[13px] leading-5 text-navy-2">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-navy-3" aria-hidden />
          <span>这段说明每个账号只弹一次。之后再打开风险较低的动作不再弹窗，只在那一行下面提示；风险更高的动作第一次打开时还会单独提醒。想再看，点「主动互动」下面的「看风险说明」。</span>
        </p>
      )}
    </div>
  )
}

/** 看过整段说明以后，第一次打开风险更高的那几项时的短提醒：只说这一项特别要注意的 */
function FocusRisk({ action, daily }: { action: ActionKey; daily: number }) {
  return (
    <div className="space-y-2.5">
      <p>{FOCUS_RISK[action] ?? '平台不欢迎自动操作，做得太勤可能被限流，严重时会限制账号。'}</p>
      <p>
        现在每天最多 {daily} {ACTION_UNITS[action]}，你可以再调低。
        {TEXT_ACTIONS.includes(action) ? '写出来的每一条默认先给你看，你确认了才发。' : ''}
        一旦发现平台有限制的迹象，这个账号会自动停下来，并且告诉你。
      </p>
    </div>
  )
}
