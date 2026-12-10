import { EditOutlined, PlusOutlined, ReloadOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Col, Form, Input, InputNumber, Modal, Row, Select, Space, Spin, Switch, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useEffect, useState } from 'react'

import { api } from '@/lib/api'
import { useAdminAction, useAdminGet } from '@/lib/hooks'
import type { AdminGenModel, MediaConfigOut, MediaTestKind, MediaTestOut } from '@/lib/types'

interface MediaFormValues {
  base_url: string
  api_key: string
  ark_base_url: string
  ark_api_key: string
  ark_enabled: boolean
  kdai_base_url: string
  kdai_api_key: string
  image_model: string
  image_size: string
  tts_model: string
  tts_voice: string
  video_model: string
  video_i2v_model: string
  video_resolution: string
  video_seconds: number
  enabled: boolean
  storage_mb: number
  video_clips_per_day: number
}

interface ModelFormValues extends Omit<AdminGenModel, 'modes' | 'ratios' | 'resolutions' | 'seconds'> {
  modes: string
  ratios: string
  resolutions: string
  seconds: string
}

const splitText = (value: string) => value.split(/[，,\s]+/).map((item) => item.trim()).filter(Boolean)
const splitNumbers = (value: string) => splitText(value).map(Number).filter((value) => Number.isFinite(value))

function modelFormValues(model?: AdminGenModel): ModelFormValues {
  return {
    id: model?.id ?? '', name: model?.name ?? '', vendor: model?.vendor ?? '', kind: model?.kind ?? 'image',
    modes: model?.modes.join(', ') ?? '', ratios: model?.ratios.join(', ') ?? '', resolutions: model?.resolutions.join(', ') ?? '',
    seconds: model?.seconds.join(', ') ?? '', max_count: model?.max_count ?? 1, max_refs: model?.max_refs ?? 0,
    units_each: model?.units_each ?? 20, note: model?.note ?? '', enabled: model?.enabled ?? true,
    vendor_model: model?.vendor_model ?? '', api: model?.api ?? model?.kind ?? 'image', default: model?.default ?? false,
  }
}

function fromModelForm(values: ModelFormValues): AdminGenModel {
  return {
    id: values.id.trim(), name: values.name.trim(), vendor: values.vendor.trim(), kind: values.kind,
    modes: splitText(values.modes), ratios: splitText(values.ratios), resolutions: splitText(values.resolutions), seconds: splitNumbers(values.seconds),
    max_count: values.kind === 'image' ? Math.max(1, Math.min(4, Number(values.max_count) || 1)) : 1,
    max_refs: Math.max(0, Math.min(4, Number(values.max_refs) || 0)), units_each: Math.max(0, Number(values.units_each) || 0),
    note: values.note.trim(), enabled: values.enabled, vendor_model: values.vendor_model.trim(), api: values.api, default: Boolean(values.default),
  }
}

