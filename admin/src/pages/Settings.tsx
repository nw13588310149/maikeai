import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, PlusOutlined, UploadOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Col, Divider, Empty, Form, Grid, Input, InputNumber, Menu, QRCode, Row, Segmented, Select, Skeleton, Space, Switch, Typography, Upload } from 'antd'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { api } from '@/lib/api'
import { notify } from '@/lib/feedback'
import { useAdminAction, useAdminGet } from '@/lib/hooks'
import { PLATFORM_LIST, PLATFORM_NAME, type LimitsSetting, type PlatformLimitItem, type RiskWordsSetting } from '@/lib/types'

type Kind = 'text' | 'textarea' | 'bool' | 'int' | 'yuan' | 'intlist' | 'select' | 'qrcode'
interface F { k: string; label: string; kind: Kind; hint?: string; options?: { value: string; label: string }[]; min?: number; max?: number }
interface ListSpec { item: F[]; blank: Record<string, string>; title: (v: Record<string, string> | undefined) => string }
interface Section { label: string; desc?: string; fields?: F[]; list?: ListSpec; custom?: 'limits' | 'risk_words' }

const SCHEMA: Record<string, Section> = {
  brand: { label: '品牌', desc: '显示在首页、登录页和浏览器标题上', fields: [
    { k: 'name', label: '站点名称', kind: 'text' },
    { k: 'slogan', label: '标语', kind: 'text' },
    { k: 'logo_text', label: 'Logo 文字', kind: 'text', hint: '1–2 个字效果最好' },
  ] },
  contact: { label: '联系方式', desc: '显示在商家控制台“联系客服”和付款页', fields: [
    { k: 'wechat', label: '客服微信', kind: 'text' },
    { k: 'qq', label: '客服 QQ / 群号', kind: 'text' },
    { k: 'hours', label: '服务时间', kind: 'text' },
    { k: 'note', label: '补充说明', kind: 'textarea' },
    { k: 'shop_url', label: '卡密购买链接', kind: 'text', hint: '发卡小铺地址，留空则不显示“购买卡密”入口' },
  ] },
  announcement: { label: '公告', desc: '商家控制台顶部横幅', fields: [
    { k: 'enabled', label: '显示公告', kind: 'bool' },
    { k: 'text', label: '公告内容', kind: 'textarea' },
  ] },
  register: { label: '注册', fields: [
    { k: 'enabled', label: '开放注册', kind: 'bool' },
    { k: 'require_invite', label: '必须填写邀请码', kind: 'bool' },
    { k: 'captcha', label: '注册需要图形验证码', kind: 'bool' },
    { k: 'trial_days', label: '新工作区注册赠送试用天数', kind: 'int', min: 0, max: 90,
      hint: '新商家注册时按试用套餐发放；0 表示关闭试用赠送' },
    { k: 'invite_gift_days', label: '邀请码注册双方赠送天数', kind: 'int', min: 0, max: 30,
      hint: '填写邀请码注册时，邀请人和被邀请人的工作区订阅各顺延对应天数；0 表示关闭' },
  ] },
  agreements: { label: '协议', desc: '支持换行，用户注册和下单时需要勾选同意', fields: [
    { k: 'user', label: '用户协议', kind: 'textarea' },
    { k: 'privacy', label: '隐私政策', kind: 'textarea' },
  ] },
  risk: { label: '风险告知', desc: '商家首次添加社媒平台账号前看到的自动化操作风险说明。正文建议由法务审核后再启用', fields: [
    { k: 'require_ack', label: '首次添加平台账号必须勾选确认', kind: 'bool', hint: '开启后，未确认风险告知的商家无法添加平台账号' },
    { k: 'notice', label: '告知正文', kind: 'textarea', hint: '最多 2000 字' },
    { k: 'version', label: '正文版本号', kind: 'int', min: 1, max: 100000, hint: '修改正文后将版本号加 1，用于记录商家确认的版本' },
  ] },
  bank: { label: '银行转账', desc: '人工转账渠道的收款信息，用户下单后会看到并按备注码转账', fields: [
    { k: 'enabled', label: '启用转账收款', kind: 'bool' },
    { k: 'account_name', label: '收款户名', kind: 'text' },
    { k: 'bank_name', label: '开户行', kind: 'text' },
    { k: 'account_no', label: '银行卡号', kind: 'text' },
    { k: 'alipay_account', label: '支付宝收款账号', kind: 'text', hint: '可选' },
    { k: 'note', label: '转账提示', kind: 'textarea' },
  ] },
  qrpay: { label: '收款码', desc: '未配置在线支付商户时，收银台的微信 / 支付宝展示这里的个人收款码。用户扫码付款后点击“我已支付”，客服在“订单 → 付款待核对”里确认到账后自动开通权益', fields: [
    { k: 'enabled', label: '启用扫码收款', kind: 'bool' },
    { k: 'wechat', label: '微信收款码', kind: 'qrcode', hint: '上传微信二维码收款图片自动识别；留空则不显示微信扫码' },
    { k: 'alipay', label: '支付宝收款码', kind: 'qrcode', hint: '上传支付宝收款码图片自动识别；留空则不显示支付宝扫码' },
    { k: 'note', label: '付款提示', kind: 'textarea' },
  ] },
  billing: { label: '计费', fields: [
    { k: 'order_timeout_minutes', label: '未支付订单关闭时间（分钟）', kind: 'int', min: 5, max: 1440 },
    { k: 'cloud_seat_cents_30d', label: '云端执行位加购单价（元 / 30 天）', kind: 'yuan', hint: '商家单独加购云端运行位时每个席位 30 天的价格' },
    { k: 'remind_days', label: '到期前提醒（天，逗号分隔）', kind: 'intlist', hint: '例：3,1,0' },
    { k: 'refund_prorate', label: '退款按剩余天数折算', kind: 'bool' },
    { k: 'alipay_only', label: '收银台只用支付宝', kind: 'bool', hint: '开着时收银台只显示支付宝；微信、银行转账、余额支付都不显示，下面的「允许余额支付」也不生效' },
    { k: 'balance_pay_enabled', label: '允许余额支付', kind: 'bool' },
    { k: 'recharge_enabled', label: '开放余额充值', kind: 'bool' },
    { k: 'min_recharge_cents', label: '单次最低充值（元）', kind: 'yuan' },
    { k: 'max_recharge_cents', label: '单次最高充值（元）', kind: 'yuan' },
  ] },
  agent: { label: '代理', desc: '各级比例在“套餐 → 代理比例”里修改', fields: [
    { k: 'enabled', label: '开启代理分佣', kind: 'bool' },
    { k: 'self_apply', label: '用户可自助申请成为代理', kind: 'bool' },
    { k: 'max_levels', label: '计佣层级数', kind: 'int', min: 1, max: 3 },
    { k: 'mode', label: '计佣模式', kind: 'select', options: [{ value: 'nearest', label: '只给直属上级' }, { value: 'diff', label: '级差（每级拿与下级的差额）' }] },
    { k: 'settle_days', label: '佣金结算等待期（天）', kind: 'int', min: 0, max: 60, hint: '到期自动结算；期间若订单退款会按比例冲回佣金' },
    { k: 'withdraw_min_cents', label: '最低提现金额（元）', kind: 'yuan' },
  ] },
  limits: { label: '发送节奏', custom: 'limits' },
  risk_words: { label: '敏感词与导流词', custom: 'risk_words' },
  runner: { label: '执行端发布', desc: '商家控制台“下载执行端”和执行端心跳版本检查使用这里的配置', fields: [
    { k: 'windows_url', label: 'Windows 安装包下载地址', kind: 'text', hint: '以 https:// 或 http:// 开头的完整下载链接' },
    { k: 'version', label: '最新版本号', kind: 'text', hint: '例：1.0.0' },
    { k: 'min_version', label: '最低可用版本号', kind: 'text', hint: '低于此版本的客户端将被提示升级' },
    { k: 'notes', label: '更新说明', kind: 'textarea', hint: '显示在商家下载页面' },
  ] },
  alerts: { label: '告警通知', desc: '选择器失效、付款待核对、提现申请等事件除了站内消息，还会推送到这个群机器人', fields: [
    { k: 'webhook_url', label: '群机器人 Webhook 地址', kind: 'text', hint: '支持企业微信、钉钉、飞书群机器人；钉钉若开了关键词校验，请把站点名称设为关键词' },
  ] },
  faq: { label: '常见问题', list: {
    item: [{ k: 'q', label: '问题', kind: 'text' }, { k: 'a', label: '回答', kind: 'textarea' }],
    blank: { q: '', a: '' },
    title: (v) => v?.q || '新问题',
  } },
  features: { label: '首页卖点', list: {
    item: [
      { k: 'icon', label: '图标', kind: 'select', options: [
        { value: 'search', label: '搜索发现' },
        { value: 'message', label: '消息触达' },
        { value: 'review', label: '人工审核' },
        { value: 'workspace', label: '工作区隔离' },
        { value: 'cloud', label: '云端运行' },
        { value: 'shield', label: '安全风控' },
        { value: 'sliders', label: '灵活配置' },
        { value: 'zap', label: '高效处理' },
        { value: 'clock', label: '定时巡检' },
        { value: 'users', label: '团队协作' },
      ] },
      { k: 'title', label: '标题', kind: 'text' },
      { k: 'desc', label: '说明', kind: 'textarea' },
    ],
    blank: { icon: 'search', title: '', desc: '' },
    title: (v) => v?.title || '新卖点',
  } },
}

