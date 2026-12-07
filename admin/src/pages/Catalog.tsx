import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Divider, Drawer, Form, Input, InputNumber, Skeleton, Space, Switch, Table, Tabs, Tag, Typography } from 'antd'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { api } from '@/lib/api'
import { cents, percent, yuan } from '@/lib/format'
import { useAdminAction, useAdminGet } from '@/lib/hooks'
import { tierText, type Plan } from '@/lib/types'

interface Pkg { id: number; amount_cents: number; bonus_cents: number; enabled: boolean; sort_order: number }
interface Rate { level: number; rate_bp: number; label: string }

export default function Catalog() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') ?? 'plans'
  return (
    <Card>
      <Tabs activeKey={tab} onChange={(k) => setParams({ tab: k }, { replace: true })} items={[
        { key: 'plans', label: '订阅套餐', children: <Plans /> },
        { key: 'packages', label: '充值档位', children: <Packages /> },
        { key: 'rates', label: '代理比例', children: <Rates /> },
      ]} />
    </Card>
  )
}

function Plans() {
  const q = useAdminGet<{ items: Plan[] }>('/plans')
  const [edit, setEdit] = useState<Plan | 'new' | null>(null)
  return (
    <>
      <Space style={{ marginBottom: 16 }}><Button type="primary" icon={<PlusOutlined />} onClick={() => setEdit('new')}>添加套餐</Button></Space>
      <Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items ?? []} pagination={false} scroll={{ x: 1200 }}
        onRow={(p) => ({ onClick: () => setEdit(p), style: { cursor: 'pointer' } })}
        columns={[
          { title: '套餐', render: (_, p) => <Space wrap><Typography.Text strong>{p.name}</Typography.Text>{p.badge && <Tag color="magenta">{p.badge}</Tag>}{!p.enabled && <Tag>已下架</Tag>}</Space> },
          { title: '编码', dataIndex: 'code', width: 120, render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
          { title: '档位', dataIndex: 'tier', width: 90, align: 'right', render: (v: number) => (v === 0 ? <Tag>试用档</Tag> : tierText(v)) },
          { title: '天数', dataIndex: 'days', width: 70, align: 'right' },
          { title: '价格', width: 130, align: 'right', render: (_, p) => <Space size={6}><Typography.Text strong>¥{yuan(p.price_cents)}</Typography.Text>{p.original_cents ? <Typography.Text type="secondary" delete>¥{yuan(p.original_cents)}</Typography.Text> : null}</Space> },
          { title: '本地位', dataIndex: 'local_seats', width: 80, align: 'right' },
          { title: '云端位', dataIndex: 'cloud_seats', width: 80, align: 'right' },
          { title: '月 AI 额度', dataIndex: 'ai_units', width: 110, align: 'right', render: (v: number) => (v ?? 0).toLocaleString() },
          { title: '卖点', width: 220, render: (_, p) => {
            const list = p.features ?? []
            if (!list.length) return <Typography.Text type="secondary">-</Typography.Text>
            return <Typography.Text ellipsis={{ tooltip: list.join('；') }} style={{ maxWidth: 200 }}>{list.join(' · ')}</Typography.Text>
          } },
          { title: '限购', width: 80, align: 'right', render: (_, p) => p.limit_per_user || '不限' },
          { title: '售卖时间（北京）', width: 190, render: (_, p) => saleWindow(p) },
          { title: '排序', dataIndex: 'sort_order', width: 70, align: 'right' },
        ]} />
      {edit && <PlanDrawer p={edit === 'new' ? null : edit} onClose={() => setEdit(null)} />}
    </>
  )
}

interface PlanForm {
  code: string
  name: string
  days: number
  price: number
  original?: number | null
  tier: number
  local_seats: number
  cloud_seats: number
  ai_units: number
  features: string[]
  badge?: string
  description?: string
  limit_per_user: number
  sort_order: number
  enabled: boolean
  starts?: string
  ends?: string
}

/** 接口时间（UTC）转成北京时间的 “YYYY-MM-DDTHH:mm”，给 datetime-local 输入框用；后端把不带时区的时间按北京时间收 */
function cnLocal(iso: string | null | undefined): string {
  if (!iso) return ''
  const t = Date.parse(iso)
  return Number.isNaN(t) ? '' : new Date(t + 8 * 3600_000).toISOString().slice(0, 16)
}

function saleWindow(p: Plan): string {
  if (!p.starts_at && !p.ends_at) return '长期'
  return `${cnLocal(p.starts_at).replace('T', ' ') || '不限'} ～ ${cnLocal(p.ends_at).replace('T', ' ') || '不限'}`
}

