/**
 * 授权面板里的「日常互动」（契约第 28.1 节的 routine）：让 AI 像真人一样每天刷一会儿。
 * 只有打开了「浏览」授权才能用。几项一起改，点「保存」才提交（PUT /accounts/{id}/routine）。
 * 最要紧的是那句预览：不用理解每个参数也知道 AI 每天会干什么。
 */
import { Plus, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Stepper, Switch } from '@/components/ui/controls'
import { toast } from '@/components/ui/feedback'
import { Field, Input, TagInput } from '@/components/ui/form'
import { ApiError } from '@/lib/api'
import { ROUTINE_LIMITS, useSaveRoutine, type Grants, type Routine } from '@/lib/automation'
import { cn } from '@/lib/cn'
import { useWorkspace } from '@/lib/queries'
import { useProfile } from '@/lib/studioQueries'
import type { Account } from '@/lib/types'

import { Callout } from './bits'
import { routinePreview, topicSuggestions, windowsProblem } from './routine'
import { errorText } from './shared'

const sameRoutine = (a: Routine, b: Routine) => JSON.stringify(a) === JSON.stringify(b)

/** 新加的时段先给一个和已有的不重叠的常见时间，商家再改 */
function nextWindow(windows: Routine['windows']): Routine['windows'][number] {
  const picks = [
    { start: '18:00', end: '19:00' },
    { start: '15:00', end: '16:00' },
    { start: '09:30', end: '10:30' },
    { start: '12:00', end: '13:00' },
  ]
  return picks.find((p) => windows.every((w) => p.end <= w.start || p.start >= w.end)) ?? { start: '', end: '' }
}

