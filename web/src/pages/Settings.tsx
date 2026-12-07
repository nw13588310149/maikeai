import { Check, Clock, Shield, Smartphone } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button } from '@/components/ui/button'
import { Pill } from '@/components/ui/data'
import { CardSkeleton, ErrorState, Notice } from '@/components/ui/feedback'
import { Field, Input } from '@/components/ui/form'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { keys, useMutateAction, useWorkspace } from '@/lib/queries'
import type { OutreachMode, Workspace } from '@/lib/types'

const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/

export default function Settings() {
  const wsQ = useWorkspace()
  const ws = wsQ.data

  const [name, setName] = useState('')
  const [industry, setIndustry] = useState('')
  const [activeStart, setActiveStart] = useState('09:00')
  const [activeEnd, setActiveEnd] = useState('22:00')
  const [defaultMode, setDefaultMode] = useState<OutreachMode>('review')
  const [savedAt, setSavedAt] = useState<string | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})

  useEffect(() => {
    if (!ws) return
    setName(ws.name)
    setIndustry(ws.industry ?? '')
    setActiveStart(ws.settings.active_start || '09:00')
    setActiveEnd(ws.settings.active_end || '22:00')
    setDefaultMode(ws.settings.default_mode || 'review')
  }, [ws])

  const saveMut = useMutateAction<Workspace, { name: string; industry: string; settings: Workspace['settings'] }>(
    (payload) => api.put<Workspace>('/workspace', payload),
    { invalidate: [keys.workspace, keys.overview], success: '工作区设置已保存' },
  )

  const dirty =
    !!ws &&
    (name.trim() !== ws.name ||
      industry.trim() !== (ws.industry ?? '') ||
      activeStart !== ws.settings.active_start ||
      activeEnd !== ws.settings.active_end ||
      defaultMode !== ws.settings.default_mode)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    const errs: Record<string, string> = {}
    if (!name.trim()) errs.name = '请填写工作区名称'
    else if (name.trim().length > 60) errs.name = '工作区名称不超过 60 个字'
    if (industry.trim().length > 40) errs.industry = '所属行业不超过 40 个字'
    if (!TIME_RE.test(activeStart)) errs.active_start = '请填写正确的时间（如 09:00）'
    if (!TIME_RE.test(activeEnd)) errs.active_end = '请填写正确的时间（如 22:00）'
    if (TIME_RE.test(activeStart) && TIME_RE.test(activeEnd) && activeStart === activeEnd) {
      errs.active_end = '结束时间不能与开始时间相同'
    }
    setErrors(errs)
    if (Object.keys(errs).length > 0) return

    await saveMut.mutateAsync({
      name: name.trim(),
      industry: industry.trim(),
      settings: {
        active_start: activeStart,
        active_end: activeEnd,
        default_mode: defaultMode,
      },
    })
    const now = new Date()
    setSavedAt(`${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`)
  }

  return (
    <div>
      <PageHeader
        title="工作区设置"
        subtitle="管理工作区名称、业务行业以及全工作区的发送活跃时段和默认审核策略"
      />

      {wsQ.isLoading ? (
        <CardSkeleton rows={5} />
      ) : wsQ.isError || !ws ? (
        <ErrorState error={wsQ.error} onRetry={() => wsQ.refetch()} />
      ) : (
        <form onSubmit={handleSubmit} noValidate className="max-w-[1040px]">
          {/* 第 1 节：工作区基本信息 */}
          <section className="grid gap-6 py-2 lg:grid-cols-[320px_1fr] lg:gap-10">
            <div className="pt-1">
              <h2 className="text-[16px] font-medium text-navy">基本信息</h2>
              <p className="mt-1.5 text-[13px] leading-5 text-navy-2">
                用于区分你的团队或门店工作区，同时会作为 AI 理解业务背景时的基础参考。
              </p>
              <div className="mt-4 rounded-2xl border border-mist bg-brand-wash px-3.5 py-2.5 text-[12px] text-navy-2">
                <div className="flex items-center justify-between gap-2">
                  <span>工作区编号</span>
                  <span className="font-mono text-navy">WS-{ws.id}</span>
                </div>
                <div className="mt-1.5 flex items-center justify-between gap-2">
                  <span>当前套餐</span>
                  <span className="text-navy">{ws.subscription?.plan_name || '未开通'}</span>
                </div>
              </div>
            </div>

            <div className="rounded-2xl bg-ground p-5 space-y-4">
              <Field label="工作区名称" required error={errors.name}>
                {(id, d) => (
                  <Input
                    id={id}
                    aria-describedby={d}
                    invalid={!!errors.name}
                    maxLength={60}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="例如：星辰家居定制工作室"
                  />
                )}
              </Field>

              <Field
                label="所属行业"
                hint="选填，例如：家居定制、口腔门诊、企业财税服务、少儿美术培训"
                error={errors.industry}
              >
                {(id, d) => (
                  <Input
                    id={id}
                    aria-describedby={d}
                    invalid={!!errors.industry}
                    maxLength={40}
                    value={industry}
                    onChange={(e) => setIndustry(e.target.value)}
                    placeholder="填写你的主营行业"
                  />
                )}
              </Field>
            </div>
          </section>

          <hr className="my-7 border-mist" />

          {/* 第 2 节：发送时段与默认模式 */}
          <section className="grid gap-6 py-2 lg:grid-cols-[320px_1fr] lg:gap-10">
            <div className="pt-1">
              <h2 className="text-[16px] font-medium text-navy">发送节奏与审核策略</h2>
              <p className="mt-1.5 text-[13px] leading-5 text-navy-2">
                活跃时段按北京时间计算，系统只在活跃时段内向执行端派发评论与私信任务，避免深夜异常互动触发平台风控。
              </p>
              {/* 生效结果实时预览 */}
              <div className="mt-4 rounded-2xl border border-mist bg-white p-3.5 text-[13px]">
                <div className="flex items-center gap-1.5 font-medium text-navy">
                  <Clock className="h-4 w-4 text-brand" aria-hidden />
                  <span>当前调度预览</span>
                </div>
                <p className="mt-1.5 leading-5 text-navy-2 num">
                  每日 {activeStart || '--:--'} 至 {activeEnd || '--:--'}（北京时间）执行自动排班发送；非活跃时段已通过的回复会暂存排队，次日窗口打开后按间隔发出。
                </p>
                <p className="mt-1.5 text-[12px] text-navy-2">
                  新增平台账号默认：{defaultMode === 'review' ? '先人工确认再发送' : '合规检查通过后自动发送'}
                </p>
              </div>
            </div>

            <div className="rounded-2xl bg-ground p-5 space-y-5">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="活跃开始时间（北京时间）" error={errors.active_start}>
                  {(id, d) => (
                    <Input
                      id={id}
                      type="time"
                      aria-describedby={d}
                      invalid={!!errors.active_start}
                      value={activeStart}
                      onChange={(e) => setActiveStart(e.target.value)}
                      className="num"
                    />
                  )}
                </Field>
                <Field label="活跃结束时间（北京时间）" error={errors.active_end}>
                  {(id, d) => (
                    <Input
                      id={id}
                      type="time"
                      aria-describedby={d}
                      invalid={!!errors.active_end}
                      value={activeEnd}
                      onChange={(e) => setActiveEnd(e.target.value)}
                      className="num"
                    />
                  )}
                </Field>
              </div>

              <div className="space-y-2">
                <span className="block text-[14px] font-medium text-navy">新账号默认发送模式</span>
                <p className="text-[12px] text-navy-2">
                  仅影响之后新添加的平台账号；已有账号的模式可在「平台账号」里逐个调整。
                </p>
                <div role="radiogroup" aria-label="新账号默认发送模式" className="grid gap-2.5 sm:grid-cols-2">
                  <button
                    type="button"
                    role="radio"
                    aria-checked={defaultMode === 'review'}
                    onClick={() => setDefaultMode('review')}
                    className={cn(
                      'rounded-2xl border bg-white p-3.5 text-left transition-colors cursor-pointer',
                      defaultMode === 'review' ? 'border-brand ring-1 ring-brand' : 'border-mist hover:border-mist-3',
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[14px] font-medium text-navy">先确认再发</span>
                      <Pill tone="positive">推荐</Pill>
                    </div>
                    <p className="mt-1 text-[12px] leading-5 text-navy-2">
                      AI 起草后先进入「待确认」队列，由人工批量审阅通过后再排队发出。
                    </p>
                  </button>

                  <button
                    type="button"
                    role="radio"
                    aria-checked={defaultMode === 'auto'}
                    onClick={() => setDefaultMode('auto')}
                    className={cn(
                      'rounded-2xl border bg-white p-3.5 text-left transition-colors cursor-pointer',
                      defaultMode === 'auto' ? 'border-brand ring-1 ring-brand' : 'border-mist hover:border-mist-3',
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[14px] font-medium text-navy">自动发送</span>
                      <Pill tone="warning">需谨慎</Pill>
                    </div>
                    <p className="mt-1 text-[12px] leading-5 text-navy-2">
                      草稿无敏感词与导流词拦截时直接进入排队；存在风险词仍会拦截待审。
                    </p>
                  </button>
                </div>

                {defaultMode === 'auto' && (
                  <Notice kind="warning" className="mt-2">
                    自动发送会跳过人工复核，若产品档案或禁用词配置不完善，可能发出不够贴合语境的回复。建议新账号先用「先确认再发」试跑一周。
                  </Notice>
                )}
              </div>

              <div className="flex flex-wrap items-center justify-end gap-3 border-t border-mist pt-4">
                {savedAt && !dirty && (
                  <span className="inline-flex items-center gap-1 text-[12px] text-brand num">
                    <Check className="h-3.5 w-3.5" aria-hidden />
                    已于 {savedAt} 保存
                  </span>
                )}
                <Button type="submit" variant="primary" size="md" loading={saveMut.isPending} disabled={!dirty}>
                  保存工作区设置
                </Button>
              </div>
            </div>
          </section>

          <hr className="my-7 border-mist" />

          {/* 第 3 节：账号安全与设备入口 */}
          <section className="grid gap-6 py-2 lg:grid-cols-[320px_1fr] lg:gap-10">
            <div>
              <h2 className="text-[16px] font-medium text-navy">账号与安全</h2>
              <p className="mt-1.5 text-[13px] leading-5 text-navy-2">
                管理当前登录账号的密码、昵称与在线终端会话。
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <Link
                to="/me/security"
                className="card pressable flex items-center gap-3 p-4 hover:bg-brand-wash"
              >
                <Shield className="h-5 w-5 shrink-0 text-navy-2" aria-hidden />
                <div className="min-w-0">
                  <div className="text-[14px] font-medium text-navy">账号安全</div>
                  <div className="text-[12px] text-navy-2">修改昵称与登录密码</div>
                </div>
              </Link>
              <Link
                to="/me/devices"
                className="card pressable flex items-center gap-3 p-4 hover:bg-brand-wash"
              >
                <Smartphone className="h-5 w-5 shrink-0 text-navy-2" aria-hidden />
                <div className="min-w-0">
                  <div className="text-[14px] font-medium text-navy">登录设备</div>
                  <div className="text-[12px] text-navy-2">查看已登录终端或远程下线</div>
                </div>
              </Link>
            </div>
          </section>
        </form>
      )}
    </div>
  )
}
