/**
 * 生成工作台左侧的参数面板：方式、参考图、描述、模型、参数，底部是生成按钮。
 *
 * 分区和流转（方式 → 参考图 → 描述 → 模型 → 参数 → 提交）参考
 * open-generative-ai（MIT，Copyright (c) 2026 Open Generative AI Contributors）的
 * packages/studio/src/components/ImageStudio.jsx、VideoStudio.jsx：那两个是几千行的单文件，这里只搬了结构，按本项目的组件重新拆。
 * 「按模型清单生成控件」和比例按钮上的小形状（AspectGlyph）改自
 * open-generative-studio（MIT，Copyright (c) 2026 PoYo AI）的 src/components/ParamControls.tsx。
 * 模型清单一律来自 GET /generations/options，这里不写任何模型和厂商。
 */

import { Sparkles, Undo2 } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { Notice, toast } from '@/components/ui/feedback'
import { Textarea } from '@/components/ui/form'
import { cn } from '@/lib/cn'
import { expandPrompt, GEN_MODE_NAMES, GEN_PROMPT_MAX, GEN_PROMPT_UNITS, genErrorText, ratioNumber, useGenActions, type GenKind, type GenMode, type GenModel, type GenOptions } from '@/lib/gen'

import { buildPromptHint, hasStyle, modelsOf, STYLE_CHIPS, toggleStyle, type GenForm, type SubmitBlock } from './form'
import { RefSlots } from './RefSlots'

/** 比例按钮上的小长方形 */
export function AspectGlyph({ ratio }: { ratio: string }) {
  const r = ratioNumber(ratio)
  const w = r >= 1 ? 14 : Math.max(6, 14 * r)
  const h = r >= 1 ? Math.max(6, 14 / r) : 14
  return (
    <span className="inline-flex h-3.5 w-3.5 shrink-0 items-center justify-center" aria-hidden>
      <span className="rounded-[2px] border-[1.5px] border-current" style={{ width: w, height: h }} />
    </span>
  )
}

const RATIO_HINTS: Record<string, string> = {
  '3:4': '竖图，小红书图文常用',
  '9:16': '竖屏，短视频和全屏封面常用',
  '1:1': '方图，商品图和头像常用',
  '4:3': '横图，适合门头和一桌菜',
  '16:9': '宽横图，适合全景和横屏视频',
}

interface ParamField {
  key: 'ratio' | 'count' | 'resolution' | 'seconds'
  label: string
  options: { value: string; label: ReactNode }[]
  value: string
  hint?: string
}

/** 所选模型支持哪些参数、每个参数有哪些取值。契约里没有的参数（反向描述之类）不出现 */
function fieldsOf(kind: GenKind, model: GenModel, form: GenForm): ParamField[] {
  const fields: ParamField[] = [
    {
      key: 'ratio',
      label: '比例',
      value: form.ratio,
      hint: RATIO_HINTS[form.ratio],
      options: model.ratios.map((r) => ({
        value: r,
        label: (
          <>
            <AspectGlyph ratio={r} />
            {r}
          </>
        ),
      })),
    },
  ]
  if (kind === 'image') {
    fields.push({ key: 'count', label: '张数', value: String(form.count), options: Array.from({ length: Math.max(1, model.max_count) }, (_, i) => ({ value: String(i + 1), label: String(i + 1) })) })
  } else {
    fields.push({ key: 'seconds', label: '时长', value: String(form.seconds ?? ''), options: model.seconds.map((s) => ({ value: String(s), label: `${s} 秒` })) })
  }
  fields.push({ key: 'resolution', label: '清晰度', value: form.resolution ?? '', options: model.resolutions.map((r) => ({ value: r, label: r })) })
  return fields.filter((f) => f.options.length > 0)
}

function SectionLabel({ children, extra }: { children: ReactNode; extra?: ReactNode }) {
  return (
    <div className="mb-2 flex items-baseline justify-between gap-3">
      <h2 className="text-[13px] font-medium leading-5 text-navy">{children}</h2>
      {extra}
    </div>
  )
}

/** 一项参数：只有一个取值时不给控件，直接写出来 */
function FieldEditor({ field, onChange }: { field: ParamField; onChange: (v: string) => void }) {
  return (
    <div>
      <SectionLabel>{field.label}</SectionLabel>
      {field.options.length > 1 ? (
        <Segmented value={field.value} onChange={onChange} options={field.options} className="flex w-full font-mono [&>button]:min-w-0 [&>button]:flex-1 [&>button]:gap-1 [&>button]:px-1" />
      ) : (
        <p className="tech-mono">{field.options[0].label}（这个模型只有这一档）</p>
      )}
      {field.hint && <p className="mt-1.5 text-[12px] leading-[18px] text-navy-3">{field.hint}</p>}
    </div>
  )
}

