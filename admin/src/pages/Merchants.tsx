/** 收款商户：密钥只在这里由管理员录入，加密保存；已保存的密钥只显示“已设置”，留空表示不修改。 */
import { PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Checkbox, Divider, Drawer, Empty, Form, Input, InputNumber, Popconfirm, Select, Skeleton, Space, Switch, Table, Tag, TimePicker, Typography } from 'antd'
import dayjs, { type Dayjs } from 'dayjs'
import { useState } from 'react'

import { api } from '@/lib/api'
import { notify } from '@/lib/feedback'
import { cents, yuan } from '@/lib/format'
import { useAdminAction, useAdminGet } from '@/lib/hooks'

interface FieldDef { key: string; label: string; required?: boolean; secret?: boolean; type?: string; help?: string; placeholder?: string }
interface Channel { code: string; name: string; fields: FieldDef[]; methods: { code: string; name: string }[] }
interface Merchant {
  id: number; channel: string; channel_name: string; name: string; enabled: boolean; sandbox: boolean; priority: number
  time_start: string | null; time_end: string | null; min_cents: number; max_cents: number; methods: string[]
  remark: string | null; config: Record<string, string>; notify_url: string; updated_at: string | null
}

export default function Merchants() {
  const q = useAdminGet<{ channels: Channel[]; items: Merchant[] }>('/merchants')
  const [edit, setEdit] = useState<Merchant | 'new' | null>(null)
  if (q.isLoading) return <Card><Skeleton active /></Card>
  if (q.isError || !q.data) return <Alert type="error" showIcon title="加载失败" description={(q.error as Error)?.message} />
  const { channels, items } = q.data
  const methodName = (m: Merchant, x: string) => channels.find((c) => c.code === m.channel)?.methods.find((y) => y.code === x)?.name ?? x
  return (
    <Card title="收款商户" extra={<Button type="primary" icon={<PlusOutlined />} onClick={() => setEdit('new')}>添加商户</Button>}>
      <Alert type="info" showIcon style={{ marginBottom: 16 }} title="同一支付方式有多个可用商户时，按优先级从高到低选择；可设置收款时段和单笔金额范围。密钥加密保存，任何页面都不会回显。" />
      <Table rowKey="id" dataSource={items} pagination={false} scroll={{ x: 900 }}
        locale={{ emptyText: <Empty description="还没有收款商户。添加后用户才能在线支付；未添加时只能用余额、卡密、收款码或银行转账" /> }}
        columns={[
          { title: '商户', render: (_, m) => <Space wrap><Typography.Text strong>{m.name}</Typography.Text><Tag>{m.channel_name}</Tag>{m.sandbox && <Tag color="orange">沙箱</Tag>}</Space> },
          { title: '支付方式', render: (_, m) => (m.methods.length ? m.methods.map((x) => methodName(m, x)).join('、') : '全部方式') },
          { title: '优先级', dataIndex: 'priority', width: 80 },
          { title: '收款时段', width: 120, render: (_, m) => (m.time_start && m.time_end ? `${m.time_start}–${m.time_end}` : '全天') },
          { title: '单笔范围', width: 140, render: (_, m) => (m.min_cents || m.max_cents ? `${m.min_cents ? yuan(m.min_cents) : '0'}–${m.max_cents ? yuan(m.max_cents) : '不限'} 元` : '不限') },
          { title: '状态', width: 90, render: (_, m) => (m.enabled ? <Tag color="green">启用中</Tag> : <Tag>已停用</Tag>) },
          { title: '', width: 150, fixed: 'right', render: (_, m) => <Space size={0}><Button type="link" size="small" onClick={() => setEdit(m)}>编辑</Button><TestButton id={m.id} /></Space> },
        ]} />
      {edit && <MerchantDrawer m={edit === 'new' ? null : edit} channels={channels} onClose={() => setEdit(null)} />}
    </Card>
  )
}

function TestButton({ id }: { id: number }) {
  const t = useAdminAction(() => api.post<{ ok: boolean; message: string }>(`/admin/merchants/${id}/test`), undefined,
    (r) => (r.ok ? notify.success(r.message) : notify.error(r.message)))
  return <Button type="link" size="small" loading={t.isPending} onClick={() => t.mutate()}>测试连接</Button>
}

interface FormValues {
  channel: string; name: string; enabled: boolean; sandbox: boolean; priority: number
  time?: [Dayjs, Dayjs] | null; min?: number | null; max?: number | null; methods: string[]; remark?: string; config: Record<string, string>
}