const GROUPS: { label: string; keys: string[] }[] = [
  { label: '站点', keys: ['brand', 'announcement', 'features', 'faq', 'contact', 'agreements', 'risk'] },
  { label: '交易', keys: ['billing', 'qrpay', 'bank', 'register', 'agent'] },
  { label: '获客与执行', keys: ['limits', 'risk_words', 'runner', 'alerts'] },
]

export default function Settings() {
  const [params, setParams] = useSearchParams()
  const key = SCHEMA[params.get('s') ?? ''] ? params.get('s')! : 'brand'
  const setKey = (k: string) => setParams({ s: k }, { replace: true })
  const q = useAdminGet<Record<string, unknown>>('/settings')
  const screens = Grid.useBreakpoint()
  const s = SCHEMA[key]
  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={6} xl={5}>
        {screens.lg
          ? <Card styles={{ body: { padding: 8 } }}>
            <Menu mode="inline" selectedKeys={[key]} onClick={(e) => setKey(e.key)} style={{ border: 'none' }}
              items={GROUPS.map((g) => ({ type: 'group' as const, label: g.label, children: g.keys.map((k) => ({ key: k, label: SCHEMA[k].label })) }))} />
          </Card>
          : <div style={{ overflowX: 'auto' }}><Segmented value={key} onChange={(v) => setKey(String(v))} options={GROUPS.flatMap((g) => g.keys).map((k) => ({ value: k, label: SCHEMA[k].label }))} /></div>}
      </Col>
      <Col xs={24} lg={18} xl={19}>
        {q.isLoading ? <Card><Skeleton active /></Card>
          : q.isError ? <Alert type="error" showIcon title="加载失败" description={(q.error as Error).message} />
            : s.custom === 'limits' ? <LimitsEditor value={q.data?.limits as Partial<LimitsSetting> | undefined} />
              : s.custom === 'risk_words' ? <RiskWordsEditor value={q.data?.risk_words as Partial<RiskWordsSetting> | undefined} />
                : s.list ? <ListEditor key={key} k={key} s={s} value={(q.data?.[key] as Record<string, string>[]) ?? []} />
                  : <DictEditor key={key} k={key} s={s} value={(q.data?.[key] as Record<string, unknown>) ?? {}} />}
      </Col>
    </Row>
  )
}