function unitsEach(m: GenModel): string {
  return m.kind === 'video' ? `${m.units_each} 点/5 秒` : `${m.units_each} 点/张`
}

/** 模型：卡片式单选。不能用的照样列出来，带上原因，但选不了 */
function ModelPicker({ models, value, onChange }: { models: GenModel[]; value: string; onChange: (id: string) => void }) {
  if (models.length <= 1) {
    const m = models[0]
    if (!m) return null
    return (
      <div className="flex items-baseline justify-between gap-3 rounded-xl bg-ground px-3.5 py-2.5">
        <span className="min-w-0 text-[14px] font-semibold leading-5 text-navy">{m.name}</span>
        <span className="tech-mono shrink-0">{unitsEach(m)}</span>
      </div>
    )
  }
  return (
    <div role="radiogroup" aria-label="模型" className="space-y-1.5">
      {models.map((m) => {
        const on = m.id === value
        return (
          <button
            key={m.id}
            type="button"
            role="radio"
            aria-checked={on}
            aria-disabled={!m.available || undefined}
            title={m.available ? undefined : `${m.name}${m.note ? `：${m.note}` : '现在用不了'}`}
            onClick={() => (m.available ? onChange(m.id) : toast(`「${m.name}」${m.note || '现在用不了'}，先用别的模型。`))}
            className={cn(
              'pressable flex w-full items-center gap-3 rounded-xl px-3.5 py-2.5 text-left',
              on ? 'bg-brand-tint ring-2 ring-inset ring-brand' : 'bg-white ring-1 ring-inset ring-mist-2',
              m.available ? cn('cursor-pointer', !on && 'hover:ring-mist-3') : 'cursor-not-allowed bg-ground',
            )}
          >
            <span className="min-w-0 flex-1">
              <span className={cn('block text-[14px] font-semibold leading-5', m.available ? (on ? 'text-brand-deep' : 'text-navy') : 'text-navy-3')}>{m.name}</span>
              <span className="block truncate text-[12px] leading-[18px] text-navy-3">{m.available ? m.note : m.note || '现在用不了'}</span>
            </span>
            {m.available ? <span className="tech-mono shrink-0">{unitsEach(m)}</span> : <span className="pill shrink-0">选不了</span>}
          </button>
        )
      })}
    </div>
  )
}

