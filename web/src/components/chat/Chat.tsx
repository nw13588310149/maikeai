/**
 * 对话里的小零件：真实步骤的清单。
 * 助手页的消息列表、输入框在 pages/assistant/ 里（用 assistant-ui 搭的）；官网首屏的对话在 pages/sky/SkyChat。
 */

import { Check, Loader2, X } from 'lucide-react'

import { cn } from '@/lib/cn'
import type { StreamStep } from '@/lib/studio'

/**
 * 真实步骤的清单：正在做的转圈，做完打勾，失败标红。只展示后端报上来的步骤。
 * `live=false`：这些步骤所在的流已经不在了（比如刷新过页面），还标着「正在做」的那一步其实停在半路，画成一个空圈。
 */
export function StepList({ steps, live = true, className }: { steps: StreamStep[]; live?: boolean; className?: string }) {
  if (!steps.length) return null
  return (
    <ol className={cn('space-y-1.5', className)}>
      {steps.map((s, index) => {
        const running = s.state === 'running' && live
        const halted = s.state === 'running' && !live
        return (
          // 同一种步骤在一次对话里会出现不止一次（比如建了两次），光用 s.key 会重复；步骤只往后加，带上序号就稳了
          <li key={`${s.key}-${index}`} className="tech-mono flex items-center gap-2">
            <span className="flex h-4 w-4 shrink-0 items-center justify-center" aria-hidden>
              {s.state === 'done' ? (
                <Check className="h-3.5 w-3.5 text-ok" strokeWidth={3} />
              ) : s.state === 'failed' ? (
                <X className="h-3.5 w-3.5 text-danger" strokeWidth={3} />
              ) : running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-brand" />
              ) : (
                <span className="h-2.5 w-2.5 rounded-full ring-[1.5px] ring-inset ring-mist-3" />
              )}
            </span>
            <span className={cn(running ? 'text-navy' : s.state === 'failed' ? 'text-danger-deep' : undefined)}>
              {s.label}
              {running && <span className="sr-only">，进行中</span>}
              {s.state === 'done' && <span className="sr-only">，已完成</span>}
              {s.state === 'failed' && <span>，没完成</span>}
              {halted && <span>，做到一半</span>}
            </span>
          </li>
        )
      })}
    </ol>
  )
}
