/**
 * 实时查看（契约第 30.3 节）：这个账号现在在干什么。
 * 动作记录（脉客助手报上来的）、最近一张页面画面、把浏览器窗口打开到那台电脑屏幕上、关掉这个浏览器的声音。
 * 面板开着时每 2 秒问一次 `GET /accounts/{id}/live?watch=1`；带了 watch，脉客助手才会接着传画面，关掉面板 20 秒后自动停。
 */
import { useQueryClient } from '@tanstack/react-query'
import { Monitor, MonitorPlay, Radio, VolumeX } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { Switch } from '@/components/ui/controls'
import { toast } from '@/components/ui/feedback'
import { Drawer } from '@/components/ui/overlay'
import { api, liveFrameUrl } from '@/lib/api'
import { cn } from '@/lib/cn'
import { friendlyLiveText } from '@/lib/labels'
import { keys, useRunners } from '@/lib/queries'
import type { Account, AccountJob, AccountLive, LiveEvent } from '@/lib/types'

import { accountName, IS_DEMO, runnerLabel } from './shared'

const POLL_MS = 2_000
const KEEP_EVENTS = 300
/** 脉客助手从这个版本起才会报动作、传画面、听「显示窗口」的开关 */
const LIVE_SINCE = '0.3.0'

/** 版本号比大小：按点分开一段一段比数字；读不出版本号时不算旧 */
export function versionLt(local: string | null | undefined, required: string): boolean {
  if (!local) return false
  const parts = (v: string) => v.split('.').map((x) => parseInt(x, 10) || 0)
  const a = parts(local)
  const b = parts(required)
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const d = (a[i] ?? 0) - (b[i] ?? 0)
    if (d !== 0) return d < 0
  }
  return false
}

/** 任务叫什么：和脉客助手报上来的说法一致 */
const JOB_NAMES: Record<string, string> = {
  login: '扫码登录',
  check_session: '检查登录状态',
  search: '搜索关键词',
  user_posts: '进主页看作品',
  fetch_comments: '读评论',
  reply_comment: '回复评论',
  comment: '发评论',
  send_dm: '发私信',
  sync_inbox: '同步消息',
  publish: '发布作品',
  browse: '浏览',
  like: '点赞',
  favorite: '收藏',
  follow: '关注',
}

export function jobName(job: AccountJob | null | undefined): string {
  if (!job) return ''
  return JOB_NAMES[job.kind] ?? '干活'
}