export function ParamPanel({
  kind,
  form,
  options,
  model,
  placeholder,
  expandBlock,
  onPatch,
}: {
  kind: GenKind
  form: GenForm
  options: GenOptions | undefined
  model: GenModel | null
  placeholder: string
  /** 「帮我写好」现在为什么用不了（套餐到期、额度不够）；能用时不传 */
  expandBlock?: string | null
  onPatch: (patch: Partial<GenForm> | ((f: GenForm) => Partial<GenForm>)) => void
}) {
  const actions = useGenActions()
  const [expanding, setExpanding] = useState(false)
  /** 「帮我写好」之前的原话，用来撤回 */
  const [original, setOriginal] = useState<string | null>(null)
  const models = modelsOf(options, kind)
  const text = form.prompt
  const over = text.length > GEN_PROMPT_MAX

  const expand = async () => {
    const source = text.trim()
    if (!source) return
    setExpanding(true)
    try {
      const better = await expandPrompt(kind, source, buildPromptHint(kind, form))
      if (better && better !== source) {
        setOriginal(text)
        onPatch({ prompt: better })
      } else toast('这句话已经够具体了，没有再改。')
      actions.refresh()
    } catch (e) {
      toast.error(genErrorText(e).text)
    } finally {
      setExpanding(false)
    }
  }

  return (
    <div className="space-y-5">
      {model && model.modes.length > 1 && (
        <section aria-label="生成方式">
          <SectionLabel>方式</SectionLabel>
          <Segmented<GenMode>
            value={form.mode}
            onChange={(mode) => onPatch({ mode })}
            options={model.modes.map((m) => ({ value: m, label: GEN_MODE_NAMES[m] }))}
            className="flex w-full [&>button]:min-w-0 [&>button]:flex-1 [&>button]:px-1.5"
          />
        </section>
      )}

      <RefSlots mode={form.mode} model={model} refs={form.refs} lastFrame={form.lastFrame} onRefs={(refs) => onPatch({ refs })} onLastFrame={(lastFrame) => onPatch({ lastFrame })} />

      <section aria-label="描述">
        <SectionLabel
          extra={
            <span className={cn('tech-mono', over && 'text-danger-deep')} aria-live="off">
              {text.length}/{GEN_PROMPT_MAX}
            </span>
          }
        >
          <label htmlFor="gen-prompt">描述</label>
        </SectionLabel>
        <Textarea
          id="gen-prompt"
          value={text}
          onChange={(e) => {
            onPatch({ prompt: e.target.value })
          }}
          rows={5}
          invalid={over}
          placeholder={placeholder}
          aria-label="描述想要的画面"
          className="min-h-[124px] resize-y"
        />
        <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <Button size="sm" variant="secondary" icon={<Sparkles className="h-3.5 w-3.5" />} loading={expanding} disabled={!text.trim() || !!expandBlock} title={expandBlock || (text.trim() ? '把这句话扩写得更具体' : '先写一句话')} onClick={() => void expand()}>
            帮我写好
          </Button>
          <span className="tech-mono">用 {GEN_PROMPT_UNITS} 点</span>
          {original !== null && (
            <Button
              size="sm"
              variant="ghost"
              icon={<Undo2 className="h-3.5 w-3.5" />}
              onClick={() => {
                onPatch({ prompt: original })
                setOriginal(null)
              }}
            >
              撤回到原话
            </Button>
          )}
        </div>
        <div className="mt-3 flex flex-wrap gap-1.5" role="group" aria-label="加上风格">
          {STYLE_CHIPS.map((chip) => {
            const on = hasStyle(text, chip.words)
            return (
              <button
                key={chip.label}
                type="button"
                aria-pressed={on}
                title={on ? `从描述里去掉「${chip.words}」` : `在描述末尾加上「${chip.words}」`}
                onClick={() => onPatch((f) => ({ prompt: toggleStyle(f.prompt, chip.words) }))}
                className={cn(
                  'hit h-7 rounded-full px-3 text-[13px] leading-none transition-colors cursor-pointer',
                  on ? 'bg-brand-tint font-semibold text-brand-deep' : 'bg-white text-navy-2 ring-1 ring-inset ring-mist-2 hover:text-navy hover:ring-mist-3',
                )}
              >
                {chip.label}
              </button>
            )
          })}
        </div>
      </section>

      {models.length > 0 && (
        <section aria-label="模型">
          <SectionLabel>模型</SectionLabel>
          <ModelPicker models={models} value={model?.id ?? ''} onChange={(id) => onPatch({ model: id })} />
        </section>
      )}

      {model &&
        fieldsOf(kind, model, form).map((field) => (
          <FieldEditor
            key={field.key}
            field={field}
            onChange={(v) => {
              if (field.key === 'ratio') onPatch({ ratio: v })
              else if (field.key === 'resolution') onPatch({ resolution: v })
              else if (field.key === 'count') onPatch({ count: Number(v) })
              else onPatch({ seconds: Number(v) })
            }}
          />
        ))}
    </div>
  )
}

/** 面板底部的生成按钮：写明这次用多少额度；不能点时说明原因 */
export function SubmitBar({
  units,
  block,
  error,
  submitting,
  onSubmit,
  className,
}: {
  units: number
  block: SubmitBlock | null
  error: { text: string; toPlan: boolean } | null
  submitting: boolean
  onSubmit: () => void
  className?: string
}) {
  const planLink = (
    <Link to="/plan" className="ml-1 whitespace-nowrap font-medium text-brand hover:text-brand-deep">
      去看套餐
    </Link>
  )
  // 额度不够、套餐到期是要商家自己去处理的事（去升级、去续费），用橙色；缺描述、缺图、今天的上限只是说明
  const turn = block?.code === 'quota' || block?.code === 'expired'
  return (
    <div className={className}>
      {error && (
        <Notice kind="error" className="mb-2.5">
          {error.text}
          {error.toPlan && planLink}
        </Notice>
      )}
      {block && block.code !== 'loading' && (
        <p id="gen-submit-why" className={cn('mb-2 text-[12px] leading-[18px]', turn ? 'text-sun-deep' : 'text-navy-2')}>
          {block.text}
          {block.toPlan && planLink}
        </p>
      )}
      <span className="block" title={block?.text}>
        <Button size="lg" block disabled={!!block} loading={submitting} aria-describedby={block ? 'gen-submit-why' : undefined} onClick={onSubmit}>
          {units > 0 ? (
            <>
              生成 · 用 <span className="sky-num">{units}</span> 点
            </>
          ) : (
            '生成'
          )}
        </Button>
      </span>
    </div>
  )
}
