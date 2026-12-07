import { DownloadOutlined } from '@ant-design/icons'
import { Button, Card, Col, DatePicker, Empty, Row, Segmented, Space, Statistic, Table, Tabs, Tag, Typography, theme } from 'antd'
import dayjs, { type Dayjs } from 'dayjs'
import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import TrendChart, { type TrendPoint } from '@/components/TrendChart'
import { SearchInput, Toolbar } from '@/components/Toolbar'
import { request } from '@/lib/api'
import { notify } from '@/lib/feedback'
import { dateTime, download, yuan } from '@/lib/format'
import { useAdminGet, useAdminTable } from '@/lib/hooks'
import { CHANNEL } from '@/lib/types'

interface DayRow { date: string; channel: string; channel_name: string; count: number; paid_cents: number; refund_cents: number; net_cents: number }
interface Notify { id: number; channel: string; merchant_id: number | null; order_no: string | null; verified: boolean; handled: boolean; error: string | null; received_at: string }

export default function Reports() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') ?? 'daily'
  return (
    <Card>
      <Tabs activeKey={tab} onChange={(k) => setParams({ tab: k }, { replace: true })} items={[
        { key: 'daily', label: '日对账', children: <Daily /> },
        { key: 'notify', label: '支付回调', children: <Notifies /> },
      ]} />
    </Card>
  )
}

interface DayGroup { date: string; count: number; paid: number; refund: number; net: number; rows: DayRow[] }

function Daily() {
  const { token } = theme.useToken()
  const [days, setDays] = useState('7')
  const q = useAdminGet<{ items: DayRow[] }>('/reports/daily', { days })
  const items = q.data?.items ?? []
  const groups = useMemo(() => {
    const m = new Map<string, DayGroup>()
    for (const r of items) {
      const g = m.get(r.date) ?? { date: r.date, count: 0, paid: 0, refund: 0, net: 0, rows: [] }
      g.count += r.count; g.paid += r.paid_cents; g.refund += r.refund_cents; g.net += r.net_cents; g.rows.push(r)
      m.set(r.date, g)
    }
    return [...m.values()].sort((a, b) => b.date.localeCompare(a.date))
  }, [items])
  const trend = useMemo<TrendPoint[]>(() => [...groups].reverse().flatMap((g) => [
    { date: g.date, type: '收款', value: g.paid / 100 }, { date: g.date, type: '退款', value: g.refund / 100 },
  ]), [groups])
  const sum = groups.reduce((a, g) => ({ count: a.count + g.count, paid: a.paid + g.paid, refund: a.refund + g.refund }), { count: 0, paid: 0, refund: 0 })

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Segmented value={days} onChange={(v) => setDays(String(v))} options={[{ value: '1', label: '今天' }, { value: '7', label: '近 7 天' }, { value: '30', label: '近 30 天' }, { value: '90', label: '近 90 天' }]} />
      <Row gutter={[16, 16]}>
        <Col xs={12} md={6}><Card size="small"><Statistic title="收款笔数" value={sum.count} /></Card></Col>
        <Col xs={12} md={6}><Card size="small"><Statistic title="收款" prefix="¥" value={yuan(sum.paid)} /></Card></Col>
        <Col xs={12} md={6}><Card size="small"><Statistic title="退款" prefix="¥" value={yuan(sum.refund)} /></Card></Col>
        <Col xs={12} md={6}><Card size="small"><Statistic title="净收入" prefix="¥" value={yuan(sum.paid - sum.refund)} styles={{ content: { color: token.colorPrimary } }} /></Card></Col>
      </Row>
      {groups.length > 1 && <TrendChart data={trend} />}
      <Table rowKey="date" loading={q.isLoading} dataSource={groups} pagination={false} size="middle"
        locale={{ emptyText: <Empty description="这段时间没有收款" /> }}
        expandable={{
          rowExpandable: (g) => g.rows.length > 0,
          expandedRowRender: (g) => (
            <Table rowKey="channel" size="small" pagination={false} dataSource={g.rows} columns={[
              { title: '渠道', dataIndex: 'channel_name' },
              { title: '笔数', dataIndex: 'count', align: 'right', width: 90 },
              { title: '收款', align: 'right', width: 130, render: (_, r) => `¥${yuan(r.paid_cents)}` },
              { title: '退款', align: 'right', width: 130, render: (_, r) => (r.refund_cents ? `¥${yuan(r.refund_cents)}` : '-') },
              { title: '净额', align: 'right', width: 130, render: (_, r) => `¥${yuan(r.net_cents)}` },
            ]} />
          ),
        }}
        columns={[
          { title: '日期', dataIndex: 'date' },
          { title: '笔数', dataIndex: 'count', align: 'right', width: 90 },
          { title: '收款', align: 'right', width: 130, render: (_, g) => `¥${yuan(g.paid)}` },
          { title: '退款', align: 'right', width: 130, render: (_, g) => (g.refund ? `¥${yuan(g.refund)}` : '-') },
          { title: '净收入', align: 'right', width: 130, render: (_, g) => <Typography.Text strong>¥{yuan(g.net)}</Typography.Text> },
        ]} />
      <Export />
    </Space>
  )
}

