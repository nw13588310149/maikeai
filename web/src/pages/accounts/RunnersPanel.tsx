/**
 * 「脉客助手」页签：这家店配对过的电脑（在线状态、版本、改名、移除），下面是安装说明，旁边写它会做什么、不会做什么。
 * 接口：GET /runners、PUT /runners/{id}、DELETE /runners/{id}、POST /runners/pair-codes、GET /runners/download。
 * `addOpen` 表示正在配对一台新电脑：安装说明里显示配对码，并加快轮询等它连上。
 */
import { Monitor, Pencil, Play, PowerOff, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Pill } from '@/components/ui/data'
import { ErrorState, Skeleton, toast } from '@/components/ui/feedback'
import { Field, Input } from '@/components/ui/form'
import { ConfirmDialog, Sheet } from '@/components/ui/overlay'
import { api } from '@/lib/api'
import { dateTime, relative } from '@/lib/format'
import { keys, useMutateAction, usePlatforms, useRunnerDownload, useRunners } from '@/lib/queries'
import type { Runner } from '@/lib/types'

import { Callout, CardHead } from './bits'
import { ConnectIntro } from './ConnectIntro'
import { versionLt } from './LivePanel'
import { RunnerFacts, RunnerInstall } from './RunnerInstall'
import { requestRunnerAction } from './shared'