export default function Media() {
  const query = useAdminGet<MediaConfigOut>('/media')
  const [form] = Form.useForm<MediaFormValues>()
  const [models, setModels] = useState<AdminGenModel[]>([])
  const [dirty, setDirty] = useState(false)
  const [editing, setEditing] = useState<AdminGenModel | null | undefined>(undefined)
  const [test, setTest] = useState<MediaTestOut | null>(null)

  const sync = (data: MediaConfigOut) => {
    form.setFieldsValue({
      base_url: data.base_url, api_key: '', ark_base_url: data.ark_base_url, ark_api_key: '', ark_enabled: data.ark_enabled, kdai_base_url: data.kdai_base_url, kdai_api_key: '', image_model: data.image_model, image_size: data.image_size, tts_model: data.tts_model,
      tts_voice: data.tts_voice, video_model: data.video_model, video_i2v_model: data.video_i2v_model,
      video_resolution: data.video_resolution, video_seconds: data.video_seconds, enabled: data.enabled,
      storage_mb: data.storage_mb, video_clips_per_day: data.video_clips_per_day,
    })
    setModels(data.models)
    setDirty(false)
  }

  useEffect(() => { if (query.data) sync(query.data) }, [query.data]) // eslint-disable-line react-hooks/exhaustive-deps

  const save = useAdminAction(
    async (values: MediaFormValues) => {
      const body: Record<string, unknown> = { ...values, base_url: values.base_url.trim(), api_key: values.api_key.trim(), ark_base_url: (values.ark_base_url ?? '').trim(), ark_api_key: (values.ark_api_key ?? '').trim(), kdai_base_url: (values.kdai_base_url ?? '').trim(), kdai_api_key: (values.kdai_api_key ?? '').trim(), models }
      return api.put<MediaConfigOut>('/admin/media', body)
    },
    '媒体生成配置已保存',
    (data) => sync(data),
  )

  const restore = useAdminAction(
    () => api.put<MediaConfigOut>('/admin/media', { models: null }),
    '已恢复内置模型清单',
    (data) => sync(data),
  )

  const testConnection = useAdminAction(
    (kind: MediaTestKind) => api.post<MediaTestOut>('/admin/media/test', { kind }),
    undefined,
    (data) => setTest(data),
  )

  if (query.isLoading) return <Card><Spin /></Card>
  if (query.isError || !query.data) return <Alert type="error" showIcon title="加载媒体生成配置失败" description={(query.error as Error)?.message} action={<Button onClick={() => void query.refetch()}>重试</Button>} />

  const data = query.data
  const columns: ColumnsType<AdminGenModel> = [
    { title: '型号', render: (_, model) => <Space orientation="vertical" size={0}><Typography.Text strong>{model.name || model.id}</Typography.Text><Typography.Text type="secondary" code>{model.id}</Typography.Text></Space> },
    { title: '类型 / 方式', render: (_, model) => <Space wrap><Tag>{model.kind === 'image' ? '图片' : '视频'}</Tag>{model.modes.map((mode) => <Tag key={mode}>{mode}</Tag>)}</Space> },
    { title: '服务商型号', dataIndex: 'vendor_model', render: (value: string) => <Typography.Text code>{value || '-'}</Typography.Text> },
    { title: '额度', dataIndex: 'units_each', render: (value: number) => `${value} 点` },
    { title: '状态', render: (_, model) => <Space wrap><Tag color={model.enabled ? 'green' : 'default'}>{model.enabled ? '启用' : '停用'}</Tag>{model.default && <Tag color="blue">默认</Tag>}{model.vendor_model.startsWith('doubao-') && !data.ark_enabled && <Tag color="orange">暂停使用</Tag>}</Space> },
    { title: '', width: 90, render: (_, model) => <Button type="link" icon={<EditOutlined />} onClick={() => setEditing(model)}>编辑</Button> },
  ]

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Card
        title="媒体生成配置"
        extra={<Space><Button icon={<ReloadOutlined />} onClick={() => query.refetch()}>重新加载</Button><Button type="primary" disabled={!dirty} loading={save.isPending} onClick={() => form.submit()}>保存</Button></Space>}
      >
        {test && <Alert type={test.ok ? 'success' : 'error'} showIcon closable onClose={() => setTest(null)} style={{ marginBottom: 16 }} title={test.ok ? `连接正常 · ${test.model || '已配置'} · ${test.latency_ms} ms` : `连接失败：${test.error || '未知错误'}`} />}
        <Form form={form} layout="vertical" onValuesChange={() => setDirty(true)} onFinish={(values) => save.mutate(values)}>
          <Row gutter={16}>
            <Col xs={24} md={12}><Form.Item name="kdai_base_url" label="聚合站接口地址" extra="型号名带斜杠（例如 bytedance/seedream-v5.5/text-to-image）时走聚合站；留空用 https://kdaiapi.com"><Input placeholder="https://kdaiapi.com" /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="kdai_api_key" label={<Space>聚合站 API Key <Tag color={data.kdai_api_key_set ? 'green' : 'default'}>{data.kdai_api_key_set ? `已设置 ${data.kdai_api_key_hint}` : '未设置'}</Tag></Space>} extra="留空表示不修改现有密钥"><Input.Password autoComplete="new-password" placeholder={data.kdai_api_key_set ? '留空表示不修改' : '请输入聚合站密钥'} /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="base_url" label="百炼接口地址" extra="万相（默认的图片、视频模型）和配音走百炼；密钥留空时用大模型的密钥"><Input placeholder="https://dashscope.aliyuncs.com" /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="api_key" label={<Space>API Key <Tag color={data.api_key_set ? 'green' : 'default'}>{data.api_key_set ? `已设置 ${data.api_key_hint}` : '未设置'}</Tag></Space>} extra="留空表示不修改现有密钥"><Input.Password autoComplete="new-password" placeholder={data.api_key_set ? '留空表示不修改' : '请输入服务商密钥'} /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="ark_base_url" label="火山方舟接口地址" extra="型号以 doubao- 开头时走火山方舟；留空用北京地域默认地址"><Input placeholder="https://ark.cn-beijing.volces.com/api/v3" /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="ark_api_key" label={<Space>火山方舟 API Key <Tag color={data.ark_api_key_set ? 'green' : 'default'}>{data.ark_api_key_set ? `已设置 ${data.ark_api_key_hint}` : '未设置'}</Tag></Space>} extra="留空表示不修改现有密钥"><Input.Password autoComplete="new-password" placeholder={data.ark_api_key_set ? '留空表示不修改' : '请输入火山方舟密钥'} /></Form.Item></Col>
          </Row>
          <Row gutter={16}>
            <Col xs={24} md={12}><Form.Item name="enabled" label="启用媒体服务" valuePropName="checked"><Switch /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="ark_enabled" label="火山方舟可用" valuePropName="checked" extra="关着时 doubao- 开头的型号在工作台上显示「暂停使用」、选不了；下面的默认型号填成 doubao- 的也会自动换回万相。账户欠费时关掉，充值后再打开"><Switch /></Form.Item></Col>
          </Row>
          <Row gutter={16}>
            <Col xs={24} md={12}><Form.Item name="image_model" label="默认图片模型" extra="内容制作配图用的型号。默认是百炼的万相 wan2.6-t2i；带斜杠的走聚合站"><Input placeholder="wan2.6-t2i" /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="image_size" label="默认图片尺寸"><Input placeholder="1104*1472" /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="tts_model" label="配音模型"><Input /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="tts_voice" label="配音音色"><Input /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="video_model" label="文生视频模型" extra="默认是百炼的万相 wan2.7-t2v；带斜杠的走聚合站"><Input placeholder="wan2.7-t2v" /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="video_i2v_model" label="图生视频模型" extra="默认是百炼的万相 wan2.7-i2v-2026-04-25；带斜杠的走聚合站"><Input placeholder="wan2.7-i2v-2026-04-25" /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="video_resolution" label="视频清晰度"><Select options={['480P', '720P', '1080P'].map((value) => ({ value, label: value }))} /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="video_seconds" label="视频默认秒数"><InputNumber min={1} max={120} style={{ width: '100%' }} /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="video_clips_per_day" label="每天视频段数上限" extra="填 0 表示不限制"><InputNumber min={0} max={1000} style={{ width: '100%' }} /></Form.Item></Col>
            <Col xs={24} md={8}><Form.Item name="storage_mb" label="每个工作区存储上限（MB）"><InputNumber min={1} style={{ width: '100%' }} /></Form.Item></Col>
          </Row>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>能力要按服务商官方文档填写，拿不准的参数不要勾选。视频每天按 5 秒计算一段。</Typography.Paragraph>
        </Form>
      </Card>

      <Card title="模型清单" extra={<Space><Button onClick={() => restore.mutate()} loading={restore.isPending}>恢复内置清单</Button><Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing(null)}>新增型号</Button></Space>}>
        <Table rowKey="id" columns={columns} dataSource={models} pagination={false} scroll={{ x: 850 }} />
      </Card>

      <ModalModel
        value={editing}
        usedIds={models.map((model) => model.id)}
        open={editing !== undefined}
        onClose={() => setEditing(undefined)}
        onSave={(model) => {
          setModels((old) => editing ? old.map((item) => item.id === editing.id ? model : item) : [...old, model])
          setDirty(true)
          setEditing(undefined)
        }}
        onDelete={editing ? () => { setModels((old) => old.filter((item) => item.id !== editing.id)); setDirty(true); setEditing(undefined) } : undefined}
      />

      <Card title="服务连通性测试" size="small">
        <Space wrap>
          {(['image', 'video', 'tts'] as MediaTestKind[]).map((kind) => <Button key={kind} icon={<ThunderboltOutlined />} loading={testConnection.isPending} onClick={() => testConnection.mutate(kind)}>{kind === 'image' ? '测试配图' : kind === 'video' ? '测试视频配置' : '测试配音'}</Button>)}
        </Space>
      </Card>
    </Space>
  )
}