function Export() {
  const [range, setRange] = useState<[Dayjs, Dayjs]>([dayjs().subtract(6, 'day'), dayjs()])
  const [busy, setBusy] = useState(false)
  const run = async () => {
    const [from, to] = range.map((d) => d.format('YYYY-MM-DD'))
    setBusy(true)
    try {
      const res = await request<Response>('/admin/reports/orders.csv', { query: { date_from: from, date_to: to }, raw: true })
      if (!res.ok) throw new Error(res.status === 403 ? '没有权限' : '导出失败')
      download(`orders_${from}_${to}.csv`, new Blob(['\ufeff', await res.blob()], { type: 'text/csv;charset=utf-8' }))
    } catch (e) {
      notify.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card size="small" title="导出订单明细">
      <Space wrap>
        <DatePicker.RangePicker value={range} allowClear={false} disabledDate={(d) => d.isAfter(dayjs(), 'day')}
          onChange={(v) => { if (v?.[0] && v[1]) setRange([v[0], v[1]]) }} />
        <Button icon={<DownloadOutlined />} loading={busy} onClick={run}>导出 CSV（Excel 可直接打开）</Button>
      </Space>
    </Card>
  )
}

function Notifies() {
  const [orderNo, setOrderNo] = useState('')
  const [failed, setFailed] = useState('all')
  const t = useAdminTable<Notify>('/pay-notifies', { order_no: orderNo || undefined, failed: failed === 'failed' || undefined })
  return (
    <>
      <Toolbar extra={<Segmented value={failed} onChange={(v) => setFailed(String(v))} options={[{ value: 'all', label: '全部' }, { value: 'failed', label: '仅失败' }]} />}>
        <SearchInput value={orderNo} onChange={setOrderNo} placeholder="按订单号查找" />
      </Toolbar>
      <Table rowKey="id" dataSource={t.rows} loading={t.loading} pagination={t.pagination} scroll={{ x: 860 }}
        locale={{ emptyText: <Empty description="没有回调记录" /> }}
        columns={[
          { title: '订单号', render: (_, n) => (n.order_no ? <Typography.Text copyable>{n.order_no}</Typography.Text> : <Typography.Text type="secondary">（未识别订单）</Typography.Text>) },
          { title: '渠道', width: 140, render: (_, n) => <>{CHANNEL[n.channel] ?? n.channel}{n.merchant_id ? <Typography.Text type="secondary"> #{n.merchant_id}</Typography.Text> : null}</> },
          { title: '结果', width: 100, render: (_, n) => (n.error ? <Tag color="red">失败</Tag> : n.handled ? <Tag color="green">已处理</Tag> : n.verified ? <Tag color="gold">已验签</Tag> : <Tag>未验签</Tag>) },
          { title: '错误', ellipsis: true, render: (_, n) => (n.error ? <Typography.Text type="danger" ellipsis={{ tooltip: n.error }}>{n.error}</Typography.Text> : '-') },
          { title: '收到时间', width: 170, render: (_, n) => dateTime(n.received_at, true) },
        ]} />
    </>
  )
}
