/**
 * 输入框：多行自动长高，回车发送、Shift 加回车换行；左边附件，右边发送（回复中变成停止）；输入 `/` 弹出快捷指令。
 *
 * 来源：assistant-ui（https://github.com/assistant-ui/assistant-ui），MIT 许可证。
 * 改自 packages/ui/src/components/react/assistant-ui/elements/thread.aui.tsx 的 Composer、ComposerAction，
 * 附件区参照 attachment.aui.tsx，快捷指令菜单参照 composer-trigger-popover.aui.tsx 的列表和键盘操作。
 * 改动：附件不走它的上传适配器，直接用本项目的素材库（选已有的，或上传进素材库再带上）；
 * 快捷指令是一份固定的前端清单，选中只填字不发送，所以没有用它的触发器适配器。
 */

import { ComposerPrimitive, useAui, useAuiState } from '@assistant-ui/react'
import * as Popover from '@radix-ui/react-popover'
import { useQueryClient } from '@tanstack/react-query'
import { ArrowUp, Images, Loader2, Paperclip, Square, Upload, X } from 'lucide-react'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'

import { toast } from '@/components/ui/feedback'
import { api } from '@/lib/api'
import { assetKindForFile, isAbortError, uploadErrorMessage, validateAssetFile } from '@/lib/assets'
import { cn } from '@/lib/cn'
import type { Asset } from '@/lib/studio'
import { studioKeys } from '@/lib/studioQueries'

import { AssetPicker, AttachmentThumb, toAssetRef } from './AssetPicker'
import { MAX_ATTACHMENTS, MAX_TEXT, useAssistantUi } from './runtime'
import { caretAfterFill, matchSlash, slashQuery, type SlashCommand } from './slash'

/** 快到上限时才显示字数 */
const COUNT_FROM = MAX_TEXT - 50

const ICON_BUTTON =
  'pressable hit flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-navy-2 hover:bg-ground-2 hover:text-navy disabled:cursor-not-allowed disabled:opacity-40 cursor-pointer'

