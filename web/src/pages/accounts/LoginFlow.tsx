/**
 * 在网页里扫码登录（契约第 28.3 节）。接入向导的最后一步和「重新登录」共用这一块。
 * 登录仍然发生在商家电脑的脉客助手里，这里只是把它回传的二维码和进度显示出来；
 * 每 2 秒轮询 GET /accounts/{id}（lib/queries 的 useAccountPolling），这一块从页面上拿掉时轮询就停了。
 *
 * 阶段（login.stage）：opening 正在打开登录页 → qr 二维码出来了 → scanned 扫到了，等手机上确认 → done / failed。
 * 两个面要各扫一次时（契约第 23.2 节），stage 会回到 qr、qr.surface 变成 web。
 * qr 为空时退回原来的说法：到装了脉客助手的电脑上，在弹出的窗口里扫码。
 */
import { useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, ChevronDown, Monitor, RefreshCw, ScanLine, Smartphone, XCircle } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { Avatar, Pill } from '@/components/ui/data'
import { Spinner } from '@/components/ui/feedback'
import { mediaUrl } from '@/lib/api'
import type { ActionKey } from '@/lib/automation'
import { cn } from '@/lib/cn'
import { platformName, translateErrorCode } from '@/lib/labels'
import { keys, useAccountPolling } from '@/lib/queries'
import { studioKeys } from '@/lib/studioQueries'
import type { Account, AccountDetail, LoginQr } from '@/lib/types'

import { Callout, StepDot } from './bits'
import { appName, IS_DEMO, loginPhase, merchantText, runnerLabel } from './shared'

type View = 'opening' | 'qr' | 'qr-local' | 'scanned' | 'done' | 'failed'

/** 默认关着的那几项主动互动；登录成功后的那句话看它们开没开来说 */
const ENGAGE_ACTIONS: ActionKey[] = ['browse', 'like', 'favorite', 'follow', 'comment', 'dm']

function viewOf(acc: AccountDetail | undefined, fresh: boolean): View {
  // 刚点了开始、新任务的数据还没回来时，手上的是上一次登录的结果，不能拿来显示
  if (!acc || !fresh) return 'opening'
  const phase = loginPhase(acc)
  if (phase === 'done') return 'done'
  if (phase === 'failed') return 'failed'
  const stage = acc.login?.stage
  if (stage === 'scanned') return 'scanned'
  if (stage === 'qr') return acc.login?.qr ? 'qr' : 'qr-local'
  // 旧后端没有 stage：任务被脉客助手接走之后就是在等扫码，只是码传不到网页上
  if (!stage && acc.login?.status === 'leased') return 'qr-local'
  return 'opening'
}

/** 每秒走一下的当前时间，倒计时用 */
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    setNow(Date.now())
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [active])
  return now
}