function clock(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const two = (n: number) => String(n).padStart(2, '0')
  return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`
}

interface LiveState {
  data: AccountLive | null
  events: LiveEvent[]
  /** 连续问不到 */
  broken: boolean
}

const EMPTY: LiveState = { data: null, events: [], broken: false }

/** 面板开着时轮询；每次只要上次之后的新记录，攒在一起显示 */
function useLive(accountId: number | null): LiveState {
  const [state, setState] = useState<LiveState>(EMPTY)
  useEffect(() => {
    if (accountId === null) return
    let stopped = false
    let after = 0
    let timer: number | undefined
    setState(EMPTY)
    const tick = async () => {
      try {
        const res = await api.get<AccountLive>(`/accounts/${accountId}/live`, { after, watch: 1 })
        if (stopped) return
        after = res.last_id
        setState((prev) => ({ data: res, broken: false, events: res.events.length ? [...prev.events, ...res.events].slice(-KEEP_EVENTS) : prev.events }))
      } catch {
        if (!stopped) setState((prev) => ({ ...prev, broken: true }))
      }
      if (!stopped) timer = window.setTimeout(tick, POLL_MS)
    }
    void tick()
    return () => {
      stopped = true
      window.clearTimeout(timer)
    }
  }, [accountId])
  return state
}

export function LivePanel({ account, onClose }: { account: Account | null; onClose: () => void }) {
  const { data, events, broken } = useLive(account?.id ?? null)
  const [showBusy, setShowBusy] = useState(false)
  const [showLocal, setShowLocal] = useState<boolean | null>(null)
  const [muteBusy, setMuteBusy] = useState(false)
  const [muteLocal, setMuteLocal] = useState<boolean | null>(null)
  const switchId = useId()
  const muteId = useId()
  const logRef = useRef<HTMLOListElement>(null)
  const stick = useRef(true)

  // 换了账号，开关跟着重新取
  useEffect(() => {
    setShowLocal(null)
    setMuteLocal(null)
  }, [account?.id])

  // 有新记录时滚到最下面；人往上翻着看的时候不抢
  useEffect(() => {
    const el = logRef.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [events.length])

  const name = accountName(account)
  const where = account ? runnerLabel(account) : ''
  const online = data ? data.runner_online : !!account?.runner_online
  const job = data ? data.job : account?.current_job ?? null
  const show = showLocal ?? data?.show_window ?? !!account?.show_window
  const muted = muteLocal ?? data?.mute_audio ?? !!account?.mute_audio
  const frame = data?.frame ?? null

  // 那台电脑上的脉客助手太旧时，这里什么都不会有：直接说清楚，免得人干等
  const runners = useRunners()
  const runner = account ? runners.data?.find((r) => r.id === account.runner_id) : undefined
  const outdated = versionLt(runner?.version, LIVE_SINCE)

  // 面板上换了任务，卡片上的「正在…」也跟着换，免得两边说的不一样
  const qc = useQueryClient()
  const liveJobId = data ? data.job?.id ?? 0 : null
  useEffect(() => {
    if (liveJobId !== null) void qc.invalidateQueries({ queryKey: [...keys.accounts] })
  }, [liveJobId, qc])

  const toggleShow = async (next: boolean) => {
    if (!account) return
    setShowBusy(true)
    setShowLocal(next)
    try {
      await api.post(`/accounts/${account.id}/window`, { show: next })
      toast.success(next ? `浏览器会在${where || '那台电脑'}上打开，几秒内就能看` : '窗口会收回去，几秒内生效')
    } catch {
      setShowLocal(!next)
      toast.error('没改成，稍后再试一次')
    } finally {
      setShowBusy(false)
    }
  }

  const toggleMute = async (next: boolean) => {
    if (!account) return
    setMuteBusy(true)
    setMuteLocal(next)
    try {
      await api.post(`/accounts/${account.id}/window`, { mute: next })
      toast.success(next ? '这个浏览器不再出声，几秒内生效' : '这个浏览器会恢复声音，几秒内生效')
    } catch {
      setMuteLocal(!next)
      toast.error('没改成，稍后再试一次')
    } finally {
      setMuteBusy(false)
    }
  }

  return (
    <Drawer
      open={account !== null}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title={`「${name}」现在在干什么`}
      description={`动作由${where || '那台电脑'}上的脉客助手报上来，每 2 秒更新一次。`}
      widthClass="sm:w-[560px]"
    >
      {account && (
        <div className="space-y-5">
          {IS_DEMO && (
            <p className="rounded-xl bg-ground px-4 py-3 text-[13px] leading-5 text-navy-2">
              这里是演示数据：下面的动作是为演示写的示例，没有真的在任何平台账号上操作，也没有真实的页面画面。
            </p>
          )}

          {outdated && (
            <div className="rounded-xl bg-sun-wash px-4 py-3 text-[13px] leading-5 text-navy" role="status">
              <p className="font-semibold text-sun-deep">{where || '那台电脑'}上的脉客助手要更新</p>
              <p className="mt-0.5">
                现在装的是 v{runner?.version}，还不会把动作和页面画面报上来，下面的「显示浏览器窗口」也不起作用。到
                <Link to="/accounts?tab=runners" className="mx-0.5 font-semibold text-brand-deep underline-offset-2 hover:underline" onClick={onClose}>
                  「脉客助手」
                </Link>
                里下载新版，在那台电脑上再运行一次「安装」就行：不用重新配对，账号的登录也都还在。
              </p>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl bg-ground p-4">
            <span
              className={cn('flex h-9 w-9 shrink-0 items-center justify-center rounded-xl', job ? 'bg-brand-tint text-brand' : 'bg-white text-navy-3')}
              aria-hidden
            >
              <Radio className={cn('h-[18px] w-[18px]', job && 'animate-pulse')} />
            </span>
            <div className="min-w-0 flex-1">
              <div className="text-[15px] font-semibold leading-6 text-navy" aria-live="polite">
                {!online ? '脉客助手离线' : job ? `正在${jobName(job)}` : '现在闲着'}
              </div>
              <p className="text-[13px] leading-5 text-navy-2">
                {!online
                  ? `打开${where || '那台电脑'}上的脉客助手，这里才会有新的动作。`
                  : job
                    ? `从 ${clock(job.since) || '刚才'} 开始`
                    : '有任务时这里会马上显示。轮到它干活的时间由授权设置和活跃时段决定。'}
              </p>
            </div>
          </div>

          <section aria-label="页面画面">
            <div className="flex items-baseline justify-between gap-3">
              <h3 className="text-[14px] font-bold leading-6 text-navy">页面画面</h3>
              {frame && <span className="num text-[12px] leading-[18px] text-navy-3">{clock(frame.at)} 的画面</span>}
            </div>
            {frame ? (
              <div className="mt-2 overflow-hidden rounded-xl bg-ground ring-1 ring-inset ring-mist">
                <img src={liveFrameUrl(account.id, frame.at)} alt={`「${name}」的浏览器页面，${clock(frame.at)}`} className="block w-full" />
                {!frame.fresh && <p className="px-3.5 py-2 text-[12px] leading-[18px] text-navy-3">这是最后一张画面。账号在干活时才会有新的。</p>}
              </div>
            ) : (
              <p className="mt-2 rounded-xl bg-ground px-4 py-3 text-[13px] leading-5 text-navy-2">
                {IS_DEMO
                  ? '演示环境没有真实的浏览器，所以没有画面。'
                  : '想看真实页面，打开下面的开关，浏览器会出现在那台电脑上。账号干活、这个面板又开着时，这里每隔几秒还会换一张画面。扫码登录时不传画面。'}
              </p>
            )}
          </section>

          <div className="flex items-center gap-4 rounded-xl bg-ground p-4">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white text-navy-3" aria-hidden>
              <MonitorPlay className="h-[18px] w-[18px]" />
            </span>
            <div className="min-w-0 flex-1">
              <label htmlFor={switchId} className="text-[14px] font-semibold leading-[22px] text-navy">
                在那台电脑上显示浏览器窗口
              </label>
              <p className="text-[13px] leading-5 text-navy-2">
                {show
                  ? `开着：${where || '那台电脑'}会打开这个账号的浏览器，没有任务时也能看。别在窗口里动鼠标键盘，会打断正在做的事。`
                  : '关着：浏览器在屏幕外面跑，不挡你用电脑。打开就能看页面。'}
              </p>
            </div>
            <Switch id={switchId} checked={show} disabled={showBusy} onChange={(v) => void toggleShow(v)} label="在那台电脑上显示浏览器窗口" />
          </div>

          <div className="flex items-center gap-4 rounded-xl bg-ground p-4">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white text-navy-3" aria-hidden>
              <VolumeX className="h-[18px] w-[18px]" />
            </span>
            <div className="min-w-0 flex-1">
              <label htmlFor={muteId} className="text-[14px] font-semibold leading-[22px] text-navy">
                关闭声音
              </label>
              <p className="text-[13px] leading-5 text-navy-2">
                {muted
                  ? '开着：这个浏览器不播放声音。正在干活时，要等这一轮做完才完全生效。'
                  : '关着：视频和提示音会从那台电脑放出来。'}
              </p>
            </div>
            <Switch id={muteId} checked={muted} disabled={muteBusy} onChange={(v) => void toggleMute(v)} label="关闭声音" />
          </div>

          <section aria-label="动作记录">
            <div className="flex items-baseline justify-between gap-3">
              <h3 className="text-[14px] font-bold leading-6 text-navy">动作记录</h3>
              <span className="text-[12px] leading-[18px] text-navy-3">{broken ? '暂时连不上，正在重试' : '最新的在最下面，保留 3 天'}</span>
            </div>
            {events.length === 0 ? (
              <p className="mt-2 flex items-center gap-2 rounded-xl bg-ground px-4 py-3 text-[13px] leading-5 text-navy-2">
                <Monitor className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />
                {data ? '还没有记录。这个账号开始干活以后，每一步都会记在这里。' : '正在取记录'}
              </p>
            ) : (
              <ol
                ref={logRef}
                onScroll={(e) => {
                  const el = e.currentTarget
                  stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
                }}
                className="mt-2 max-h-[46dvh] space-y-1 overflow-y-auto rounded-xl bg-ground p-3"
                aria-live="polite"
              >
                {events.map((ev) => (
                  <li key={ev.id} className="flex gap-3 text-[13px] leading-5">
                    <time className="num w-[58px] shrink-0 text-navy-3" dateTime={ev.at}>
                      {clock(ev.at)}
                    </time>
                    <span
                      className={cn(
                        'min-w-0 flex-1 break-words',
                        ev.level === 'error' ? 'text-danger-deep' : ev.level === 'warn' ? 'text-sun-deep' : 'text-navy',
                        /^(开始|完成|没有成功|结果不确定)/.test(ev.text) && 'font-semibold',
                      )}
                    >
                      {friendlyLiveText(ev.text)}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
      )}
    </Drawer>
  )
}
