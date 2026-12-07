import { FlaskConical } from 'lucide-react'
import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { Button } from '@/components/ui/button'
import { Notice } from '@/components/ui/feedback'
import { api } from '@/lib/api'

export default function MockPay() {
  const { no = '' } = useParams()
  const nav = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const complete = async () => {
    setBusy(true)
    setError('')
    try {
      await api.post(`/pay/mock/${no}/complete`)
      nav(`/pay/${no}`, { replace: true })
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page-narrow">
      <PageHeader title="模拟支付" back={`/pay/${no}`} />
      <section className="card px-6 py-10 text-center">
        <FlaskConical className="mx-auto h-10 w-10 text-navy-2" aria-hidden />
        <h2 className="mt-3 text-[18px] font-semibold text-navy">开发与演示环境模拟支付</h2>
        <p className="mt-1 text-[13px] text-navy-2 num">订单号：{no}。正式环境不会出现此页面。</p>
        {error && <Notice kind="error" className="mx-auto mt-4 max-w-md text-left">{error}</Notice>}
        <div className="mx-auto mt-6 flex max-w-xs flex-col gap-2.5">
          <Button size="lg" variant="primary" loading={busy} onClick={() => void complete()}>
            模拟支付成功
          </Button>
          <Button size="lg" variant="outline" onClick={() => nav(`/pay/${no}`, { replace: true })}>
            返回收银台
          </Button>
        </div>
      </section>
    </div>
  )
}