function ModalModel({ value, usedIds, open, onClose, onSave, onDelete }: {
  value: AdminGenModel | null | undefined
  usedIds: string[]
  open: boolean
  onClose: () => void
  onSave: (model: AdminGenModel) => void
  onDelete?: () => void
}) {
  const [form] = Form.useForm<ModelFormValues>()
  useEffect(() => { if (open) form.setFieldsValue(modelFormValues(value ?? undefined)) }, [open, value, form])
  const kind = Form.useWatch('kind', form) ?? 'image'
  return (
    <Modal open={open} title={value ? `编辑型号 · ${value.id}` : '新增型号'} width={760} okText="确定" cancelText="取消" onCancel={onClose} onOk={() => form.submit()} footer={(_, { OkBtn, CancelBtn }) => <Space>{onDelete && <Button danger onClick={onDelete}>删除</Button>}<CancelBtn /><OkBtn /></Space>}>
      <Form form={form} layout="vertical" onFinish={(values) => {
        const model = fromModelForm(values)
        if (!model.id) { form.setFields([{ name: 'id', errors: ['模型编号不能为空'] }]); return }
        const duplicate = usedIds.includes(model.id) && model.id !== value?.id
        if (duplicate) { form.setFields([{ name: 'id', errors: ['模型编号不能重复'] }]); return }
        onSave(model)
      }}>
        <Row gutter={12}>
          <Col span={8}><Form.Item name="id" label="编号" rules={[{ required: true }]}><Input /></Form.Item></Col>
          <Col span={8}><Form.Item name="name" label="名称" rules={[{ required: true }]}><Input /></Form.Item></Col>
          <Col span={8}><Form.Item name="vendor" label="服务商"><Input /></Form.Item></Col>
          <Col span={8}><Form.Item name="kind" label="类型"><Select options={[{ value: 'image', label: '图片' }, { value: 'video', label: '视频' }]} onChange={(next) => form.setFieldValue('api', next)} /></Form.Item></Col>
          <Col span={8}><Form.Item name="api" label="调用方式"><Select options={[{ value: 'image', label: 'image' }, { value: 'video', label: 'video' }]} /></Form.Item></Col>
          <Col span={4}><Form.Item name="enabled" label="启用" valuePropName="checked"><Switch /></Form.Item></Col>
          <Col span={4}><Form.Item name="default" label="默认" valuePropName="checked" tooltip="同类型里优先默认选它；用不了时再往下找能用的"><Switch /></Form.Item></Col>
          <Col span={12}><Form.Item name="modes" label="生成方式"><Input placeholder={kind === 'image' ? 't2i, i2i' : 't2v, i2v, frames'} /></Form.Item></Col>
          <Col span={12}><Form.Item name="ratios" label="比例"><Input placeholder="9:16, 3:4, 1:1" /></Form.Item></Col>
          <Col span={12}><Form.Item name="resolutions" label="清晰度"><Input placeholder="1K, 2K 或 720P, 1080P" /></Form.Item></Col>
          <Col span={12}><Form.Item name="seconds" label="时长（秒）"><Input placeholder="视频填写，例如 5, 10, 15" /></Form.Item></Col>
          <Col span={8}><Form.Item name="max_count" label="最多张数"><InputNumber min={1} max={4} disabled={kind === 'video'} style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={8}><Form.Item name="max_refs" label="最多参考图"><InputNumber min={0} max={4} style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={8}><Form.Item name="units_each" label="每次额度"><InputNumber min={0} style={{ width: '100%' }} /></Form.Item></Col>
          <Col span={24}><Form.Item name="vendor_model" label="服务商型号"><Input /></Form.Item></Col>
          <Col span={24}><Form.Item name="note" label="说明"><Input.TextArea rows={2} /></Form.Item></Col>
        </Row>
      </Form>
    </Modal>
  )
}
