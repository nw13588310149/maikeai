import { CopyOutlined, PlusOutlined } from '@ant-design/icons'
import { Alert, Badge, Button, Card, Empty, Form, Input, InputNumber, Modal, Select, Space, Switch, Table, Tag, Tooltip, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'

import { SearchInput, Toolbar } from '@/components/Toolbar'
import { api } from '@/lib/api'
import { confirmDanger, copyText } from '@/lib/feedback'
import { dateTime, relative } from '@/lib/format'
import { useAdminAction, useAdminTable } from '@/lib/hooks'
import type { AdminRunner } from '@/lib/types'

export default function Runners() {
  const [params, setParams] = useSearchParams()
  const nav = useNavigate()
  const [q, setQ] = useState(params.get('q') ?? '')
  const [kind, setKind] = useState(params.get('kind') ?? '')
  const [online, setOnline] = useState(params.get('online') ?? '')

  const syncParam = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params)
    Object.entries(patch).forEach(([k, v]) => { if (v) next.set(k, v); else next.delete(k) })
    setParams(next, { replace: true })
  }

  const t = useAdminTable<AdminRunner>('/runners', {
    kind: kind || undefined,
    q: q || undefined,
    online: online === '' ? undefined : online === 'true',
  })

  const [creating, setCreating] = useState(false)
  const [createdToken, setCreatedToken] = useState<{ id: number; name: string; token: string } | null>(null)
  const [editing, setEditing] = useState<AdminRunner | null>(null)

  const remove = useAdminAction((id: number) => api.del(`/admin/runners/${id}`), '执行端已删除')

  const handleDelete = (r: AdminRunner) => {
    confirmDanger({
      title: '删除执行端',
      okText: '确认删除',
      content: `删除后，执行端「${r.name}」的接入令牌将立即吊销且无法恢复；绑定在该节点上的平台账号会变为“登录失效”并解除节点绑定。确认删除吗？`,
      onOk: () => remove.mutateAsync(r.id).catch(() => undefined),
    })
  }

  const columns: ColumnsType<AdminRunner> = [
    { title: 'ID', dataIndex: 'id', width: 70 },
    { title: '名称', render: (_, r) => (
      <Space orientation="vertical" size={0}>
        <Typography.Text strong>{r.name}</Typography.Text>
        {r.hostname && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{r.hostname}</Typography.Text>}
      </Space>
    ) },
    { title: '类型', width: 90, render: (_, r) => (r.kind === 'cloud' ? <Tag color="purple">云端</Tag> : <Tag>本地</Tag>) },
    { title: '所属工作区', width: 170, render: (_, r) => {
      if (r.workspace_id == null) return <Typography.Text type="secondary">云端公共池</Typography.Text>
      return (
        <Button type="link" size="small" style={{ padding: 0, height: 'auto' }} onClick={() => nav(`/workspaces?open=${r.workspace_id}`)}>
          {r.workspace_name || `工作区 #${r.workspace_id}`}
        </Button>
      )
    } },
    { title: '系统', width: 110, render: (_, r) => r.os || '-' },
    { title: '版本', width: 95, render: (_, r) => (r.version ? <Typography.Text code>{r.version}</Typography.Text> : '-') },
    { title: '在线状态', width: 100, render: (_, r) => (r.online ? <Badge status="success" text="在线" /> : <Badge status="default" text="离线" />) },
    { title: '最后在线', width: 140, render: (_, r) => (
      r.last_seen_at ? (
        <Tooltip title={`${dateTime(r.last_seen_at, true)}${r.last_ip ? ` · IP ${r.last_ip}` : ''}`}>
          <span>{relative(r.last_seen_at)}</span>
        </Tooltip>
      ) : '-'
    ) },
    { title: '承载账号数', width: 120, align: 'right', render: (_, r) => (
      r.kind === 'cloud' ? `${r.accounts ?? 0} / ${r.capacity ?? 0}` : `${r.accounts ?? 0}`
    ) },
    { title: '是否启用', width: 95, render: (_, r) => (r.enabled ? <Tag color="green">已启用</Tag> : <Tag>已停用</Tag>) },
    { title: '', width: 120, fixed: 'right', render: (_, r) => (
      <Space size={4}>
        <Button type="link" size="small" onClick={() => setEditing(r)}>编辑</Button>
        <Button type="link" size="small" danger onClick={() => handleDelete(r)}>删除</Button>
      </Space>
    ) },
  ]

  return (
    <Card>
      <Toolbar
        extra={
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>
            新建云端执行端
          </Button>
        }
      >
        <SearchInput value={q} onChange={(v) => { setQ(v); syncParam({ q: v }) }} placeholder="名称 / 主机名 / 工作区" />
        <Select
          style={{ width: 130 }}
          value={kind}
          onChange={(v) => { setKind(v); syncParam({ kind: v }) }}
          options={[
            { value: '', label: '全部类型' },
            { value: 'local', label: '本地执行端' },
            { value: 'cloud', label: '云端执行端' },
          ]}
        />
        <Select
          style={{ width: 130 }}
          value={online}
          onChange={(v) => { setOnline(v); syncParam({ online: v }) }}
          options={[
            { value: '', label: '全部状态' },
            { value: 'true', label: '在线' },
            { value: 'false', label: '离线' },
          ]}
        />
      </Toolbar>

      <Table
        rowKey="id"
        columns={columns}
        dataSource={t.rows}
        loading={t.loading}
        pagination={t.pagination}
        scroll={{ x: 1180 }}
        locale={{ emptyText: <Empty description="没有符合条件的执行端节点" /> }}
      />

      {creating && (
        <CreateCloudRunnerModal
          onClose={() => setCreating(false)}
          onCreated={(res) => {
            setCreating(false)
            setCreatedToken(res)
          }}
        />
      )}

      {createdToken && (
        <RunnerTokenModal info={createdToken} onClose={() => setCreatedToken(null)} />
      )}

      {editing && (
        <EditRunnerModal runner={editing} onClose={() => setEditing(null)} />
      )}
    </Card>
  )
}