function PlanDrawer({ p, onClose }: { p: Plan | null; onClose: () => void }) {
  const [form] = Form.useForm<PlanForm>()
  const m = useAdminAction((body: Record<string, unknown>) => (p ? api.put(`/admin/plans/${p.id}`, body) : api.post('/admin/plans', body)), '套餐已保存', onClose)
  const submit = (v: PlanForm) => m.mutate({
    code: v.code,
    name: v.name.trim(),
    days: v.days,
    price_cents: cents(v.price) ?? 0,
    original_cents: v.original ? cents(v.original) : null,
    tier: v.tier ?? 0,
    local_seats: v.local_seats ?? 0,
    cloud_seats: v.cloud_seats ?? 0,
    ai_units: v.ai_units ?? 0,
    features: (v.features ?? []).map((s) => (s ?? '').trim()).filter(Boolean),
    badge: v.badge?.trim() || null,
    description: v.description?.trim() || null,
    limit_per_user: v.limit_per_user ?? 0,
    enabled: v.enabled,
    sort_order: v.sort_order ?? 0,
    starts_at: v.starts ? `${v.starts}:00` : null,
    ends_at: v.ends ? `${v.ends}:00` : null,
  })
  return (
    <Drawer open onClose={onClose} size={580} title={p ? `编辑 ${p.name}` : '添加套餐'}
      footer={<Space style={{ width: '100%', justifyContent: 'flex-end' }}><Button onClick={onClose}>取消</Button><Button type="primary" loading={m.isPending} onClick={() => form.submit()}>保存</Button></Space>}>
      <Form form={form} layout="vertical" onFinish={submit} initialValues={{
        code: p?.code ?? '',
        name: p?.name ?? '',
        days: p?.days ?? 30,
        price: p ? p.price_cents / 100 : undefined,
        original: p?.original_cents ? p.original_cents / 100 : null,
        tier: p?.tier ?? 1,
        local_seats: p?.local_seats ?? 2,
        cloud_seats: p?.cloud_seats ?? 0,
        ai_units: p?.ai_units ?? 5000,
        features: p?.features?.length ? p.features : [],
        badge: p?.badge ?? '',
        description: p?.description ?? '',
        limit_per_user: p?.limit_per_user ?? 0,
        sort_order: p?.sort_order ?? 0,
        enabled: p?.enabled ?? true,
        starts: cnLocal(p?.starts_at),
        ends: cnLocal(p?.ends_at),
      }}>
        <Form.Item name="enabled" label="上架销售" extra="注册赠送的试用套餐应保持下架，避免出现在购买页" valuePropName="checked"><Switch /></Form.Item>
        <Space size={16} wrap style={{ width: '100%' }}>
          <Form.Item name="name" label="名称" style={{ flex: 1, minWidth: 220 }} rules={[{ required: true, whitespace: true, message: '请填写名称' }]}>
            <Input placeholder="例：专业版" />
          </Form.Item>
          <Form.Item name="code" label="编码" style={{ width: 220 }} extra="唯一标识，创建后不建议修改" rules={[{ required: true, pattern: /^[a-z0-9_]{2,32}$/, message: '2–32 位小写字母、数字、下划线' }]}>
            <Input placeholder="pro_30" />
          </Form.Item>
        </Space>

        <Space size={16} wrap>
          <Form.Item name="days" label="天数" rules={[{ required: true, message: '请填写天数' }]}><InputNumber min={1} max={3650} precision={0} style={{ width: 150 }} /></Form.Item>
          <Form.Item name="price" label="价格（元）" rules={[{ required: true, message: '请填写价格' }, { type: 'number', min: 0, message: '价格不能为负数' }]}><InputNumber min={0} precision={2} style={{ width: 150 }} /></Form.Item>
          <Form.Item name="original" label="划线原价（元）"><InputNumber min={0} precision={2} placeholder="可选" style={{ width: 150 }} /></Form.Item>
        </Space>

        <Divider titlePlacement="start" plain>套餐权益与档位</Divider>
        <Space size={16} wrap>
          <Form.Item name="tier" label="套餐档位" extra="0 为试用档，越大档位越高" rules={[{ required: true, message: '请填写档位' }]}>
            <InputNumber min={0} max={99} precision={0} style={{ width: 120 }} />
          </Form.Item>
          <Form.Item name="local_seats" label="本地执行位" extra="可绑本地账号数" rules={[{ required: true, message: '请填写本地执行位' }]}>
            <InputNumber min={0} max={1000} precision={0} style={{ width: 120 }} />
          </Form.Item>
          <Form.Item name="cloud_seats" label="云端位" extra="自带云端账号数" rules={[{ required: true, message: '请填写云端位' }]}>
            <InputNumber min={0} max={1000} precision={0} style={{ width: 120 }} />
          </Form.Item>
          <Form.Item name="ai_units" label="每月 AI 额度" extra="按自然月刷新" rules={[{ required: true, message: '请填写月 AI 额度' }]}>
            <InputNumber min={0} max={100_000_000} precision={0} style={{ width: 140 }} />
          </Form.Item>
        </Space>

        <Form.Item label="套餐卖点" extra="展示在商家控制台购买页的套餐卡片上">
          <Form.List name="features">
            {(fields, { add, remove, move }) => (
              <Space orientation="vertical" size={8} style={{ width: '100%' }}>
                {fields.map((field, index) => (
                  <Space key={field.key} style={{ display: 'flex', width: '100%' }} align="center">
                    <Form.Item {...field} noStyle rules={[{ required: true, whitespace: true, message: '请输入卖点文案或删除该行' }]}>
                      <Input placeholder={`卖点 ${index + 1}，例：支持 6 个社媒账号同时运行`} style={{ width: 380, maxWidth: '100%' }} />
                    </Form.Item>
                    <Button type="text" size="small" icon={<ArrowUpOutlined />} disabled={index === 0} aria-label="上移" onClick={() => move(index, index - 1)} />
                    <Button type="text" size="small" icon={<ArrowDownOutlined />} disabled={index === fields.length - 1} aria-label="下移" onClick={() => move(index, index + 1)} />
                    <Button type="text" size="small" danger icon={<DeleteOutlined />} aria-label="删除" onClick={() => remove(field.name)} />
                  </Space>
                ))}
                <Button type="dashed" icon={<PlusOutlined />} onClick={() => add('')}>添加卖点</Button>
              </Space>
            )}
          </Form.List>
        </Form.Item>

        <Divider titlePlacement="start" plain>展示与售卖限制</Divider>
        <Space size={16} wrap>
          <Form.Item name="badge" label="角标"><Input placeholder="例：推荐" style={{ width: 150 }} /></Form.Item>
          <Form.Item name="limit_per_user" label="每人限购" extra="0 不限"><InputNumber min={0} precision={0} style={{ width: 150 }} /></Form.Item>
          <Form.Item name="sort_order" label="排序" extra="小的在前"><InputNumber precision={0} style={{ width: 150 }} /></Form.Item>
        </Space>
        <Space size={16} wrap>
          <Form.Item name="starts" label="开售时间（北京时间）" extra="留空为立即"><Input type="datetime-local" style={{ width: 220 }} /></Form.Item>
          <Form.Item name="ends" label="停售时间（北京时间）" extra="留空为长期；到这个时间停售"><Input type="datetime-local" style={{ width: 220 }} /></Form.Item>
        </Space>
        <Form.Item name="description" label="补充描述"><Input.TextArea rows={2} placeholder="可选，显示在套餐卡片副标题" /></Form.Item>
      </Form>
    </Drawer>
  )
}