export function Composer({ placeholder }: { placeholder: string }) {
  const aui = useAui()
  const qc = useQueryClient()
  const { chat, phase, attachments, setAttachments, building } = useAssistantUi()
  const text = useAuiState((s) => s.composer.text)
  const running = chat.busy
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const uploadAbort = useRef<AbortController | null>(null)
  const formRef = useRef<HTMLFormElement>(null)
  const attachRef = useRef<HTMLButtonElement>(null)
  const [menuOpen, setMenuOpen] = useState(false)
  // 附件菜单离按钮多远：要越过输入框的上沿，不盖住正在写的字。输入框会长高，所以每次打开时现量
  const [menuOffset, setMenuOffset] = useState(8)
  const openMenu = (open: boolean) => {
    if (open && formRef.current && attachRef.current) {
      setMenuOffset(Math.max(8, attachRef.current.getBoundingClientRect().top - formRef.current.getBoundingClientRect().top + 8))
    }
    setMenuOpen(open)
  }
  const [pickerOpen, setPickerOpen] = useState(false)
  const [uploading, setUploading] = useState(0)

  // 换对话、离开页面时，没传完的图不再往下传
  useEffect(() => () => uploadAbort.current?.abort(), [])

  // ───── 快捷指令 ─────
  const query = slashQuery(text)
  const commands = query === null ? [] : matchSlash(query)
  const [active, setActive] = useState(0)
  const [dismissed, setDismissed] = useState<string | null>(null)
  const slashOpen = commands.length > 0 && dismissed !== text && !building
  useEffect(() => setActive(0), [query])

  const pick = (cmd: SlashCommand) => {
    aui.composer.setText(cmd.fill)
    const at = caretAfterFill(cmd.fill)
    // 等输入框拿到新的字再放光标
    requestAnimationFrame(() => {
      const el = inputRef.current
      if (!el) return
      el.focus({ preventScroll: true })
      el.setSelectionRange(at, at)
    })
  }

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (!slashOpen || e.nativeEvent.isComposing) return
    // 菜单开着时，上下键选、回车或 Tab 填入、Esc 收起；preventDefault 之后输入框自己的回车发送就不会触发
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((i) => (i + (e.key === 'ArrowDown' ? 1 : commands.length - 1)) % commands.length)
    } else if (e.key === 'Enter' || e.key === 'Tab') {
      e.preventDefault()
      pick(commands[Math.min(active, commands.length - 1)])
    } else if (e.key === 'Escape') {
      e.preventDefault()
      setDismissed(text)
    }
  }

  // ───── 附件 ─────
  const room = MAX_ATTACHMENTS - attachments.length - uploading
  const canAttach = phase !== 'building' && !building

  const onFiles = async (files: File[]) => {
    if (!files.length) return
    const media: File[] = []
    for (const file of files) {
      const kind = assetKindForFile(file)
      const reason = kind === 'image' || kind === 'video' ? validateAssetFile(file) : '对话里只能带图片（jpg、png、webp）或视频（mp4、mov）。'
      if (reason) toast.error(`${file.name}：${reason}`)
      else media.push(file)
    }
    const take = media.slice(0, Math.max(0, room))
    if (media.length > take.length) toast.error(`一句话最多带 ${MAX_ATTACHMENTS} 个图片或视频，多出来的没有带上`)
    if (!take.length) return
    const ctrl = new AbortController()
    uploadAbort.current = ctrl
    setUploading((n) => n + take.length)
    let next = attachments
    for (const file of take) {
      try {
        // 传进素材库再带上：对话里的图片、视频和素材库是同一份，之后做内容也能用
        const asset = await api.upload<Asset>('/assets', file, undefined, ctrl.signal)
        next = [...next, toAssetRef(asset)]
        setAttachments(next)
      } catch (e) {
        if (!isAbortError(e)) toast.error(`${file.name}：${uploadErrorMessage(e)}`)
      } finally {
        setUploading((n) => Math.max(0, n - 1))
      }
    }
    void qc.invalidateQueries({ queryKey: studioKeys.assets })
  }

  const count = text.length
  const canSend = !!text.trim() && !running && !building && uploading === 0

  return (
    <>
    <ComposerPrimitive.Root
      ref={formRef}
      className={cn(
        'relative cursor-text rounded-3xl bg-white shadow-float-sm transition-shadow duration-150',
        // 回复中外沿是流光（只表示 AI 此刻正在干活），停了就回到静态；平时聚焦用一圈品牌蓝
        running ? 'tech-beam is-live' : 'focus-within:ring-2 focus-within:ring-brand',
        building && 'bg-brand-wash shadow-none ring-1 ring-inset ring-mist',
      )}
    >
      {slashOpen && (
        <div
          role="listbox"
          aria-label="快捷指令"
          className="absolute bottom-full left-0 z-float mb-2 w-[min(100%,380px)] overflow-hidden rounded-2xl bg-white p-1.5 shadow-pop animate-fade-in"
        >
          {commands.map((cmd, i) => (
            <button
              key={cmd.name}
              type="button"
              role="option"
              aria-selected={i === active}
              // 按下时不让输入框失焦
              onMouseDown={(e) => e.preventDefault()}
              onMouseEnter={() => setActive(i)}
              onClick={() => pick(cmd)}
              className={cn('flex min-h-10 w-full items-center gap-3 rounded-xl px-3 py-1.5 text-left cursor-pointer', i === active ? 'bg-brand-wash' : 'hover:bg-ground')}
            >
              <span className="shrink-0 text-[14px] font-semibold leading-5 text-navy">{cmd.name}</span>
              <span className="min-w-0 flex-1 truncate text-right text-[13px] leading-5 text-navy-3">{cmd.hint}</span>
            </button>
          ))}
          <p className="px-3 pb-1 pt-1.5 text-[12px] leading-[18px] text-navy-3">选中只是把话填进输入框，改好了再发</p>
        </div>
      )}

      {(attachments.length > 0 || uploading > 0) && (
        <ul className="flex flex-wrap gap-2 px-3 pt-3" aria-label="这句话要带的图片和视频">
          {attachments.map((a) => (
            <li key={a.id} className="relative h-14 w-14 overflow-hidden rounded-xl bg-ground-2">
              <AttachmentThumb item={a} />
              <button
                type="button"
                aria-label={a.kind === 'video' ? '不带这段视频' : '不带这张图'}
                title={a.kind === 'video' ? '不带这段视频' : '不带这张图'}
                onClick={() => setAttachments(attachments.filter((x) => x.id !== a.id))}
                className="hit absolute right-1 top-1 flex h-5 w-5 items-center justify-center rounded-full bg-navy/70 text-white hover:bg-navy cursor-pointer"
              >
                <X className="h-3 w-3" strokeWidth={3} aria-hidden />
              </button>
            </li>
          ))}
          {Array.from({ length: uploading }).map((_, i) => (
            <li key={`up-${i}`} className="flex h-14 w-14 items-center justify-center rounded-xl bg-ground-2" role="status" aria-label="正在上传">
              <Loader2 className="h-4 w-4 animate-spin text-navy-3" aria-hidden />
            </li>
          ))}
        </ul>
      )}

      <ComposerPrimitive.Input
        ref={inputRef}
        placeholder={placeholder}
        aria-label="输入消息"
        autoFocus
        minRows={1}
        maxRows={8}
        maxLength={MAX_TEXT}
        enterKeyHint="send"
        // 菜单开着时 Esc 只收起菜单，不去停正在进行的回复
        cancelOnEscape={!slashOpen}
        // 粘贴进来的文件交给下面的 onPaste，走素材库
        addAttachmentOnPaste={false}
        onKeyDown={onKeyDown}
        onPaste={(e) => {
          const files = Array.from(e.clipboardData?.files ?? [])
          if (files.length && canAttach) {
            e.preventDefault()
            void onFiles(files)
          }
        }}
        className="block w-full resize-none bg-transparent px-4 pb-1 pt-3.5 text-[16px] leading-6 text-navy placeholder:text-navy-3 focus:outline-none focus-visible:outline-none disabled:cursor-not-allowed sm:text-[15px]"
      />

      <div className="flex items-center justify-between gap-2 px-2 pb-2 pt-1">
        <div className="flex items-center">
          {canAttach && (
            <Popover.Root open={menuOpen} onOpenChange={openMenu}>
              <Popover.Trigger
                ref={attachRef}
                aria-label="带上图片或视频"
                title={room > 0 ? '带上图片或视频' : `一句话最多带 ${MAX_ATTACHMENTS} 个图片或视频`}
                disabled={room <= 0}
                className={ICON_BUTTON}
              >
                <Paperclip className="h-[18px] w-[18px]" aria-hidden />
              </Popover.Trigger>
              <Popover.Portal>
                <Popover.Content
                  side="top"
                  align="start"
                  sideOffset={menuOffset}
                  collisionPadding={8}
                  // 浮层在 React 里仍是表单的子节点：不拦一下，点它会被表单当成「点了空白处」把焦点抢回输入框
                  onMouseDown={(e) => e.stopPropagation()}
                  className="z-modal w-[236px] rounded-2xl bg-white p-1.5 shadow-pop animate-fade-in"
                >
                  <button
                    type="button"
                    onClick={() => {
                      setMenuOpen(false)
                      setPickerOpen(true)
                    }}
                    className="flex h-10 w-full items-center gap-2.5 rounded-xl px-2.5 text-left text-[14px] text-navy hover:bg-ground cursor-pointer"
                  >
                    <Images className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />
                    从素材库选
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setMenuOpen(false)
                      fileRef.current?.click()
                    }}
                    className="flex h-10 w-full items-center gap-2.5 rounded-xl px-2.5 text-left text-[14px] text-navy hover:bg-ground cursor-pointer"
                  >
                    <Upload className="h-4 w-4 shrink-0 text-navy-3" aria-hidden />
                    上传图片或视频
                  </button>
                  <p className="px-2.5 pb-1 pt-1.5 text-[12px] leading-[18px] text-navy-3">
                    一句话最多带 {MAX_ATTACHMENTS} 个，视频我会看其中几帧画面，听不到声音。
                    <br />
                    上传的会存进素材库。
                  </p>
                </Popover.Content>
              </Popover.Portal>
            </Popover.Root>
          )}
          <input
            ref={fileRef}
            type="file"
            accept=".jpg,.jpeg,.png,.webp,.mp4,.mov"
            multiple
            hidden
            onChange={(e) => {
              const files = Array.from(e.target.files ?? [])
              e.target.value = ''
              void onFiles(files)
            }}
          />
        </div>

        <div className="flex items-center gap-2">
          {count >= COUNT_FROM && (
            <span className={cn('tech-mono', count >= MAX_TEXT && 'text-danger-deep')} aria-live="polite">
              {count}/{MAX_TEXT}
            </span>
          )}
          {running && chat.runKind === 'reply' ? (
            <ComposerPrimitive.Cancel asChild>
              <button
                type="button"
                aria-label="停止"
                title="停止"
                className="pressable hit flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-navy text-white hover:bg-navy-hover cursor-pointer"
              >
                <Square className="h-3.5 w-3.5 fill-current" aria-hidden />
              </button>
            </ComposerPrimitive.Cancel>
          ) : (
            <ComposerPrimitive.Send asChild disabled={!canSend}>
              <button
                type="button"
                aria-label="发送"
                title="发送"
                className="pressable hit flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand text-white hover:bg-brand-deep disabled:cursor-not-allowed disabled:bg-brand-tint disabled:text-brand-ink cursor-pointer"
              >
                <ArrowUp className="h-5 w-5" strokeWidth={2.4} aria-hidden />
              </button>
            </ComposerPrimitive.Send>
          )}
        </div>
      </div>

    </ComposerPrimitive.Root>
      {/* 放在表单外面：弹窗里的点击不该被表单当成「点了空白处」 */}
      <AssetPicker
        open={pickerOpen}
        onOpenChange={setPickerOpen}
        room={Math.max(0, room)}
        taken={attachments.map((a) => a.id)}
        onPick={(items) => setAttachments([...attachments, ...items.filter((x) => !attachments.some((a) => a.id === x.id))].slice(0, MAX_ATTACHMENTS))}
      />
    </>
  )
}