export function RunnersPanel({
  addOpen,
  onAddOpenChange,
  onConnect,
}: {
  addOpen: boolean
  onAddOpenChange: (v: boolean) => void
  /** 一台电脑都没有时，空状态里点一个平台就打开接入向导；不传就直接在这里显示安装说明。 */
  onConnect?: (platform?: string) => void
}) {
  const runnersQ = useRunners(addOpen)
  const { data: platforms } = usePlatforms()
  const { data: download } = useRunnerDownload()
  const latest = download?.version || ''
  const runners = runnersQ.data ?? []
  const baselineIdsRef = useRef<Set<number> | null>(null)

  const [renameTarget, setRenameTarget] = useState<Runner | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const [removeTarget, setRemoveTarget] = useState<Runner | null>(null)
  const [controlId, setControlId] = useState<number | null>(null)
  const [controlAction, setControlAction] = useState<'start' | 'stop' | null>(null)

  // 开始配对时记下已有的电脑，之后出现的新电脑上线就算配对成功
  useEffect(() => {
    if (!addOpen) {
      baselineIdsRef.current = null
      return
    }
    if (baselineIdsRef.current === null && runnersQ.data) {
      baselineIdsRef.current = new Set(runnersQ.data.map((r) => r.id))
    }
  }, [addOpen, runnersQ.data])

  useEffect(() => {
    const baseline = baselineIdsRef.current
    if (!addOpen || !baseline) return
    const fresh = runners.find((r) => !baseline.has(r.id) && r.online)
    if (fresh) {
      toast.success(`「${fresh.name}」上的脉客助手连上了`)
      onAddOpenChange(false)
    }
  }, [addOpen, runners, onAddOpenChange])

  const renameMut = useMutateAction<Runner, { id: number; name: string }>(
    ({ id, name }) => api.put<Runner>(`/runners/${id}`, { name }),
    { invalidate: [keys.runners, keys.accounts], success: '名字改好了' },
  )

  const removeMut = useMutateAction<unknown, number>(
    (id) => api.del(`/runners/${id}`),
    { invalidate: [keys.runners, keys.accounts, keys.overview, keys.workspace], success: '已移除这台电脑' },
  )

  const startRename = (r: Runner) => {
    setRenameTarget(r)
    setRenameValue(r.name)
  }

  const submitRename = async () => {
    const name = renameValue.trim()
    if (!renameTarget || !name || renameMut.isPending) return
    try {
      await renameMut.mutateAsync({ id: renameTarget.id, name })
      setRenameTarget(null)
    } catch {
      /* 错误已经在 useMutateAction 里提示过 */
    }
  }

  const controlRunner = async (runner: Runner, action: 'start' | 'stop') => {
    if (controlId !== null) return
    setControlId(runner.id)
    setControlAction(action)
    // 通过本机 maike:// 协议唤起已安装的助手；网页本身不能直接杀进程，只能请求本机协议入口
    requestRunnerAction(action)
    toast(
      action === 'start'
        ? `正在请求打开「${runner.name}」上的脉客助手…`
        : `正在请求关闭「${runner.name}」上的脉客助手…`,
    )
    const onlineWanted = action === 'start'
    let reached = false
    try {
      for (let round = 0; round < 12; round += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 1_500))
        const fresh = await runnersQ.refetch()
        if (fresh.data?.some((item) => item.id === runner.id && item.online === onlineWanted)) {
          reached = true
          break
        }
      }
      if (reached) {
        toast.success(action === 'start' ? `「${runner.name}」上的脉客助手已经上线` : `「${runner.name}」上的脉客助手已经关闭`)
      } else {
        toast.error(
          action === 'start'
            ? `还没有检测到「${runner.name}」上线。请确认这台电脑已安装脉客助手，并允许浏览器打开 maike:// 链接`
            : `还没有确认「${runner.name}」已经关闭。可到那台电脑上的脉客助手状态窗口里手动退出，再刷新本页`,
        )
      }
    } finally {
      setControlId(null)
      setControlAction(null)
    }
  }

  const allOffline = runners.length > 0 && !runners.some((r) => r.online)
  const startable = runners.find((r) => !r.online && (!r.os || /windows/i.test(r.os)))

  return (
    <div>
      {runnersQ.isLoading ? (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start" aria-busy="true" aria-label="正在加载电脑列表">
          <div className="card space-y-4 p-5 lg:p-6" aria-hidden>
            <Skeleton className="h-4 w-36" />
            <div className="flex items-center gap-3">
              <Skeleton className="h-10 w-10 rounded-xl" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-4 w-32" />
                <Skeleton className="h-3.5 w-48" />
              </div>
            </div>
          </div>
          <div className="card hidden space-y-3 p-6 lg:block" aria-hidden>
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-3.5 w-full" />
            <Skeleton className="h-3.5 w-4/5" />
          </div>
        </div>
      ) : runnersQ.isError ? (
        <ErrorState error={runnersQ.error} onRetry={() => runnersQ.refetch()} />
      ) : runners.length === 0 && !addOpen && onConnect ? (
        <ConnectIntro platforms={platforms ?? []} runnerOnline={false} onStart={onConnect} />
      ) : (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start">
          <div className="min-w-0 space-y-5">
            {runners.length > 0 && (
              <section className="card p-5 lg:p-6" aria-labelledby="runners-list">
                <CardHead
                  title={<span id="runners-list">装了脉客助手的电脑</span>}
                  extra={<span className="sky-num text-[14px] font-medium text-navy-3">{runners.length}</span>}
                />

                {allOffline && (
                  <Callout
                    tone="turn"
                    className="mt-4"
                    icon={<Monitor className="h-4 w-4" />}
                    title="所有电脑上的脉客助手都离线了"
                    action={startable ? <Button size="sm" loading={controlId === startable.id && controlAction === 'start'} onClick={() => void controlRunner(startable, 'start')} icon={<Play className="h-3.5 w-3.5" />}>
                      一键上线
                    </Button> : undefined}
                  >
                    到发布时间时内容发不出去，回复也发不出去。可以先尝试让已安装的 Windows 助手重新上线。
                  </Callout>
                )}

                <ul className="mt-1 divide-y divide-mist">
                  {runners.map((r) => (
                    <li key={r.id} className="flex flex-wrap items-center gap-x-6 gap-y-3 py-4 last:pb-0">
                      <div className="flex min-w-0 flex-1 basis-[15em] items-center gap-3">
                        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-tint text-brand" aria-hidden>
                          <Monitor className="h-5 w-5" />
                        </span>
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                            <span className="min-w-0 truncate text-[15px] font-semibold leading-6 text-navy">{r.name}</span>
                            <Pill tone={r.online ? 'positive' : 'neutral'}>{r.online ? '在线' : '离线'}</Pill>
                            {!!latest && versionLt(r.version, latest) && <Pill tone="warning">有新版</Pill>}
                          </div>
                          <div className="num mt-0.5 break-all text-[13px] leading-5 text-navy-3">
                            {[r.os || 'Windows', r.version ? `v${r.version}` : '', r.hostname].filter(Boolean).join(' · ')}
                          </div>
                          {!!latest && versionLt(r.version, latest) && (
                            <p className="mt-1 text-[13px] leading-5 text-navy-2">
                              新版是 v{latest}。在下面下载，到这台电脑上再运行一次「安装」就行：不用重新配对，账号的登录也都还在。
                            </p>
                          )}
                        </div>
                      </div>

                      <dl className="flex shrink-0 gap-6">
                        <div>
                          <dt className="text-[13px] leading-5 text-navy-3">最后在线</dt>
                          <dd className="num mt-0.5 text-[14px] font-medium leading-[22px] text-navy" title={dateTime(r.last_seen_at)}>
                            {relative(r.last_seen_at)}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-[13px] leading-5 text-navy-3">挂着的账号</dt>
                          <dd className="num mt-0.5 text-[14px] font-medium leading-[22px] text-navy">{r.accounts} 个</dd>
                        </div>
                      </dl>

                      <div className="-mr-1 ml-auto flex shrink-0 items-center gap-1">
                        {!r.online && (!r.os || /windows/i.test(r.os)) && (
                          <Button size="sm" variant="secondary" loading={controlId === r.id && controlAction === 'start'} icon={<Play className="h-3.5 w-3.5" />} onClick={() => void controlRunner(r, 'start')}>
                            一键上线
                          </Button>
                        )}
                        {r.online && (!r.os || /windows/i.test(r.os)) && (
                          <Button size="sm" variant="secondary" loading={controlId === r.id && controlAction === 'stop'} icon={<PowerOff className="h-3.5 w-3.5" />} onClick={() => void controlRunner(r, 'stop')}>
                            关闭助手
                          </Button>
                        )}
                        <Button size="sm" variant="ghost" icon={<Pencil className="h-3.5 w-3.5" />} onClick={() => startRename(r)}>
                          改名
                        </Button>
                        <Button size="sm" variant="ghost" icon={<Trash2 className="h-3.5 w-3.5" />} onClick={() => setRemoveTarget(r)}>
                          移除
                        </Button>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            )}

            <section className="card p-5 lg:p-6" aria-labelledby="runners-install">
              <CardHead title={<span id="runners-install">{runners.length > 0 ? '在另一台电脑上装脉客助手' : '在这台电脑上装脉客助手'}</span>} />
              <p className="mb-5 mt-1 max-w-[40em] text-[13px] leading-5 text-navy-2">
                在要用来发内容的那台 Windows 或 Mac 上打开这个页面，照下面四步做。Mac 请按芯片下载对应的那一份。
              </p>
              <RunnerInstall
                active={addOpen}
                facts={false}
                onStart={() => onAddOpenChange(true)}
                waitingText="连上之后它会出现在电脑列表里，不用刷新。"
              />
            </section>
          </div>

          <aside className="card p-5 lg:p-6" aria-labelledby="runners-facts">
            <h2 id="runners-facts" className="text-[16px] font-bold leading-6 text-navy">
              脉客助手是什么
            </h2>
            <p className="mt-1 text-[13px] leading-5 text-navy-2">装在你电脑上的一个小程序。内容由它在你的电脑上、用你登录好的账号发出去。</p>
            <RunnerFacts className="mt-4" />
            <p className="mt-4 border-t border-mist pt-4 text-[13px] leading-5 text-navy-2">
              电脑关机或脉客助手没开时，到点的内容发不出去，会留在排期里，等它重新在线后再发。
            </p>
          </aside>
        </div>
      )}

      <Sheet
        open={renameTarget !== null}
        onOpenChange={(open) => {
          if (!open && !renameMut.isPending) setRenameTarget(null)
        }}
        title="给这台电脑改个名字"
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="outline" disabled={renameMut.isPending} onClick={() => setRenameTarget(null)}>
              取消
            </Button>
            <Button loading={renameMut.isPending} disabled={!renameValue.trim()} onClick={() => void submitRename()}>
              保存
            </Button>
          </div>
        }
      >
        <Field label="电脑名字" hint="写成好认的位置，比如「门店前台电脑」。">
          {(id, d) => (
            <Input
              id={id}
              aria-describedby={d}
              value={renameValue}
              maxLength={60}
              onChange={(e) => setRenameValue(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.nativeEvent.isComposing) void submitRename()
              }}
              placeholder="门店前台电脑"
            />
          )}
        </Field>
      </Sheet>

      <ConfirmDialog
        open={removeTarget !== null}
        onOpenChange={(open) => {
          if (!open) setRemoveTarget(null)
        }}
        title={`移除「${removeTarget?.name || ''}」`}
        confirmText="移除"
        danger
        onConfirm={async () => {
          if (!removeTarget) return
          await removeMut.mutateAsync(removeTarget.id)
        }}
      >
        <p>移除后，这台电脑上的脉客助手就断开了，不会再替你发内容、回评论。</p>
        {(removeTarget?.accounts ?? 0) > 0 ? (
          <p className="mt-2">
            挂在它上面的 <strong className="font-semibold text-navy">{removeTarget?.accounts} 个平台账号</strong>
            会变成「要重新登录」，要换到另一台在线的电脑上重新扫码才能接着用。
          </p>
        ) : (
          <p className="mt-2">这台电脑上没有挂平台账号，移除不影响内容发布。</p>
        )}
      </ConfirmDialog>
    </div>
  )
}
