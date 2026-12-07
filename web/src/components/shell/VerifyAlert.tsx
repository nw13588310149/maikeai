import { ShieldAlert } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Sheet } from '@/components/ui/overlay'
import { platformName } from '@/lib/labels'
import type { Account } from '@/lib/types'

/**
 * 执行端碰到平台验证（验证码、短信验证）：脉客助手停在验证页面、把浏览器窗口放到了最前面，在等人处理。
 * 网页这边弹窗告诉商家去电脑上处理；验证完窗口自己消失。同一次验证点了「知道了」就不再弹。
 */
export function VerifyAlert({ accounts }: { accounts: Account[] | undefined }) {
  const [dismissed, setDismissed] = useState<number[]>([])
  const waiting = (accounts ?? []).filter((a) => a.current_job?.verify && !dismissed.includes(a.current_job.id))
  const first = waiting[0]
  if (!first || !first.current_job?.verify) return null
  const name = first.nickname || first.label || `账号 ${first.id}`
  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open && first.current_job) setDismissed((ids) => [...ids, first.current_job!.id])
      }}
      title="需要你验证一下"
      className="sm:w-[460px]"
      footer={
        <div className="flex justify-end">
          <Button variant="primary" onClick={() => first.current_job && setDismissed((ids) => [...ids, first.current_job!.id])}>
            知道了，我去处理
          </Button>
        </div>
      }
    >
      <div className="flex gap-3">
        <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-sun-wash text-sun-deep" aria-hidden>
          <ShieldAlert className="h-5 w-5" />
        </span>
        <div className="min-w-0 text-[14px] leading-6 text-navy">
          <p>
            {platformName(first.platform)}账号「{name}」{first.current_job.verify.doing || '做事'}时，{platformName(first.platform)}弹出了验证：
            <span className="font-medium">{first.current_job.verify.reason}</span>
          </p>
          <p className="mt-2 text-navy-2">
            脉客助手已经停在这个验证页面，并把浏览器窗口放到了电脑屏幕最前面。请到运行脉客助手的电脑上，直接在那个窗口里完成验证（拖滑块、输入手机收到的短信验证码等）。验证完会自动接着做刚才的事，不会跳过，也不会重新开始。
          </p>
          <p className="mt-2 text-[13px] text-navy-3">10 分钟内没有完成，这个号会先暂停，等你重新登录后再继续。</p>
          {waiting.length > 1 && <p className="mt-2 text-[13px] text-navy-3">另外还有 {waiting.length - 1} 个号也在等验证。</p>}
        </div>
      </div>
    </Sheet>
  )
}
