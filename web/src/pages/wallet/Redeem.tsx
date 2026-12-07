import { useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, ExternalLink, KeyRound } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button, LinkButton } from '@/components/ui/button'
import { Notice } from '@/components/ui/feedback'
import { Field, Input } from '@/components/ui/form'
import { api } from '@/lib/api'
import { useSite } from '@/lib/auth'
import { yuan } from '@/lib/format'
import { keys } from '@/lib/queries'
import type { Order } from '@/lib/types'
import { orderParam } from '@/pages/pay/payGuide'

function formatCode(v: string) {
  return v.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 24).replace(/(.{4})(?=.)/g, '$1-')
}

export default function Redeem() {
  const qc = useQueryClient()
  const shopUrl = useSite().data?.contact.shop_url
  const [params] = useSearchParams()
  const fromOrder = orderParam(params.get('order'))
  const [code, setCode] = useState(() => formatCode(params.get('code') ?? ''))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState<Order | null>(null)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (code.replace(/-/g, '').length < 8) {
      setError('请输入完整的卡密')
      return
    }
    setBusy(true)
    setError('')
    try {
      const o = await api.post<Order>('/cardkey/redeem', { code })
      setDone(o)
      ;[keys.workspace, keys.overview, keys.wallet, keys.orders, ['me']].forEach((k) => {
        void qc.invalidateQueries({ queryKey: k })
      })
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (done) {
    return (
      <RedeemDone
        done={done}
        fromOrder={fromOrder}
        onAgain={() => {
          setDone(null)
          setCode('')
        }}
      />
    )
  }

  return (
    <div className="page-narrow">
      <PageHeader
        title="卡密兑换"
        subtitle="输入从官方小铺、客服或代理获取的卡密，立即兑换工作区套餐时长或账户余额"
        back={fromOrder ? `/pay/${fromOrder}` : '/plan'}
      />

      <form onSubmit={submit} noValidate className="card space-y-4 p-5">
        <div className="flex items-start gap-2.5 text-[13px] leading-5 text-navy-2">
          <KeyRound className="mt-0.5 h-4 w-4 shrink-0 text-brand" aria-hidden />
          <p>套餐卡兑换后会直接作用于当前工作区订阅；余额卡兑换后会立即入账至钱包余额。</p>
        </div>

        {fromOrder && (
          <Notice kind="info">
            余额卡兑换后，回到刚才的订单选「余额支付」即可完成购买；套餐卡兑换后已直接生效，那笔待支付订单不用再付。
          </Notice>
        )}

        {error && <Notice kind="error">{error}</Notice>}

        <Field label="卡密" required>
          {(id) => (
            <Input
              id={id}
              value={code}
              onChange={(e) => setCode(formatCode(e.target.value))}
              autoCapitalize="characters"
              autoComplete="off"
              spellCheck={false}
              placeholder="XXXX-XXXX-XXXX-XXXX"
              className="font-mono tracking-wider"
            />
          )}
        </Field>

        <Button type="submit" size="lg" block loading={busy}>
          立即兑换
        </Button>
      </form>

      {shopUrl && (
        <a
          href={shopUrl}
          target="_blank"
          rel="noopener noreferrer"
          className="card pressable mt-3 flex min-h-[48px] items-center justify-between px-4 py-3 text-[13px] hover:bg-brand-wash"
        >
          <span className="text-navy-2">
            还没有卡密？<span className="ml-1 font-medium text-brand">去官方小铺购买</span>
          </span>
          <ExternalLink className="h-4 w-4 text-navy-2" aria-hidden />
        </a>
      )}
    </div>
  )
}

/** 兑换成功页：从收银台过来时根据卡密类型引导回订单或直接查看套餐与余额 */
export function RedeemDone({
  done,
  fromOrder,
  onAgain,
}: {
  done: Order
  fromOrder: string | null
  onAgain: () => void
}) {
  const isPlan = done.kind === 'plan' || done.kind === 'addon'
  return (
    <div className="page-narrow">
      <PageHeader title="卡密兑换" back="/plan" />
      <section className="card px-6 py-10 text-center">
        <CheckCircle2 className="mx-auto h-12 w-12 text-brand" aria-hidden />
        <h2 className="mt-3 text-[20px] font-semibold text-navy">兑换成功</h2>
        <p className="mt-1 text-[14px] text-navy-2">
          {isPlan
            ? `${done.title}${done.days > 0 ? `（${done.days} 天）` : ''}已发放到当前工作区`
            : `余额到账 ¥${yuan(done.amount_cents)}`}
        </p>
        {fromOrder && (
          <p className="mx-auto mt-2.5 max-w-sm text-[13px] leading-5 text-navy-2">
            {isPlan
              ? '套餐权益已经生效，刚才那笔待支付订单不用再付，可以回去取消。'
              : '回到刚才的订单，选择「余额支付」即可完成购买。'}
          </p>
        )}
        <div className="mx-auto mt-6 flex max-w-xs flex-col gap-2.5">
          {fromOrder && !isPlan && (
            <LinkButton size="lg" variant="primary" to={`/pay/${fromOrder}`}>
              回到订单，用余额支付
            </LinkButton>
          )}
          {isPlan ? (
            <LinkButton size="lg" variant="primary" to="/plan">
              查看套餐与用量
            </LinkButton>
          ) : (
            <LinkButton size="lg" variant={fromOrder ? 'outline' : 'primary'} to="/wallet">
              查看钱包
            </LinkButton>
          )}
          {fromOrder && isPlan && (
            <LinkButton size="lg" variant="outline" to={`/pay/${fromOrder}`}>
              回到刚才的订单
            </LinkButton>
          )}
          <Button size="lg" variant="outline" onClick={onAgain}>
            继续兑换
          </Button>
        </div>
      </section>
    </div>
  )
}
