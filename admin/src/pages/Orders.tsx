import { Alert, Button, Card, Checkbox, Descriptions, Drawer, Empty, Form, Input, InputNumber, Modal, Segmented, Select, Skeleton, Space, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useCallback, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'

import { SearchInput, Toolbar } from '@/components/Toolbar'
import { api } from '@/lib/api'
import { useIsAdmin } from '@/lib/auth'
import { confirmDanger, notify } from '@/lib/feedback'
import { cents, dateTime, percent, yuan } from '@/lib/format'
import { useAdminAction, useAdminGet, useAdminTable } from '@/lib/hooks'
import { CHANNEL, ORDER_KIND, type Order } from '@/lib/types'

interface AdminOrder extends Order {
  user_id: number; user_phone: string | null; merchant_id: number | null; transfer_code: string | null
  claimed_paid_at: string | null; amount_mismatch: boolean; channel_trade_no: string | null
}
interface OrderDetail extends AdminOrder {
  user: { id: number; phone: string | null; nickname: string | null }
  merchant: { id: number; name: string; channel: string } | null
  remark: string | null; client_ip: string | null; scene: string | null
  suggested_refund_cents: number; refundable_cents: number
  refunds: { refund_no: string; amount_cents: number; status: number; reason: string; to_balance: boolean; error: string | null; created_at: string }[]
  notifies: { id: number; verified: boolean; handled: boolean; error: string | null; received_at: string }[]
  commissions: { agent_id: number; level: number; rate_bp: number; amount_cents: number; status: number }[]
}

export const ORDER_COLOR: Record<number, string> = { 0: 'gold', 1: 'green', 2: 'default', 3: 'default', 4: 'blue' }
/** 用户付款后点“我已支付”需人工核对的渠道 */
const MANUAL = ['bank', 'qrpay']
const QR_APP: Record<string, string> = { wechat: '微信', alipay: '支付宝' }
const channelText = (o: Pick<Order, 'pay_channel' | 'pay_method'>) =>
  o.pay_channel === 'qrpay' ? `${QR_APP[o.pay_method ?? ''] ?? ''}收款码` : CHANNEL[o.pay_channel ?? ''] ?? o.pay_channel
const REFUND_TEXT: Record<number, string> = { 0: '处理中', 1: '成功', 2: '失败' }
const COMMISSION_TEXT: Record<number, string> = { 1: '待结算', 2: '已结算', 4: '已冲回' }
const FILTERS = [
  { value: 'all', label: '全部' }, { value: 'claimed', label: '付款待核对' }, { value: 'mismatch', label: '金额不一致' },
  { value: '0', label: '待支付' }, { value: '1', label: '已支付' }, { value: '4', label: '部分退款' }, { value: '2', label: '已退款' }, { value: '3', label: '已关闭' },
]

function orderKindSummary(o: Order): string {
  if (o.kind === 'plan') return `套餐订阅 · ${o.days} 天`
  if (o.kind === 'addon') {
    const seats = o.meta?.seats
    return `云端位加购${seats ? ` · ${seats} 个席位` : ''}${o.days ? ` · ${o.days} 天` : ''}`
  }
  return '余额充值'
}

export default function Orders() {
  const [params, setParams] = useSearchParams()
  const filter = params.get('claimed') ? 'claimed' : params.get('mismatch') ? 'mismatch' : params.get('status') ?? 'all'
  const qText = params.get('q') ?? ''
  const channel = params.get('channel') ?? ''
  const kind = params.get('kind') ?? ''
  const set = useCallback((patch: Record<string, string>) => {
    const next = new URLSearchParams(params)
    Object.entries(patch).forEach(([k, v]) => { if (v) next.set(k, v); else next.delete(k) })
    setParams(next, { replace: true })
  }, [params, setParams])
  const t = useAdminTable<AdminOrder>('/orders', {
    q: qText, channel, kind: kind || undefined,
    status: /^\d$/.test(filter) ? Number(filter) : undefined,
    claimed: filter === 'claimed' || undefined, mismatch: filter === 'mismatch' || undefined,
  })
  const [open, setOpen] = useState<string | null>(null)

  const columns: ColumnsType<AdminOrder> = [
    { title: '订单', render: (_, o) => <Space orientation="vertical" size={0}><Typography.Text strong>{o.title}</Typography.Text><Typography.Text type="secondary" copyable={{ text: o.order_no }} style={{ fontSize: 12 }}>{o.order_no}</Typography.Text></Space> },
    { title: '类型', width: 110, render: (_, o) => {
      const k = ORDER_KIND[o.kind]
      return k ? <Tag color={k.color}>{k.text}</Tag> : <Tag>其他订单</Tag>
    } },
    { title: '用户', width: 150, render: (_, o) => <Space orientation="vertical" size={0}><span>ID {o.user_id}</span><Typography.Text type="secondary" style={{ fontSize: 12 }}>{o.user_phone ?? '-'}</Typography.Text></Space> },
    { title: '金额', width: 110, align: 'right', render: (_, o) => <Typography.Text strong>¥{yuan(o.amount_cents)}</Typography.Text> },
    { title: '渠道', width: 130, render: (_, o) => <Space orientation="vertical" size={0}><span>{channelText(o) ?? '未选'}</span>{o.transfer_code && <Typography.Text type="secondary" style={{ fontSize: 12 }}>备注码 {o.transfer_code}</Typography.Text>}</Space> },
    { title: '状态', width: 150, render: (_, o) => <Space size={4} wrap><Tag color={ORDER_COLOR[o.status]}>{o.status_text}</Tag>{o.claimed_paid_at && o.status === 0 && <Tag color="purple">用户称已付</Tag>}{o.amount_mismatch && <Tag color="red">金额不符</Tag>}</Space> },
    { title: '下单时间', width: 150, dataIndex: 'created_at', render: (v) => dateTime(v) },
    { title: '', width: 70, fixed: 'right', render: (_, o) => <Button type="link" size="small" onClick={() => setOpen(o.order_no)}>详情</Button> },
  ]

  return (
    <Card>
      <Toolbar>
        <SearchInput value={qText} onChange={(v) => set({ q: v })} placeholder="订单号 / 备注码 / 渠道单号 / 手机号 / 用户ID" width={340} />
        <Select style={{ width: 140 }} value={kind} onChange={(v) => set({ kind: v })}
          options={[
            { value: '', label: '全部类型' },
            { value: 'plan', label: '套餐订阅' },
            { value: 'recharge', label: '余额充值' },
            { value: 'addon', label: '云端位加购' },
          ]} />
        <Select style={{ width: 140 }} value={channel} onChange={(v) => set({ channel: v })}
          options={[{ value: '', label: '全部渠道' }, ...Object.entries(CHANNEL).map(([value, label]) => ({ value, label }))]} />
      </Toolbar>
      <div style={{ overflowX: 'auto', marginBottom: 16 }}>
        <Segmented value={filter} options={FILTERS}
          onChange={(v) => set({ status: /^\d$/.test(String(v)) ? String(v) : '', claimed: v === 'claimed' ? '1' : '', mismatch: v === 'mismatch' ? '1' : '' })} />
      </div>
      <Table rowKey="order_no" columns={columns} dataSource={t.rows} loading={t.loading} pagination={t.pagination} scroll={{ x: 1040 }}
        onRow={(o) => ({ onDoubleClick: () => setOpen(o.order_no) })} locale={{ emptyText: <Empty description="没有符合条件的订单" /> }} />
      {open && <OrderDrawer no={open} onClose={() => setOpen(null)} />}
    </Card>
  )
}

function OrderDrawer({ no, onClose }: { no: string; onClose: () => void }) {
  const q = useAdminGet<OrderDetail>(`/orders/${no}`)
  const isAdmin = useIsAdmin()
  const nav = useNavigate()
  const [mode, setMode] = useState<'confirm' | 'refund' | null>(null)
  const query = useAdminAction(() => api.post<Order>(`/admin/orders/${no}/query`), (o) => `查单完成：${o.status_text}`)
  const o = q.data
  const close = () => confirmDanger({
    title: '关闭订单', okText: '关闭',
    content: '关闭后用户不能再支付这笔订单；如果渠道侧已经付款，系统会先查单再决定是否关闭。',
    onOk: async () => {
      try { const r = await api.post<Order>(`/admin/orders/${no}/close`); notify.success(`订单${r.status_text}`) } catch (e) { notify.error((e as Error).message) }
      void q.refetch()
    },
  })
  return (
    <Drawer open onClose={onClose} size={640} title="订单详情"
      extra={o && (
        <Space>
          {(o.status === 0 || o.status === 3) && (MANUAL.includes(o.pay_channel ?? '') || isAdmin) && <Button type="primary" onClick={() => setMode('confirm')}>核对到账</Button>}
          {o.status === 0 && o.pay_channel && ![...MANUAL, 'balance', 'admin', 'cardkey', 'invite'].includes(o.pay_channel) && <Button loading={query.isPending} onClick={() => query.mutate()}>主动查单</Button>}
          {o.status === 0 && <Button onClick={close}>关闭订单</Button>}
          {isAdmin && (o.status === 1 || o.status === 4) && o.refundable_cents > 0 && <Button danger onClick={() => setMode('refund')}>退款</Button>}
        </Space>
      )}>
      {q.isLoading ? <Skeleton active /> : q.isError || !o ? <Alert type="error" title="加载失败" description={(q.error as Error)?.message} /> : (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          <Space align="baseline" wrap>
            <Typography.Title level={3} style={{ margin: 0 }}>¥{yuan(o.amount_cents)}</Typography.Title>
            {o.bonus_cents ? <Typography.Text type="secondary">赠送 ¥{yuan(o.bonus_cents)}</Typography.Text> : null}
            <Tag color={ORDER_COLOR[o.status]}>{o.status_text}</Tag>
            <Tag color={ORDER_KIND[o.kind]?.color}>{ORDER_KIND[o.kind]?.text ?? '其他订单'}</Tag>
          </Space>
          {o.amount_mismatch && <Alert type="warning" showIcon title="渠道回调金额与订单金额不一致，未自动入账。核实后可人工确认或退款。" />}
          {o.claimed_paid_at && o.status === 0 && <Alert type="info" showIcon title={<>用户于 {dateTime(o.claimed_paid_at)} 点了“我已支付”，请到{o.pay_channel === 'qrpay' ? `${channelText(o)}的收款记录里` : '收款账户'}核对金额与备注码 <b>{o.transfer_code}</b>。</>} />}
          <Descriptions column={1} size="small" bordered styles={{ label: { width: 110 } }}>
            <Descriptions.Item label="订单号"><Typography.Text copyable>{o.order_no}</Typography.Text></Descriptions.Item>
            <Descriptions.Item label="内容">{o.title} · {orderKindSummary(o)}</Descriptions.Item>
            <Descriptions.Item label="用户">{o.user?.id ?? o.user_id} · {o.user?.phone ?? o.user_phone ?? '-'}{o.user?.nickname ? ` · ${o.user.nickname}` : ''}</Descriptions.Item>
            {o.workspace_id && (
              <Descriptions.Item label="工作区">
                <Button type="link" size="small" style={{ padding: 0, height: 'auto' }} onClick={() => { onClose(); nav(`/workspaces?open=${o.workspace_id}`) }}>
                  工作区 #{o.workspace_id}
                </Button>
              </Descriptions.Item>
            )}
            <Descriptions.Item label="渠道">{o.pay_channel === 'qrpay' ? channelText(o) : <>{CHANNEL[o.pay_channel ?? ''] ?? o.pay_channel ?? '-'}{o.pay_method ? ` · ${o.pay_method}` : ''}</>}{o.merchant ? ` · ${o.merchant.name}` : ''}</Descriptions.Item>
            {o.channel_trade_no && <Descriptions.Item label="渠道单号"><Typography.Text copyable>{o.channel_trade_no}</Typography.Text></Descriptions.Item>}
            {o.transfer_code && <Descriptions.Item label="备注码"><Typography.Text copyable strong>{o.transfer_code}</Typography.Text></Descriptions.Item>}
            <Descriptions.Item label="实付 / 已退">¥{yuan(o.paid_cents)} / ¥{yuan(o.refunded_cents)}</Descriptions.Item>
            <Descriptions.Item label="下单">{dateTime(o.created_at, true)}{o.client_ip ? ` · ${o.client_ip}` : ''}</Descriptions.Item>
            {o.paid_at && <Descriptions.Item label="支付">{dateTime(o.paid_at, true)}</Descriptions.Item>}
            {o.closed_at && <Descriptions.Item label="关闭">{dateTime(o.closed_at, true)}</Descriptions.Item>}
            {o.remark && <Descriptions.Item label="备注">{o.remark}</Descriptions.Item>}
          </Descriptions>
          {!!(o.refunds ?? []).length && (
            <Table size="small" rowKey="refund_no" pagination={false} title={() => <b>退款记录</b>} dataSource={o.refunds ?? []} columns={[
              { title: '金额', render: (_, r) => `¥${yuan(r.amount_cents)}` },
              { title: '状态', render: (_, r) => <Tag color={r.status === 1 ? 'green' : r.status === 2 ? 'red' : 'gold'}>{REFUND_TEXT[r.status]}</Tag> },
              { title: '去向', render: (_, r) => (r.to_balance ? '余额' : '原路') },
              { title: '原因', render: (_, r) => <>{r.reason}{r.error && <Typography.Text type="danger"> · {r.error}</Typography.Text>}</> },
              { title: '时间', render: (_, r) => dateTime(r.created_at) },
            ]} />
          )}
          {!!(o.commissions ?? []).length && (
            <Table size="small" rowKey={(c) => `${c.agent_id}-${c.level}`} pagination={false} title={() => <b>佣金</b>} dataSource={o.commissions ?? []} columns={[
              { title: '代理', render: (_, c) => `ID ${c.agent_id}` }, { title: '层级', render: (_, c) => `第 ${c.level} 级` },
              { title: '比例', render: (_, c) => percent(c.rate_bp) }, { title: '金额', render: (_, c) => `¥${yuan(c.amount_cents)}` },
              { title: '状态', render: (_, c) => COMMISSION_TEXT[c.status] ?? '待处理' },
            ]} />
          )}
          {!!(o.notifies ?? []).length && (
            <Table size="small" rowKey="id" pagination={false} title={() => <b>渠道回调</b>} dataSource={o.notifies ?? []} columns={[
              { title: '时间', render: (_, n) => dateTime(n.received_at, true) },
              { title: '验签', render: (_, n) => (n.verified ? <Tag color="green">通过</Tag> : <Tag color="red">失败</Tag>) },
              { title: '处理', render: (_, n) => (n.handled ? '已处理' : '未处理') },
              { title: '错误', render: (_, n) => n.error ?? '-' },
            ]} />
          )}
        </Space>
      )}
      {o && mode === 'confirm' && <ConfirmPaid o={o} onClose={() => setMode(null)} />}
      {o && mode === 'refund' && <RefundModal o={o} onClose={() => setMode(null)} />}
    </Drawer>
  )
}

function ConfirmPaid({ o, onClose }: { o: OrderDetail; onClose: () => void }) {
  const [form] = Form.useForm<{ amount: number; remark?: string }>()
  const m = useAdminAction((v: { amount: number; remark?: string }) => api.post(`/admin/orders/${o.order_no}/confirm-paid`, { amount_cents: cents(v.amount), remark: v.remark ?? '' }),
    '已确认到账并发放权益', onClose)
  const targetDesc = o.kind === 'recharge' ? '充值到用户余额' : '开通对应权益'
  return (
    <Modal open title="核对到账" okText="确认已收到" onCancel={onClose} confirmLoading={m.isPending} onOk={() => form.submit()} destroyOnHidden>
      <Alert type="warning" showIcon style={{ marginBottom: 16 }} title={`请先在${o.pay_channel === 'qrpay' ? `${channelText(o)}的收款记录` : '收款账户'}里确认这笔款项已到账，并核对金额和备注码 ${o.transfer_code ?? '-'}。确认后立即${targetDesc}，操作会记入审计日志。`} />
      <Form form={form} layout="vertical" initialValues={{ amount: o.amount_cents / 100 }} onFinish={(v) => m.mutate(v)}>
        <Form.Item name="amount" label="实际到账（元）" rules={[{ required: true, message: '请输入金额' },
          { validator: (_, v) => (cents(v) === o.amount_cents ? Promise.resolve() : Promise.reject(new Error(`与订单金额 ¥${yuan(o.amount_cents)} 不一致，不能确认`))) }]}>
          <InputNumber min={0} precision={2} style={{ width: '100%' }} prefix="¥" />
        </Form.Item>
        <Form.Item name="remark" label="备注（可选）"><Input placeholder="例：银行流水尾号 1234" /></Form.Item>
      </Form>
    </Modal>
  )
}

function RefundModal({ o, onClose }: { o: OrderDetail; onClose: () => void }) {
  const [form] = Form.useForm<{ amount: number; reason: string; to_balance: boolean }>()
  const m = useAdminAction((v: { amount: number; reason: string; to_balance: boolean }) => api.post<{ status: number; error: string | null }>(`/admin/orders/${o.order_no}/refund`, {
    amount_cents: cents(v.amount), reason: v.reason.trim(), to_balance: !!v.to_balance,
  }), (r) => (r.status === 2 ? `退款失败：${r.error ?? ''}` : r.status === 1 ? '退款成功' : '退款已提交，等待渠道处理'), onClose)
  const suggested = Math.min(o.suggested_refund_cents || o.refundable_cents, o.refundable_cents)
  return (
    <Modal open title="订单退款" okText="确认退款" okButtonProps={{ danger: true }} onCancel={onClose} confirmLoading={m.isPending} onOk={() => form.submit()} destroyOnHidden>
      <Typography.Paragraph type="secondary">
        实付 ¥{yuan(o.paid_cents)}，已退 ¥{yuan(o.refunded_cents)}。{o.suggested_refund_cents ? `按剩余天数折算建议退 ¥${yuan(o.suggested_refund_cents)}。` : ''}已开通的权益时长按退款比例扣回，佣金按比例冲回。
      </Typography.Paragraph>
      <Form form={form} layout="vertical" initialValues={{ amount: suggested / 100, to_balance: false }} onFinish={(v) => m.mutate(v)}>
        <Form.Item name="amount" label="退款金额（元）" rules={[{ required: true, message: '请输入金额' },
          { validator: (_, v) => { const c = cents(v); return c && c > 0 && c <= o.refundable_cents ? Promise.resolve() : Promise.reject(new Error(`最多可退 ¥${yuan(o.refundable_cents)}`)) } }]}>
          <InputNumber min={0.01} max={o.refundable_cents / 100} precision={2} style={{ width: '100%' }} prefix="¥" />
        </Form.Item>
        <Form.Item name="reason" label="退款原因" extra="用户会在站内消息里看到" rules={[{ required: true, whitespace: true, min: 2, message: '至少 2 个字' }]}>
          <Input.TextArea rows={2} />
        </Form.Item>
        <Form.Item name="to_balance" valuePropName="checked"><Checkbox>退到用户余额（不走原路退回）</Checkbox></Form.Item>
      </Form>
    </Modal>
  )
}
