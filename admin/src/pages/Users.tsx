import { Alert, Button, Card, Descriptions, Drawer, Dropdown, Empty, Form, Input, InputNumber, Modal, Segmented, Select, Skeleton, Space, Table, Tabs, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import dayjs from 'dayjs'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { SearchInput, Toolbar } from '@/components/Toolbar'
import { api } from '@/lib/api'
import { useIsAdmin } from '@/lib/auth'
import { confirmDanger } from '@/lib/feedback'
import { cents, dateTime, newRequestId, percent, yuan } from '@/lib/format'
import { useAdminAction, useAdminGet, useAdminTable } from '@/lib/hooks'
import { LEDGER_KIND_TEXT, ROLE, userName, type AdminUser, type Order, type UserWorkspaceSummary } from '@/lib/types'

import { ORDER_COLOR } from './Orders'

interface UserDetail {
  user: AdminUser
  parent: AdminUser | null
  downlines: number
  workspace?: UserWorkspaceSummary | null
  orders: Order[]
  ledger: { delta_cents: number; balance_after: number; kind: string; remark: string | null; created_at: string }[]
  sessions: { id: number; device: string | null; platform: string | null; ip: string | null; last_seen_at: string | null }[]
}

const ROLE_COLOR = { user: 'default', support: 'blue', admin: 'gold' } as const

function extractWorkspace(u: AdminUser, detailWs?: UserWorkspaceSummary | null): {
  id: number | null
  name: string | null
  plan_name: string | null
  expire_at: string | null
  active: boolean
} {
  const ws = detailWs ?? u.workspace
  const expire = ws?.expire_at ?? u.expire_at ?? null
  const active = ws?.active ?? u.subscription_active ?? (expire ? dayjs(expire).valueOf() > Date.now() : false)
  return {
    id: ws?.id ?? u.workspace_id ?? null,
    name: ws?.name ?? u.workspace_name ?? null,
    plan_name: ws?.plan_name ?? u.plan_name ?? null,
    expire_at: expire,
    active,
  }
}

export default function Users() {
  const [q, setQ] = useState('')
  const [f, setF] = useState<'all' | 'agent' | 'support' | 'admin'>('all')
  const t = useAdminTable<AdminUser>('/users', { q, agent: f === 'agent' || undefined, role: f === 'support' || f === 'admin' ? f : undefined })
  const [open, setOpen] = useState<number | null>(null)
  const nav = useNavigate()

  const columns: ColumnsType<AdminUser> = [
    { title: 'ID', dataIndex: 'id', width: 80 },
    { title: '用户', render: (_, u) => (
      <Space orientation="vertical" size={0}>
        <Space size={4} wrap>
          <Typography.Text strong>{userName(u)}</Typography.Text>
          {u.role !== 'user' && <Tag color={ROLE_COLOR[u.role]}>{ROLE[u.role]}</Tag>}
          {u.status === 2 && <Tag color="red">已禁用</Tag>}
        </Space>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>{u.phone ?? '-'}</Typography.Text>
      </Space>
    ) },
    { title: '工作区', width: 160, render: (_, u) => {
      const ws = extractWorkspace(u)
      if (!ws.name && !ws.id) return '-'
      const to = ws.id ? `/workspaces?open=${ws.id}` : `/workspaces?q=${encodeURIComponent(ws.name ?? '')}`
      return (
        <Button type="link" size="small" style={{ padding: 0, height: 'auto' }} onClick={() => nav(to)}>
          {ws.name || `工作区 #${ws.id}`}
        </Button>
      )
    } },
    { title: '套餐', width: 130, render: (_, u) => {
      const ws = extractWorkspace(u)
      if (!ws.plan_name) return <Typography.Text type="secondary">未开通</Typography.Text>
      return <Space size={4} wrap><span>{ws.plan_name}</span>{!ws.active && ws.expire_at && <Tag color="orange">已到期</Tag>}</Space>
    } },
    { title: '到期时间', width: 150, render: (_, u) => {
      const ws = extractWorkspace(u)
      return dateTime(ws.expire_at)
    } },
    { title: '代理', width: 130, render: (_, u) => (u.agent_level ? <Tag color="cyan">{u.agent_level} 级 · {percent(u.effective_rate_bp)}</Tag> : '-') },
    { title: '余额', width: 110, align: 'right', render: (_, u) => `¥${yuan(u.balance_cents)}` },
    { title: '注册时间', width: 150, render: (_, u) => dateTime(u.created_at) },
    { title: '最近登录', width: 150, render: (_, u) => dateTime(u.last_login_at) },
    { title: '', width: 70, fixed: 'right', render: (_, u) => <Button type="link" size="small" onClick={() => setOpen(u.id)}>详情</Button> },
  ]

  return (
    <Card>
      <Toolbar>
        <SearchInput value={q} onChange={setQ} placeholder="手机号 / 用户名 / 昵称 / 邀请码 / ID" />
        <Segmented value={f} onChange={(v) => setF(v as typeof f)} options={[{ value: 'all', label: '全部' }, { value: 'agent', label: '代理' }, { value: 'support', label: '客服' }, { value: 'admin', label: '管理员' }]} />
      </Toolbar>
      <Table rowKey="id" columns={columns} dataSource={t.rows} loading={t.loading} pagination={t.pagination} scroll={{ x: 1180 }}
        onRow={(u) => ({ onDoubleClick: () => setOpen(u.id) })} locale={{ emptyText: <Empty description="没有找到用户" /> }} />
      {open && <UserDrawer id={open} onClose={() => setOpen(null)} />}
    </Card>
  )
}

type Mode = 'balance' | 'password' | 'agent' | null

function UserDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const q = useAdminGet<UserDetail>(`/users/${id}`)
  const isAdmin = useIsAdmin()
  const nav = useNavigate()
  const [mode, setMode] = useState<Mode>(null)
  const patch = useAdminAction((body: Record<string, unknown>) => api.patch(`/admin/users/${id}`, body), '已保存')
  const d = q.data
  const ws = d ? extractWorkspace(d.user, d.workspace) : null

  const goGrant = () => {
    if (!d) return
    onClose()
    if (ws?.id) {
      nav(`/workspaces?open=${ws.id}&grant=1`)
    } else {
      nav(`/workspaces?q=${encodeURIComponent(ws?.name || d.user.phone || String(d.user.id))}&grant=1`)
    }
  }

  const ban = () => d && confirmDanger({
    title: d.user.status === 2 ? '解除禁用' : '禁用账号',
    okText: d.user.status === 2 ? '解除' : '禁用',
    danger: d.user.status !== 2,
    content: d.user.status === 2 ? '解除后用户可以重新登录商家控制台。' : '禁用后该用户所有登录设备立即下线，且不能再登录。',
    onOk: () => patch.mutateAsync({ status: d.user.status === 2 ? 1 : 2 }).catch(() => undefined),
  })

  return (
    <Drawer open onClose={onClose} size={720} title={d ? `${userName(d.user)} · ID ${d.user.id}` : '用户详情'}
      extra={isAdmin && d && (
        <Space>
          <Button type="primary" onClick={() => setMode('balance')}>调整余额</Button>
          <Dropdown trigger={['click']} menu={{ items: [
            { key: 'grant', label: '去工作区赠送/调整套餐', onClick: goGrant },
            { key: 'agent', label: '角色与代理', onClick: () => setMode('agent') },
            { key: 'password', label: '重置密码', onClick: () => setMode('password') },
            { type: 'divider' },
            { key: 'ban', danger: d.user.status !== 2, label: d.user.status === 2 ? '解除禁用' : '禁用账号', onClick: ban },
          ] }}><Button>更多操作</Button></Dropdown>
        </Space>
      )}>
      {q.isLoading ? <Skeleton active /> : q.isError || !d ? <Alert type="error" title="加载失败" description={(q.error as Error)?.message} /> : (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          {d.user.status === 2 && <Alert type="error" showIcon title="该账号已被禁用" />}
          <Descriptions column={{ xs: 1, sm: 2 }} size="small" bordered>
            <Descriptions.Item label="手机号">{d.user.phone ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="角色"><Tag color={ROLE_COLOR[d.user.role]}>{ROLE[d.user.role]}</Tag></Descriptions.Item>
            <Descriptions.Item label="所属工作区">
              {ws?.id || ws?.name ? (
                <Button
                  type="link"
                  size="small"
                  style={{ padding: 0, height: 'auto' }}
                  onClick={() => {
                    onClose()
                    nav(ws.id ? `/workspaces?open=${ws.id}` : `/workspaces?q=${encodeURIComponent(ws.name ?? '')}`)
                  }}
                >
                  {ws.name || `工作区 #${ws.id}`}
                </Button>
              ) : '-'}
            </Descriptions.Item>
            <Descriptions.Item label="套餐与到期">
              {ws?.plan_name ? `${ws.plan_name}（${dateTime(ws.expire_at)}）` : '未开通'}
            </Descriptions.Item>
            <Descriptions.Item label="余额">¥{yuan(d.user.balance_cents)}</Descriptions.Item>
            <Descriptions.Item label="佣金冲回欠款">¥{yuan(Math.max(0, -(d.user.commission_cents ?? 0)))}</Descriptions.Item>
            <Descriptions.Item label="代理">{d.user.agent_level ? `${d.user.agent_level} 级 · ${percent(d.user.effective_rate_bp)}${d.user.agent_rate_bp != null ? '（个人比例）' : ''}` : '否'}</Descriptions.Item>
            <Descriptions.Item label="下级">{d.downlines ?? 0} 人</Descriptions.Item>
            <Descriptions.Item label="上级">{d.parent ? `${userName(d.parent)} · ID ${d.parent.id}` : '无'}</Descriptions.Item>
            <Descriptions.Item label="邀请码"><Typography.Text copyable={!!d.user.invite_code}>{d.user.invite_code ?? '-'}</Typography.Text></Descriptions.Item>
            <Descriptions.Item label="注册时间">{dateTime(d.user.created_at)}</Descriptions.Item>
            <Descriptions.Item label="最近登录">{d.user.last_login_at ? `${dateTime(d.user.last_login_at)} · ${d.user.last_login_ip ?? ''}` : '-'}</Descriptions.Item>
          </Descriptions>
          <Tabs items={[
            { key: 'orders', label: '最近订单', children: (
              <Table size="small" rowKey="order_no" pagination={false} dataSource={d.orders ?? []} locale={{ emptyText: '没有订单' }} columns={[
                { title: '时间', render: (_, o) => dateTime(o.created_at) },
                { title: '内容', dataIndex: 'title' },
                { title: '金额', align: 'right', render: (_, o) => `¥${yuan(o.amount_cents)}` },
                { title: '状态', render: (_, o) => <Tag color={ORDER_COLOR[o.status]}>{o.status_text}</Tag> },
              ]} />
            ) },
            { key: 'ledger', label: '余额流水', children: (
              <Table size="small" rowKey={(_, i) => String(i)} pagination={false} dataSource={d.ledger ?? []} locale={{ emptyText: '没有余额变动' }} columns={[
                { title: '时间', render: (_, l) => dateTime(l.created_at) },
                { title: '变动', align: 'right', render: (_, l) => <Typography.Text type={l.delta_cents < 0 ? 'danger' : 'success'}>{yuan(l.delta_cents, { sign: true })}</Typography.Text> },
                { title: '余额', align: 'right', render: (_, l) => yuan(l.balance_after) },
                { title: '说明', render: (_, l) => l.remark || LEDGER_KIND_TEXT[l.kind] || '余额变动' },
              ]} />
            ) },
            { key: 'sessions', label: `在线设备 ${(d.sessions ?? []).length}`, children: (
              <Table size="small" rowKey="id" pagination={false} dataSource={d.sessions ?? []} locale={{ emptyText: '当前无活跃登录设备' }} columns={[
                { title: '设备', render: (_, s) => s.device ?? '未知设备' },
                { title: '平台', render: (_, s) => s.platform ?? '-' },
                { title: 'IP', render: (_, s) => s.ip ?? '-' },
                { title: '最近活跃', render: (_, s) => dateTime(s.last_seen_at) },
              ]} />
            ) },
          ]} />
        </Space>
      )}
      {d && mode === 'balance' && <BalanceModal u={d.user} onClose={() => setMode(null)} />}
      {d && mode === 'password' && <PasswordModal u={d.user} onClose={() => setMode(null)} />}
      {d && mode === 'agent' && <AgentModal u={d.user} onClose={() => setMode(null)} />}
    </Drawer>
  )
}

function BalanceModal({ u, onClose }: { u: AdminUser; onClose: () => void }) {
  const [form] = Form.useForm<{ amount: number; remark: string }>()
  const [rid] = useState(newRequestId)
  const m = useAdminAction((v: { amount: number; remark: string }) => api.post<{ balance_cents: number }>(`/admin/users/${u.id}/balance`, {
    delta_cents: cents(v.amount, true), remark: v.remark.trim(), request_id: rid,
  }), (r) => `已调整，当前余额 ¥${yuan(r.balance_cents)}`, onClose)
  return (
    <Modal open title={`调整余额 · ${userName(u)}`} onCancel={onClose} confirmLoading={m.isPending} onOk={() => form.submit()} destroyOnHidden>
      <Typography.Paragraph type="secondary">当前余额 ¥{yuan(u.balance_cents)}。人工加款不产生佣金，用户会收到站内消息通知。</Typography.Paragraph>
      <Form form={form} layout="vertical" onFinish={(v) => m.mutate(v)}>
        <Form.Item name="amount" label="金额（元，扣减填负数）" rules={[{ required: true, message: '请输入金额' }, {
          validator: (_, v) => {
            const c = cents(v, true)
            if (!c) return Promise.reject(new Error('请输入非 0 金额'))
            return u.balance_cents + c < 0 ? Promise.reject(new Error('扣减后余额不能为负')) : Promise.resolve()
          },
        }]}>
          <InputNumber precision={2} style={{ width: '100%' }} prefix="¥" placeholder="例：50 或 -20" />
        </Form.Item>
        <Form.Item name="remark" label="原因" extra="会显示给用户" rules={[{ required: true, whitespace: true, min: 2, message: '至少 2 个字' }]}>
          <Input placeholder="例：活动赠送或异常补偿" />
        </Form.Item>
      </Form>
    </Modal>
  )
}

function PasswordModal({ u, onClose }: { u: AdminUser; onClose: () => void }) {
  const [form] = Form.useForm<{ password: string }>()
  const m = useAdminAction((v: { password: string }) => api.post(`/admin/users/${u.id}/password`, v), '密码已重置，用户所有设备已下线', onClose)
  return (
    <Modal open title={`重置 ${userName(u)} 的密码`} okText="重置密码" onCancel={onClose} confirmLoading={m.isPending} onOk={() => form.submit()} destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={(v) => m.mutate(v)}>
        <Form.Item name="password" label="新密码" extra="请通过客服渠道告知用户，并提醒其登录后修改" rules={[{ required: true, min: 8, message: '至少 8 位' }]}>
          <Input.Password autoComplete="new-password" />
        </Form.Item>
      </Form>
    </Modal>
  )
}

function AgentModal({ u, onClose }: { u: AdminUser; onClose: () => void }) {
  const [form] = Form.useForm<{ role: string; agent_level: number; rate?: number | null; parent_id?: number | null }>()
  const m = useAdminAction((body: Record<string, unknown>) => api.patch(`/admin/users/${u.id}`, body), '已保存', onClose)
  const save = (v: { role: string; agent_level: number; rate?: number | null; parent_id?: number | null }) => {
    const body: Record<string, unknown> = {}
    if (v.role !== u.role) body.role = v.role
    if (v.agent_level !== u.agent_level) body.agent_level = v.agent_level
    const bp = v.rate == null ? -1 : Math.round(v.rate * 100)
    if (bp !== (u.agent_rate_bp ?? -1)) body.agent_rate_bp = bp
    const pid = v.parent_id ?? null
    if (pid !== u.parent_id) body.parent_id = pid
    if (!Object.keys(body).length) { onClose(); return }
    m.mutate(body)
  }
  return (
    <Modal open title="角色与代理" onCancel={onClose} confirmLoading={m.isPending} onOk={() => form.submit()} destroyOnHidden>
      <Form form={form} layout="vertical" onFinish={save} initialValues={{
        role: u.role, agent_level: u.agent_level, rate: u.agent_rate_bp != null ? u.agent_rate_bp / 100 : null, parent_id: u.parent_id,
      }}>
        <Form.Item name="role" label="后台角色" extra="客服可查看用户和订单、核对转账和扫码付款；管理员可操作资金和全局配置">
          <Select options={[{ value: 'user', label: '普通用户' }, { value: 'support', label: '客服' }, { value: 'admin', label: '管理员' }]} />
        </Form.Item>
        <Form.Item name="agent_level" label="代理层级">
          <Select options={[0, 1, 2, 3, 4, 5].map((n) => ({ value: n, label: n ? `${n} 级代理` : '不是代理' }))} />
        </Form.Item>
        <Form.Item name="rate" label="个人佣金比例" extra={`留空使用层级默认比例；当前生效 ${percent(u.effective_rate_bp)}。需低于上级、高于下级代理`}>
          <InputNumber min={0} max={90} precision={2} style={{ width: '100%' }} suffix="%" placeholder="留空 = 层级默认" />
        </Form.Item>
        <Form.Item name="parent_id" label="上级用户 ID" extra="留空表示没有上级；不能形成循环">
          <InputNumber min={1} precision={0} style={{ width: '100%' }} />
        </Form.Item>
      </Form>
    </Modal>
  )
}
