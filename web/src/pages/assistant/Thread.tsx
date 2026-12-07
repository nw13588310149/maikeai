/**
 * 对话区：消息列表、欢迎页、每条消息下面的操作、「回到最新」。
 *
 * 来源：assistant-ui（https://github.com/assistant-ui/assistant-ui），MIT 许可证。
 * 改自 packages/ui/src/components/react/assistant-ui/elements/thread.aui.tsx：
 * 保留了 Thread / ThreadMessage / AssistantMessage / AssistantActionBar / UserMessage / UserActionBar / EditComposer /
 * ThreadScrollToBottom / ThreadWelcome 的结构；去掉了工具调用、推理过程、语音、分支切换；
 * 按钮和提示换成本项目 components/ui 里的；卡片、步骤、附件、建议是我们自己的消息字段，从消息的 custom 里读。
 */

import { ActionBarPrimitive, ComposerPrimitive, MessagePrimitive, ThreadPrimitive, useAuiState } from '@assistant-ui/react'
import { ArrowDown, BarChart3, CalendarClock, Check, Copy, MessageCircleQuestion, PenLine, Pencil, RefreshCw } from 'lucide-react'
import { forwardRef, useState, type ButtonHTMLAttributes, type ComponentType, type ReactNode } from 'react'

import { BrandMark } from '@/components/brand/BrandMark'
import { StepList } from '@/components/chat/Chat'
import { ContentTile } from '@/components/studio/bits'
import { renderChatCard } from '@/components/studio/cards'
import { Button, LinkButton } from '@/components/ui/button'
import { Notice } from '@/components/ui/feedback'
import { Sheet } from '@/components/ui/overlay'
import { mediaUrl } from '@/lib/api'
import { cn } from '@/lib/cn'
import type { AssetRef } from '@/lib/studio'

import { AttachmentThumb } from './AssetPicker'
import { Composer } from './Composer'
import { MarkdownText } from './MarkdownText'
import { hasChange, useAssistantUi, type UiMessage } from './runtime'

const IS_DEMO = import.meta.env.VITE_DEMO === '1'

/** 访谈第一句的几个现成回答：还一句话都没说时给出来，点了直接发 */
const INTERVIEW_REPLIES = ['我开了一家咖啡店', '我做美甲美睫', '我开服装店', '我做健身私教', '我做家政保洁']

/** 空对话里的四个建议，各管一类事：改发布节奏、做一条内容、看战报、问个问题 */
const WELCOME: { icon: ComponentType<{ className?: string }>; text: string; kind: string }[] = [
  { icon: CalendarClock, text: '每天多发一条', kind: '改发布节奏' },
  { icon: PenLine, text: '做一条关于周末新品的图文', kind: '做一条内容' },
  { icon: BarChart3, text: '今天的战报', kind: '看团队做了什么' },
  { icon: MessageCircleQuestion, text: '团队现在怎么设置的', kind: '问个问题' },
]

const useRaw = () => useAuiState((s) => (s.message.metadata.custom as { raw: UiMessage }).raw)

