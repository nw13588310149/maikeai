/**
 * 节点上的一个参数，按它的 kind 渲染成对应的控件（契约第 26.1 节的 NodeParam）。
 * 控件用的是普通模式那一套（../fields.tsx），所以在这里改和在岗位表单里改是同一件事。
 */

import { Switch } from '@/components/ui/controls'
import { Field, Input } from '@/components/ui/form'
import type { NodeParam } from '@/lib/flowNodes'
import type { Benchmark } from '@/lib/studio'
import type { Account, PlatformInfo } from '@/lib/types'

import { AccountsControl, badBenchmarks, BenchmarksControl, cleanBenchmarks, cleanSlots, EnumControl, Group, IntControl, LimitControl, MultiControl, TagsControl, TimesControl } from '../fields'
import { ReplyImageControl } from '../ReplyImageControl'
import { accountName } from '../shared'

/** 标签类参数每一项最长几个字（契约第 14.2 节白名单；NodeParam 里没有这一项） */
const ITEM_MAX: Record<string, number> = { 'plan.pillars': 20, 'engage.keywords': 30, 'engage.comment_keywords': 20 }
const PLACEHOLDERS: Record<string, string> = {
  'plan.pillars': '输入后按回车，比如：探店日常',
  'engage.keywords': '输入后按回车，比如：附近面包店推荐',
  'engage.comment_keywords': '输入后按回车，比如：怎么买',
  'profile.tone': '比如：亲切自然',
  'engage.reply_cta': '比如：注册送1天，扫图里的码就能试',
  'create.voice': '不填就用默认的配音',
}
/** 多选项下面的小字说明，和普通模式的表单一致 */
const OPTION_DESC: Record<string, Record<string, string>> = {
  'create.formats': { image_text: '标题、正文、配图', mix_cut: '用你上传的片段剪，带配音和字幕', ai_video: '画面由 AI 生成，用的额度多' },
  'engage.actions': { reply: '在对方的评论下面回一句', dm: '被平台限制的风险比回复评论高' },
  'engage.nurture_actions': { like: '给他最近的一条作品点个赞', comment: '在那条作品下面留一句，AI 起草', follow: '关注他。比点赞、评论更容易被平台留意' },
}

export interface ParamContext {
  /** 能用来发内容的账号 */
  accounts: Account[]
  platforms: PlatformInfo[] | undefined
}

const list = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : [])

/** 这个值能不能保存；不能时返回写给商家看的原因。和后端的校验是同一套范围，后端的话仍然以它返回的为准。 */
export function paramError(p: NodeParam, v: unknown): string | null {
  if (p.readonly) return null
  if (p.kind === 'multi' && p.min && list(v).length < p.min) return '至少选一种。'
  if (p.kind === 'tags' && p.min && list(v).length < p.min) return `至少留 ${p.min} 个。`
  if (p.kind === 'times' && cleanSlots(list<string>(v)).length < (p.min ?? 1)) return '至少留一个时段。'
  if (p.kind === 'text' && p.max && typeof v === 'string' && v.length > p.max) return `最多 ${p.max} 个字。`
  if (p.kind === 'benchmarks' && badBenchmarks(list<Benchmark>(v)).length) return '有链接认不出来，要贴小红书或抖音的主页链接。'
  return null
}

/** 保存时发给接口的值：时段去重排好，文字去掉两头的空格，对标账号去掉空行，其余原样 */
export function paramPayload(p: NodeParam, v: unknown): unknown {
  if (p.kind === 'times') return cleanSlots(list<string>(v))
  if (p.kind === 'benchmarks') return cleanBenchmarks(list<Benchmark>(v))
  if (p.kind === 'text' && typeof v === 'string') return v.trim()
  return v
}

/** 把当前的值写成一句人话：只读展示和节点卡片上的摘要用 */
export function formatParam(p: NodeParam, v: unknown, ctx?: ParamContext): string {
  if (v === undefined || v === null) return ''
  if (p.kind === 'int') return v === 0 && p.zero_label ? p.zero_label : `${String(v)} ${p.unit ?? ''}`.trim()
  if (p.kind === 'enum') return p.options?.find((o) => o.value === v)?.label ?? String(v)
  if (p.kind === 'multi') return list<string>(v).map((x) => p.options?.find((o) => o.value === x)?.label ?? x).join('、')
  if (p.kind === 'tags' || p.kind === 'times') return list<string>(v).join('、')
  if (p.kind === 'bool') return v ? '开' : '关'
  if (p.kind === 'image') return typeof v === 'number' ? '已选 1 张图' : ''
  if (p.kind === 'benchmarks') return list<Benchmark>(v).map((b) => b.name || b.url).join('、')
  if (p.kind === 'accounts') {
    const ids = list<number>(v)
    if (!ids.length) return '所有可用的账号'
    const names = ids.map((id) => ctx?.accounts.find((a) => a.id === id)).filter((a): a is Account => !!a).map(accountName)
    return names.length ? names.join('、') : `${ids.length} 个账号`
  }
  return String(v)
}

