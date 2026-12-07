/**
 * 助手回复的 Markdown 渲染：段落、列表、加粗、链接、代码块、表格。
 *
 * 来源：assistant-ui（https://github.com/assistant-ui/assistant-ui），MIT 许可证。
 * 改自 packages/ui/src/components/react/assistant-ui/elements/markdown-text.tsx：
 * 保留了组件表的结构和代码块头部的复制按钮；样式从 shadcn / Tailwind 4 换成本项目的晴空蓝；
 * 去掉了图片的按来源放行（助手的回复不带图）；站内路径的链接改走前端路由。
 */

import type { TextMessagePartProps } from '@assistant-ui/react'
import { type CodeHeaderProps, MarkdownTextPrimitive, memoizeMarkdownComponents, useIsMarkdownCodeBlock } from '@assistant-ui/react-markdown'
import { Check, Copy } from 'lucide-react'
import { memo, useEffect, useRef, useState, type FC } from 'react'
import { Link } from 'react-router-dom'
import remarkGfm from 'remark-gfm'

import { cn } from '@/lib/cn'

/** 复制一段文字，成功后 `copied` 亮两秒（改自 packages/ui/src/hooks/use-copy-to-clipboard.ts） */
export function useCopy(duration = 2000) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<number>()
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const copy = (value: string) => {
    if (!value) return
    void navigator.clipboard?.writeText(value).then(
      () => {
        setCopied(true)
        window.clearTimeout(timer.current)
        timer.current = window.setTimeout(() => setCopied(false), duration)
      },
      () => undefined,
    )
  }
  return { copied, copy }
}