function Packages() {
  const q = useAdminGet<{ items: Pkg[] }>('/recharge-packages')
  const [edit, setEdit] = useState<Pkg | 'new' | null>(null)
  return (
    <>
      <Space style={{ marginBottom: 16 }}><Button type="primary" icon={<PlusOutlined />} onClick={() => setEdit('new')}>添加充值档位</Button></Space>
      <Table rowKey="id" loading={q.isLoading} dataSource={q.data?.items ?? []} pagination={false}
        onRow={(p) => ({ onClick: () => setEdit(p), style: { cursor: 'pointer' } })}
        columns={[
          { title: '充值金额', render: (_, p) => <Typography.Text strong>¥{yuan(p.amount_cents)}</Typography.Text> },
          { title: '赠送', render: (_, p) => (p.bonus_cents ? <Typography.Text type="success">送 ¥{yuan(p.bonus_cents)}</Typography.Text> : '-') },
          { title: '状态', width: 100, render: (_, p) => (p.enabled ? <Tag color="green">启用</Tag> : <Tag>已停用</Tag>) },
          { title: '排序', dataIndex: 'sort_order', width: 80, align: 'right' },
        ]} />
      {edit && <PackageDrawer p={edit === 'new' ? null : edit} onClose={() => setEdit(null)} />}
    </>
  )
}

