import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Building2, CheckCircle2, Clock, Copy, ExternalLink, Smartphone, Wallet, XCircle } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { BottomBar, PageHeader } from '@/components/shell/AppShell'
import { Button, LinkButton, buttonClass } from '@/components/ui/button'
import { KV } from '@/components/ui/data'
import { ErrorState, Notice, PageLoading, Spinner, toast } from '@/components/ui/feedback'
import { ConfirmDialog } from '@/components/ui/overlay'
import { QR, alipayDeepLink } from '@/components/ui/qr'
import { api } from '@/lib/api'
import { useSite } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { env } from '@/lib/env'
import { yuan } from '@/lib/format'
import { keys } from '@/lib/queries'
import type { Order, PayAction, PayOption } from '@/lib/types'
import { copyText } from '@/pages/me/Help'

import { CardKeyGuide, SlowPayNotice } from './CardKeyGuide'
import { optionHint, preferredOption, slowPay } from './payGuide'
import { paidNext } from './paidNext'

interface OptionsResp {
  scene: string
  order: Order
  options: PayOption[]
}

const ICON: Record<PayOption['type'], JSX.Element> = {
  wechat: <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-brand-tint text-[13px] font-semibold text-brand-deep">微</span>,
  alipay: <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-brand-tint text-[13px] font-semibold text-brand-deep">支</span>,
  bank: <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-ground-2 text-navy"><Building2 className="h-4 w-4" aria-hidden /></span>,
  balance: <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-ground-2 text-navy"><Wallet className="h-4 w-4" aria-hidden /></span>,
}

declare global {
  interface Window {
    WeixinJSBridge?: { invoke: (name: string, params: Record<string, string>, cb: (r: { err_msg: string }) => void) => void }
  }
}

function wxPay(params: Record<string, string>): Promise<'ok' | 'cancel' | 'fail'> {
  return new Promise((resolve) => {
    const run = () =>
      window.WeixinJSBridge!.invoke('getBrandWCPayRequest', params, (r) => {
        resolve(r.err_msg === 'get_brand_wcpay_request:ok' ? 'ok' : r.err_msg.endsWith(':cancel') ? 'cancel' : 'fail')
      })
    if (window.WeixinJSBridge) run()
    else document.addEventListener('WeixinJSBridgeReady', run, { once: true } as AddEventListenerOptions)
  })
}

function submitForm(html: string) {
  const box = document.createElement('div')
  box.style.display = 'none'
  box.innerHTML = html
  document.body.appendChild(box)
  const form = box.querySelector('form')
  if (form) form.submit()
}

function useCountdown(to: string | undefined) {
  const [left, setLeft] = useState(0)
  useEffect(() => {
    if (!to) return
    const tick = () => setLeft(Math.max(0, Math.floor((new Date(to).getTime() - Date.now()) / 1000)))
    tick()
    const t = window.setInterval(tick, 1000)
    return () => window.clearInterval(t)
  }, [to])
  return left
}