export function LoginFlow({
  accountId,
  jobId,
  starting,
  onRetry,
  onSetup,
  onClose,
}: {
  accountId: number
  /** 这次登录任务的编号。给了的话，轮询回来的数据不是这个任务的就先不显示 */
  jobId?: number | null
  /** 正在发起登录（请求还没回来） */
  starting?: boolean
  onRetry: () => void
  /** 登录成功后的主按钮「设置 AI 能做什么」 */
  onSetup: (accountId: number) => void
  onClose: () => void
}) {
  const detailQ = useAccountPolling(accountId, jobId)
  const qc = useQueryClient()
  const acc = detailQ.data
  const fresh = !starting && (!jobId || acc?.login?.job_id === jobId)
  const view = viewOf(acc, fresh)

  // 轮询拿到最新账号状态时，直接同步到账号列表缓存，卡片和弹窗同一帧更新
  useEffect(() => {
    if (!acc || !fresh) return
    qc.setQueryData<Account[]>(keys.accounts, (list) =>
      list?.map((item) =>
        item.id === acc.id
          ? {
              ...item,
              state: acc.state,
              nickname: acc.nickname,
              avatar_url: acc.avatar_url,
              status_note: acc.status_note,
              risk_code: acc.risk_code,
              profile_url: acc.profile_url,
            }
          : item,
      ),
    )
  }, [acc, fresh, qc])

  // 关掉扫码弹窗时再刷新一次列表，保证卡片不落伍
  useEffect(() => {
    return () => {
      void qc.invalidateQueries({ queryKey: [...keys.accounts] })
    }
  }, [qc])

  // 登录有了结果，列表里的状态跟着刷新；登上了的话，启动清单和团队里「缺账号」的提示也要跟着变
  useEffect(() => {
    if (view !== 'done' && view !== 'failed') return
    void qc.invalidateQueries({ queryKey: [...keys.accounts] })
    if (view === 'done') {
      void qc.invalidateQueries({ queryKey: [...studioKeys.checklist] })
      void qc.invalidateQueries({ queryKey: [...studioKeys.team] })
      void qc.invalidateQueries({ queryKey: [...keys.workspace] })
    }
  }, [view, qc])

  const where = runnerLabel(acc)
  const app = appName(acc?.platform)
  const platform = acc ? platformName(acc.platform) : '平台'
  const second = acc?.login?.qr?.surface === 'web'
  // 脉客助手回传的那句提示。码传不到网页上时它说的是那台电脑上该怎么操作，比通用说法具体，直接替换掉通用说法；
  // 其他阶段（比如扫码后平台要求再验证一次）单独显示在下面。
  const hint = fresh && acc?.login?.hint ? merchantText(acc.login.hint) : ''

  if (view === 'done') {
    if (!acc) return null
    const name = acc.nickname || acc.label || `${platform}账号`
    return (
      <div role="status" aria-live="polite">
        <div className="flex flex-col items-center rounded-xl bg-ok-wash px-4 py-6 text-center">
          <Avatar name={name} src={acc.avatar_url} size={56} />
          <p className="sky-display mt-3 text-[22px] leading-8 text-navy">{name} 登录好了</p>
          <p className="mt-1 flex items-center gap-1.5 text-[13px] leading-5 text-ok-deep">
            <CheckCircle2 className="h-4 w-4 text-ok" aria-hidden />
            {platform}账号 · 登录状态只存在{where}上
          </p>
        </div>
        <p className="mt-4 text-[14px] leading-[22px] text-navy-2">
          {ENGAGE_ACTIONS.some((a) => acc.grants?.[a]?.enabled)
            ? '授权设置没有变：之前打开的那些动作，AI 会接着按原来的上限做。日常互动如果因为掉线停了，要你手动再开一次。'
            : '现在 AI 只会用它发你确认过的内容、起草评论区的回复。浏览、点赞、收藏这些默认都关着，要不要打开由你定。'}
        </p>
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <Button variant="outline" size="lg" onClick={onClose}>
            先这样
          </Button>
          <Button size="lg" onClick={() => onSetup(acc.id)}>
            设置 AI 能做什么
          </Button>
        </div>
      </div>
    )
  }

  if (view === 'failed') {
    const timedOut = acc?.login?.status === 'expired' || acc?.login?.error_code === 'timeout'
    const reason = merchantText(acc?.login?.error || translateErrorCode(acc?.login?.error_code, acc?.status_note || '登录超时或被取消了。'))
    return (
      <div>
        <div className="flex items-start gap-3.5" role="alert">
          <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-danger-tint text-danger" aria-hidden>
            <XCircle className="h-6 w-6" />
          </span>
          <div className="min-w-0 pt-0.5">
            <p className="text-[16px] font-bold leading-6 text-navy">{timedOut ? '等得太久，这次登录超时了' : '这次没登上'}</p>
            <p className="mt-1 text-[14px] leading-[22px] text-navy-2">{reason}</p>
          </div>
        </div>
        <Callout className="mt-4">确认{where}开着、脉客助手在线，再试一次会出一张新的二维码。</Callout>
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <Button variant="outline" size="lg" onClick={onClose}>
            先不登了
          </Button>
          <Button size="lg" loading={starting} icon={<RefreshCw className="h-4 w-4" />} onClick={onRetry}>
            再试一次
          </Button>
        </div>
      </div>
    )
  }

  const head: Record<Exclude<View, 'done' | 'failed'>, { title: string; desc: string }> = {
    opening: { title: `正在让${where}打开${platform}的登录页`, desc: '一般几秒钟，二维码会直接显示在这里。' },
    qr: second
      ? { title: '再扫一次，这次是浏览用的', desc: '刚才登上的是发内容用的后台。浏览、评论、回复走的是另一个入口，要单独登一次。' }
      : { title: `用${app} 扫一扫`, desc: '扫完别关这个页面，这里会自己往下走。' },
    'qr-local': { title: '请到装了脉客助手的电脑上，在弹出的窗口里扫码', desc: hint || `这次没能把二维码传到网页上。${where}的屏幕上已经弹出了登录窗口，用${app} 扫那里的码。` },
    scanned: { title: '扫到了，在手机上点确认', desc: `${app} 里会弹出一个确认登录的页面，点一下「确认」。` },
  }
  const h = head[view]
  const steps: { label: string; state: 'done' | 'running' | 'todo' }[] = [
    { label: `脉客助手在${where}上打开登录页`, state: view === 'opening' ? 'running' : 'done' },
    { label: second ? `用${app} 再扫一次（浏览用）` : `用${app} 扫码`, state: view === 'opening' ? 'todo' : view === 'scanned' ? 'done' : 'running' },
    { label: '在手机上点确认', state: view === 'scanned' ? 'running' : 'todo' },
    { label: '登录好了', state: 'todo' },
  ]

  return (
    <div>
      {/* 只有脉客助手正在打开登录页的这几秒用流光；二维码出来之后是等你扫，不再转 */}
      <div className={cn('tech-panel relative px-4 pb-5 text-center', IS_DEMO ? 'pt-9' : 'pt-5', view === 'opening' && 'tech-beam is-live')} role="status" aria-live="polite">
        {IS_DEMO && <Pill className="absolute right-3 top-3">演示</Pill>}
        {second && view === 'qr' && <p className="mb-1 text-[13px] font-semibold leading-5 text-sun-deep">第 2 次扫码</p>}
        <p className="mx-auto max-w-[22em] text-[16px] font-bold leading-6 text-navy [text-wrap:balance]">{h.title}</p>
        <p className="mx-auto mt-1 max-w-[28em] text-[13px] leading-5 text-navy-2">{h.desc}</p>

        <div className="mt-4 flex justify-center">
          {view === 'qr' && acc?.login?.qr ? (
            <QrBox qr={acc.login.qr} app={app} />
          ) : (
            <StageBox>
              {view === 'opening' && <Spinner className="h-7 w-7 text-brand" label="正在打开登录页" />}
              {view === 'qr-local' && <Monitor className="h-10 w-10 text-navy-3" aria-hidden />}
              {view === 'scanned' && (
                <>
                  <span className="flex h-14 w-14 items-center justify-center rounded-full bg-sun-tint text-sun-deep" aria-hidden>
                    <Smartphone className="h-7 w-7" />
                  </span>
                  <span className="text-[13px] font-semibold leading-5 text-sun-deep">等你在手机上确认</span>
                </>
              )}
            </StageBox>
          )}
        </div>

        {IS_DEMO && view === 'qr' && <p className="mx-auto mt-3 max-w-[26em] text-[12px] leading-[18px] text-navy-3">演示用的示意码，扫不出东西。几秒后会自动当作你已经扫码。</p>}
      </div>

      {hint && view !== 'qr-local' && <Callout className="mt-4">{hint}</Callout>}

      <ol className="mt-4 space-y-2.5 rounded-xl bg-ground p-4">
        {steps.map((s) => (
          <li key={s.label} className="flex items-center gap-2.5 text-[14px] leading-[22px]">
            <StepDot state={s.state} />
            <span className={s.state === 'running' ? 'font-semibold text-navy' : s.state === 'done' ? 'text-navy' : 'text-navy-3'}>
              {s.label}
              {s.state === 'running' && <span className="sr-only">，进行中</span>}
              {s.state === 'done' && <span className="sr-only">，已完成</span>}
            </span>
          </li>
        ))}
      </ol>

      {(view === 'qr' || view === 'opening') && (
        <details className="group mt-3 rounded-xl px-1">
          <summary className="flex cursor-pointer list-none items-center gap-1 py-1.5 text-[13px] font-medium text-navy-2 hover:text-brand [&::-webkit-details-marker]:hidden">
            <ChevronDown className="h-4 w-4 transition-transform group-open:rotate-180" aria-hidden />
            扫不了？在那台电脑上登录
          </summary>
          <p className="pb-1 pl-5 text-[13px] leading-5 text-navy-2">
            脉客助手已经在{where}上打开了{platform}的登录窗口。直接在那个窗口里扫码，或者用手机号和验证码登录都行，登上之后这里会自动更新。
          </p>
        </details>
      )}

      <div className="mt-4 flex justify-end">
        <Button variant="outline" onClick={onClose}>
          先关掉，登录好了会自动更新
        </Button>
      </div>
    </div>
  )
}