function toForm(f: F, v: unknown): unknown {
  if (f.kind === 'bool') return Boolean(v)
  if (f.kind === 'yuan') return v == null ? 0 : Number(v) / 100
  if (f.kind === 'intlist') return Array.isArray(v) ? v.join(',') : ''
  if (f.kind === 'int') return v == null || v === '' ? 0 : Number(v)
  return v == null ? '' : String(v)
}

function fromForm(f: F, v: unknown): unknown {
  if (f.kind === 'yuan') return Math.round(Number(v ?? 0) * 100)
  if (f.kind === 'intlist') return String(v ?? '').split(/[,，\s]+/).filter(Boolean).map(Number)
  if (typeof v === 'string') return v.trim()
  return v
}

function fieldItem(f: F, name: string | (string | number)[]) {
  const common = { name, label: f.label, extra: f.hint }
  switch (f.kind) {
    case 'bool': return <Form.Item key={f.k} {...common} valuePropName="checked"><Switch /></Form.Item>
    case 'textarea': return <Form.Item key={f.k} {...common}><Input.TextArea autoSize={{ minRows: 3, maxRows: 14 }} /></Form.Item>
    case 'select': return <Form.Item key={f.k} {...common}><Select options={f.options} style={{ maxWidth: 360 }} /></Form.Item>
    case 'qrcode': return <Form.Item key={f.k} {...common}><QrCodeInput /></Form.Item>
    case 'int': return (
      <Form.Item key={f.k} {...common} rules={[{ required: true, message: '请输入整数' }]}>
        <InputNumber min={f.min} max={f.max} precision={0} style={{ width: 200 }} />
      </Form.Item>
    )
    case 'yuan': return (
      <Form.Item key={f.k} {...common} rules={[{ required: true, message: '请输入金额' }]}>
        <InputNumber min={0} precision={2} prefix="¥" style={{ width: 200 }} />
      </Form.Item>
    )
    case 'intlist': return (
      <Form.Item key={f.k} {...common} rules={[{ pattern: /^\s*(\d+\s*[,，\s]\s*)*\d*\s*$/, message: '只能填数字，用逗号分隔' }]}>
        <Input style={{ maxWidth: 360 }} />
      </Form.Item>
    )
    default: return <Form.Item key={f.k} {...common}><Input /></Form.Item>
  }
}

async function decodeQrFile(file: File): Promise<string | null> {
  const { default: jsQR } = await import('jsqr')
  const bitmap = await createImageBitmap(file)
  const scale = Math.min(1, 1200 / Math.max(bitmap.width, bitmap.height))
  const w = Math.round(bitmap.width * scale), h = Math.round(bitmap.height * scale)
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')
  if (!ctx) return null
  ctx.drawImage(bitmap, 0, 0, w, h)
  return jsQR(ctx.getImageData(0, 0, w, h).data, w, h)?.data ?? null
}

