import { Alert, Button, Card, Descriptions, Drawer, Empty, Input, Select, Space, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useState } from 'react'

import { useAdminTable } from '@/lib/hooks'
import { dateTime } from '@/lib/format'
import { GEN_KIND_TEXT, GEN_MODE_TEXT, genStatusMeta, HOLD_STATE, type AdminGeneration } from '@/lib/types'

export default function Generations() {
  const [workspace, setWorkspace] = useState('')
  const [status, setStatus] = useState('')
  const [kind, setKind] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [open, setOpen] = useState<AdminGeneration | null>(null)
  const table = useAdminTable<AdminGeneration>('/generations', {
    workspace_id: /^\d+$/.test(workspace) ? Number(workspace) : undefined,
    status: status || undefined,
    kind: kind || undefined,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
  })

  const columns: ColumnsType<AdminGeneration> = [
    { title: 'ID', dataIndex: 'id', width: 75 },
    { title: '工作区', width: 150, render: (_, row) => row.workspace_name ? `${row.workspace_name} (#${row.workspace_id})` : `#${row.workspace_id}` },
    { title: '类型 / 方式', width: 140, render: (_, row) => <Space orientation="vertical" size={0}><span>{GEN_KIND_TEXT[row.kind] ?? row.kind}</span><Typography.Text type="secondary">{GEN_MODE_TEXT[row.mode] ?? row.mode}</Typography.Text></Space> },
    { title: '模型', width: 180, render: (_, row) => <Space orientation="vertical" size={0}><Typography.Text code>{row.model}</Typography.Text><Typography.Text type="secondary" ellipsis={{ tooltip: row.vendor_model }}>{row.vendor_model || '-'}</Typography.Text></Space> },
    { title: '状态', width: 120, render: (_, row) => { const meta = genStatusMeta(row.status); return <Space wrap><Tag color={meta.color}>{meta.text}</Tag>{row.stuck && <Tag color="red">预扣未结</Tag>}</Space> } },
    { title: '额度', dataIndex: 'units', width: 85, align: 'right', render: (value: number) => `${value} 点` },
    { title: '创建 / 完成', width: 190, render: (_, row) => <Space orientation="vertical" size={0} style={{ fontSize: 12 }}><span>建：{dateTime(row.created_at, true)}</span><Typography.Text type="secondary">完：{dateTime(row.finished_at, true)}</Typography.Text></Space> },
    { title: '', width: 85, fixed: 'right', render: (_, row) => <Button type="link" size="small" onClick={() => setOpen(row)}>详情</Button> },
  ]

  return (
    <Card title="生成任务" extra={<Typography.Text type="secondary">查看额度预扣、结算和失败原因</Typography.Text>}>
      <Space wrap style={{ marginBottom: 16 }}>
        <Input allowClear value={workspace} onChange={(event) => setWorkspace(event.target.value.trim())} placeholder="工作区编号" style={{ width: 130 }} />
        <Select value={status} onChange={setStatus} style={{ width: 130 }} options={[{ value: '', label: '全部状态' }, ...Object.entries({ queued: '排队中', running: '生成中', done: '已完成', failed: '失败', cancelled: '已取消' }).map(([value, label]) => ({ value, label }))]} />
        <Select value={kind} onChange={setKind} style={{ width: 120 }} options={[{ value: '', label: '全部类型' }, { value: 'image', label: '图片' }, { value: 'video', label: '视频' }]} />
        <Input type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} style={{ width: 150 }} aria-label="开始日期" />
        <Input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} style={{ width: 150 }} aria-label="结束日期" />
        <Button onClick={() => { setWorkspace(''); setStatus(''); setKind(''); setDateFrom(''); setDateTo('') }}>清空筛选</Button>
      </Space>
      <Table rowKey="id" columns={columns} dataSource={table.rows} loading={table.loading} pagination={table.pagination} scroll={{ x: 1100 }} locale={{ emptyText: <Empty description="没有生成任务" /> }} onRow={(row) => ({ onDoubleClick: () => setOpen(row) })} />
      {open && <GenerationDrawer generation={open} onClose={() => setOpen(null)} />}
    </Card>
  )
}

function GenerationDrawer({ generation, onClose }: { generation: AdminGeneration; onClose: () => void }) {
  const status = genStatusMeta(generation.status)
  const hold = generation.hold
  return (
    <Drawer open onClose={onClose} title={`生成任务详情 · #${generation.id}`} size={680}>
      <Space orientation="vertical" size={16} style={{ width: '100%' }}>
        {generation.stuck && <Alert type="error" showIcon title="这条任务已经结束，但额度预扣还没有结算或退回" description="请检查媒体进程日志或手动核对额度流水。" />}
        <Descriptions bordered size="small" column={{ xs: 1, sm: 2 }}>
          <Descriptions.Item label="状态"><Tag color={status.color}>{status.text}</Tag></Descriptions.Item>
          <Descriptions.Item label="类型">{GEN_KIND_TEXT[generation.kind] ?? generation.kind} / {GEN_MODE_TEXT[generation.mode] ?? generation.mode}</Descriptions.Item>
          <Descriptions.Item label="工作区">{generation.workspace_name || '-'}（#{generation.workspace_id}）</Descriptions.Item>
          <Descriptions.Item label="模型">{generation.model}</Descriptions.Item>
          <Descriptions.Item label="服务商型号">{generation.vendor_model || '-'}</Descriptions.Item>
          <Descriptions.Item label="额度">{generation.units} 点</Descriptions.Item>
          <Descriptions.Item label="尝试次数">{generation.attempts}</Descriptions.Item>
          <Descriptions.Item label="服务商任务号">{generation.provider_task_id || '-'}</Descriptions.Item>
          <Descriptions.Item label="创建时间">{dateTime(generation.created_at, true)}</Descriptions.Item>
          <Descriptions.Item label="完成时间">{dateTime(generation.finished_at, true)}</Descriptions.Item>
          {generation.error && <Descriptions.Item label="失败原因" span={2}><Typography.Text type="danger">{generation.error}</Typography.Text></Descriptions.Item>}
        </Descriptions>
        <Card size="small" title="额度流水">
          {hold ? <Descriptions bordered size="small" column={1}>
            <Descriptions.Item label="状态"><Tag color={HOLD_STATE[hold.state]?.color}>{HOLD_STATE[hold.state]?.text ?? hold.state}</Tag></Descriptions.Item>
            <Descriptions.Item label="预扣额度">{hold.units} 点</Descriptions.Item>
            <Descriptions.Item label="实际结算">{hold.used_units == null ? '-' : `${hold.used_units} 点`}</Descriptions.Item>
            <Descriptions.Item label="视频段数">预扣 {hold.clips}，实际 {hold.used_clips ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="预扣时间">{dateTime(hold.created_at, true)}</Descriptions.Item>
            <Descriptions.Item label="结算时间">{dateTime(hold.settled_at, true)}</Descriptions.Item>
          </Descriptions> : <Typography.Text type="secondary">没有找到额度流水</Typography.Text>}
        </Card>
      </Space>
    </Drawer>
  )
}
