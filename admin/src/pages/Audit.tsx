import { Card, Empty, Input, Select, Table, Typography } from 'antd'
import { useState } from 'react'

import { SearchInput, Toolbar } from '@/components/Toolbar'
import { dateTime } from '@/lib/format'
import { useAdminTable } from '@/lib/hooks'

interface Log { id: number; actor_id: number | null; action: string; target: string | null; detail: unknown; ip: string | null; created_at: string }

const GROUPS = [
  { value: '', label: '全部操作' },
  { value: 'workspace', label: '工作区' },
  { value: 'user', label: '用户' },
  { value: 'balance', label: '余额' },
  { value: 'order', label: '订单' },
  { value: 'refund', label: '退款' },
  { value: 'withdraw', label: '提现' },
  { value: 'merchant', label: '商户' },
  { value: 'plan', label: '套餐' },
  { value: 'package', label: '充值档位' },
  { value: 'cardkey', label: '卡密' },
  { value: 'agent', label: '代理' },
  { value: 'runner', label: '执行端' },
  { value: 'selector', label: '选择器' },
  { value: 'llm', label: 'AI 服务' },
  { value: 'settings', label: '站点设置' },
]

function detailText(d: unknown) {
  if (d == null || d === '') return ''
  return typeof d === 'string' ? d : JSON.stringify(d)
}

export default function Audit() {
  const [action, setAction] = useState('')
  const [target, setTarget] = useState('')
  const [actor, setActor] = useState('')
  const t = useAdminTable<Log>('/audit', { action: action || undefined, target: target || undefined, actor_id: /^\d+$/.test(actor) ? actor : undefined }, 50)
  return (
    <Card>
      <Toolbar>
        <Select value={action} onChange={setAction} options={GROUPS} style={{ width: 140 }} />
        <SearchInput value={target} onChange={setTarget} placeholder="对象（订单号、工作区 ID、用户 ID 等）" />
        <Input value={actor} onChange={(e) => setActor(e.target.value.trim())} placeholder="操作人 ID" allowClear style={{ width: 120 }} />
      </Toolbar>
      <Table rowKey="id" dataSource={t.rows} loading={t.loading} pagination={t.pagination} size="middle" scroll={{ x: 900 }}
        locale={{ emptyText: <Empty description="没有审计记录" /> }}
        expandable={{
          rowExpandable: (l) => !!detailText(l.detail),
          expandedRowRender: (l) => <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-all', fontSize: 12 }}>{JSON.stringify(l.detail, null, 2)}</pre>,
        }}
        columns={[
          { title: '时间', width: 170, render: (_, l) => dateTime(l.created_at, true) },
          { title: '操作', width: 200, render: (_, l) => <Typography.Text code>{l.action}</Typography.Text> },
          { title: '对象', width: 200, render: (_, l) => l.target ?? '-' },
          { title: '操作人', width: 100, render: (_, l) => (l.actor_id ? `#${l.actor_id}` : '系统') },
          { title: 'IP', width: 140, render: (_, l) => l.ip ?? '-' },
          { title: '详情', ellipsis: true, render: (_, l) => <Typography.Text type="secondary" style={{ fontSize: 12 }}>{detailText(l.detail)}</Typography.Text> },
        ]} />
    </Card>
  )
}