export function ParamControl({
  param,
  value,
  onChange,
  error,
  ctx,
}: {
  param: NodeParam
  value: unknown
  onChange: (v: unknown) => void
  /** 服务端说的没改成的原因；没有时显示本地校验的结果 */
  error?: string | null
  ctx: ParamContext
}) {
  const p = param
  const problem = error ?? paramError(p, value)

  if (p.readonly) {
    return (
      <Group label={p.label} hint={p.help}>
        <p className="rounded-xl bg-ground px-3.5 py-2.5 text-[14px] leading-[22px] text-navy">{formatParam(p, value, ctx) || '还没填'}</p>
      </Group>
    )
  }

  if (p.kind === 'int') {
    const min = p.min ?? 0
    const max = p.max ?? 100
    if (p.zero_label) {
      return (
        <LimitControl
          label={p.label}
          hint={p.help ?? `${min} 到 ${max}${p.unit ? ` ${p.unit}` : ''}。`}
          error={problem}
          value={typeof value === 'number' ? value : min}
          onChange={onChange}
          min={min}
          max={max}
          step={p.step ?? 1}
          unit={p.unit}
          zeroLabel={p.zero_label}
          fallback={min}
        />
      )
    }
    return (
      <IntControl
        label={p.label}
        hint={p.help ?? `${min} 到 ${max}${p.unit ? ` ${p.unit}` : ''}。`}
        error={problem}
        value={typeof value === 'number' ? value : min}
        onChange={onChange}
        min={min}
        max={max}
        step={p.step ?? 1}
        unit={p.unit}
        // 意向分 0–100 这类用滑块；范围小的、或者上千的（要能直接输数）用加减框
        slider={max - min > 30 && max <= 100}
      />
    )
  }

  if (p.kind === 'enum') {
    return <EnumControl label={p.label} hint={p.help} error={problem} value={String(value ?? '')} onChange={onChange} options={p.options ?? []} />
  }

  if (p.kind === 'multi') {
    const descs = OPTION_DESC[p.path] ?? {}
    return (
      <MultiControl
        label={p.label}
        hint={p.help}
        error={problem}
        values={list<string>(value)}
        onChange={onChange}
        options={(p.options ?? []).map((o) => ({ ...o, desc: descs[o.value] }))}
      />
    )
  }

  if (p.kind === 'tags') {
    return (
      <TagsControl label={p.label} hint={p.help} error={problem} values={list<string>(value)} onChange={onChange} maxItems={p.max} maxLength={ITEM_MAX[p.path]} placeholder={PLACEHOLDERS[p.path]} />
    )
  }

  if (p.kind === 'times') {
    return <TimesControl label={p.label} hint={p.help} error={problem} values={list<string>(value)} onChange={onChange} max={p.max ?? 6} />
  }

  if (p.kind === 'accounts') {
    const all = ctx.accounts.map((a) => a.id)
    const stored = list<number>(value)
    // 存的是空 = 发到所有可用的账号，所以全部显示成勾上的；全勾上时存回空，以后新连接的账号也一起发
    const checked = stored.length ? stored : all
    return (
      <AccountsControl
        label={p.label}
        hint={ctx.accounts.length > 1 ? '全部勾上时，以后新连接的账号也会一起发。至少留一个。' : p.help}
        error={problem}
        accounts={ctx.accounts}
        platforms={ctx.platforms}
        checked={checked}
        onChange={(next) => onChange(all.every((id) => next.includes(id)) ? [] : next)}
        keepOne
      />
    )
  }

  if (p.kind === 'benchmarks') {
    return <BenchmarksControl label={p.label} hint={p.help} values={list<Benchmark>(value).map((b) => ({ url: b.url ?? '', name: b.name ?? '' }))} onChange={onChange} max={p.max ?? 20} />
  }

  if (p.kind === 'image') {
    return <ReplyImageControl label={p.label} hint={p.help} error={problem} value={typeof value === 'number' ? value : null} onChange={onChange} />
  }

  if (p.kind === 'bool') {
    return (
      <Group label={p.label} hint={p.help} error={problem}>
        <Switch checked={!!value} onChange={onChange} label={p.label} />
      </Group>
    )
  }

  return (
    <Field label={p.label} hint={p.help} error={problem}>
      {(id) => (
        <Input id={id} value={typeof value === 'string' ? value : ''} onChange={(e) => onChange(e.target.value)} placeholder={PLACEHOLDERS[p.path]} maxLength={p.max} invalid={!!problem} />
      )}
    </Field>
  )
}