function PackageDrawer({ p, onClose }: { p: Pkg | null; onClose: () => void }) {
  const [form] = Form.useForm<{ amount: number; bonus?: number | null; sort_order: number; enabled: boolean }>()
  const m = useAdminAction((body: Record<string, unknown>) => (p ? api.put(`/admin/recharge-packages/${p.id}`, body) : api.post('/admin/recharge-packages', body)), '已保存', onClose)
  return (
    <Drawer open onClose={onClose} size={420} title={p ? '编辑充值档位' : '添加充值档位'}
      footer={<Space style={{ width: '100%', justifyContent: 'flex-end' }}><Button onClick={onClose}>取消</Button><Button type="primary" loading={m.isPending} onClick={() => form.submit()}>保存</Button></Space>}>
      <Form form={form} layout="vertical"
        initialValues={{ amount: p ? p.amount_cents / 100 : undefined, bonus: p?.bonus_cents ? p.bonus_cents / 100 : null, sort_order: p?.sort_order ?? 0, enabled: p?.enabled ?? true }}
        onFinish={(v) => m.mutate({ amount_cents: cents(v.amount), bonus_cents: v.bonus ? cents(v.bonus) : 0, enabled: v.enabled, sort_order: v.sort_order ?? 0 })}>
        <Form.Item name="enabled" label="启用" valuePropName="checked"><Switch /></Form.Item>
        <Form.Item name="amount" label="充值金额（元）" rules={[{ required: true, message: '请填写金额' }, { type: 'number', min: 1, message: '至少 1 元' }]}><InputNumber min={0} precision={2} style={{ width: '100%' }} /></Form.Item>
        <Form.Item name="bonus" label="赠送金额（元）" extra="赠送部分不计佣金"><InputNumber min={0} precision={2} placeholder="0" style={{ width: '100%' }} /></Form.Item>
        <Form.Item name="sort_order" label="排序"><InputNumber precision={0} style={{ width: '100%' }} /></Form.Item>
      </Form>
    </Drawer>
  )
}

interface RateRow { level: number; rate: number | null; label: string }

function Rates() {
  const q = useAdminGet<{ items: Rate[] }>('/agent-rates')
  const [rows, setRows] = useState<RateRow[]>([])
  useEffect(() => { if (q.data) setRows(q.data.items.map((r) => ({ level: r.level, rate: r.rate_bp / 100, label: r.label }))) }, [q.data])
  const bp = rows.map((r) => (r.rate == null ? null : Math.round(r.rate * 100)))
  const err = bp.some((v) => v == null || v > 9000) ? '比例需在 0%–90% 之间'
    : bp.some((v, i) => i > 0 && v! >= bp[i - 1]!) ? '下级比例必须低于上级' : ''
  const m = useAdminAction(() => api.put('/admin/agent-rates', { items: rows.map((r, i) => ({ level: r.level, rate_bp: bp[i], label: r.label.trim() })) }), '代理比例已保存')
  if (q.isLoading) return <Skeleton active />
  const upd = (i: number, patch: Partial<RateRow>) => setRows(rows.map((x, j) => (j === i ? { ...x, ...patch } : x)))
  return (
    <Space orientation="vertical" size={16} style={{ width: '100%', maxWidth: 640 }}>
      <Alert type="info" showIcon title="只对之后的订单生效。代理可以给自己的下级设置更低的个人比例；层级数量和计佣模式在“站点设置 → 代理”里修改。" />
      <Table rowKey="level" dataSource={rows} pagination={false} size="middle"
        columns={[
          { title: '层级', width: 80, render: (_, r) => `${r.level} 级` },
          { title: '名称', render: (_, r, i) => <Input value={r.label} onChange={(e) => upd(i, { label: e.target.value })} aria-label={`${r.level} 级名称`} /> },
          { title: '默认比例', width: 160, render: (_, r, i) => <InputNumber value={r.rate} min={0} max={90} precision={2} suffix="%" onChange={(v) => upd(i, { rate: v })} style={{ width: '100%' }} aria-label={`${r.level} 级比例`} /> },
          { title: '', width: 60, render: (_, _r, i) => (i === rows.length - 1 && rows.length > 1 ? <Button type="text" danger icon={<DeleteOutlined />} aria-label="删除这一级" onClick={() => setRows(rows.slice(0, -1))} /> : null) },
        ]} />
      {err ? <Typography.Text type="danger">{err}</Typography.Text>
        : <Typography.Text type="secondary">当前：{rows.map((r, i) => `${r.label} ${percent(bp[i])}`).join(' · ')}</Typography.Text>}
      <Space>
        {rows.length < 3 && <Button icon={<PlusOutlined />} onClick={() => { const n = (rows[rows.length - 1]?.level ?? 0) + 1; setRows([...rows, { level: n, rate: 0, label: `${n}级代理` }]) }}>添加一级</Button>}
        <Button type="primary" disabled={!!err} loading={m.isPending} onClick={() => m.mutate()}>保存</Button>
      </Space>
    </Space>
  )
}
