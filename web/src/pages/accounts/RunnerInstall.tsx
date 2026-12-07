/**
 * 装脉客助手：四步（下载、解压安装、填配对码连接、等它连上），加上那句关于 Windows 安全确认的实话（契约 24.6），
 * 以及它会做什么、不会做什么。
 * 接入向导第一步和「脉客助手」页签共用。
 * 配对码由这里申请；过期了自动换新码。上线检测由调用方轮询 GET /runners。
 * `active` 为假时不申请配对码（页签里平时摆着的安装说明），点了下载或「拿配对码」再通过 `onStart` 让调用方打开。
 */
import { Ban, Check, Copy, Download } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'

import { buttonClass, Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/feedback'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { formatPairCode } from '@/lib/format'
import { showApiError, useRunnerDownload } from '@/lib/queries'
import type { RunnerDownloadFile, RunnerMacDownload, RunnerPairCode } from '@/lib/types'
import { copyText } from '@/pages/me/Help'

import { Callout } from './bits'
import { fileSizeLabel, pairCodeExpired } from './connect'

export const WINDOWS_TRUTH = 'Windows 可能会弹出一次安全确认，这是因为安装包还没有做数字签名，选择『仍要运行』即可'
export const MAC_TRUTH = '第一次打开如果提示「无法验证开发者」，是因为安装包还没有苹果的签名。按住 Control 再点「安装」，选择「打开」'

function hostOs(): 'mac' | 'windows' | 'other' {
  if (typeof navigator === 'undefined') return 'other'
  const nav = navigator as Navigator & { userAgentData?: { platform?: string } }
  const platform = `${nav.userAgentData?.platform || ''} ${navigator.platform || ''} ${navigator.userAgent || ''}`
  if (/mac/i.test(platform)) return 'mac'
  if (/win/i.test(platform)) return 'windows'
  return 'other'
}

const COPIED_TEXT = '配对码已复制，安装时会自动填好'

export function RunnerInstall({
  active,
  waitingText = '装好之后这里会自动往下走，不用刷新。',
  facts = true,
  onStart,
}: {
  active: boolean
  waitingText?: string
  /** 是否在步骤下面带上「会做什么、不会做什么」。页签里这一块放在旁边的卡片里，传 false。 */
  facts?: boolean
  /** `active` 为假时，点了下载或「拿配对码」会调它。 */
  onStart?: () => void
}) {
  const downloadQ = useRunnerDownload()
  const download = downloadQ.data as RunnerDownloadFile | undefined
  const [code, setCode] = useState<RunnerPairCode | null>(null)
  const [renewed, setRenewed] = useState(false)
  const [failed, setFailed] = useState(false)
  const busyRef = useRef(false)
  const copiedOnceRef = useRef(false)
  const copyWhenReadyRef = useRef(false)

  const fetchCode = useCallback(async (isRenew: boolean) => {
    if (busyRef.current) return
    busyRef.current = true
    try {
      const res = await api.post<RunnerPairCode>('/runners/pair-codes', {})
      setCode(res)
      setRenewed(isRenew)
      setFailed(false)
      copiedOnceRef.current = false
    } catch (e) {
      setFailed(true)
      showApiError(e)
    } finally {
      busyRef.current = false
    }
  }, [])

  useEffect(() => {
    if (active && !code && !failed) void fetchCode(false)
  }, [active, code, failed, fetchCode])

  // 配对码到期时自动换新码，不让商家对着一个已经失效的码操作
  useEffect(() => {
    if (!active || !code) return
    const t = window.setInterval(() => {
      if (pairCodeExpired(code.expires_at)) void fetchCode(true)
    }, 5_000)
    return () => window.clearInterval(t)
  }, [active, code, fetchCode])

  const formatted = code ? formatPairCode(code.code) : ''
  const host = hostOs()
  const url = download?.windows_url || ''
  const meta = [download?.version ? `v${download.version}` : '', fileSizeLabel(download?.size)].filter(Boolean).join(' · ')
  const macFiles = (download?.mac ?? []).filter((item): item is RunnerMacDownload => (item.arch === 'arm64' || item.arch === 'x64') && !!item.url)
  const arm = macFiles.find((item) => item.arch === 'arm64')
  const intel = macFiles.find((item) => item.arch === 'x64')
  const ready = Boolean(url || arm || intel)
  const macAsButtons = host !== 'windows' || !url
  const windowsAsButton = Boolean(url) && (host !== 'mac' || (!arm && !intel))
  const truth = host === 'mac' ? MAC_TRUTH : host === 'windows' ? WINDOWS_TRUTH : `${WINDOWS_TRUTH}。用 Mac 的话，${MAC_TRUTH}`

  // 点下载时配对码还没取到：等取到了再复制
  useEffect(() => {
    if (!formatted || !copyWhenReadyRef.current) return
    copyWhenReadyRef.current = false
    copiedOnceRef.current = true
    void copyText(formatted, COPIED_TEXT)
  }, [formatted])

  const onDownloadClick = () => {
    if (formatted) {
      if (!copiedOnceRef.current) {
        copiedOnceRef.current = true
        void copyText(formatted, COPIED_TEXT)
      }
      return
    }
    copyWhenReadyRef.current = true
    if (!active) onStart?.()
  }

  return (
    <div className="space-y-5">
      <ol>
        <Step n={1} title="下载安装包">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            {downloadQ.isLoading ? (
              <span className="inline-flex h-11 items-center gap-2 text-[14px] text-navy-2">
                <Spinner /> 正在取安装包信息
              </span>
            ) : ready ? (
              <>
                {windowsAsButton && (
                  <a href={url} download className={buttonClass('primary', 'lg')} onClick={onDownloadClick}>
                    <Download className="h-4 w-4" aria-hidden />
                    下载 Windows 版
                  </a>
                )}
                {windowsAsButton && meta && <span className="num text-[13px] text-navy-3">{meta}</span>}
                {macAsButtons && arm && (
                  <a href={arm.url} download className={buttonClass(windowsAsButton ? 'outline' : 'primary', 'lg')} onClick={onDownloadClick}>
                    <Download className="h-4 w-4" aria-hidden />
                    下载 Apple 芯片版
                  </a>
                )}
                {macAsButtons && arm && fileSizeLabel(arm.size) && (
                  <span className="num text-[13px] text-navy-3">{fileSizeLabel(arm.size)}</span>
                )}
                {macAsButtons && intel && (
                  <a href={intel.url} download className={buttonClass(arm || windowsAsButton ? 'outline' : 'primary', 'lg')} onClick={onDownloadClick}>
                    <Download className="h-4 w-4" aria-hidden />
                    下载 Intel 版
                  </a>
                )}
                {macAsButtons && intel && fileSizeLabel(intel.size) && (
                  <span className="num text-[13px] text-navy-3">{fileSizeLabel(intel.size)}</span>
                )}
              </>
            ) : (
              <span className="inline-flex h-11 items-center rounded-xl bg-ground px-4 text-[14px] text-navy-2">安装包还没准备好</span>
            )}
            {!downloadQ.isLoading && !ready && (
              <span className="text-[13px] leading-5 text-navy-2">
                {host === 'mac'
                  ? '已经装过的，打开「应用程序」里的「脉客助手」，双击「状态」。要换配对码就再运行一次「安装」。'
                  : '已经装过脉客助手的，从开始菜单打开「脉客助手」，点「重新配对」，填第 3 步的配对码。'}
              </span>
            )}
          </div>
          {ready && host === 'mac' && (
            <p className="mt-2 text-[13px] leading-5 text-navy-2">
              2020 年以后的 Mac 多数是 Apple 芯片。不确定的话，点左上角苹果菜单，打开「关于本机」，看芯片或处理器。
            </p>
          )}
          {ready && host === 'windows' && (arm || intel) && (
            <p className="mt-2 text-[13px] leading-5 text-navy-2">
              用 Mac 安装的话，
              {arm && (
                <a href={arm.url} download className="font-medium text-brand hover:text-brand-deep" onClick={onDownloadClick}>
                  下载 Apple 芯片版
                </a>
              )}
              {arm && intel && '，或'}
              {intel && (
                <a href={intel.url} download className="font-medium text-brand hover:text-brand-deep" onClick={onDownloadClick}>
                  下载 Intel 版
                </a>
              )}
              。
            </p>
          )}
          {ready && host === 'mac' && url && (
            <p className="mt-2 text-[13px] leading-5 text-navy-2">
              用 Windows 安装的话，
              <a href={url} download className="font-medium text-brand hover:text-brand-deep" onClick={onDownloadClick}>
                下载 Windows 版
              </a>
              {meta ? <span className="num text-navy-3">（{meta}）</span> : null}。
            </p>
          )}
          {download?.notes && <p className="mt-2 text-[13px] leading-5 text-navy-3">这一版更新：{download.notes}</p>}
        </Step>

        <Step n={2} title="解压，双击里面的「安装」">
          <p className="text-[13px] leading-5 text-navy-2">电脑上要先有 Chrome 或 Edge。{truth}。</p>
        </Step>

        <Step n={3} title="在弹出的窗口里点「连接」">
          {active ? (
            <div className="rounded-xl bg-brand-wash p-4">
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
                <div className="min-w-0">
                  <div className="text-[13px] leading-5 text-navy-2">配对码</div>
                  <div className="mt-1 flex min-h-[36px] items-center" aria-live="polite">
                    {formatted ? (
                      <span className="sky-num select-all text-[30px] leading-9 tracking-[0.04em] text-navy">{formatted}</span>
                    ) : failed ? (
                      <Button size="sm" variant="outline" onClick={() => void fetchCode(false)}>
                        重新取配对码
                      </Button>
                    ) : (
                      <span className="inline-flex items-center gap-2 text-[14px] text-navy-2">
                        <Spinner label="正在取配对码" /> 正在取配对码
                      </span>
                    )}
                  </div>
                </div>
                {formatted && (
                  <Button variant="outline" size="sm" icon={<Copy className="h-3.5 w-3.5" />} onClick={() => void copyText(formatted, '配对码已复制')}>
                    复制
                  </Button>
                )}
              </div>
              <p className="mt-2 text-[13px] leading-5 text-navy-2">
                点下载时已经替你复制好，安装窗口会自动填上；没填上就照着输。10 分钟内有效，过期会自动换一个新的。
              </p>
            </div>
          ) : (
            <p className="text-[13px] leading-5 text-navy-2">
              配对码在点下载之后出现在这里，安装窗口会自动填上。
              {onStart && (
                <>
                  已经下载过？
                  <button type="button" onClick={onStart} className="font-medium text-brand hover:text-brand-deep cursor-pointer">
                    直接拿配对码
                  </button>
                </>
              )}
            </p>
          )}
        </Step>

        <Step n={4} title="回到这个页面" last>
          {active ? (
            <p className="flex items-start gap-2 text-[13px] leading-5 text-navy-2" role="status">
              <Spinner className="mt-[3px] h-3.5 w-3.5 shrink-0 text-brand" label="正在等这台电脑连上" />
              <span>正在等这台电脑连上。{waitingText}</span>
            </p>
          ) : (
            <p className="text-[13px] leading-5 text-navy-2">连上之后，这台电脑会出现在电脑列表里，状态是「在线」。</p>
          )}
        </Step>
      </ol>

      {renewed && active && <Callout tone="info">刚才的配对码过期了，已经换了一个新的。安装窗口里请填现在这个。</Callout>}

      {facts && <RunnerFacts className="rounded-xl bg-ground p-4 sm:grid-cols-2" />}
    </div>
  )
}

function Step({ n, title, last, children }: { n: number; title: string; last?: boolean; children?: ReactNode }) {
  return (
    <li className={cn('relative flex gap-3.5', !last && 'pb-5')}>
      {!last && <span className="absolute bottom-0 left-[15px] top-9 w-0.5 rounded-full bg-mist" aria-hidden />}
      <span className="sky-num relative flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-tint text-[15px] text-brand-ink" aria-hidden>
        {n}
      </span>
      <div className="min-w-0 flex-1 pt-1">
        <div className="text-[15px] font-semibold leading-6 text-navy">
          <span className="sr-only">第 {n} 步：</span>
          {title}
        </div>
        {children && <div className="mt-1.5">{children}</div>}
      </div>
    </li>
  )
}

const DOES = [
  '到了发布时间，在你的电脑上打开平台的创作者后台，把内容发出去。',
  '发完截一张图传回来，你能看到是真的发出去了。',
  '按你定的方式，把回复发到评论区。',
]

const DOES_NOT = [
  '不会把账号的登录状态传到脉客星球的服务器，它只存在你的电脑上。',
  '不需要你把平台密码告诉脉客星球，登录是你自己在弹出的窗口里扫码。',
  '没发成功不会自己重发；拿不准发没发出去的，会标出来等你核对。',
]

/** 脉客助手会做什么、不会做什么。都是产品现在的真实规则。 */
export function RunnerFacts({ className }: { className?: string }) {
  return (
    <div className={cn('grid gap-x-6 gap-y-4', className)}>
      <div>
        <h3 className="text-[14px] font-semibold leading-6 text-navy">它会做的</h3>
        <ul className="mt-1.5 space-y-2">
          {DOES.map((line) => (
            <li key={line} className="flex items-start gap-2 text-[13px] leading-5 text-navy-2">
              <Check className="mt-0.5 h-4 w-4 shrink-0 text-ok" strokeWidth={2.5} aria-hidden />
              <span>{line}</span>
            </li>
          ))}
        </ul>
      </div>
      <div>
        <h3 className="text-[14px] font-semibold leading-6 text-navy">它不会做的</h3>
        <ul className="mt-1.5 space-y-2">
          {DOES_NOT.map((line) => (
            <li key={line} className="flex items-start gap-2 text-[13px] leading-5 text-navy-2">
              <Ban className="mt-0.5 h-4 w-4 shrink-0 text-navy-3" aria-hidden />
              <span>{line}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