function QrCodeInput({ value, onChange }: { value?: string; onChange?: (v: string) => void }) {
  const [busy, setBusy] = useState(false)
  const pick = async (file: File) => {
    setBusy(true)
    try {
      const code = await decodeQrFile(file)
      if (code) { onChange?.(code); notify.success('已识别收款码，记得点保存') } else notify.error('没有识别到二维码，请换一张更清晰的图片')
    } catch {
      notify.error('图片读取失败，请换一张图片')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Space orientation="vertical" style={{ width: '100%', maxWidth: 520 }}>
      <Space wrap>
        <Upload accept="image/*" showUploadList={false} beforeUpload={(f) => { void pick(f); return false }}>
          <Button icon={<UploadOutlined />} loading={busy}>{value ? '重新上传' : '上传收款码图片'}</Button>
        </Upload>
        {value && <Button danger type="link" onClick={() => onChange?.('')}>清除</Button>}
      </Space>
      {value && (
        <Space align="start" wrap>
          <QRCode value={value} size={128} />
          <Typography.Text type="secondary" copyable style={{ wordBreak: 'break-all', maxWidth: 360, display: 'inline-block' }}>{value}</Typography.Text>
        </Space>
      )}
    </Space>
  )
}

function DictEditor({ k, s, value }: { k: string; s: Section; value: Record<string, unknown> }) {
  const fields = s.fields ?? []
  const [form] = Form.useForm()
  const [dirty, setDirty] = useState(false)
  useEffect(() => {
    form.setFieldsValue(Object.fromEntries(fields.map((f) => [f.k, toForm(f, value[f.k])])))
    setDirty(false)
  }, [value]) // eslint-disable-line react-hooks/exhaustive-deps
  const m = useAdminAction((v: Record<string, unknown>) => api.put(`/admin/settings/${k}`, Object.fromEntries(fields.map((f) => [f.k, fromForm(f, v[f.k])]))), `${s.label}设置已保存`)
  const test = useAdminAction(() => api.post('/admin/alerts/test'), '测试告警已发送，请到群里查看')
  return (
    <Card title={s.label} extra={<Space>
      {dirty && <Button onClick={() => { form.resetFields(); form.setFieldsValue(Object.fromEntries(fields.map((f) => [f.k, toForm(f, value[f.k])]))); setDirty(false) }}>撤销修改</Button>}
      <Button type="primary" disabled={!dirty} loading={m.isPending} onClick={() => form.submit()}>保存</Button>
    </Space>}>
      {s.desc && <Typography.Paragraph type="secondary">{s.desc}</Typography.Paragraph>}
      {k === 'bank' && <Alert type="info" showIcon style={{ marginBottom: 16 }} title="在线支付的商户密钥请到“收款商户”页配置，这里只填人工转账的收款信息。" />}
      <Form form={form} layout="vertical" style={{ maxWidth: 720 }} onValuesChange={() => setDirty(true)} onFinish={(v) => m.mutate(v)}>
        {fields.map((f) => fieldItem(f, f.k))}
      </Form>
      {k === 'alerts' && (
        <Button disabled={dirty || !value.webhook_url} loading={test.isPending} onClick={() => test.mutate()}>
          {dirty ? '保存后再发送测试' : '发送一条测试告警'}
        </Button>
      )}
    </Card>
  )
}

function ListEditor({ k, s, value }: { k: string; s: Section; value: Record<string, string>[] }) {
  const spec = s.list!
  const [form] = Form.useForm<{ items: Record<string, string>[] }>()
  const [dirty, setDirty] = useState(false)
  useEffect(() => { form.setFieldsValue({ items: value }); setDirty(false) }, [value]) // eslint-disable-line react-hooks/exhaustive-deps
  const items = Form.useWatch('items', form) ?? []
  const m = useAdminAction((v: { items?: Record<string, string>[] }) => api.put(`/admin/settings/${k}`,
    (v.items ?? []).map((it) => Object.fromEntries(spec.item.map((f) => [f.k, (it?.[f.k] ?? '').trim()])))), `${s.label}已保存`)
  return (
    <Card title={`${s.label}（${items.length}）`} extra={<Button type="primary" disabled={!dirty} loading={m.isPending} onClick={() => form.submit()}>保存</Button>}>
      <Typography.Paragraph type="secondary">按显示顺序排列，修改后点保存才会生效。</Typography.Paragraph>
      <Form form={form} layout="vertical" onValuesChange={() => setDirty(true)} onFinish={(v) => m.mutate(v)}>
        <Form.List name="items">
          {(list, { add, remove, move }) => (
            <Space orientation="vertical" size={12} style={{ width: '100%' }}>
              {!list.length && <Empty description="还没有内容" />}
              {list.map((field, i) => (
                <Card key={field.key} size="small" type="inner" title={`${i + 1}. ${spec.title(items[i])}`}
                  extra={<Space size={0}>
                    <Button type="text" size="small" icon={<ArrowUpOutlined />} disabled={i === 0} aria-label="上移" onClick={() => { move(i, i - 1); setDirty(true) }} />
                    <Button type="text" size="small" icon={<ArrowDownOutlined />} disabled={i === list.length - 1} aria-label="下移" onClick={() => { move(i, i + 1); setDirty(true) }} />
                    <Button type="text" size="small" danger icon={<DeleteOutlined />} aria-label="删除" onClick={() => { remove(i); setDirty(true) }} />
                  </Space>}>
                  {spec.item.map((f) => (
                    <Form.Item key={f.k} name={[field.name, f.k]} label={f.label} rules={[{ required: true, whitespace: true, message: `请填写${f.label}` }]}>
                      {f.kind === 'textarea' ? <Input.TextArea autoSize={{ minRows: 2, maxRows: 8 }} /> : f.kind === 'select' ? <Select options={f.options} style={{ maxWidth: 240 }} /> : <Input />}
                    </Form.Item>
                  ))}
                </Card>
              ))}
              <Button type="dashed" block icon={<PlusOutlined />} onClick={() => { add({ ...spec.blank }); setDirty(true) }}>添加一项</Button>
            </Space>
          )}
        </Form.List>
      </Form>
    </Card>
  )
}

// ───────────────────────── 发送节奏 limits ─────────────────────────

const DEFAULT_PLATFORM_LIMIT: PlatformLimitItem = {
  daily_reply: 30, daily_comment: 10, daily_dm: 10, min_gap_s: 180, max_gap_s: 600, read_per_hour: 30,
}

const DEFAULT_LIMITS: LimitsSetting = {
  platforms: {
    '*': { ...DEFAULT_PLATFORM_LIMIT },
    xhs: { ...DEFAULT_PLATFORM_LIMIT, daily_dm: 0 },
    douyin: { ...DEFAULT_PLATFORM_LIMIT },
  },
  max: { daily_reply: 80, daily_comment: 30, daily_dm: 30, min_gap_s: 60 },
  warmup: [[2, 0.3], [4, 0.5], [7, 0.75]],
  warmup_floor: 3,
}

interface LimitsFormValue {
  max: { daily_reply: number; daily_comment: number; daily_dm: number; min_gap_s: number }
  platforms: Record<string, PlatformLimitItem>
  warmup_floor: number
  warmup: { days: number; ratio: number }[]
}

function normalizeLimitsToForm(raw?: Partial<LimitsSetting>): LimitsFormValue {
  const base = raw ?? DEFAULT_LIMITS
  const platformsRaw = base.platforms ?? DEFAULT_LIMITS.platforms
  const platforms: Record<string, PlatformLimitItem> = {}
  const keys = Array.from(new Set(['*', ...Object.keys(platformsRaw)]))
  for (const k of keys) {
    const p = platformsRaw[k]
    if (!p && k !== '*') continue
    platforms[k] = {
      daily_reply: Number(p?.daily_reply ?? 30),
      daily_comment: Number(p?.daily_comment ?? 10),
      daily_dm: Number(p?.daily_dm ?? (k === 'xhs' ? 0 : 10)),
      min_gap_s: Number(p?.min_gap_s ?? 180),
      max_gap_s: Number(p?.max_gap_s ?? 600),
      read_per_hour: Number(p?.read_per_hour ?? 30),
    }
  }
  const warmupArr = Array.isArray(base.warmup) ? base.warmup : DEFAULT_LIMITS.warmup
  return {
    max: {
      daily_reply: Number(base.max?.daily_reply ?? 80),
      daily_comment: Number(base.max?.daily_comment ?? 30),
      daily_dm: Number(base.max?.daily_dm ?? 30),
      min_gap_s: Number(base.max?.min_gap_s ?? 60),
    },
    platforms,
    warmup_floor: Number(base.warmup_floor ?? 3),
    warmup: warmupArr.map(([days, ratio]) => ({ days: Number(days), ratio: Number(ratio) })),
  }
}

function platformLabel(code: string) {
  return code === '*' ? '所有平台默认（*）' : (PLATFORM_NAME[code] ?? '其他平台')
}

function LimitsEditor({ value }: { value?: Partial<LimitsSetting> }) {
  const [form] = Form.useForm<LimitsFormValue>()
  const [dirty, setDirty] = useState(false)
  const [platformKeys, setPlatformKeys] = useState<string[]>(['*', 'xhs', 'douyin'])
  const [addPlat, setAddPlat] = useState<string | undefined>(undefined)
  const [valErr, setValErr] = useState('')

  const resetToValue = () => {
    const init = normalizeLimitsToForm(value)
    setPlatformKeys(Object.keys(init.platforms))
    form.resetFields()
    form.setFieldsValue(init)
    setDirty(false)
    setValErr('')
  }

  useEffect(() => { resetToValue() }, [value]) // eslint-disable-line react-hooks/exhaustive-deps

  const m = useAdminAction((payload: LimitsSetting) => api.put('/admin/settings/limits', payload), '发送节奏设置已保存', () => {
    setDirty(false)
    setValErr('')
  })

  const onFinish = (v: LimitsFormValue) => {
    setValErr('')
    const platforms: Record<string, PlatformLimitItem> = {}
    for (const k of platformKeys) {
      const p = v.platforms?.[k]
      if (!p) continue
      if (p.min_gap_s > p.max_gap_s) {
        setValErr(`${platformLabel(k)}：最小间隔（${p.min_gap_s} 秒）不能大于最大间隔（${p.max_gap_s} 秒）`)
        return
      }
      if (p.min_gap_s < v.max.min_gap_s) {
        setValErr(`${platformLabel(k)}：默认最小间隔（${p.min_gap_s} 秒）不能低于全局最短间隔下限（${v.max.min_gap_s} 秒）`)
        return
      }
      if (p.daily_reply > v.max.daily_reply || p.daily_comment > v.max.daily_comment || p.daily_dm > v.max.daily_dm) {
        setValErr(`${platformLabel(k)}：默认每日发送上限不能超过全局硬上限`)
        return
      }
      platforms[k] = p
    }
    const warmupRows = v.warmup ?? []
    for (let i = 0; i < warmupRows.length; i++) {
      const r = warmupRows[i]
      if (!r || !Number.isInteger(r.days) || r.days < 1) {
        setValErr(`新号放量第 ${i + 1} 阶段：天数必须是大于等于 1 的整数`)
        return
      }
      if (typeof r.ratio !== 'number' || r.ratio <= 0 || r.ratio > 1) {
        setValErr(`新号放量第 ${i + 1} 阶段：系数必须在 0 到 1 之间（不含 0）`)
        return
      }
      if (i > 0 && r.days <= warmupRows[i - 1].days) {
        setValErr(`新号放量第 ${i + 1} 阶段的天数（${r.days}）必须大于上一阶段的天数（${warmupRows[i - 1].days}）`)
        return
      }
    }

    m.mutate({
      platforms,
      max: v.max,
      warmup: warmupRows.map((r) => [r.days, r.ratio]),
      warmup_floor: v.warmup_floor,
    })
  }

  const unusedPlatforms = PLATFORM_LIST.filter((p) => !platformKeys.includes(p.code))

  const handleAddPlatform = () => {
    if (!addPlat || platformKeys.includes(addPlat)) return
    const star = form.getFieldValue(['platforms', '*']) ?? DEFAULT_PLATFORM_LIMIT
    setPlatformKeys([...platformKeys, addPlat])
    form.setFieldValue(['platforms', addPlat], { ...star })
    setAddPlat(undefined)
    setDirty(true)
  }

  const handleRemovePlatform = (code: string) => {
    if (code === '*') return
    setPlatformKeys(platformKeys.filter((k) => k !== code))
    setDirty(true)
  }

  return (
    <Card
      title="发送节奏"
      extra={
        <Space>
          {dirty && <Button onClick={resetToValue}>撤销修改</Button>}
          <Button type="primary" disabled={!dirty} loading={m.isPending} onClick={() => form.submit()}>保存</Button>
        </Space>
      }
    >
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        title="这些数值决定系统操作商家账号的快慢和频次，设置越保守，账号越安全、越不容易触发平台限流或风控。"
      />
      {valErr && <Alert type="error" showIcon style={{ marginBottom: 16 }} title={valErr} />}

      <Form form={form} layout="vertical" onValuesChange={() => { setDirty(true); setValErr('') }} onFinish={onFinish}>
        <Divider titlePlacement="start" plain>全局安全硬上限</Divider>
        <Typography.Paragraph type="secondary" style={{ marginTop: -8 }}>
          商家在控制台自定义单个账号的限额时，不能超过这里的每日上限，也不能把发送间隔调得比最短间隔更小。
        </Typography.Paragraph>
        <Space size={16} wrap>
          <Form.Item name={['max', 'daily_reply']} label="单日回复硬上限" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={0} max={1000} precision={0} style={{ width: 150 }} suffix="条" />
          </Form.Item>
          <Form.Item name={['max', 'daily_comment']} label="单日评论硬上限" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={0} max={1000} precision={0} style={{ width: 150 }} suffix="条" />
          </Form.Item>
          <Form.Item name={['max', 'daily_dm']} label="单日私信硬上限" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={0} max={1000} precision={0} style={{ width: 150 }} suffix="条" />
          </Form.Item>
          <Form.Item name={['max', 'min_gap_s']} label="最短发送间隔下限" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={1} max={86400} precision={0} style={{ width: 160 }} suffix="秒" />
          </Form.Item>
        </Space>

        <Divider titlePlacement="start" plain>各平台默认节奏</Divider>
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {platformKeys.map((code) => (
            <Card
              key={code}
              size="small"
              type="inner"
              title={platformLabel(code)}
              extra={code !== '*' && (
                <Button type="text" size="small" danger icon={<DeleteOutlined />} onClick={() => handleRemovePlatform(code)}>
                  移除单独配置
                </Button>
              )}
            >
              <Space size={14} wrap>
                <Form.Item name={['platforms', code, 'daily_reply']} label="每日回复上限" style={{ marginBottom: 4 }} rules={[{ required: true, message: '必填' }]}>
                  <InputNumber min={0} max={1000} precision={0} style={{ width: 130 }} suffix="条" />
                </Form.Item>
                <Form.Item name={['platforms', code, 'daily_comment']} label="每日评论上限" style={{ marginBottom: 4 }} rules={[{ required: true, message: '必填' }]}>
                  <InputNumber min={0} max={1000} precision={0} style={{ width: 130 }} suffix="条" />
                </Form.Item>
                <Form.Item name={['platforms', code, 'daily_dm']} label="每日私信上限" style={{ marginBottom: 4 }} rules={[{ required: true, message: '必填' }]}>
                  <InputNumber min={0} max={1000} precision={0} style={{ width: 130 }} suffix="条" />
                </Form.Item>
                <Form.Item name={['platforms', code, 'min_gap_s']} label="最小间隔" style={{ marginBottom: 4 }} rules={[{ required: true, message: '必填' }]}>
                  <InputNumber min={1} max={86400} precision={0} style={{ width: 130 }} suffix="秒" />
                </Form.Item>
                <Form.Item name={['platforms', code, 'max_gap_s']} label="最大间隔" style={{ marginBottom: 4 }} rules={[{ required: true, message: '必填' }]}>
                  <InputNumber min={1} max={86400} precision={0} style={{ width: 130 }} suffix="秒" />
                </Form.Item>
                <Form.Item name={['platforms', code, 'read_per_hour']} label="每小时读取次数" style={{ marginBottom: 4 }} rules={[{ required: true, message: '必填' }]}>
                  <InputNumber min={1} max={1000} precision={0} style={{ width: 140 }} suffix="次" />
                </Form.Item>
              </Space>
            </Card>
          ))}
          {unusedPlatforms.length > 0 && (
            <Space wrap>
              <Select
                placeholder="选择要单独配置的平台"
                style={{ width: 220 }}
                value={addPlat}
                onChange={setAddPlat}
                options={unusedPlatforms.map((p) => ({ value: p.code, label: p.name }))}
              />
              <Button icon={<PlusOutlined />} disabled={!addPlat} onClick={handleAddPlatform}>添加平台配置</Button>
            </Space>
          )}
        </Space>

        <Divider titlePlacement="start" plain>新号放量</Divider>
        <Typography.Paragraph type="secondary" style={{ marginTop: -8 }}>
          账号首次激活后的前几天按阶梯系数折算当日发送上限，超过最后一个阶梯天数后恢复为 100%。折算后向下取整，且不低于保底条数（原上限为 0 时仍为 0）。
        </Typography.Paragraph>
        <Form.Item name="warmup_floor" label="放量期间每日保底条数" rules={[{ required: true, message: '必填' }]}>
          <InputNumber min={0} max={100} precision={0} style={{ width: 180 }} suffix="条" />
        </Form.Item>

        <Form.List name="warmup">
          {(fields, { add, remove }) => (
            <Space orientation="vertical" size={8} style={{ width: '100%' }}>
              {fields.map((field, index) => (
                <Space key={field.key} align="baseline" wrap>
                  <Typography.Text type="secondary">阶段 {index + 1}：激活起第</Typography.Text>
                  <Form.Item name={[field.name, 'days']} style={{ marginBottom: 4 }} rules={[{ required: true, message: '请填天数' }]}>
                    <InputNumber min={1} max={365} precision={0} style={{ width: 110 }} suffix="天内" />
                  </Form.Item>
                  <Typography.Text type="secondary">上限乘以系数</Typography.Text>
                  <Form.Item
                    name={[field.name, 'ratio']}
                    style={{ marginBottom: 4 }}
                    rules={[
                      { required: true, message: '请填系数' },
                      {
                        validator: (_, val) => (typeof val === 'number' && val > 0 && val <= 1
                          ? Promise.resolve()
                          : Promise.reject(new Error('系数需大于 0 且不超过 1'))),
                      },
                    ]}
                  >
                    <InputNumber min={0.05} max={1} step={0.05} precision={2} style={{ width: 120 }} />
                  </Form.Item>
                  <Button type="text" danger size="small" icon={<DeleteOutlined />} aria-label="删除阶梯" onClick={() => { remove(field.name); setDirty(true) }} />
                </Space>
              ))}
              <Button
                type="dashed"
                icon={<PlusOutlined />}
                onClick={() => {
                  const cur = form.getFieldValue('warmup') ?? []
                  const lastDays = cur.length ? Number(cur[cur.length - 1]?.days ?? 7) : 0
                  add({ days: lastDays + 3, ratio: 0.8 })
                  setDirty(true)
                }}
              >
                添加放量阶段
              </Button>
            </Space>
          )}
        </Form.List>
      </Form>
    </Card>
  )
}

// ───────────────────────── 敏感词与导流词 risk_words ─────────────────────────

const DEFAULT_RISK_WORDS: RiskWordsSetting = {
  sensitive: [
    '最便宜', '最低价', '全网最低', '全网第一', '行业第一', '第一名', '顶级', '极品',
    '绝对有效', '保证有效', '保证成功', '稳赚', '稳赚不赔', '包过', '包治', '根治',
    '永久有效', '无效退款', '百分百', '100%有效', '零风险', '立刻见效', '马上暴富',
    '躺赚', '官方指定', '国家级', '独家秘方', '销量冠军', '唯一选择', '必买',
  ],
  diversion: {
    '*': ['私信我', '私聊', '加我', '加一下', '主页有', '看主页', '主页置顶', '进群', '群里', '留个方式', '联系方式'],
    xhs: ['小窗', '薯我', '看收藏', '主页笔记'],
    douyin: ['抖我', '看橱窗', '点头像', '主页团购'],
  },
  max_len: { reply: 80, comment: 80, dm: 120 },
}

function cleanTags(arr: unknown): string[] {
  if (!Array.isArray(arr)) return []
  return Array.from(new Set(arr.map((x) => String(x ?? '').trim()).filter(Boolean)))
}

function RiskWordsEditor({ value }: { value?: Partial<RiskWordsSetting> }) {
  const [form] = Form.useForm<RiskWordsSetting>()
  const [dirty, setDirty] = useState(false)
  const [divKeys, setDivKeys] = useState<string[]>(['*', 'xhs', 'douyin'])
  const [addPlat, setAddPlat] = useState<string | undefined>(undefined)

  const resetToValue = () => {
    const src = value ?? {}
    const divRaw = src.diversion !== undefined ? src.diversion : DEFAULT_RISK_WORDS.diversion
    const keys = Array.from(new Set(['*', ...Object.keys(divRaw)]))
    const diversion: Record<string, string[]> = {}
    for (const k of keys) diversion[k] = cleanTags(divRaw[k])
    setDivKeys(keys)
    form.resetFields()
    form.setFieldsValue({
      sensitive: src.sensitive !== undefined ? cleanTags(src.sensitive) : DEFAULT_RISK_WORDS.sensitive,
      diversion,
      max_len: {
        reply: Number(src.max_len?.reply ?? DEFAULT_RISK_WORDS.max_len.reply),
        comment: Number(src.max_len?.comment ?? DEFAULT_RISK_WORDS.max_len.comment),
        dm: Number(src.max_len?.dm ?? DEFAULT_RISK_WORDS.max_len.dm),
      },
    })
    setDirty(false)
  }

  useEffect(() => { resetToValue() }, [value]) // eslint-disable-line react-hooks/exhaustive-deps

  const m = useAdminAction((payload: RiskWordsSetting) => api.put('/admin/settings/risk_words', payload), '敏感词与导流词已保存', () => {
    setDirty(false)
  })

  const onFinish = (v: RiskWordsSetting) => {
    const diversion: Record<string, string[]> = {}
    for (const k of divKeys) {
      diversion[k] = cleanTags(v.diversion?.[k])
    }
    m.mutate({
      sensitive: cleanTags(v.sensitive),
      diversion,
      max_len: v.max_len,
    })
  }

  const unusedPlatforms = PLATFORM_LIST.filter((p) => !divKeys.includes(p.code))

  const handleAddDivPlatform = () => {
    if (!addPlat || divKeys.includes(addPlat)) return
    setDivKeys([...divKeys, addPlat])
    form.setFieldValue(['diversion', addPlat], [])
    setAddPlat(undefined)
    setDirty(true)
  }

  return (
    <Card
      title="敏感词与导流词"
      extra={
        <Space>
          {dirty && <Button onClick={resetToValue}>撤销修改</Button>}
          <Button type="primary" disabled={!dirty} loading={m.isPending} onClick={() => form.submit()}>保存</Button>
        </Space>
      }
    >
      <Typography.Paragraph type="secondary">
        发送话术前系统会在本地检查文本：命中广告极限词等敏感词会直接拦截，禁止发送；命中站外导流词或超出字数上限会给出风险警告。输入词条后按回车或逗号即可生成标签。
      </Typography.Paragraph>

      <Form form={form} layout="vertical" onValuesChange={() => setDirty(true)} onFinish={onFinish}>
        <Divider titlePlacement="start" plain>字数上限</Divider>
        <Space size={16} wrap>
          <Form.Item name={['max_len', 'reply']} label="回复评论字数上限" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={1} max={2000} precision={0} style={{ width: 160 }} suffix="字" />
          </Form.Item>
          <Form.Item name={['max_len', 'comment']} label="一级评论字数上限" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={1} max={2000} precision={0} style={{ width: 160 }} suffix="字" />
          </Form.Item>
          <Form.Item name={['max_len', 'dm']} label="私信字数上限" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={1} max={2000} precision={0} style={{ width: 160 }} suffix="字" />
          </Form.Item>
        </Space>

        <Divider titlePlacement="start" plain>全局敏感词（命中直接拦截）</Divider>
        <Form.Item name="sensitive" extra="输入词语后按回车或逗号添加标签，支持一次粘贴多行词条">
          <Select mode="tags" open={false} tokenSeparators={[',', '，', '\n']} placeholder="输入敏感词后按回车添加" style={{ width: '100%' }} />
        </Form.Item>

        <Divider titlePlacement="start" plain>平台导流词（命中警告提醒）</Divider>
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          {divKeys.map((code) => (
            <Card
              key={code}
              size="small"
              type="inner"
              title={code === '*' ? '所有平台通用（*）' : (PLATFORM_NAME[code] ?? '其他平台')}
              extra={code !== '*' && (
                <Button type="text" size="small" danger icon={<DeleteOutlined />} onClick={() => { setDivKeys(divKeys.filter((x) => x !== code)); setDirty(true) }}>
                  移除分组
                </Button>
              )}
            >
              <Form.Item name={['diversion', code]} style={{ marginBottom: 0 }}>
                <Select mode="tags" open={false} tokenSeparators={[',', '，', '\n']} placeholder="输入导流词后按回车添加" style={{ width: '100%' }} />
              </Form.Item>
            </Card>
          ))}
          {unusedPlatforms.length > 0 && (
            <Space wrap>
              <Select
                placeholder="添加其他平台专属导流词分组"
                style={{ width: 240 }}
                value={addPlat}
                onChange={setAddPlat}
                options={unusedPlatforms.map((p) => ({ value: p.code, label: p.name }))}
              />
              <Button icon={<PlusOutlined />} disabled={!addPlat} onClick={handleAddDivPlatform}>添加平台分组</Button>
            </Space>
          )}
        </Space>
      </Form>
    </Card>
  )
}