function MerchantDrawer({ m, channels, onClose }: { m: Merchant | null; channels: Channel[]; onClose: () => void }) {
  const [form] = Form.useForm<FormValues>()
  const channel = Form.useWatch('channel', form) ?? m?.channel ?? channels[0]?.code
  const enabled = Form.useWatch('enabled', form)
  const ch = channels.find((c) => c.code === channel)
  const save = useAdminAction((body: Record<string, unknown>) => (m ? api.put(`/admin/merchants/${m.id}`, body) : api.post('/admin/merchants', body)), '商户已保存', onClose)
  const remove = useAdminAction(() => api.del<{ disabled_only?: boolean }>(`/admin/merchants/${m!.id}`),
    (r) => (r.disabled_only ? '该商户已有订单，已改为停用' : '商户已删除'), onClose)
  const isSet = (k: string) => m?.config[k] === '已设置'

  const submit = (v: FormValues) => {
    const config: Record<string, string> = {}
    for (const f of ch?.fields ?? []) config[f.key] = (v.config?.[f.key] ?? '').trim()
    save.mutate({
      channel: v.channel, name: v.name.trim(), enabled: v.enabled, sandbox: v.sandbox, priority: v.priority ?? 0,
      time_start: v.time?.[0]?.format('HH:mm') ?? null, time_end: v.time?.[1]?.format('HH:mm') ?? null,
      min_cents: v.min ? cents(v.min) : 0, max_cents: v.max ? cents(v.max) : 0, methods: v.methods ?? [], remark: v.remark?.trim() || null, config,
    })
  }
  const initConfig: Record<string, string> = {}
  for (const [k, v] of Object.entries(m?.config ?? {})) initConfig[k] = v === '已设置' ? '' : v

  return (
    <Drawer open onClose={onClose} size={640} title={m ? `编辑 ${m.name}` : '添加收款商户'}
      footer={<Space style={{ width: '100%', justifyContent: 'space-between' }}>
        {m ? <Popconfirm title="删除收款商户" description="已有订单的商户只会被停用，保留对账记录。" okText="删除" okButtonProps={{ danger: true }} onConfirm={() => remove.mutateAsync().catch(() => undefined)}>
          <Button danger type="text">删除商户</Button>
        </Popconfirm> : <span />}
        <Space><Button onClick={onClose}>取消</Button><Button type="primary" loading={save.isPending} onClick={() => form.submit()}>保存</Button></Space>
      </Space>}>
      <Form form={form} layout="vertical" onFinish={submit} initialValues={{
        channel: m?.channel ?? channels[0]?.code, name: m?.name ?? '', enabled: m?.enabled ?? false, sandbox: m?.sandbox ?? false, priority: m?.priority ?? 0,
        time: m?.time_start && m?.time_end ? [dayjs(m.time_start, 'HH:mm'), dayjs(m.time_end, 'HH:mm')] : null,
        min: m?.min_cents ? m.min_cents / 100 : null, max: m?.max_cents ? m.max_cents / 100 : null, methods: m?.methods ?? [], remark: m?.remark ?? '', config: initConfig,
      }}>
        <Space size={24} wrap>
          <Form.Item name="channel" label="支付渠道" style={{ minWidth: 220 }}>
            <Select disabled={!!m} options={channels.map((c) => ({ value: c.code, label: c.name }))} onChange={() => form.setFieldValue('methods', [])} />
          </Form.Item>
          <Form.Item name="enabled" label="启用收款" valuePropName="checked"><Switch /></Form.Item>
          <Form.Item name="sandbox" label="沙箱 / 测试环境" valuePropName="checked"><Switch /></Form.Item>
        </Space>
        <Form.Item name="name" label="商户名称" extra="仅后台可见，便于区分多个商户" rules={[{ required: true, whitespace: true, message: '请填写名称' }]}>
          <Input placeholder="例：盛付通主商户" />
        </Form.Item>

        <Divider titlePlacement="start" plain>接入参数</Divider>
        {(ch?.fields ?? []).map((f) => {
          const ph = f.secret && isSet(f.key) ? '已设置，留空表示不修改' : f.placeholder ?? ''
          const required = !!enabled && !!f.required && !(f.secret && isSet(f.key))
          return (
            <Form.Item key={`${channel}-${f.key}`} name={['config', f.key]} label={f.label} extra={f.help}
              rules={required ? [{ required: true, whitespace: true, message: `启用前需填写${f.label}` }] : []}>
              {f.type === 'textarea'
                ? <Input.TextArea rows={4} placeholder={ph} spellCheck={false} style={{ fontFamily: 'monospace', fontSize: 12 }} />
                : f.secret ? <Input.Password placeholder={ph} autoComplete="new-password" spellCheck={false} />
                  : <Input placeholder={ph} autoComplete="off" spellCheck={false} />}
            </Form.Item>
          )
        })}
        {m && (
          <Form.Item label="异步通知地址" extra="部分渠道需要在商户后台填写这个地址">
            <Typography.Text copyable code style={{ wordBreak: 'break-all' }}>{m.notify_url}</Typography.Text>
          </Form.Item>
        )}

        <Divider titlePlacement="start" plain>收款规则</Divider>
        {!!ch?.methods.length && (
          <Form.Item name="methods" label="支付方式" extra="都不勾选表示该渠道支持的全部方式">
            <Checkbox.Group options={ch.methods.map((x) => ({ value: x.code, label: x.name }))} />
          </Form.Item>
        )}
        <Space size={16} wrap>
          <Form.Item name="priority" label="优先级" extra="数字越大越优先"><InputNumber precision={0} style={{ width: 120 }} /></Form.Item>
          <Form.Item name="time" label="收款时段" extra="留空表示全天"><TimePicker.RangePicker format="HH:mm" /></Form.Item>
        </Space>
        <Space size={16} wrap>
          <Form.Item name="min" label="单笔最低（元）"><InputNumber min={0} precision={2} placeholder="不限" style={{ width: 160 }} /></Form.Item>
          <Form.Item name="max" label="单笔最高（元）"><InputNumber min={0} precision={2} placeholder="不限" style={{ width: 160 }} /></Form.Item>
        </Space>
        <Form.Item name="remark" label="备注"><Input /></Form.Item>
      </Form>
    </Drawer>
  )
}
