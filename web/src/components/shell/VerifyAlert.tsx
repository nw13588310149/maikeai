import { ShieldAlert } from 'lucide-react'
import { useEffect, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Sheet } from '@/components/ui/overlay'
import { platformName } from '@/lib/labels'
import type { Account } from '@/lib/types'
import { addDismissed, clockText, readDismissed, saveDismissed, verifySecondsLeft, verifyWaits } from '@/lib/verify'

/** 每秒走一下的当前时间，倒计时用；不用时不走 */
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    setNow(Date.now())
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [active])
  return now
}

/**
 * 执行端碰到平台验证（验证码、短信验证）：脉客助手停在验证页面、把浏览器窗口放到了最前面，在等人处理。
 * 网页这边弹一次窗告诉商家去电脑上处理：
 *   几个号同时在等就一次列全，不一个接一个地弹；
 *   每个号写明还剩多久（过了时限这个号会先暂停）；
 *   同一次验证点了「知道了」就不再弹，刷新页面也不弹（记在这次会话里）；账号卡片上一直留着提示，验证完自己消失。
 */
export function VerifyAlert({ accounts }: { accounts: Account[] | undefined }) {
  const [dismissed, setDismissed] = useState<number[]>(() => readDismissed())
  const waits = verifyWaits(accounts)
  const unseen = waits.some((w) => !dismissed.includes(w.jobId))
  const now = useNow(unseen)
  if (!unseen) return null

  const close = () => {
    const next = addDismissed(dismissed, waits.map((w) => w.jobId))
    setDismissed(next)
    saveDismissed(next)
  }
  const where = [...new Set(waits.map((w) => (w.account.runner_name ? `「${w.account.runner_name}」` : '运行脉客助手的那台电脑')))].join('、')

  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) close()
      }}
      title={waits.length > 1 ? `有 ${waits.length} 个账号等你验证一下` : '需要你验证一下'}
      description="平台要确认是你本人。AI 已经停下，等你处理完再接着做。"
      className="sm:w-[480px]"
      footer={
        <div className="flex justify-end">
          <Button variant="primary" onClick={close}>
            知道了，我去处理
          </Button>
        </div>
      }
    >
      <ul className="space-y-2.5">
        {waits.map((w) => {
          const acc = w.account
          const name = acc.nickname || acc.label || `账号 ${acc.id}`
          const left = verifySecondsLeft(w.since, now, w.waitS)
          return (
            <li key={w.jobId} className="flex gap-3 rounded-xl bg-sun-wash p-3.5">
              <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white text-sun-deep" aria-hidden>
                <ShieldAlert className="h-5 w-5" />
              </span>
              <div className="min-w-0 flex-1 text-[14px] leading-[22px] text-navy">
                <p className="font-semibold">
                  {platformName(acc.platform)}账号「{name}」
                </p>
                <p>
                  {w.doing || '做事'}时，{platformName(acc.platform)}弹出了验证：<span className="font-medium">{w.reason}</span>
                </p>
                {left !== null && (
                  <p className="mt-0.5 text-[13px] leading-5 text-sun-deep" aria-live="off">
                    {left > 0 ? (
                      <>
                        还剩 <span className="sky-num">{clockText(left)}</span>，过了这个号会先暂停
                      </>
                    ) : (
                      '等得太久，这个号马上会先暂停'
                    )}
                  </p>
                )}
              </div>
            </li>
          )
        })}
      </ul>

      <ol className="mt-4 list-decimal space-y-1 pl-5 text-[14px] leading-[22px] text-navy">
        <li>到{where}上，浏览器窗口已经弹到屏幕最前面。</li>
        <li>直接在那个窗口里完成验证：拖滑块，或者输入手机收到的短信验证码。</li>
        <li>验证完不用回来点什么，AI 会接着做刚才的事，不跳过也不重来。</li>
      </ol>
      <p className="mt-3 text-[13px] leading-5 text-navy-3">
        现在处理不了也没关系：上面的时间走完还没有完成，这个号会先暂停，别的账号不受影响；之后在账号页重新登录就能接着用。如果验证出现得很频繁，建议把这个号每天的上限调低一些。
      </p>
    </Sheet>
  )
}
