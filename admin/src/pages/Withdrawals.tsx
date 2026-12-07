import { Alert, Button, Card, Descriptions, Drawer, Empty, Input, Segmented, Space, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useState } from 'react'

import { api } from '@/lib/api'
import { dateTime, yuan } from '@/lib/format'
import { useAdminAction, useAdminTable } from '@/lib/hooks'

interface W { id: number; user_id: number; amount_cents: number; method: string; account: string; real_name: string; status: number; status_text: string; remark: string | null; created_at: string; handled_at: string | null }

const METHOD: Record<string, string> = { alipay: '支付宝', wechat: '微信', bank: '银行卡' }
const COLOR: Record<number, string> = { 0: 'gold', 1: 'blue', 2: 'red', 3: 'green' }

export default function Withdrawals() {
  const [f, setF] = useState<string>('0')
  const t = useAdminTable<W>('/withdrawals', { status: f === 'all' ? undefined : Number(f) })
  const [open, setOpen] = useState<W | null>(null)
  const columns: ColumnsType<W> = [
    { title: 'ID', dataIndex: 'id', width: 70 },
    { title: '收款人', render: (_, w) => <Space orientation="vertical" size={0}><Typography.Text strong>{w.real_name}</Typography.Text><Typography.Text type="secondary" style={{ fontSize: 12 }}>{METHOD[w.method] ?? w.method} · {w.account}</Typography.Text></Space> },
    { title: '用户', width: 90, render: (_, w) => `ID ${w.user_id}` },
    { title: '金额', width: 110, align: 'right', render: (_, w) => <Typography.Text strong>¥{yuan(w.amount_cents)}</Typography.Text> },
    { title: '状态', width: 100, render: (_, w) => <Tag color={COLOR[w.status]}>{w.status_text}</Tag> },
    { title: '申请时间', width: 150, render: (_, w) => dateTime(w.created_at) },
    { title: '', width: 70, fixed: 'right', render: (_, w) => <Button type="link" size="small" onClick={() => setOpen(w)}>{w.status <= 1 ? '处理' : '查看'}</Button> },
  ]
  return (
    <Card>
      <div style={{ marginBottom: 16, overflowX: 'auto' }}>
        <Segmented value={f} onChange={(v) => setF(String(v))} options={[{ value: '0', label: '待审核' }, { value: '1', label: '待打款' }, { value: '3', label: '已打款' }, { value: '2', label: '已驳回' }, { value: 'all', label: '全部' }]} />
      </div>
      <Table rowKey="id" columns={columns} dataSource={t.rows} loading={t.loading} pagination={t.pagination} scroll={{ x: 760 }}
        locale={{ emptyText: <Empty description="没有提现申请" /> }} />
      {open && <WithdrawDrawer w={open} onClose={() => setOpen(null)} />}
    </Card>
  )
}

function WithdrawDrawer({ w, onClose }: { w: W; onClose: () => void }) {
  const [remark, setRemark] = useState(w.remark ?? '')
  const act = useAdminAction((action: 'approve' | 'paid' | 'reject') => api.post(`/admin/withdrawals/${w.id}`, { action, remark: remark.trim() }), '已处理', onClose)
  const pending = w.status === 0 || w.status === 1
  return (
    <Drawer open onClose={onClose} size={480} title="提现申请"
      footer={pending && (
        <Space style={{ width: '100%', justifyContent: 'flex-end' }}>
          <Button danger disabled={remark.trim().length < 2} loading={act.isPending} onClick={() => act.mutate('reject')}>驳回并退回</Button>
          {w.status === 0 && <Button loading={act.isPending} onClick={() => act.mutate('approve')}>审核通过</Button>}
          <Button type="primary" loading={act.isPending} onClick={() => act.mutate('paid')}>已打款</Button>
        </Space>
      )}>
      <Space orientation="vertical" size={16} style={{ width: '100%' }}>
        <Typography.Title level={2} style={{ margin: 0 }}>¥{yuan(w.amount_cents)}</Typography.Title>
        <Descriptions column={1} size="small" bordered styles={{ label: { width: 100 } }}>
          <Descriptions.Item label="状态"><Tag color={COLOR[w.status]}>{w.status_text}</Tag></Descriptions.Item>
          <Descriptions.Item label="收款方式">{METHOD[w.method] ?? w.method}</Descriptions.Item>
          <Descriptions.Item label="收款账号"><Typography.Text copyable strong>{w.account}</Typography.Text></Descriptions.Item>
          <Descriptions.Item label="真实姓名"><Typography.Text copyable strong>{w.real_name}</Typography.Text></Descriptions.Item>
          <Descriptions.Item label="用户">ID {w.user_id}</Descriptions.Item>
          <Descriptions.Item label="申请时间">{dateTime(w.created_at, true)}</Descriptions.Item>
          {w.handled_at && <Descriptions.Item label="处理时间">{dateTime(w.handled_at, true)}</Descriptions.Item>}
          {!pending && w.remark && <Descriptions.Item label="备注">{w.remark}</Descriptions.Item>}
        </Descriptions>
        {pending && (
          <>
            <Alert type="info" showIcon title="核实收款信息无误后，请线下完成打款再点击“已打款”；若驳回申请，款项将退回用户账户（可用于购买套餐），驳回时必须填写原因。" />
            <div>
              <Typography.Text strong>备注 / 驳回原因</Typography.Text>
              <Input.TextArea rows={2} value={remark} onChange={(e) => setRemark(e.target.value)} placeholder="驳回时必填，用户会看到" style={{ marginTop: 8 }} />
            </div>
          </>
        )}
      </Space>
    </Drawer>
  )
}