const BOX = 'flex h-[216px] w-[216px] flex-col items-center justify-center gap-3 rounded-2xl'

function StageBox({ children }: { children: ReactNode }) {
  return <div className={cn(BOX, 'bg-ground')}>{children}</div>
}

/** 二维码和它的有效期。过了 expires_at 还没换上新图时盖一层「正在换新的」；图换了，这一层自然就没了。 */
function QrBox({ qr, app }: { qr: LoginQr; app: string }) {
  const now = useNow(true)
  const left = Math.ceil((Date.parse(qr.expires_at) - now) / 1000)
  const expired = Number.isFinite(left) && left <= 0
  return (
    <div>
      <div className={cn(BOX, 'relative overflow-hidden bg-white ring-1 ring-inset ring-mist')}>
        <img src={mediaUrl(qr.image)} alt={`${app} 登录二维码${IS_DEMO ? '（演示）' : ''}`} width={200} height={200} className="h-[200px] w-[200px]" />
        {expired && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-white/90 px-4 text-center">
            <Spinner className="h-6 w-6 text-brand" label="正在换新的二维码" />
            <span className="text-[14px] font-semibold leading-[22px] text-navy">二维码过期了，正在换新的</span>
          </div>
        )}
      </div>
      <p className="mt-3 flex items-center justify-center gap-1.5 text-[13px] leading-5 text-navy-2">
        <ScanLine className="h-4 w-4 text-navy-3" aria-hidden />
        {expired || !Number.isFinite(left) ? (
          <span>不用刷新页面，新码马上出来</span>
        ) : (
          <span>
            这张码 <span className="sky-num text-navy">{left}</span> 秒后过期，会自动换新
          </span>
        )}
      </p>
    </div>
  )
}