/** 消息下面的小图标按钮：28 见方，手机上可点区域补到 44 */
const TinyButton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { label: string }>(function TinyButton(
  { label, className, children, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type="button"
      aria-label={label}
      title={label}
      className={cn(
        'pressable hit flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-navy-3 hover:bg-ground-2 hover:text-navy disabled:hidden cursor-pointer',
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  )
})

/** 点缩略图看大图 */
function Thumbs({ items }: { items: AssetRef[] }) {
  const [open, setOpen] = useState<AssetRef | null>(null)
  if (!items.length) return null
  return (
    <>
      <ul className="flex flex-wrap justify-end gap-1.5">
        {items.map((a) => (
          <li key={a.id}>
            <button
              type="button"
              aria-label={a.kind === 'video' ? '看视频' : '看大图'}
              onClick={() => setOpen(a)}
              className="pressable relative block h-16 w-16 overflow-hidden rounded-lg bg-ground-2 cursor-zoom-in"
            >
              <AttachmentThumb item={a} />
            </button>
          </li>
        ))}
      </ul>
      <Sheet open={!!open} onOpenChange={(v) => !v && setOpen(null)} title={open?.kind === 'video' ? '这句话带的视频' : '这句话带的图'} className="sm:w-[640px]">
        {open?.kind === 'video' ? (
          <video src={mediaUrl(open.url)} controls playsInline className="mx-auto block max-h-[64dvh] w-auto max-w-full rounded-xl bg-navy" />
        ) : (
          open && <img src={mediaUrl(open.url)} alt="" className="mx-auto block max-h-[64dvh] w-auto max-w-full rounded-xl" />
        )}
      </Sheet>
    </>
  )
}

function Suggestions({ items }: { items: string[] }) {
  const { chat, building } = useAssistantUi()
  if (!items.length) return null
  return (
    <div className="flex flex-wrap gap-2 pt-1">
      {items.map((text) => (
        <button
          key={text}
          type="button"
          disabled={chat.busy || building}
          onClick={() => void chat.send(text)}
          className="pressable hit min-h-8 rounded-full bg-white px-3.5 py-1 text-left text-[13px] font-medium leading-5 text-brand-deep ring-1 ring-inset ring-mist-2 hover:bg-brand-wash hover:ring-brand disabled:opacity-50 cursor-pointer"
        >
          {text}
        </button>
      ))}
    </div>
  )
}

function AssistantActionBar({ isLast, changed }: { isLast: boolean; changed: boolean }) {
  const copied = useAuiState((s) => s.message.isCopied)
  // 重新回答只给最后一条，而且它前面得有一句用户的话（开场白没有可重答的东西）；
  // 已经动了团队设置的回复不给：重答等于再改一次，想改回去用撤销
  const canReload =
    useAuiState((s) => s.message.isLast && s.thread.capabilities.reload && s.thread.messages[s.message.index - 1]?.role === 'user') && !changed
  return (
    <ActionBarPrimitive.Root
      hideWhenRunning
      autohide="never"
      // 手机上常显。宽屏上除了最后一条，悬停或键盘聚焦到这条消息时才出现；
      // 这时它不占位置，贴着消息的下沿浮在两条消息之间的空当里，免得每条回复下面都空出一行
      className={cn(
        '-ml-1.5 flex items-center gap-0.5',
        !isLast && 'lg:absolute lg:left-0 lg:top-full lg:!mt-0 lg:opacity-0 lg:transition-opacity lg:duration-150 lg:focus-within:opacity-100 lg:group-hover/msg:opacity-100',
      )}
    >
      <ActionBarPrimitive.Copy asChild>
        <TinyButton label={copied ? '已复制' : '复制'}>
          {copied ? <Check className="h-3.5 w-3.5 text-ok" strokeWidth={3} aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
        </TinyButton>
      </ActionBarPrimitive.Copy>
      {canReload && (
        <ActionBarPrimitive.Reload asChild>
          <TinyButton label="重新回答">
            <RefreshCw className="h-3.5 w-3.5" aria-hidden />
          </TinyButton>
        </ActionBarPrimitive.Reload>
      )}
    </ActionBarPrimitive.Root>
  )
}

function AssistantMessage() {
  const raw = useRaw()
  const isLast = useAuiState((s) => s.message.isLast)
  const { chat, phase } = useAssistantUi()
  const state = chat.state
  const steps = raw.steps ?? []
  const thinking = !!raw.live && !raw.text && !steps.length
  // 定位卡只有最后一张下面带「搭建我的团队」
  const lastBrandCardId = phase === 'card' ? [...(state?.messages ?? [])].reverse().find((m) => m.cards?.some((c) => c.type === 'brand_card'))?.id : undefined
  const startButton = (
    <div>
      <Button size="lg" loading={chat.busy} onClick={() => void chat.start()}>
        搭建我的团队
      </Button>
      <p className="mt-2.5 text-[14px] leading-6 text-navy-2">哪里说得不准，直接在下面告诉我，我改完再搭。</p>
    </div>
  )
  const building = !!raw.live && chat.runKind === 'build'
  const gift = state?.gift
  const text = raw.text ? <MessagePrimitive.Parts components={{ Text: MarkdownText }} /> : null

  return (
    <MessagePrimitive.Root data-role="assistant" className="group/msg flex gap-2.5 sm:gap-3" aria-busy={raw.live || undefined}>
      <BrandMark size={24} className="mt-[1px]" />
      <div className="relative min-w-0 flex-1 space-y-3">
        {steps.length > 0 && (
          <StepList steps={steps} live={!!raw.live} className="w-fit max-w-full rounded-xl bg-white px-3.5 py-2.5 ring-1 ring-inset ring-mist" />
        )}
        {thinking && (
          <p className="flex min-h-[26px] items-center gap-2.5 text-[14px] leading-[26px] text-navy-2">
            <span className="tech-pulse" aria-hidden />
            正在想
          </p>
        )}
        {text}

        {/* 搭建中：写好一条出现一条 */}
        {building && chat.arrivals.length > 0 && (
          <section aria-label="已经写好的图文" className="max-w-[560px]">
            <h3 className="text-[13px] font-medium leading-5 text-navy-2">已经写好的图文</h3>
            <div className="mt-2 grid grid-cols-3 gap-2 sm:gap-3">
              {chat.arrivals.map((content) => (
                <div key={content.id} className="animate-slide-up">
                  <ContentTile content={content} />
                </div>
              ))}
            </div>
          </section>
        )}

        {raw.cards?.map((card, i) => (
          <div key={`${raw.id}-${i}`} className="min-w-0 empty:hidden">
            {renderChatCard(card, {
              profile: state?.profile ?? null,
              arrivals: chat.arrivals,
              isLastBrandCard: raw.id === lastBrandCardId,
              brandFooter: startButton,
              brandCollapsible: phase !== 'card' || raw.id !== lastBrandCardId,
            })}
          </div>
        ))}

        {/* 搭到一半停下了：已经写好的留着，给一个接着搭的按钮 */}
        {raw.resume && (
          <div className="space-y-3">
            {!!gift?.content_ids.length && renderChatCard({ type: 'gift', content_ids: gift.content_ids, topic_count: gift.topic_count }, { profile: state?.profile ?? null, arrivals: chat.arrivals })}
            <p className="max-w-[44em] text-[15px] leading-[26px] text-navy">团队搭到一半停下了，已经做好的部分都留着，接着搭就行。</p>
            <Button onClick={() => void chat.start()}>接着搭</Button>
          </div>
        )}

        {raw.stopped && <p className="tech-mono">已停止{raw.text ? '' : '，还没来得及回答'}</p>}

        {!raw.live && !raw.resume && <AssistantActionBar isLast={isLast} changed={hasChange(raw)} />}
        {isLast && !chat.busy && !raw.resume && <Suggestions items={raw.suggestions ?? []} />}
      </div>
    </MessagePrimitive.Root>
  )
}

function UserMessage() {
  const raw = useRaw()
  return (
    <MessagePrimitive.Root data-role="user" className="group/msg flex flex-col items-end gap-1.5">
      <Thumbs items={raw.attachments ?? []} />
      <div className="flex max-w-[88%] items-center gap-1 sm:max-w-[80%]">
        <ActionBarPrimitive.Root
          hideWhenRunning
          autohide="never"
          className="flex shrink-0 lg:opacity-0 lg:transition-opacity lg:duration-150 lg:focus-within:opacity-100 lg:group-hover/msg:opacity-100"
        >
          <ActionBarPrimitive.Edit asChild>
            <TinyButton label="改一下重新发">
              <Pencil className="h-3.5 w-3.5" aria-hidden />
            </TinyButton>
          </ActionBarPrimitive.Edit>
        </ActionBarPrimitive.Root>
        <p className="min-w-0 whitespace-pre-wrap break-words rounded-2xl rounded-tr-md bg-brand px-4 py-2.5 text-[15px] leading-[26px] text-white">{raw.text}</p>
      </div>
    </MessagePrimitive.Root>
  )
}

/** 编辑一条已经发出去的话：改完重新回答，它后面的消息会被换掉 */
function EditComposer() {
  return (
    <MessagePrimitive.Root data-role="user" className="flex justify-end">
      <ComposerPrimitive.Root className="w-full max-w-[88%] cursor-text rounded-2xl bg-white p-2 ring-2 ring-inset ring-brand sm:max-w-[80%]">
        <ComposerPrimitive.Input
          autoFocus
          maxLength={500}
          minRows={1}
          maxRows={8}
          aria-label="修改这句话"
          className="block w-full resize-none bg-transparent px-2.5 py-1.5 text-[16px] leading-6 text-navy focus:outline-none focus-visible:outline-none sm:text-[15px]"
        />
        <div className="mt-1 flex flex-wrap items-center justify-between gap-2 pl-2.5">
          <span className="text-[12px] leading-[18px] text-navy-3">改完会重新回答，后面的消息会被换掉</span>
          <span className="ml-auto flex items-center gap-2">
            <ComposerPrimitive.Cancel asChild>
              <Button variant="ghost" size="sm">
                取消
              </Button>
            </ComposerPrimitive.Cancel>
            <ComposerPrimitive.Send asChild>
              <Button variant="secondary" size="sm">
                重新发
              </Button>
            </ComposerPrimitive.Send>
          </span>
        </div>
      </ComposerPrimitive.Root>
    </MessagePrimitive.Root>
  )
}

function ThreadMessage() {
  const role = useAuiState((s) => s.message.role)
  const isEditing = useAuiState((s) => s.message.composer.isEditing)
  if (isEditing) return <EditComposer />
  return role === 'user' ? <UserMessage /> : <AssistantMessage />
}

/** 空对话：一句带店名的问候，四个能直接发的建议 */
function Welcome({ shopName }: { shopName: string }) {
  const { chat } = useAssistantUi()
  return (
    <div className="mx-auto w-full max-w-[640px] py-6">
      <h2 className="sky-display text-center text-[24px] leading-9 text-navy [text-wrap:balance] sm:text-[30px] sm:leading-[42px]">
        {shopName ? `${shopName}，今天想让团队做点什么？` : '今天想让团队做点什么？'}
      </h2>
      <p className="mt-2 text-center text-[14px] leading-[22px] text-navy-2">说一句话就行。下面四句可以直接点。</p>
      <ul className="mt-7 grid grid-cols-1 gap-3 sm:grid-cols-2">
        {WELCOME.map(({ icon: Icon, text, kind }) => (
          <li key={text}>
            <button
              type="button"
              disabled={chat.busy}
              onClick={() => void chat.send(text)}
              className="card pressable flex h-full w-full items-center gap-3 p-4 text-left hover:shadow-float disabled:opacity-60 cursor-pointer"
            >
              <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-tint text-brand" aria-hidden>
                <Icon className="h-5 w-5" />
              </span>
              <span className="min-w-0">
                <span className="block text-[15px] font-semibold leading-6 text-navy">{text}</span>
                <span className="block text-[13px] leading-5 text-navy-3">{kind}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** 出错的提示：说清楚发生了什么，给出路（额度用完、套餐到期去套餐页；其余可以关掉重发） */
function ErrorNotice() {
  const { chat } = useAssistantUi()
  const error = chat.streamError
  if (!error || error.code === 'cannot_rewind') return null
  const toPlan = error.code === 'ai_quota_exceeded' ? '看套餐' : error.code === 'subscription_required' ? '去续费' : null
  const hint = error.code === 'network' ? '刚才那句话已经放回输入框，网络好了再发一次。' : ''
  return (
    <Notice
      kind={toPlan ? 'warning' : 'error'}
      className="mb-2.5"
      action={
        <span className="flex items-center gap-1.5">
          {toPlan && (
            <LinkButton to="/plan" size="sm" variant="outline">
              {toPlan}
            </LinkButton>
          )}
          <Button size="sm" variant="ghost" onClick={chat.dismissError}>
            知道了
          </Button>
        </span>
      }
    >
      {error.message}
      {hint && ` ${hint}`}
    </Notice>
  )
}

const PLACEHOLDER: Record<string, string> = {
  interview: '比如：我在小区门口开了家花店',
  card: '定位哪里不准，直接告诉我',
  building: '团队搭好就能继续聊',
  ready: '想改什么、做什么，直接说。输入 / 看指令',
}

export function ThreadView({ shopName, header }: { shopName: string; header?: ReactNode }) {
  const { chat, phase, building } = useAssistantUi()
  const count = useAuiState((s) => s.thread.messages.length)
  const welcome = count === 0 && phase === 'ready' && !chat.loading
  const started = !!chat.state?.messages.some((m) => m.role === 'user')

  return (
    <ThreadPrimitive.Root className="flex min-h-0 flex-1 flex-col">
      {header}
      {/* 空对话时铺一层网格和一团光晕（DESIGN.md 第 11 节）；有了消息就收掉，保持干净 */}
      <div className={cn('relative min-h-0 flex-1', welcome && 'tech-grid')}>
        {welcome && <span aria-hidden className="tech-glow left-1/2 top-[6%] h-[300px] w-[560px] -translate-x-1/2" />}
        <ThreadPrimitive.Viewport className="absolute inset-0 overflow-y-auto overflow-x-hidden overscroll-contain px-4 lg:px-8">
          <div className={cn('mx-auto flex min-h-full w-full max-w-[760px] flex-col', welcome ? 'justify-center' : 'pb-6 pt-5')}>
            {welcome ? (
              <Welcome shopName={shopName} />
            ) : (
              <div className="flex flex-col gap-7" role="log" aria-live="polite" aria-relevant="additions">
                <ThreadPrimitive.Messages>{() => <ThreadMessage />}</ThreadPrimitive.Messages>
                {phase === 'interview' && !started && !chat.busy && (
                  <div className="pl-[34px] sm:pl-9">
                    <Suggestions items={INTERVIEW_REPLIES} />
                  </div>
                )}
              </div>
            )}
          </div>
        </ThreadPrimitive.Viewport>
        {/* 往上翻看历史时不会被新内容拉回底部，这里给一个回去的入口 */}
        <ThreadPrimitive.ScrollToBottom asChild>
          <button
            type="button"
            className="pressable absolute bottom-3 right-4 flex h-9 items-center gap-1.5 rounded-full bg-white pl-3 pr-3.5 text-[13px] font-medium text-navy shadow-float-sm hover:text-brand disabled:hidden lg:right-8 cursor-pointer"
          >
            <ArrowDown className="h-4 w-4" aria-hidden />
            回到最新
          </button>
        </ThreadPrimitive.ScrollToBottom>
      </div>

      <div className="shrink-0 px-4 pb-3 pt-1 lg:px-8 lg:pb-4">
        <div className="mx-auto w-full max-w-[760px]">
          <ErrorNotice />
          <Composer placeholder={building ? PLACEHOLDER.building : PLACEHOLDER[phase]} />
          <p className="mt-2 text-center text-[12px] leading-[18px] text-navy-3">
            {IS_DEMO ? '演示模式：回复来自内置规则，不是真实的 AI' : '每次改动我都会说清改了什么，不合适可以撤销'}
          </p>
        </div>
      </div>
    </ThreadPrimitive.Root>
  )
}