function CreateCloudRunnerModal({
  onClose,
  onCreated,
}: {
  onClose: () => void
  onCreated: (res: { id: number; name: string; token: string }) => void
}) {
  const [form] = Form.useForm<{ name: string; capacity: number }>()
  const m = useAdminAction(
    async (v: { name: string; capacity: number }) => {
      const r = await api.post<{ id: number; token: string }>('/admin/runners', { name: v.name.trim(), capacity: v.capacity })
      return { id: r.id, name: v.name.trim(), token: r.token }
    },
    '云端执行端已创建',
    onCreated,
  )

  return (
    <Modal
      open
      title="新建云端执行端"
      okText="创建并生成令牌"
      onCancel={onClose}
      confirmLoading={m.isPending}
      onOk={() => form.submit()}
      destroyOnHidden
    >
      <Typography.Paragraph type="secondary">
        云端执行端归属公共资源池，供购买了云端席位的商家运行浏览器会话。创建后会生成接入令牌（Token）。
      </Typography.Paragraph>
      <Form form={form} layout="vertical" initialValues={{ capacity: 10 }} onFinish={(v) => m.mutate(v)}>
        <Form.Item name="name" label="节点名称" rules={[{ required: true, whitespace: true, message: '请填写节点名称' }]}>
          <Input placeholder="例：华东云端节点 01" maxLength={60} />
        </Form.Item>
        <Form.Item name="capacity" label="可承载账号容量" extra="该节点最多同时承载的云端账号数量" rules={[{ required: true, message: '请填写容量' }]}>
          <InputNumber min={1} max={500} precision={0} style={{ width: '100%' }} />
        </Form.Item>
      </Form>
    </Modal>
  )
}

