import { AlertCircle, CheckCircle2, ExternalLink, Image as ImageIcon, Send, XCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { Button, LinkButton } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { Pill } from '@/components/ui/data'
import { CardSkeleton, Empty, ErrorState, Notice, toast } from '@/components/ui/feedback'
import { Sheet } from '@/components/ui/overlay'
import { api, artifactUrl } from '@/lib/api'
import { formatCount } from '@/lib/format'
import { actionKindLabel, actionStateMeta, platformName, translateErrorCode } from '@/lib/labels'
import { keys, showApiError, useActions, useMutateAction } from '@/lib/queries'
import type { OutreachAction } from '@/lib/types'

import { actionSourceText, displayDate, humanHint, humanInterventionMeta, MISSING_RECORD } from './bits'
import { panelParams } from './tab'

/** 这几种失败再发也没用，和后端 api/mk/content_routes.py 的 NO_RESEND_ERRORS 一致 */
const NO_RESEND = ['rejected', 'target_gone', 'not_allowed']

/** 没发出去、而且再发有意义的（契约第 33 节） */
export function canResend(act: Pick<OutreachAction, 'state' | 'error_code'>): boolean {
  return act.state === 'failed' && !NO_RESEND.includes(act.error_code ?? '')
}

const STATE_FILTERS = [
  { value: 'all', label: '全部', apiState: 'approved,queued,sending,sent,failed,uncertain,cancelled' },
  { value: 'uncertain', label: '要你核对', apiState: 'uncertain' },
  { value: 'queued', label: '等着发', apiState: 'approved,queued,sending' },
  { value: 'sent', label: '发出去了', apiState: 'sent' },
  { value: 'failed', label: '没发出去', apiState: 'failed' },
  { value: 'cancelled', label: '取消了', apiState: 'cancelled' },
] as const

type StateFilter = (typeof STATE_FILTERS)[number]['value']

/** 已发送：确认过的回复发没发出去、发到哪了，带发送时的截图。原「发送记录」页的主体。 */
export default function SentPanel() {
  const [params, setParams] = useSearchParams()
  const [filter, setFilter] = useState<StateFilter>(() => {
    const s = params.get('state')
    return STATE_FILTERS.find((t) => t.value === s)?.value ?? 'all'
  })
  const [page, setPage] = useState(1)
  const [previewAct, setPreviewAct] = useState<OutreachAction | null>(null)
  const [previewSrc, setPreviewSrc] = useState<string | null>(null)

  const current = STATE_FILTERS.find((t) => t.value === filter) ?? STATE_FILTERS[0]
  const size = 20
  const actionsQ = useActions({ state: current.apiState, page, size })
  const items = actionsQ.data?.items ?? []
  const total = actionsQ.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / size))

  useEffect(() => {
    setParams((prev) => panelParams(prev, { state: filter === 'all' ? null : filter }), { replace: true })
  }, [filter, setParams])

  // 截图地址要带访问令牌
  useEffect(() => {
    setPreviewSrc(previewAct?.artifact_id ? artifactUrl(previewAct.artifact_id) : null)
  }, [previewAct])

  const invalidate = [keys.actions, keys.overview, keys.leads]

  const resolveMut = useMutateAction<OutreachAction, { id: number; result: 'sent' | 'failed' }>(
    ({ id, result }) => api.post<OutreachAction>(`/actions/${id}/resolve`, { result }),
    { invalidate },
  )

  const cancelMut = useMutateAction(
    (id: number) => api.post('/actions/batch', { ids: [id], op: 'cancel' }),
    { invalidate, success: '这条不发了' },
  )

  // 没发出去的再发一次（契约第 33 节）：回到「等着发」，按账号的节奏重新排队。有几条没成的照实说
  const retryMut = useMutateAction(
    async (ids: number[]) => {
      const r = await api.post<{ ok: number; failed: { id: number; message: string }[] }>('/actions/batch', { ids, op: 'retry' })
      if (r.failed.length === 0) toast.success(r.ok > 1 ? `${r.ok} 条已重新排队，会按账号的节奏发` : '已重新排队，会按账号的节奏发')
      else toast.error(r.ok > 0 ? `${r.ok} 条已重新排队，${r.failed.length} 条没成：${r.failed[0].message}` : r.failed[0].message)
      return r
    },
    { invalidate },
  )
  const resendable = items.filter(canResend)

  const handleResolve = async (id: number, result: 'sent' | 'failed') => {
    try {
      await resolveMut.mutateAsync({ id, result })
      toast.success(result === 'sent' ? '记下了：已经发出去' : '记下了：没发出去')
    } catch (e) {
      showApiError(e)
    }
  }

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="scrollbar-none max-w-full overflow-x-auto">
          <Segmented
            value={filter}
            onChange={(v) => {
              setFilter(v)
              setPage(1)
            }}
            options={STATE_FILTERS.map((t) => ({ value: t.value, label: t.label }))}
          />
        </div>
        {!actionsQ.isLoading && !actionsQ.isError && <span className="text-[13px] text-navy-2 num">共 {formatCount(total)} 条</span>}
      </div>

      {filter === 'uncertain' && items.length > 0 && (
        <Notice kind="warning" className="mb-4">
          这几条没法确定发出去没有。为了不重复打扰对方，不会自动再发。请点开原帖看一眼，再选「确认已发出」或「确认没发出」。
        </Notice>
      )}

      {filter === 'failed' && resendable.length > 0 && (
        <Notice kind="info" className="mb-4">
          <span className="flex flex-wrap items-center justify-between gap-3">
            <span>这一页有 {resendable.length} 条可以再发：当时没点到发送就停了，对方没有收到过。再发会回到「等着发」，照样按每天上限和间隔来。</span>
            <Button size="sm" variant="outline" loading={retryMut.isPending} onClick={() => retryMut.mutate(resendable.map((a) => a.id))}>
              这一页的都再发一次
            </Button>
          </span>
        </Notice>
      )}

      {actionsQ.isLoading ? (
        <CardSkeleton rows={5} />
      ) : actionsQ.isError ? (
        <ErrorState error={actionsQ.error} onRetry={() => actionsQ.refetch()} />
      ) : items.length === 0 ? (
        <Empty
          icon={<Send className="h-6 w-6" />}
          title={filter === 'all' ? '还没有发过回复' : '这一类还没有记录'}
          desc="在「等你确认」里通过的回复，会按账号的节奏陆续发出，发完能在这里看到截图。"
          action={<LinkButton to="/leads?tab=drafts" variant="outline" size="sm">去等你确认</LinkButton>}
        />
      ) : (
        <>
          <ul className="space-y-3">
            {items.map((act) => {
              const st = actionStateMeta(act.state)
              const human = humanInterventionMeta('contacted', act.state)
              const hint = humanHint(human, st.label)
              const errMsg = act.state === 'failed' ? translateErrorCode(act.error_code, act.error) : null
              return (
                <li key={act.id} className="card min-w-0 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="flex min-w-0 flex-wrap items-center gap-2">
                      <Pill tone={st.tone}>{st.label}</Pill>
                      <Pill tone="neutral">{platformName(act.platform)}</Pill>
                      <Pill tone="neutral">{actionKindLabel(act.kind)}</Pill>
                      {hint && <Pill tone={human.tone}>{hint}</Pill>}
                      <span className="min-w-0 truncate text-[14px] font-medium text-navy">{act.target_name || act.lead?.nickname || MISSING_RECORD}</span>
                      <span className="text-[12px] text-navy-2">· 用账号「{act.account.nickname || MISSING_RECORD}」</span>
                    </div>
                    <span className="text-[12px] text-navy-3 num">
                      {act.sent_at ? `发送于 ${displayDate(act.sent_at)}` : act.approved_at ? `确认于 ${displayDate(act.approved_at)}` : displayDate(act.created_at)}
                    </span>
                  </div>

                  {act.lead?.content && (
                    <div className="mt-2.5">
                      <p className="text-[12px] text-navy-2">{act.kind === 'dm' ? '对方的评论' : '回复的这条评论'}</p>
                      <blockquote className="mt-1 rounded-xl bg-ground px-4 py-3">
                        <p className="whitespace-pre-wrap break-words text-[14px] leading-[22px] text-navy">{act.lead.content}</p>
                      </blockquote>
                    </div>
                  )}

                  {act.lead?.content && <p className="mt-2.5 text-[12px] text-navy-2">账号「{act.account.nickname || MISSING_RECORD}」发的</p>}
                  <p className={`${act.lead?.content ? 'mt-1' : 'mt-2.5'} break-words text-[14px] leading-6 text-navy`}>{act.text || MISSING_RECORD}</p>

                  <div className="mt-2.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-navy-2">
                    <span className="min-w-0 truncate">来源：{act.target && !act.lead ? `浏览时看到的《${act.target.title}》` : actionSourceText(act.lead?.item_title)}</span>
                    {(act.lead?.item_url || act.target?.url) && (
                      <a href={act.lead?.item_url || act.target?.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-0.5 text-brand hover:underline">
                        打开原帖
                        <ExternalLink className="h-3 w-3" aria-hidden />
                      </a>
                    )}
                  </div>

                  <div className="mt-2.5 flex flex-wrap items-center gap-2 rounded-xl bg-brand-wash px-3 py-2 text-[13px] text-navy">
                    <span className="font-semibold">AI 记录</span>
                    {act.target && !act.lead ? (
                      <span className="min-w-0 break-words">为什么评论：{act.target.reason || MISSING_RECORD}</span>
                    ) : (
                      <span>意向分：{act.lead?.score != null ? act.lead.score : MISSING_RECORD}</span>
                    )}
                  </div>

                  {hint && (
                    <div className="mt-2.5 rounded-xl bg-sun-wash px-3 py-2 text-[13px] leading-5 text-navy">
                      {human.detail}
                    </div>
                  )}

                  {act.held === 'time_range' && (
                    <div className="mt-2.5 rounded-xl bg-ground px-3 py-2 text-[13px] leading-5 text-navy-2" role="status">
                      先留着没发：它回的那条评论不在你设的「互动时间范围」里。在团队页的获客设置里把范围改宽，它会接着发；不想发了就点「不发了」。
                    </div>
                  )}

                  {errMsg && (
                    <div className="mt-2.5 flex items-start gap-2 rounded-xl border border-danger-tint bg-danger-wash px-3 py-2 text-[13px] text-danger-deep">
                      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-danger" aria-hidden />
                      <span>{errMsg}</span>
                    </div>
                  )}

                  {act.state === 'uncertain' && (
                    <div className="mt-2.5 rounded-xl border border-sun-tint bg-sun-wash px-3 py-2 text-[13px] text-sun-deep">{st.guide}</div>
                  )}

                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-mist pt-3">
                    <div>
                      {act.artifact_id ? (
                        <Button size="sm" variant="outline" icon={<ImageIcon className="h-3.5 w-3.5" />} onClick={() => setPreviewAct(act)}>
                          看发送截图
                        </Button>
                      ) : (
                        <span className="text-[12px] text-navy-3">
                          {act.state === 'queued' || act.state === 'approved' || act.state === 'sending' ? '发完会传回截图' : '没有截图'}
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {canResend(act) && (
                        <Button size="sm" variant="outline" loading={retryMut.isPending && retryMut.variables?.length === 1 && retryMut.variables[0] === act.id} onClick={() => retryMut.mutate([act.id])}>
                          再发一次
                        </Button>
                      )}
                      {(act.state === 'queued' || act.state === 'approved') && (
                        <Button size="sm" variant="outline" loading={cancelMut.isPending && cancelMut.variables === act.id} onClick={() => cancelMut.mutate(act.id)}>
                          不发了
                        </Button>
                      )}
                      {act.state === 'uncertain' && (
                        <>
                          <Button
                            size="sm"
                            variant="outline"
                            icon={<XCircle className="h-3.5 w-3.5" />}
                            loading={resolveMut.isPending}
                            onClick={() => void handleResolve(act.id, 'failed')}
                          >
                            确认没发出
                          </Button>
                          <Button
                            size="sm"
                            variant="primary"
                            icon={<CheckCircle2 className="h-3.5 w-3.5" />}
                            loading={resolveMut.isPending}
                            onClick={() => void handleResolve(act.id, 'sent')}
                          >
                            确认已发出
                          </Button>
                        </>
                      )}
                    </div>
                  </div>
                </li>
              )
            })}
          </ul>

          {totalPages > 1 && (
            <div className="mt-4 flex items-center justify-between border-t border-mist pt-3 text-[13px] text-navy-2">
              <span className="num">共 {formatCount(total)} 条</span>
              <div className="flex items-center gap-2">
                <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                  上一页
                </Button>
                <span className="px-2 num">
                  {page} / {totalPages}
                </span>
                <Button size="sm" variant="outline" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>
                  下一页
                </Button>
              </div>
            </div>
          )}
        </>
      )}

      <Sheet
        open={previewAct !== null}
        onOpenChange={(open) => {
          if (!open) setPreviewAct(null)
        }}
        title="发送时的截图"
        description={previewAct ? `${platformName(previewAct.platform)} · 发给「${previewAct.target_name || previewAct.lead?.nickname || MISSING_RECORD}」` : undefined}
        className="sm:w-[680px]"
      >
        {previewSrc ? (
          <img src={previewSrc} alt="执行端发送时截下的页面" className="w-full rounded-2xl border border-mist bg-ground" />
        ) : (
          <CardSkeleton rows={4} />
        )}
      </Sheet>
    </div>
  )
}
