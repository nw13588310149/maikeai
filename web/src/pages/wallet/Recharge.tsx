import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { BottomBar, PageHeader } from '@/components/shell/AppShell'
import { Button } from '@/components/ui/button'
import { CardSkeleton, ErrorState, Notice } from '@/components/ui/feedback'
import { Field, Input } from '@/components/ui/form'
import { api } from '@/lib/api'
import { useSite } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { yuan } from '@/lib/format'
import type { Order } from '@/lib/types'
import { CardKeyGuide, SlowPayNotice } from '@/pages/pay/CardKeyGuide'

interface Pkgs {
  enabled: boolean
  min_cents: number
  max_cents: number
  manual_pay?: boolean
  items: { id: number; amount_cents: number; bonus_cents: number }[]
}

export default function Recharge() {
  const nav = useNavigate()
  const q = useQuery({ queryKey: ['recharge-packages'], queryFn: () => api.get<Pkgs>('/recharge-packages') })
  const contact = useSite().data?.contact
  const [pkg, setPkg] = useState<number | null>(null)
  const [custom, setCustom] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const data = q.data
  const customCents = Math.round(Number(custom || 0) * 100)
  const chosen = data?.items.find((p) => p.id === pkg)
  const amount = chosen ? chosen.amount_cents : customCents
  const customErr =
    !chosen && custom && data && (customCents < data.min_cents || customCents > data.max_cents)
      ? `金额需在 ${yuan(data.min_cents)}–${yuan(data.max_cents)} 元之间`
      : ''

  const submit = async () => {
    setBusy(true)
    setError('')
    try {
      const o = await api.post<Order>(
        '/orders',
        chosen ? { kind: 'recharge', package_id: chosen.id } : { kind: 'recharge', amount_cents: customCents },
      )
      nav(`/pay/${o.order_no}`)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page-narrow">
      <PageHeader title="账户充值" subtitle="充值后可用于购买或续费任意档位的工作区套餐" back="/wallet" />

      {q.isLoading ? (
        <CardSkeleton rows={4} />
      ) : q.isError || !data ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !data.enabled ? (
        <Notice kind="warning">暂未开放在线充值，如需入账请使用卡密兑换或联系客服。</Notice>
      ) : (
        <>
          <CardKeyGuide kind="recharge" shopUrl={contact?.shop_url} />

          <section className="mt-5">
            <h2 className="mb-2.5 text-[15px] font-semibold text-navy">在线充值</h2>
            {data.manual_pay && <SlowPayNotice hours={contact?.hours} className="mb-3" />}
            {data.items.length > 0 && (
              <div role="radiogroup" aria-label="充值档位" className="grid grid-cols-3 gap-3">
                {data.items.map((p) => {
                  const on = p.id === pkg
                  return (
                    <button
                      key={p.id}
                      type="button"
                      role="radio"
                      aria-checked={on}
                      onClick={() => {
                        setPkg(p.id)
                        setCustom('')
                      }}
                      className={cn(
                        'card pressable flex min-h-[76px] flex-col items-center justify-center p-3 cursor-pointer',
                        on && 'border-brand ring-1 ring-brand',
                      )}
                    >
                      <span className="text-[20px] font-semibold text-navy num">¥{yuan(p.amount_cents)}</span>
                      {p.bonus_cents > 0 && (
                        <span className="mt-0.5 text-[12px] font-medium text-brand num">送 ¥{yuan(p.bonus_cents)}</span>
                      )}
                    </button>
                  )
                })}
              </div>
            )}

            <Field className="mt-4" label="自定义金额（元）" error={customErr || null}>
              {(id, d) => (
                <Input
                  id={id}
                  aria-describedby={d}
                  invalid={!!customErr}
                  inputMode="decimal"
                  value={custom}
                  onChange={(e) => {
                    setCustom(e.target.value.replace(/[^\d.]/g, '').replace(/(\.\d{0,2}).*/, '$1'))
                    setPkg(null)
                  }}
                  placeholder={`${yuan(data.min_cents)}–${yuan(data.max_cents)}`}
                  className="num"
                />
              )}
            </Field>

            {error && <Notice kind="error" className="mt-4">{error}</Notice>}
            <p className="mt-3 text-[12px] leading-5 text-navy-2">
              余额仅用于本站套餐与权益消费，不支持提现。充值赠送金额不参与退款。
            </p>
          </section>

          <BottomBar>
            <div className="min-w-0 flex-1">
              <span className="text-[12px] text-navy-2">实际到账</span>
              <div className="text-[20px] font-semibold text-navy num">¥{yuan(amount + (chosen?.bonus_cents || 0))}</div>
            </div>
            <Button
              size="lg"
              variant="primary"
              className="min-w-[140px]"
              disabled={!amount || !!customErr}
              loading={busy}
              onClick={() => void submit()}
            >
              前往支付
            </Button>
          </BottomBar>
        </>
      )}
    </div>
  )
}
