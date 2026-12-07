import { ApiOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Col, Form, Input, InputNumber, Row, Skeleton, Space, Switch, Tag, Typography } from 'antd'
import { useEffect, useState } from 'react'

import { api } from '@/lib/api'
import { useAdminAction, useAdminGet } from '@/lib/hooks'
import type { LlmConfigOut, LlmTestOut } from '@/lib/types'

interface LlmFormValues {
  enabled: boolean
  base_url: string
  api_key?: string
  model_score: string
  model_draft: string
  model_chat: string
  model_vision: string
  timeout: number
}

const PROVIDER_EXAMPLES: { name: string; baseUrl: string; note: string }[] = [
  { name: '通义千问（阿里云百炼）', baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1', note: '提供 OpenAI 兼容接口，具体地域节点与模型标识请查阅百炼官方文档' },
  { name: '豆包（火山方舟）', baseUrl: 'https://ark.cn-beijing.volces.com/api/v3', note: '提供 OpenAI 兼容接口，推理接入点或模型标识请以火山方舟控制台为准' },
  { name: '智谱清言（开放平台）', baseUrl: 'https://open.bigmodel.cn/api/paas/v4', note: '提供 OpenAI 兼容接口，可用模型标识与计费标准请查阅智谱开放平台文档' },
  { name: 'DeepSeek', baseUrl: 'https://api.deepseek.com/v1', note: '提供 OpenAI 兼容接口，可用模型标识与计费标准请以 DeepSeek 官方文档为准' },
]

export default function Llm() {
  const q = useAdminGet<LlmConfigOut>('/llm')
  const [form] = Form.useForm<LlmFormValues>()
  const enabledWatch = Form.useWatch('enabled', form)
  const [dirty, setDirty] = useState(false)
  const [testResult, setTestResult] = useState<LlmTestOut | null>(null)

  const syncForm = (d: LlmConfigOut) => {
    form.setFieldsValue({
      enabled: d.enabled,
      base_url: d.base_url ?? '',
      api_key: '',
      model_score: d.model_score ?? '',
      model_draft: d.model_draft ?? '',
      model_chat: d.model_chat ?? '',
      model_vision: d.model_vision ?? '',
      timeout: d.timeout ?? 30,
    })
    setDirty(false)
  }

  useEffect(() => {
    if (q.data) syncForm(q.data)
  }, [q.data]) // eslint-disable-line react-hooks/exhaustive-deps

  const save = useAdminAction(
    async (v: LlmFormValues) => {
      const payload: Record<string, unknown> = {
        enabled: v.enabled,
        base_url: v.base_url.trim(),
        model_score: v.model_score.trim(),
        model_draft: v.model_draft.trim(),
        model_chat: (v.model_chat ?? '').trim(),
        model_vision: (v.model_vision ?? '').trim(),
        timeout: v.timeout,
      }
      const keyTrimmed = (v.api_key ?? '').trim()
      if (keyTrimmed) payload.api_key = keyTrimmed
      return api.put<LlmConfigOut>('/admin/llm', payload)
    },
    'AI 服务配置已保存',
    (res) => {
      setTestResult(null)
      if (res) syncForm(res)
      else {
        form.setFieldValue('api_key', '')
        setDirty(false)
      }
    },
  )

  const testConn = useAdminAction(
    () => api.post<LlmTestOut>('/admin/llm/test'),
    undefined,
    (res) => setTestResult(res),
  )

  if (q.isLoading) return <Card><Skeleton active paragraph={{ rows: 6 }} /></Card>
  if (q.isError || !q.data) {
    return <Alert type="error" showIcon title="加载 AI 服务配置失败" description={(q.error as Error)?.message} action={<Button onClick={() => void q.refetch()}>重试</Button>} />
  }

  const d = q.data
  const cleanHint = d.api_key_hint?.replace(/^(\.\.\.|…|\*)+/, '').trim()
  const keyStatusText = d.api_key_set
    ? `已设置（尾号 ${cleanHint || '****'}）`
    : '未设置'
  const mustFill = enabledWatch ?? d.enabled

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} xl={15}>
        <Card
          title="AI 服务配置"
          extra={
            <Space>
              <Button
                icon={<ApiOutlined />}
                disabled={dirty}
                loading={testConn.isPending}
                onClick={() => testConn.mutate()}
              >
                {dirty ? '请先保存再测试' : '测试连接'}
              </Button>
              {dirty && <Button onClick={() => syncForm(d)}>撤销修改</Button>}
              <Button type="primary" disabled={!dirty} loading={save.isPending} onClick={() => form.submit()}>
                保存配置
              </Button>
            </Space>
          }
        >
          {testResult && (
            <Alert
              type={testResult.ok ? 'success' : 'error'}
              showIcon
              closable
              onClose={() => setTestResult(null)}
              style={{ marginBottom: 16 }}
              title={
                testResult.ok
                  ? `连接正常${testResult.model ? ` · 模型 ${testResult.model}` : ''}${testResult.latency_ms != null ? ` · 耗时 ${testResult.latency_ms} ms` : ''}`
                  : `连接测试失败：${testResult.error || '未知错误'}`
              }
            />
          )}

          <Form form={form} layout="vertical" onValuesChange={() => setDirty(true)} onFinish={(v) => save.mutate(v)}>
            <Form.Item name="enabled" label="启用 AI 服务" extra="停用后，评论打分、自动起草、关键词推荐等 AI 功能将暂停调用" valuePropName="checked">
              <Switch />
            </Form.Item>

            <Form.Item
              name="base_url"
              label="接口地址"
              extra="填写服务商提供的 OpenAI 兼容接口根路径（系统会自动在末尾请求 /chat/completions）"
              rules={mustFill ? [{ required: true, whitespace: true, message: '启用时请填写接口地址' }] : []}
            >
              <Input placeholder="https://..." autoComplete="off" spellCheck={false} />
            </Form.Item>

            <Form.Item
              name="api_key"
              label={
                <Space size={8}>
                  <span>API Key</span>
                  <Tag color={d.api_key_set ? 'green' : 'default'}>{keyStatusText}</Tag>
                </Space>
              }
              extra="密钥加密存储，保存后不会回显明文；留空提交表示保持现有密钥不修改"
            >
              <Input.Password
                placeholder={d.api_key_set ? `${keyStatusText}，留空提交表示不修改` : '未设置，请输入服务商提供的 API Key'}
                autoComplete="new-password"
                spellCheck={false}
              />
            </Form.Item>

            <Row gutter={16}>
              <Col xs={24} md={12}>
                <Form.Item
                  name="model_score"
                  label="评估用模型"
                  extra="用于批量给评论打分、识别购买意向，建议选用响应快的高性价比模型"
                  rules={mustFill ? [{ required: true, whitespace: true, message: '启用时请填写评估用模型标识' }] : []}
                >
                  <Input placeholder="请按服务商文档填写模型标识" autoComplete="off" spellCheck={false} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item
                  name="model_draft"
                  label="起草用模型"
                  extra="用于起草评论回复、私信话术和收件箱跟进建议，建议选用表达自然的模型"
                  rules={mustFill ? [{ required: true, whitespace: true, message: '启用时请填写起草用模型标识' }] : []}
                >
                  <Input placeholder="请按服务商文档填写模型标识" autoComplete="off" spellCheck={false} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item
                  name="model_chat"
                  label="对话用模型"
                  extra="用于助手对话。留空时改用上面的起草用模型"
                >
                  <Input placeholder="留空表示沿用起草用模型" autoComplete="off" spellCheck={false} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item
                  name="model_vision"
                  label="看图用模型"
                  extra="用于识别商家上传的图片内容，要选支持图片输入的模型。留空表示不开放看图"
                >
                  <Input placeholder="留空表示不开放看图" autoComplete="off" spellCheck={false} />
                </Form.Item>
              </Col>
            </Row>

            <Form.Item
              name="timeout"
              label="请求超时时间（秒）"
              rules={[{ required: true, message: '请填写超时秒数' }]}
            >
              <InputNumber min={3} max={300} precision={0} style={{ width: 180 }} suffix="秒" />
            </Form.Item>
          </Form>
        </Card>
      </Col>

      <Col xs={24} xl={9}>
        <Card title="常见服务商接入参考" size="small">
          <Typography.Paragraph type="secondary" style={{ fontSize: 13 }}>
            通义千问、豆包、智谱、DeepSeek 均提供兼容 OpenAI 协议的接口。点击“填入地址”可快速填充示例路径；实际接口地址、可用模型名称和计费标准请以服务商最新官方文档与控制台说明为准。
          </Typography.Paragraph>
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            {PROVIDER_EXAMPLES.map((p) => (
              <Card
                key={p.name}
                size="small"
                type="inner"
                title={p.name}
                extra={
                  <Button
                    type="link"
                    size="small"
                    onClick={() => {
                      form.setFieldValue('base_url', p.baseUrl)
                      setDirty(true)
                    }}
                  >
                    填入地址
                  </Button>
                }
              >
                <Typography.Text code copyable style={{ wordBreak: 'break-all', fontSize: 12 }}>
                  {p.baseUrl}
                </Typography.Text>
                <Typography.Paragraph type="secondary" style={{ margin: '6px 0 0', fontSize: 12 }}>
                  {p.note}
                </Typography.Paragraph>
              </Card>
            ))}
          </Space>
        </Card>
      </Col>
    </Row>
  )
}