function RunnerTokenModal({ info, onClose }: { info: { id: number; name: string; token: string }; onClose: () => void }) {
  const serverUrl = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8100'
  const bashCmd = `MK_SERVER=${serverUrl} MK_RUNNER_TOKEN=${info.token} python -m mkrunner run`
  const psCmd = `$env:MK_SERVER="${serverUrl}"; $env:MK_RUNNER_TOKEN="${info.token}"; python -m mkrunner run`

  return (
    <Modal
      open
      title={`接入令牌 · ${info.name}（#${info.id}）`}
      mask={{ closable: false }}
      keyboard={false}
      cancelButtonProps={{ style: { display: 'none' } }}
      okText="我已妥善保存令牌"
      onOk={onClose}
      onCancel={onClose}
      width={640}
    >
      <Space orientation="vertical" size={16} style={{ width: '100%' }}>
        <Alert
          type="warning"
          showIcon
          title="请立即复制并保存下方令牌，它只显示这一次"
          description="服务端只保存令牌的哈希值，关闭此弹窗后任何人都无法再次查看完整令牌。如果遗失，只能删除该节点重新创建。"
        />

        <div>
          <Space style={{ width: '100%', justifyContent: 'space-between', marginBottom: 6 }}>
            <Typography.Text strong>执行端令牌（MK_RUNNER_TOKEN）</Typography.Text>
            <Button size="small" type="primary" icon={<CopyOutlined />} onClick={() => copyText(info.token, '令牌已复制')}>
              复制令牌
            </Button>
          </Space>
          <pre style={{ margin: 0, padding: 12, borderRadius: 6, background: 'rgba(128,128,128,0.1)', whiteSpace: 'pre-wrap', wordBreak: 'break-all', fontSize: 13 }}>
            {info.token}
          </pre>
        </div>

        <div>
          <Space style={{ width: '100%', justifyContent: 'space-between', marginBottom: 6 }}>
            <Typography.Text strong>Linux / macOS 启动命令示例</Typography.Text>
            <Button size="small" icon={<CopyOutlined />} onClick={() => copyText(bashCmd, '启动命令已复制')}>复制命令</Button>
          </Space>
          <pre style={{ margin: 0, padding: 12, borderRadius: 6, background: 'rgba(128,128,128,0.1)', whiteSpace: 'pre-wrap', wordBreak: 'break-all', fontSize: 12 }}>
            {bashCmd}
          </pre>
        </div>

        <div>
          <Space style={{ width: '100%', justifyContent: 'space-between', marginBottom: 6 }}>
            <Typography.Text strong>Windows PowerShell 启动命令示例</Typography.Text>
            <Button size="small" icon={<CopyOutlined />} onClick={() => copyText(psCmd, 'PowerShell 命令已复制')}>复制命令</Button>
          </Space>
          <pre style={{ margin: 0, padding: 12, borderRadius: 6, background: 'rgba(128,128,128,0.1)', whiteSpace: 'pre-wrap', wordBreak: 'break-all', fontSize: 12 }}>
            {psCmd}
          </pre>
        </div>
      </Space>
    </Modal>
  )
}

function EditRunnerModal({ runner, onClose }: { runner: AdminRunner; onClose: () => void }) {
  const [form] = Form.useForm<{ name: string; capacity: number; enabled: boolean }>()
  const m = useAdminAction(
    (v: { name: string; capacity: number; enabled: boolean }) => api.put(`/admin/runners/${runner.id}`, {
      name: v.name.trim(),
      ...(runner.kind === 'cloud' ? { capacity: v.capacity } : {}),
      enabled: v.enabled,
    }),
    '执行端配置已更新',
    onClose,
  )

  return (
    <Modal
      open
      title={`编辑执行端 · #${runner.id}`}
      okText="保存"
      onCancel={onClose}
      confirmLoading={m.isPending}
      onOk={() => form.submit()}
      destroyOnHidden
    >
      <Form
        form={form}
        layout="vertical"
        initialValues={{ name: runner.name, capacity: runner.capacity ?? 0, enabled: runner.enabled }}
        onFinish={(v) => m.mutate(v)}
      >
        <Form.Item name="enabled" label="启用节点" extra="停用后不再向该执行端派发新任务" valuePropName="checked">
          <Switch />
        </Form.Item>
        <Form.Item name="name" label="节点名称" rules={[{ required: true, whitespace: true, message: '请填写节点名称' }]}>
          <Input maxLength={60} />
        </Form.Item>
        {runner.kind === 'cloud' && (
          <Form.Item name="capacity" label="可承载账号容量" rules={[{ required: true, message: '请填写容量' }]}>
            <InputNumber min={0} max={500} precision={0} style={{ width: '100%' }} />
          </Form.Item>
        )}
      </Form>
    </Modal>
  )
}