const CodeHeader: FC<CodeHeaderProps> = ({ language, code }) => {
  const { copied, copy } = useCopy()
  return (
    <div className="mt-3 flex items-center justify-between rounded-t-xl bg-ground-2 py-1 pl-3.5 pr-1.5">
      <span className="tech-mono lowercase">{language || '代码'}</span>
      <button
        type="button"
        aria-label={copied ? '已复制' : '复制代码'}
        title={copied ? '已复制' : '复制代码'}
        onClick={() => copy(code)}
        className="pressable hit flex h-7 w-7 items-center justify-center rounded-full text-navy-2 hover:bg-white hover:text-navy cursor-pointer"
      >
        {copied ? <Check className="h-3.5 w-3.5 text-ok" strokeWidth={3} aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
      </button>
    </div>
  )
}

const components = memoizeMarkdownComponents({
  h1: ({ className, ...props }) => <h1 className={cn('mb-2 mt-5 text-[18px] font-bold leading-7 text-navy first:mt-0 last:mb-0', className)} {...props} />,
  h2: ({ className, ...props }) => <h2 className={cn('mb-2 mt-5 text-[17px] font-bold leading-7 text-navy first:mt-0 last:mb-0', className)} {...props} />,
  h3: ({ className, ...props }) => <h3 className={cn('mb-1.5 mt-4 text-[16px] font-bold leading-6 text-navy first:mt-0 last:mb-0', className)} {...props} />,
  h4: ({ className, ...props }) => <h4 className={cn('mb-1 mt-3.5 text-[15px] font-semibold leading-6 text-navy first:mt-0 last:mb-0', className)} {...props} />,
  p: ({ className, ...props }) => <p className={cn('my-3 first:mt-0 last:mb-0', className)} {...props} />,
  a: ({ className, href, children, ...props }) => {
    const style = cn('font-medium text-brand underline hover:text-brand-deep', className)
    // 回复里的站内路径（契约第 22.3、25.1 节的写法）走前端路由，不整页刷新
    if (href?.startsWith('/')) {
      return (
        <Link to={href} className={style}>
          {children}
        </Link>
      )
    }
    return (
      <a href={href} target="_blank" rel="noreferrer" className={style} {...props}>
        {children}
      </a>
    )
  },
  // 引用不用彩色竖条（DESIGN.md 第 4 节），用一块浅底
  blockquote: ({ className, ...props }) => <blockquote className={cn('my-3 rounded-xl bg-ground px-4 py-2.5 text-navy-2', className)} {...props} />,
  ul: ({ className, ...props }) => <ul className={cn('my-3 ml-5 list-disc marker:text-mist-3 first:mt-0 last:mb-0 [&>li]:mt-1.5', className)} {...props} />,
  ol: ({ className, ...props }) => <ol className={cn('my-3 ml-5 list-decimal marker:text-navy-3 first:mt-0 last:mb-0 [&>li]:mt-1.5', className)} {...props} />,
  li: ({ className, ...props }) => <li className={cn('pl-0.5', className)} {...props} />,
  hr: ({ className, ...props }) => <hr className={cn('my-4 border-mist', className)} {...props} />,
  strong: ({ className, ...props }) => <strong className={cn('font-semibold text-navy', className)} {...props} />,
  // 表格放不下时只让表格自己横向滚，页面不跟着滚
  table: ({ className, ...props }) => (
    <div className="my-3 max-w-full overflow-x-auto rounded-xl bg-white ring-1 ring-inset ring-mist first:mt-0 last:mb-0">
      <table className={cn('w-full border-collapse text-[14px] leading-5', className)} {...props} />
    </div>
  ),
  th: ({ className, ...props }) => <th className={cn('whitespace-nowrap bg-ground px-3 py-2 text-left text-[12px] font-medium text-navy-3', className)} {...props} />,
  td: ({ className, ...props }) => <td className={cn('whitespace-nowrap border-t border-mist px-3 py-2 text-left text-navy', className)} {...props} />,
  pre: ({ className, ...props }) => <pre className={cn('overflow-x-auto rounded-b-xl bg-ground p-3.5 font-mono text-[13px] leading-5 text-navy', className)} {...props} />,
  code: function Code({ className, ...props }) {
    const isCodeBlock = useIsMarkdownCodeBlock()
    return <code className={cn(!isCodeBlock && 'rounded-md bg-ground-2 px-1.5 py-0.5 font-mono text-[0.9em]', className)} {...props} />
  },
  img: ({ alt }) => (alt ? <span>{alt}</span> : null),
  CodeHeader,
})

/**
 * 光标：正文还在流式输出时（容器上 data-status=running，所以选择器要写成「容器带这个属性、里面的最后一段」，不能用 data-[…]: 叠在前面：那样属性会落到段落上），跟在最后一段或最后一个列表项的末尾。
 * 三组类只差选择器。Tailwind 只认源码里完整写出来的类名，不能在运行时拼，所以写死在这里。
 */
const LIVE_CARET = cn(
  "[&[data-status=running]>p:last-child]:after:ml-0.5 [&[data-status=running]>p:last-child]:after:inline-block [&[data-status=running]>p:last-child]:after:h-[1.05em] [&[data-status=running]>p:last-child]:after:w-[2px] [&[data-status=running]>p:last-child]:after:translate-y-[3px] [&[data-status=running]>p:last-child]:after:animate-caret-blink [&[data-status=running]>p:last-child]:after:bg-brand [&[data-status=running]>p:last-child]:after:content-['']",
  "[&[data-status=running]>ul:last-child>li:last-child]:after:ml-0.5 [&[data-status=running]>ul:last-child>li:last-child]:after:inline-block [&[data-status=running]>ul:last-child>li:last-child]:after:h-[1.05em] [&[data-status=running]>ul:last-child>li:last-child]:after:w-[2px] [&[data-status=running]>ul:last-child>li:last-child]:after:translate-y-[3px] [&[data-status=running]>ul:last-child>li:last-child]:after:animate-caret-blink [&[data-status=running]>ul:last-child>li:last-child]:after:bg-brand [&[data-status=running]>ul:last-child>li:last-child]:after:content-['']",
  "[&[data-status=running]>ol:last-child>li:last-child]:after:ml-0.5 [&[data-status=running]>ol:last-child>li:last-child]:after:inline-block [&[data-status=running]>ol:last-child>li:last-child]:after:h-[1.05em] [&[data-status=running]>ol:last-child>li:last-child]:after:w-[2px] [&[data-status=running]>ol:last-child>li:last-child]:after:translate-y-[3px] [&[data-status=running]>ol:last-child>li:last-child]:after:animate-caret-blink [&[data-status=running]>ol:last-child>li:last-child]:after:bg-brand [&[data-status=running]>ol:last-child>li:last-child]:after:content-['']",
)

const MarkdownTextImpl: FC<Partial<TextMessagePartProps>> = () => (
  <MarkdownTextPrimitive
    remarkPlugins={[remarkGfm]}
    components={components}
    // 演示和真实后端都是一小段一小段推过来的，本身就有打字的节奏，不再叠一层平滑动画
    smooth={false}
    className={cn('min-w-0 max-w-[44em] break-words text-[15px] leading-[26px] text-navy', LIVE_CARET)}
  />
)

export const MarkdownText = memo(MarkdownTextImpl)
