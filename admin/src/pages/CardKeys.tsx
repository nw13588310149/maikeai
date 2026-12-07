import { CopyOutlined, DownloadOutlined, PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Drawer, Empty, Form, InputNumber, Progress, Segmented, Select, Space, Table, Tag, Typography } from 'antd'
import { useState } from 'react'

import { api } from '@/lib/api'
import { confirmDanger, copyText } from '@/lib/feedback'
import { cents, dateTime, download, yuan } from '@/lib/format'
import { useAdminAction, useAdminGet } from '@/lib/hooks'
import type { Plan } from '@/lib/types'

interface Batch { batch_no: string; kind: 'plan' | 'balance'; plan: string | null; amount_cents: number; total: number; used: number; created_at: string }
interface CardKey { id: number; code: string; used_by: number | null; used_at: string | null; disabled: boolean; expire_at: string | null }

const exportCodes = (name: string, codes: string[]) => download(`${name}.txt`, new Blob([codes.join('\r\n')], { type: 'text/plain;charset=utf-8' }))

export default function CardKeys() {
  const q = useAdminGet<{ items: Batch[] }>('/cardkeys/batches')
  const [gen, setGen] = useState(false)
  const [open, setOpen] = useState<Batch | null>(null)
  return (
    <Card title="卡密批次" extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => setGen(true)}>生成卡密</Button>}>
      <Table rowKey="batch_no" loading={q.isLoading} dataSource={q.data?.items ?? []} pagination={{ pageSize: 20, hideOnSinglePage: true }} scroll={{ x: 760 }}
        locale={{ emptyText: <Empty description="还没有卡密。卡密可用于线下销售或活动赠送，兑换套餐订阅或账户余额" /> }}
        onRow={(b) => ({ onClick: () => setOpen(b), style: { cursor: 'pointer' } })}
        columns={[
          { title: '批次号', dataIndex: 'batch_no', render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
          { title: '内容', render: (_, b) => (b.kind === 'plan' ? <Space><Tag color="blue">套餐</Tag>{b.plan ?? '套餐已删除'}</Space> : <Space><Tag color="gold">余额</Tag>¥{yuan(b.amount_cents)}</Space>) },
          { title: '使用情况', width: 200, render: (_, b) => <Progress percent={b.total ? Math.round((b.used / b.total) * 100) : 0} size="small" format={() => `${b.used}/${b.total}`} /> },
          { title: '生成时间', width: 150, render: (_, b) => dateTime(b.created_at) },
        ]} />
      {gen && <GenDrawer onClose={() => setGen(false)} />}
      {open && <BatchDrawer b={open} onClose={() => setOpen(null)} />}
    </Card>
  )
}

interface GenForm { kind: 'plan' | 'balance'; plan_id?: number; amount?: number; count: number; expire_days: number }