export function RoutineSection({
  account,
  grants,
  readOnly,
}: {
  account: Account
  /** 面板里当前生效的授权（含还在保存中的改动），预览那句话跟着它变 */
  grants: Grants
  readOnly: boolean
}) {
  const saved = account.routine
  const { data: ws } = useWorkspace()
  const { data: profile } = useProfile()
  const saveMut = useSaveRoutine()
  const [form, setForm] = useState<Routine | null>(saved ?? null)
  const [serverError, setServerError] = useState<string | null>(null)

  // 换账号，或者服务端的设置变了而这边没有没保存的改动时，表单跟着服务端走
  const savedKey = JSON.stringify(saved ?? null)
  const [baseKey, setBaseKey] = useState(savedKey)
  useEffect(() => {
    if (savedKey === baseKey) return
    setBaseKey(savedKey)
    setForm(saved ?? null)
    // 只在服务端数据变化时同步
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedKey])

  const suggestions = useMemo(
    () => topicSuggestions({ industry: profile?.industry, region: profile?.region, pillars: profile?.card?.pillars.map((p) => p.name) }, form?.topics ?? []),
    [profile, form?.topics],
  )

  if (!saved || !form) return null

  const browseOn = !!grants.browse?.enabled
  const blocked = account.state === 'need_login' || account.state === 'risk_paused'
  const locked = readOnly || !browseOn
  const from = ws?.settings.active_start
  const to = ws?.settings.active_end
  const windowError = windowsProblem(form.windows, from, to)
  const dirty = !sameRoutine(form, saved)
  const set = (patch: Partial<Routine>) => {
    setServerError(null)
    setForm((f) => (f ? { ...f, ...patch } : f))
  }
  const setWindow = (i: number, patch: Partial<Routine['windows'][number]>) => set({ windows: form.windows.map((w, j) => (j === i ? { ...w, ...patch } : w)) })

  const save = async () => {
    if (windowError || saveMut.isPending) return
    try {
      await saveMut.mutateAsync({ accountId: account.id, routine: form })
      toast.success(form.enabled ? (saved.enabled ? '日常互动的设置保存好了' : '日常互动打开了，一两分钟内会先看一小会儿') : '保存好了，日常互动现在关着')
    } catch (e) {
      if (e instanceof ApiError && e.code === 'subscription_required') return
      setServerError(e instanceof ApiError && e.code === 'grant_required' ? '要先打开上面的「浏览」，才能用日常互动。' : errorText(e))
    }
  }

  return (
    <section aria-labelledby="routine-title">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 id="routine-title" className="text-[16px] font-bold leading-6 text-navy">
            日常互动
          </h3>
          <p className="mt-0.5 text-[13px] leading-5 text-navy-2">让 AI 像真人一样，每天在固定的时候刷一会儿和你的店相关的内容。</p>
        </div>
        <Switch label="日常互动" checked={form.enabled && browseOn} disabled={locked || blocked} onChange={(v) => set({ enabled: v })} />
      </div>

      {!browseOn && (
        <Callout className="mt-3">先打开上面「主动互动」里的「浏览」，才能用日常互动。</Callout>
      )}
      {browseOn && blocked && (
        <Callout tone="turn" className="mt-3">
          这个账号现在{account.state === 'need_login' ? '要重新登录' : '被平台限制着'}，日常互动已经自动停了。恢复之后它不会自己打开，要你回来手动再开一次。
        </Callout>
      )}

      <div className={cn('mt-4 space-y-4', locked && 'pointer-events-none opacity-50')} aria-disabled={locked || undefined}>
        <p className="rounded-xl bg-brand-wash px-4 py-3 text-[14px] leading-[22px] text-navy" aria-live="polite">
          <span className="font-semibold text-brand-deep">{form.enabled && browseOn ? 'AI 每天会这样做：' : '打开之后，AI 每天会这样做：'}</span>
          {routinePreview(form, grants)}
        </p>

        <Field label="看什么" hint={`最多 ${ROUTINE_LIMITS.topics} 个话题，每个 ${ROUTINE_LIMITS.topicLength} 个字以内。不填就看平台推荐的。`}>
          {(id) => (
            <TagInput id={id} values={form.topics} onChange={(topics) => set({ topics })} maxItems={ROUTINE_LIMITS.topics} maxLength={ROUTINE_LIMITS.topicLength} placeholder="比如：烘焙、社区美食，输入后按回车" />
          )}
        </Field>
        {suggestions.length > 0 && form.topics.length < ROUTINE_LIMITS.topics && (
          <div className="-mt-2 flex flex-wrap items-center gap-2">
            <span className="text-[12px] leading-[18px] text-navy-3">按你的店可以加：</span>
            {suggestions.map((t) => (
              <button
                key={t}
                type="button"
                disabled={locked}
                onClick={() => set({ topics: [...form.topics, t] })}
                className="hit inline-flex h-7 cursor-pointer items-center gap-1 rounded-full bg-white px-2.5 text-[13px] text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-brand hover:ring-brand"
              >
                <Plus className="h-3 w-3" aria-hidden />
                {t}
              </button>
            ))}
          </div>
        )}

        <div>
          <div className="mb-1.5 text-[13px] font-medium leading-5 text-navy">什么时候</div>
          <ul className="space-y-2">
            {form.windows.map((w, i) => (
              <li key={i} className="flex items-center gap-2">
                <Input type="time" aria-label={`第 ${i + 1} 段开始时间`} value={w.start} disabled={locked} onChange={(e) => setWindow(i, { start: e.target.value })} className="num w-[124px]" />
                <span className="text-navy-3" aria-hidden>
                  –
                </span>
                <Input type="time" aria-label={`第 ${i + 1} 段结束时间`} value={w.end} disabled={locked} onChange={(e) => setWindow(i, { end: e.target.value })} className="num w-[124px]" />
                {form.windows.length > ROUTINE_LIMITS.windowsMin && (
                  <button
                    type="button"
                    aria-label={`去掉第 ${i + 1} 段`}
                    disabled={locked}
                    onClick={() => set({ windows: form.windows.filter((_, j) => j !== i) })}
                    className="hit flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-full text-navy-3 hover:bg-ground-2 hover:text-navy"
                  >
                    <X className="h-4 w-4" aria-hidden />
                  </button>
                )}
              </li>
            ))}
          </ul>
          {windowError ? (
            <p role="alert" className="mt-1.5 text-[12px] leading-[18px] text-danger-deep">
              {windowError}
            </p>
          ) : (
            <p className="mt-1.5 text-[12px] leading-[18px] text-navy-3">
              1 到 {ROUTINE_LIMITS.windowsMax} 段{from && to ? `，要落在团队的活跃时段 ${from}–${to} 之内` : ''}。
            </p>
          )}
          {form.windows.length < ROUTINE_LIMITS.windowsMax && (
            <Button
              size="sm"
              variant="ghost"
              className="-ml-2 mt-1"
              icon={<Plus className="h-3.5 w-3.5" />}
              disabled={locked}
              onClick={() => set({ windows: [...form.windows, nextWindow(form.windows)] })}
            >
              加一个时段
            </Button>
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="每次多久">
            {(id) => (
              <Stepper
                id={id}
                label="每次多久"
                suffix="分钟"
                value={form.session_minutes}
                min={ROUTINE_LIMITS.sessionMinutesMin}
                max={ROUTINE_LIMITS.sessionMinutesMax}
                disabled={locked}
                onChange={(n) => set({ session_minutes: n })}
              />
            )}
          </Field>
          <Field label="每天几次">
            {(id) => (
              <Stepper
                id={id}
                label="每天几次"
                suffix="次"
                value={form.sessions_per_day}
                min={ROUTINE_LIMITS.sessionsPerDayMin}
                max={ROUTINE_LIMITS.sessionsPerDayMax}
                disabled={locked}
                onChange={(n) => set({ sessions_per_day: n })}
              />
            )}
          </Field>
        </div>
      </div>

      {serverError && (
        <p role="alert" className="mt-3 text-[13px] leading-5 text-danger-deep">
          {serverError}
        </p>
      )}

      <div className="mt-4 flex flex-wrap items-center justify-end gap-x-3 gap-y-2">
        {dirty && !locked && <span className="text-[13px] leading-5 text-sun-deep">有改动还没保存</span>}
        {dirty && !locked && (
          <Button variant="ghost" size="sm" disabled={saveMut.isPending} onClick={() => setForm(saved)}>
            放弃改动
          </Button>
        )}
        <Button loading={saveMut.isPending} disabled={!dirty || locked || !!windowError} onClick={() => void save()}>
          保存日常互动
        </Button>
      </div>
    </section>
  )
}