export default function Cashier() {
  const { no = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const contact = useSite().data?.contact
  const opts = useQuery({ queryKey: ['pay-options', no], queryFn: () => api.get<OptionsResp>(`/orders/${no}/pay-options`), staleTime: 0 })
  const [order, setOrder] = useState<Order | null>(null)
  const [picked, setPicked] = useState<PayOption['type'] | null>(null)
  const [action, setAction] = useState<PayAction | null>(null)
  const [busy, setBusy] = useState(false)
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState('')
  const [cancelOpen, setCancelOpen] = useState(false)
  const autoRef = useRef(false)

  useEffect(() => {
    if (!opts.data) return
    setOrder(opts.data.order)
    if (!action && opts.data.order.pay_action && ['qrcode', 'offline', 'manual_qr'].includes(opts.data.order.pay_action.type)) {
      setAction(opts.data.order.pay_action)
    }
    if (!picked) setPicked(preferredOption(opts.data.options, env))
  }, [opts.data, action, picked])

  const pending = order?.status === 0
  const waiting = pending && (!!action || params.get('back') === '1')

  useEffect(() => {
    if (!waiting) return
    const t = window.setInterval(async () => {
      try {
        const o = await api.get<Order>(`/orders/${no}`)
        setOrder(o)
      } catch {
        /* 网络抖动忽略 */
      }
    }, 3000)
    return () => window.clearInterval(t)
  }, [waiting, no])

  useEffect(() => {
    if (order && order.status === 1) {
      void qc.invalidateQueries({ queryKey: keys.workspace })
      void qc.invalidateQueries({ queryKey: keys.overview })
      void qc.invalidateQueries({ queryKey: keys.wallet })
      void qc.invalidateQueries({ queryKey: keys.plans })
      void qc.invalidateQueries({ queryKey: keys.orders })
      void qc.invalidateQueries({ queryKey: ['me'] })
    }
  }, [order, qc])

  const pay = useCallback(
    async (type: PayOption['type'], openidToken?: string) => {
      setBusy(true)
      setError('')
      try {
        const returnUrl = `${window.location.origin}/pay/${no}?back=1`
        const r = await api.post<{ action: PayAction; paid: boolean; order: Order }>(`/orders/${no}/pay`, {
          pay_type: type,
          return_url: returnUrl,
          openid_token: openidToken,
        })
        setOrder(r.order)
        const a = r.action
        if (a.type === 'paid') return
        if (a.type === 'mock') {
          nav(`/pay/mock/${no}`)
          return
        }
        if (a.type === 'redirect' && a.url) {
          window.location.href = a.url
          return
        }
        if (a.type === 'form' && a.html) {
          submitForm(a.html)
          return
        }
        if (a.type === 'jsapi' && a.params) {
          const res = await wxPay(a.params)
          if (res === 'ok') {
            setAction(a)
            toast('支付完成，正在确认…')
          } else if (res === 'cancel') {
            toast('已取消支付')
          } else {
            setError('微信支付没有完成，请重试或换一种方式')
          }
          return
        }
        setAction(a)
      } catch (e) {
        setError((e as Error).message)
      } finally {
        setBusy(false)
      }
    },
    [no, nav],
  )

  useEffect(() => {
    const token = params.get('wx_openid')
    if (!token || autoRef.current || !opts.data || opts.data.order.status !== 0) return
    autoRef.current = true
    const next = new URLSearchParams(params)
    next.delete('wx_openid')
    next.delete('autopay')
    next.delete('order_no')
    setParams(next, { replace: true })
    void pay('wechat', token)
  }, [params, opts.data, pay, setParams])

  const left = useCountdown(order?.expire_at)

  const check = async () => {
    setChecking(true)
    try {
      const o = await api.post<Order>(`/orders/${no}/check`)
      setOrder(o)
      if (o.status === 0) toast('还没有收到付款，如已支付请稍等片刻')
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setChecking(false)
    }
  }

  if (opts.isLoading) {
    return (
      <div className="page-narrow">
        <PageHeader title="收银台" back="/orders" />
        <PageLoading />
      </div>
    )
  }
  if (opts.isError || !order) {
    return (
      <div className="page-narrow">
        <PageHeader title="收银台" back="/orders" />
        <ErrorState error={opts.error} onRetry={() => opts.refetch()} />
      </div>
    )
  }

  if (order.status === 1) return <PaidView order={order} />
  if (order.status !== 0) {
    return (
      <div className="page-narrow">
        <PageHeader title="收银台" back="/orders" />
        <div className="card py-12 text-center">
          <XCircle className="mx-auto h-10 w-10 text-navy-2" aria-hidden />
          <p className="mt-3 text-[16px] font-semibold text-navy">订单{order.status_text}</p>
          <p className="mt-1 text-[13px] text-navy-2">如果你已经付款，请联系客服并提供订单号 {order.order_no}</p>
          <div className="mt-5">
            <LinkButton to="/plan">重新选择套餐</LinkButton>
          </div>
        </div>
      </div>
    )
  }

  const options = opts.data?.options || []
  const pickedManual = !!options.find((o) => o.type === picked)?.manual
  const claimed = !!order.claimed_paid_at
  const mm = Math.floor(left / 60)
  const ss = left % 60

  return (
    <div className="page-narrow">
      <PageHeader
        title="收银台"
        subtitle={`订单号 ${order.order_no}`}
        back="/orders"
        actions={!claimed && <Button variant="outline" size="sm" onClick={() => setCancelOpen(true)}>取消订单</Button>}
      />

      <section className="card p-5 text-center">
        <p className="text-[14px] text-navy-2">{order.title}</p>
        <p className="mt-1.5 text-[32px] font-semibold leading-10 text-navy num">¥{yuan(order.amount_cents)}</p>
        {claimed ? (
          <p className="mt-2 inline-flex items-center gap-1.5 text-[13px] text-navy-2">
            <Clock className="h-4 w-4" aria-hidden />
            已提交付款，等待客服核对
          </p>
        ) : (
          <p className={cn('mt-2 inline-flex items-center gap-1.5 text-[13px]', left < 300 ? 'text-sun-deep' : 'text-navy-2')}>
            <Clock className="h-4 w-4" aria-hidden />
            {left > 0 ? (
              <span className="num">
                请在 {left >= 3600 ? `${Math.floor(left / 3600)} 小时 ` : ''}
                {String(mm % 60).padStart(2, '0')}:{String(ss).padStart(2, '0')} 内完成支付
              </span>
            ) : (
              '订单即将关闭'
            )}
          </p>
        )}
      </section>

      {error && <Notice kind="error" className="mt-4">{error}</Notice>}

      {action ? (
        <ActionView action={action} order={order} hours={contact?.hours} onChange={() => setAction(null)} onOrder={setOrder} />
      ) : params.get('back') === '1' ? (
        <section className="card mt-4 flex flex-col items-center p-6 text-center">
          <Spinner className="h-6 w-6" />
          <p className="mt-3 font-medium text-navy">正在确认支付结果…</p>
          <p className="mt-1 text-[13px] text-navy-2">如果没有完成付款，可以重新选择支付方式</p>
          <Button variant="outline" className="mt-4" onClick={() => setParams({}, { replace: true })}>
            重新选择
          </Button>
        </section>
      ) : (
        <PayChooser
          order={order}
          options={options}
          picked={picked}
          shopUrl={contact?.shop_url}
          hours={contact?.hours}
          onPick={(o) => (o.available ? setPicked(o.type) : o.guide && setError(o.reason || ''))}
        />
      )}

      {!action && params.get('back') !== '1' && (
        <BottomBar>
          <Button size="lg" variant="primary" disabled={!picked} loading={busy} onClick={() => picked && void pay(picked)}>
            {!picked
              ? '请选择支付方式'
              : picked === 'balance'
                ? '余额支付'
                : picked === 'bank'
                  ? '获取转账信息'
                  : pickedManual
                    ? '获取收款码'
                    : `确认支付 ¥${yuan(order.amount_cents)}`}
          </Button>
        </BottomBar>
      )}
      {action && action.type !== 'offline' && action.type !== 'manual_qr' && (
        <BottomBar>
          <Button size="lg" variant="outline" loading={checking} onClick={() => void check()}>
            我已支付，刷新状态
          </Button>
        </BottomBar>
      )}

      <ConfirmDialog
        open={cancelOpen}
        onOpenChange={setCancelOpen}
        title="取消这笔订单？"
        confirmText="确认取消"
        danger
        onConfirm={async () => {
          const o = await api.post<Order>(`/orders/${no}/cancel`)
          setOrder(o)
          void qc.invalidateQueries({ queryKey: keys.orders })
        }}
      >
        如果你已经付款，请不要取消，稍等片刻会自动到账。
      </ConfirmDialog>
    </div>
  )
}

/**
 * 选择支付方式：顶部是卡密引导（马上到账），下面列出其他支付通道。
 */
export function PayChooser({
  order,
  options,
  picked,
  shopUrl,
  hours,
  onPick,
}: {
  order: Order
  options: PayOption[]
  picked: PayOption['type'] | null
  shopUrl?: string | null
  hours?: string | null
  onPick: (o: PayOption) => void
}) {
  const slow = options.some((o) => o.available && o.type !== 'bank' && slowPay(o))
  return (
    <>
      <CardKeyGuide
        className="mt-4"
        kind={order.kind === 'recharge' ? 'recharge' : 'plan'}
        orderNo={order.order_no}
        shopUrl={shopUrl}
        balancePay={options.some((o) => o.type === 'balance')}
      />
      <section className="mt-5">
        <h2 className="mb-2.5 text-[15px] font-semibold text-navy">其他支付方式</h2>
        {slow && <SlowPayNotice hours={hours} className="mb-3" />}
        <div role="radiogroup" aria-label="支付方式" className="card divide-y divide-mist overflow-hidden">
          {options.map((o) => {
            const on = picked === o.type
            const hint = optionHint(o, yuan(o.balance_cents))
            return (
              <button
                key={o.type}
                type="button"
                role="radio"
                aria-checked={on}
                disabled={!o.available && !o.guide}
                onClick={() => onPick(o)}
                className="pressable flex min-h-[60px] w-full items-center gap-3 px-4 py-3 text-left hover:bg-brand-wash cursor-pointer disabled:cursor-not-allowed disabled:opacity-50"
              >
                {ICON[o.type]}
                <span className="min-w-0 flex-1">
                  <span className="block text-[14px] font-medium text-navy">
                    {o.name}
                    {o.mock && <span className="ml-1.5 text-[12px] text-sun-deep">（测试）</span>}
                  </span>
                  <span className={cn('block truncate text-[12px]', hint.warn ? 'font-medium text-sun-deep' : 'text-navy-2')}>
                    {hint.text}
                  </span>
                </span>
                <span
                  className={cn(
                    'flex h-5 w-5 shrink-0 items-center justify-center rounded-full border-2',
                    on ? 'border-brand' : 'border-mist-3',
                  )}
                >
                  {on && <span className="h-2.5 w-2.5 rounded-full bg-brand" />}
                </span>
              </button>
            )
          })}
        </div>
        {env.wechat && options.find((o) => o.type === 'alipay')?.guide && (
          <p className="mt-2 text-[12px] text-navy-2">想用支付宝？点右上角「···」→「在浏览器打开」</p>
        )}
      </section>
    </>
  )
}

function ActionView({
  action,
  order,
  hours,
  onChange,
  onOrder,
}: {
  action: PayAction
  order: Order
  hours?: string | null
  onChange: () => void
  onOrder: (o: Order) => void
}) {
  const [claiming, setClaiming] = useState(false)
  if (action.type === 'qrcode' && action.code) {
    const isAlipay =
      order.pay_channel === 'alipay' ||
      order.pay_channel === 'alipayVibe' ||
      /alipay/i.test(action.code) ||
      action.method?.startsWith('alipay')
    return (
      <section className="card mt-4 flex flex-col items-center p-6 text-center">
        <p className="text-[15px] font-semibold text-navy">{isAlipay ? '支付宝扫码支付' : '微信扫码支付'}</p>
        <QR value={action.code} size={208} className="mt-4" />
        {env.mobile && isAlipay ? (
          <a
            href={action.url?.startsWith('alipays://') ? action.url : alipayDeepLink(action.code)}
            className={buttonClass('primary', 'lg', 'mt-5 w-full max-w-xs')}
          >
            <Smartphone className="h-4 w-4" aria-hidden />
            打开支付宝付款
          </a>
        ) : env.mobile ? (
          <p className="mt-4 text-[13px] leading-5 text-navy-2">
            截图保存，打开微信「扫一扫」→ 右上角「相册」选择截图即可付款。
            <br />
            或在电脑上打开本页扫码。
          </p>
        ) : (
          <p className="mt-4 text-[13px] text-navy-2">打开手机{isAlipay ? '支付宝' : '微信'}「扫一扫」</p>
        )}
        <p className="mt-3 flex items-center gap-1.5 text-[13px] text-navy-2">
          <Spinner className="h-4 w-4" />
          付款后自动跳转
        </p>
        <Button variant="ghost" size="sm" className="mt-2" onClick={onChange}>
          换一种支付方式
        </Button>
      </section>
    )
  }
  if (action.type === 'manual_qr' && action.code && action.info) {
    return <ManualQrView action={action} order={order} hours={hours} onChange={onChange} onOrder={onOrder} />
  }
  if (action.type === 'offline' && action.info) {
    const info = action.info
    const rows: [string, string | undefined][] = [
      ['收款户名', info.account_name],
      ['收款账号', info.account_no],
      ['开户银行', info.bank_name],
      ['支付宝账号', info.alipay_account],
    ]
    return (
      <section className="card mt-4 p-5">
        <h2 className="text-[15px] font-semibold text-navy">银行 / 支付宝转账</h2>
        <div className="mt-3 rounded-2xl border border-brand-tint bg-ground p-4 text-center">
          <p className="text-[12px] text-navy-2">转账备注码（必填）</p>
          <button
            type="button"
            onClick={() => void copyText(info.remark_code || '', '备注码已复制')}
            className="mt-1 inline-flex items-center gap-2 font-mono text-[24px] font-semibold tracking-[0.2em] text-brand cursor-pointer"
          >
            {info.remark_code}
            <Copy className="h-4 w-4" aria-label="复制备注码" />
          </button>
        </div>
        <div className="mt-3 divide-y divide-mist">
          <KV label="转账金额">
            <span className="font-semibold">¥{info.amount}</span>
          </KV>
          {rows
            .filter(([, v]) => v)
            .map(([k, v]) => (
              <KV key={k} label={k}>
                <button
                  type="button"
                  onClick={() => void copyText(v!, `${k}已复制`)}
                  className="inline-flex items-center gap-1.5 cursor-pointer"
                >
                  {v}
                  <Copy className="h-3.5 w-3.5 text-navy-2" aria-hidden />
                </button>
              </KV>
            ))}
        </div>
        {info.note && <Notice kind="warning" className="mt-3">{info.note}</Notice>}
        {order.claimed_paid_at ? (
          <Notice kind="success" className="mt-3">
            已提交，客服核对到账后立即开通（服务时间内一般 10 分钟内），开通后会发消息通知你。
          </Notice>
        ) : (
          <Button
            size="lg"
            block
            className="mt-4"
            loading={claiming}
            onClick={async () => {
              setClaiming(true)
              try {
                onOrder(await api.post<Order>(`/orders/${order.order_no}/claim-transfer`))
              } catch (e) {
                toast.error((e as Error).message)
              } finally {
                setClaiming(false)
              }
            }}
          >
            我已转账
          </Button>
        )}
        <Button variant="ghost" size="sm" block className="mt-2" onClick={onChange}>
          换一种支付方式
        </Button>
      </section>
    )
  }
  if (action.type === 'guide') {
    return (
      <section className="card mt-4 p-5">
        <Notice kind="warning">{action.message}</Notice>
        <Button
          variant="outline"
          block
          className="mt-3"
          icon={<ExternalLink className="h-4 w-4" />}
          onClick={() => void copyText(window.location.href.split('?')[0], '链接已复制，请到浏览器打开')}
        >
          复制本页链接
        </Button>
        <Button variant="ghost" size="sm" block className="mt-2" onClick={onChange}>
          换一种支付方式
        </Button>
      </section>
    )
  }
  if (action.type === 'app') {
    return (
      <section className="card mt-4 p-5">
        <Notice kind="info">该支付方式需要在 App 内完成，请换一种支付方式。</Notice>
        <Button variant="ghost" size="sm" block className="mt-2" onClick={onChange}>
          换一种支付方式
        </Button>
      </section>
    )
  }
  return (
    <section className="card mt-4 flex flex-col items-center p-6 text-center">
      <Spinner className="h-6 w-6" />
      <p className="mt-3 font-medium text-navy">正在确认支付结果…</p>
      <Button variant="ghost" size="sm" className="mt-2" onClick={onChange}>
        换一种支付方式
      </Button>
    </section>
  )
}

/** 个人收款码：码里不带金额，用户扫码后手动输金额、填备注码，付完点“我已支付”等客服核对 */
export function ManualQrView({
  action,
  order,
  hours,
  onChange,
  onOrder,
}: {
  action: PayAction
  order: Order
  hours?: string | null
  onChange: () => void
  onOrder: (o: Order) => void
}) {
  const [claiming, setClaiming] = useState(false)
  const info = action.info!
  const code = action.code!
  const isAlipay = action.method === 'alipay'
  const app = isAlipay ? '支付宝' : '微信'
  const claimed = !!order.claimed_paid_at
  const deepLink = env.mobile && isAlipay && !env.wechat
  const hint =
    env.wechat && !isAlipay
      ? '长按二维码，选择「识别图中的二维码」付款；识别不了就截图，用微信「扫一扫」→ 右上角「相册」选择截图。'
      : env.mobile
        ? `${deepLink ? '也可以' : ''}截图保存，打开${app}「扫一扫」→ 右上角「相册」选择截图付款。`
        : `打开手机${app}「扫一扫」扫码付款。`

  const claim = async () => {
    setClaiming(true)
    try {
      onOrder(await api.post<Order>(`/orders/${order.order_no}/claim-transfer`))
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setClaiming(false)
    }
  }
  return (
    <section className="card mt-4 p-5">
      <h2 className="flex items-center gap-2.5 text-[15px] font-semibold text-navy">
        {ICON[isAlipay ? 'alipay' : 'wechat']}
        {app}扫码付款
      </h2>
      {!claimed && (
        <Notice kind="warning" className="mt-3">
          {app}付款后要等客服人工核对，<strong className="font-semibold">不能及时到账</strong>
          {hours ? `（客服时间：${hours}）` : ''}。着急使用可以点下面的「换一种支付方式」改用卡密。
        </Notice>
      )}
      <div className="mt-4 flex flex-col items-center text-center">
        <QR value={code} size={208} label={`${app}收款码`} />
        {deepLink && (
          <a href={alipayDeepLink(code)} className={buttonClass('primary', 'lg', 'mt-4 w-full max-w-xs')}>
            <Smartphone className="h-4 w-4" aria-hidden />
            打开支付宝付款
          </a>
        )}
        <p className="mt-3 text-[13px] leading-5 text-navy-2">{hint}</p>
      </div>
      <div className="mt-4 rounded-2xl border border-brand-tint bg-ground px-4 py-2">
        <KV label="付款金额">
          <CopyValue text={info.amount} shown={`¥${info.amount}`} done="金额已复制" />
        </KV>
        <KV label="付款备注">
          <CopyValue text={info.remark_code} done="备注码已复制" />
        </KV>
        <p className="pb-1 text-[12px] leading-5 text-navy-2">收款码不带金额，扫码后请手动输入上面的金额。</p>
      </div>
      {info.note && <Notice kind="warning" className="mt-3">{info.note}</Notice>}
      {claimed ? (
        <Notice kind="success" className="mt-3">
          已提交，客服核对到账后立即{order.kind === 'recharge' ? '入账' : '开通'}（服务时间内一般 10 分钟内
          {hours ? `，客服时间：${hours}` : ''}），完成后会发消息通知你。
        </Notice>
      ) : (
        <>
          <Button size="lg" block className="mt-4" loading={claiming} onClick={() => void claim()}>
            我已支付
          </Button>
          <Button variant="ghost" size="sm" block className="mt-2" onClick={onChange}>
            换一种支付方式
          </Button>
        </>
      )}
    </section>
  )
}

function CopyValue({ text, shown, done }: { text: string; shown?: string; done: string }) {
  return (
    <button
      type="button"
      onClick={() => void copyText(text, done)}
      aria-label={`${shown ?? text}，点按复制`}
      className="inline-flex items-center gap-1.5 text-[16px] font-semibold text-brand num cursor-pointer"
    >
      {shown ?? text}
      <Copy className="h-4 w-4 shrink-0" aria-hidden />
    </button>
  )
}

export function PaidView({ order }: { order: Order }) {
  const isRecharge = order.kind === 'recharge'
  const next = paidNext(order)
  return (
    <div className="page-narrow">
      <PageHeader title="支付成功" back="/" />
      <section className="card py-10 px-6 text-center">
        <CheckCircle2 className="mx-auto h-12 w-12 text-brand" aria-hidden />
        <h2 className="mt-3 text-[20px] font-semibold text-navy">支付成功</h2>
        <p className="mt-1 text-[14px] text-navy-2">
          {order.title} · <span className="font-medium text-navy num">¥{yuan(order.paid_cents || order.amount_cents)}</span>
        </p>
        <p className="mt-2 text-[13px] text-navy-2">
          {isRecharge ? '余额已到账，可用于开通或续费套餐。' : '工作区套餐权益已立即生效，有效期与额度已更新。'}
        </p>
        <div className="mx-auto mt-6 flex max-w-xs flex-col gap-2.5">
          <LinkButton size="lg" variant="primary" to={next.to}>
            {next.label}
          </LinkButton>
          <LinkButton size="lg" variant="outline" to="/">
            返回总览
          </LinkButton>
        </div>
      </section>
    </div>
  )
}