function GenDrawer({ onClose }: { onClose: () => void }) {
  const plans = useAdminGet<{ items: Plan[] }>('/plans')
  const [form] = Form.useForm<GenForm>()
  const kind = Form.useWatch('kind', form) ?? 'plan'
  const count = Form.useWatch('count', form)
  const [result, setResult] = useState<{ batch_no: string; codes: string[] } | null>(null)
  const m = useAdminAction((v: GenForm) => api.post<{ batch_no: string; codes: string[] }>('/admin/cardkeys', {
    kind: v.kind, count: v.count, plan_id: v.kind === 'plan' ? v.plan_id : null, amount_cents: v.kind === 'balance' ? cents(v.amount) : 0, expire_days: v.expire_days ?? 0,
  }), (r) => `已生成 ${r.codes.length} 个卡密`, setResult)

  if (result) {
    return (
      <Drawer open onClose={onClose} size={560} title={`批次 ${result.batch_no}`}
        footer={<Space style={{ width: '100%', justifyContent: 'flex-end' }}>
          <Button icon={<CopyOutlined />} onClick={() => copyText(result.codes.join('\n'), `已复制 ${result.codes.length} 个卡密`)}>复制全部</Button>
          <Button type="primary" icon={<DownloadOutlined />} onClick={() => exportCodes(result.batch_no, result.codes)}>导出 TXT</Button>
        </Space>}>
        <Alert type="warning" showIcon title="卡密等同现金，请妥善保管，不要发到公开群聊。之后也可以在批次里再次查看。" style={{ marginBottom: 16 }} />
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: 6 }}>
          {result.codes.map((c) => <Typography.Text key={c} code copyable style={{ fontSize: 13 }}>{c}</Typography.Text>)}
        </div>
      </Drawer>
    )
  }
  return (
    <Drawer open onClose={onClose} size={440} title="生成卡密"
      footer={<Space style={{ width: '100%', justifyContent: 'flex-end' }}><Button onClick={onClose}>取消</Button><Button type="primary" loading={m.isPending} onClick={() => form.submit()}>生成 {count || ''} 个</Button></Space>}>
      <Form form={form} layout="vertical" initialValues={{ kind: 'plan', count: 10, expire_days: 0 }} onFinish={(v) => m.mutate(v)}>
        <Form.Item name="kind" label="类型"><Segmented block options={[{ value: 'plan', label: '套餐订阅' }, { value: 'balance', label: '账户余额' }]} /></Form.Item>
        {kind === 'plan'
          ? <Form.Item name="plan_id" label="套餐" rules={[{ required: true, message: '请选择套餐' }]}>
            <Select placeholder="请选择" loading={plans.isLoading} options={(plans.data?.items ?? []).map((p) => ({ value: p.id, label: `${p.name} · ${p.days} 天${p.enabled ? '' : '（已下架）'}` }))} />
          </Form.Item>
          : <Form.Item name="amount" label="面额（元）" rules={[{ required: true, message: '请填写面额' }, { type: 'number', min: 0.01, message: '面额需大于 0' }]}>
            <InputNumber min={0} precision={2} style={{ width: '100%' }} />
          </Form.Item>}
        <Form.Item name="count" label="数量" extra="单次最多 1000 个" rules={[{ required: true, message: '请填写数量' }]}><InputNumber min={1} max={1000} precision={0} style={{ width: '100%' }} /></Form.Item>
        <Form.Item name="expire_days" label="有效期（天）" extra="0 表示永久有效"><InputNumber min={0} max={3650} precision={0} style={{ width: '100%' }} /></Form.Item>
      </Form>
    </Drawer>
  )
}

function BatchDrawer({ b, onClose }: { b: Batch; onClose: () => void }) {
  const q = useAdminGet<{ items: CardKey[] }>('/cardkeys', { batch_no: b.batch_no })
  const disable = useAdminAction(() => api.post<{ disabled: number }>(`/admin/cardkeys/disable?batch_no=${encodeURIComponent(b.batch_no)}`), (r) => `已作废 ${r.disabled} 个未使用卡密`)
  const items = q.data?.items ?? []
  const now = Date.now()
  const unused = items.filter((c) => !c.used_by && !c.disabled).map((c) => c.code)
  return (
    <Drawer open onClose={onClose} size={640} title={`批次 ${b.batch_no}`}
      footer={<Space style={{ width: '100%', justifyContent: 'flex-end' }}>
        <Button disabled={!unused.length} icon={<DownloadOutlined />} onClick={() => exportCodes(`${b.batch_no}-未使用`, unused)}>导出未使用（{unused.length}）</Button>
        <Button danger disabled={!unused.length} onClick={() => confirmDanger({
          title: '作废未使用卡密', okText: '作废', content: `${unused.length} 个未使用的卡密将无法再兑换，已兑换的不受影响。此操作不可撤销。`,
          onOk: () => disable.mutateAsync().catch(() => undefined),
        })}>作废未使用</Button>
      </Space>}>
      <Table rowKey="id" size="small" loading={q.isLoading} dataSource={items} pagination={{ pageSize: 50, hideOnSinglePage: true }}
        columns={[
          { title: '卡密', render: (_, c) => <Typography.Text code copyable>{c.code}</Typography.Text> },
          { title: '状态', width: 220, render: (_, c) => (c.used_by ? <Tag color="green">用户 {c.used_by} · {dateTime(c.used_at)}</Tag>
            : c.disabled ? <Tag>已作废</Tag>
              : c.expire_at && new Date(c.expire_at).valueOf() < now ? <Tag color="orange">已过期</Tag> : <Tag color="blue">未使用</Tag>) },
        ]} />
    </Drawer>
  )
}
