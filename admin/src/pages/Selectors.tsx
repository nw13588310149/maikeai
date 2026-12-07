import { CopyOutlined, DiffOutlined, PlusOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Drawer, Empty, Form, Input, Modal, Segmented, Select, Space, Switch, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useMemo, useState } from 'react'

import { Toolbar } from '@/components/Toolbar'
import { api } from '@/lib/api'
import { confirmDanger, copyText, notify } from '@/lib/feedback'
import { dateTime } from '@/lib/format'
import { useAdminAction, useAdminGet } from '@/lib/hooks'
import { PLATFORM_LIST, PLATFORM_NAME, type SelectorVersion } from '@/lib/types'

const DOT_KEY_RE = /^[a-zA-Z0-9_-]+(\.[a-zA-Z0-9_-]+)+$/

function extractVersions(raw: SelectorVersion[] | { items?: SelectorVersion[] } | undefined): SelectorVersion[] {
  if (!raw) return []
  const arr = Array.isArray(raw) ? raw : (raw.items ?? [])
  return [...arr].sort((a, b) => b.version - a.version)
}

export function validateSelectorJson(text: string): { ok: true; config: Record<string, string> } | { ok: false; error: string } {
  const trimmed = (text ?? '').trim()
  if (!trimmed) return { ok: false, error: '请输入选择器 JSON 配置' }
  let parsed: unknown
  try {
    parsed = JSON.parse(trimmed)
  } catch (e) {
    return { ok: false, error: `JSON 语法错误：${(e as Error).message}` }
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return { ok: false, error: '选择器配置必须是一个 JSON 对象（不能是数组、字符串或数字）' }
  }
  const entries = Object.entries(parsed as Record<string, unknown>)
  if (!entries.length) {
    return { ok: false, error: '请至少填写一个选择器键值配置' }
  }
  for (const [k, v] of entries) {
    if (!DOT_KEY_RE.test(k)) {
      return { ok: false, error: `键名「${k}」格式不正确，必须是点分路径字符串（例如 search.input）` }
    }
    if (typeof v !== 'string') {
      return { ok: false, error: `键「${k}」的值必须是字符串` }
    }
    if (!v.trim()) {
      return { ok: false, error: `键「${k}」的选择器内容不能为空字符串` }
    }
  }
  return { ok: true, config: parsed as Record<string, string> }
}

interface DiffRow {
  key: string
  kind: 'added' | 'removed' | 'changed' | 'same'
  before?: string
  after?: string
}

function diffConfigs(before: Record<string, string>, after: Record<string, string>): DiffRow[] {
  const keys = Array.from(new Set([...Object.keys(before ?? {}), ...Object.keys(after ?? {})])).sort()
  return keys.map((key) => {
    const hasB = Object.prototype.hasOwnProperty.call(before ?? {}, key)
    const hasA = Object.prototype.hasOwnProperty.call(after ?? {}, key)
    if (!hasB && hasA) return { key, kind: 'added', after: after[key] }
    if (hasB && !hasA) return { key, kind: 'removed', before: before[key] }
    if (before[key] !== after[key]) return { key, kind: 'changed', before: before[key], after: after[key] }
    return { key, kind: 'same', before: before[key], after: after[key] }
  })
}

export default function Selectors() {
  const [platform, setPlatform] = useState('xhs')
  const q = useAdminGet<SelectorVersion[] | { items: SelectorVersion[] }>('/selectors', { platform })
  const versions = useMemo(() => extractVersions(q.data), [q.data])
  const activeVersion = useMemo(() => versions.find((v) => v.enabled) ?? null, [versions])

  const [creating, setCreating] = useState(false)
  const [viewing, setViewing] = useState<SelectorVersion | null>(null)
  const [diffOpen, setDiffOpen] = useState(false)

  const enableAct = useAdminAction((id: number) => api.post(`/admin/selectors/${id}/enable`), '已启用该选择器版本')
  const disableAct = useAdminAction((id: number) => api.post(`/admin/selectors/${id}/disable`), '已停用该选择器版本')

  const handleEnable = (v: SelectorVersion) => {
    confirmDanger({
      title: `启用选择器版本 v${v.version}`,
      okText: '确认启用',
      content: `启用后，${PLATFORM_NAME[v.platform] ?? v.platform} 的原启用版本将自动停用，所有在线执行端会在下次心跳拉取并切换至 v${v.version}。若选择器与线上页面不匹配，采集和发送任务会报“选择器失效”。确认启用吗？`,
      onOk: () => enableAct.mutateAsync(v.id).catch(() => undefined),
    })
  }

  const handleDisable = (v: SelectorVersion) => {
    confirmDanger({
      title: `停用选择器版本 v${v.version}`,
      okText: '确认停用',
      content: `停用后，${PLATFORM_NAME[v.platform] ?? v.platform} 将没有线上覆盖版本，执行端会回退使用客户端内置的默认选择器。确认停用吗？`,
      onOk: () => disableAct.mutateAsync(v.id).catch(() => undefined),
    })
  }

  const columns: ColumnsType<SelectorVersion> = [
    { title: '版本号', width: 110, render: (_, v) => <Typography.Text strong code>v{v.version}</Typography.Text> },
    { title: '状态', width: 110, render: (_, v) => (v.enabled ? <Tag color="green">启用中</Tag> : <Tag>未启用</Tag>) },
    { title: '条目数', width: 100, align: 'right', render: (_, v) => `${Object.keys(v.config ?? {}).length} 项` },
    { title: '备注', render: (_, v) => v.note || <Typography.Text type="secondary">-</Typography.Text> },
    { title: '创建时间', width: 170, render: (_, v) => dateTime(v.created_at, true) },
    { title: '', width: 180, fixed: 'right', render: (_, v) => (
      <Space size={4}>
        <Button type="link" size="small" onClick={() => setViewing(v)}>查看配置</Button>
        {v.enabled ? (
          <Button type="link" size="small" danger loading={disableAct.isPending} onClick={() => handleDisable(v)}>停用</Button>
        ) : (
          <Button type="link" size="small" loading={enableAct.isPending} onClick={() => handleEnable(v)}>启用</Button>
        )}
      </Space>
    ) },
  ]

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        title="平台改版导致执行端找不到页面元素时，在这里下发新的选择器，执行端会自动拉取，不用重新发版。"
      />

      <Card>
        <Toolbar
          extra={
            <Space wrap>
              <Button icon={<DiffOutlined />} disabled={versions.length < 2} onClick={() => setDiffOpen(true)}>
                对比版本差异
              </Button>
              <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreating(true)}>
                新建版本
              </Button>
            </Space>
          }
        >
          <div style={{ overflowX: 'auto' }}>
            <Segmented
              value={platform}
              onChange={(v) => setPlatform(String(v))}
              options={PLATFORM_LIST.map((p) => ({ value: p.code, label: p.name }))}
            />
          </div>
        </Toolbar>

        <Table
          rowKey="id"
          columns={columns}
          dataSource={versions}
          loading={q.isFetching}
          pagination={false}
          scroll={{ x: 820 }}
          locale={{ emptyText: <Empty description={`还没有为「${PLATFORM_NAME[platform] ?? platform}」下发过选择器版本，当前使用执行端内置默认配置`} /> }}
        />
      </Card>

      {creating && (
        <CreateSelectorDrawer
          defaultPlatform={platform}
          initialActive={activeVersion}
          onClose={() => setCreating(false)}
          onSaved={(plat) => {
            setPlatform(plat)
            setCreating(false)
          }}
        />
      )}

      {viewing && <ViewSelectorModal version={viewing} onClose={() => setViewing(null)} />}

      {diffOpen && versions.length >= 2 && (
        <DiffSelectorDrawer platform={platform} versions={versions} onClose={() => setDiffOpen(false)} />
      )}
    </Space>
  )
}

function CreateSelectorDrawer({
  defaultPlatform,
  initialActive,
  onClose,
  onSaved,
}: {
  defaultPlatform: string
  initialActive: SelectorVersion | null
  onClose: () => void
  onSaved: (platform: string) => void
}) {
  const [form] = Form.useForm<{ platform: string; json: string; note?: string }>()
  const selectedPlat = Form.useWatch('platform', form) ?? defaultPlatform
  const platQuery = useAdminGet<SelectorVersion[] | { items: SelectorVersion[] }>('/selectors', { platform: selectedPlat })
  const platVersions = useMemo(() => extractVersions(platQuery.data), [platQuery.data])
  const currentEnabled = useMemo(
    () => (selectedPlat === defaultPlatform ? (platVersions.find((v) => v.enabled) ?? initialActive) : platVersions.find((v) => v.enabled) ?? null),
    [selectedPlat, defaultPlatform, platVersions, initialActive],
  )
  const latestAny = platVersions[0] ?? null

  const createAct = useAdminAction(
    (body: { platform: string; config: Record<string, string>; note?: string }) => api.post('/admin/selectors', body),
    '新选择器版本已创建并启用',
  )

  const fillFromVersion = (ver: SelectorVersion | null) => {
    if (!ver) {
      notify.warning('当前平台暂无启用中的线上版本')
      return
    }
    form.setFieldValue('json', JSON.stringify(ver.config ?? {}, null, 2))
    notify.success(`已填入 v${ver.version} 的配置`)
  }

  const formatJson = () => {
    const raw = form.getFieldValue('json') ?? ''
    const check = validateSelectorJson(raw)
    if (!check.ok) {
      notify.error(check.error)
      return
    }
    form.setFieldValue('json', JSON.stringify(check.config, null, 2))
  }

  const onFinish = (v: { platform: string; json: string; note?: string }) => {
    const check = validateSelectorJson(v.json)
    if (!check.ok) {
      notify.error(check.error)
      return
    }
    const platName = PLATFORM_NAME[v.platform] ?? v.platform
    confirmDanger({
      title: `发布并启用「${platName}」新选择器`,
      okText: '确认发布并启用',
      content: `即将为「${platName}」创建包含 ${Object.keys(check.config).length} 个键的新版本并立即设为启用状态，在线执行端会在下次心跳自动拉取。请确认选择器已在真实页面验证无误。`,
      onOk: async () => {
        await createAct.mutateAsync({
          platform: v.platform,
          config: check.config,
          note: v.note?.trim() || undefined,
        })
        onSaved(v.platform)
      },
    })
  }

  return (
    <Drawer
      open
      onClose={onClose}
      size={620}
      title="新建选择器版本"
      footer={
        <Space style={{ width: '100%', justifyContent: 'flex-end' }}>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={createAct.isPending} onClick={() => form.submit()}>
            发布并启用
          </Button>
        </Space>
      }
    >
      <Form
        form={form}
        layout="vertical"
        initialValues={{
          platform: defaultPlatform,
          json: initialActive ? JSON.stringify(initialActive.config, null, 2) : '',
          note: '',
        }}
        onFinish={onFinish}
      >
        <Form.Item name="platform" label="目标平台" rules={[{ required: true, message: '请选择平台' }]}>
          <Select options={PLATFORM_LIST.map((p) => ({ value: p.code, label: p.name }))} />
        </Form.Item>

        <Space wrap style={{ marginBottom: 8 }}>
          <Button size="small" disabled={!currentEnabled} onClick={() => fillFromVersion(currentEnabled)}>
            {currentEnabled ? `以当前启用版本（v${currentEnabled.version}）为基础预填` : '当前无启用版本'}
          </Button>
          {!currentEnabled && latestAny && (
            <Button size="small" onClick={() => fillFromVersion(latestAny)}>
              以最新历史版本（v{latestAny.version}）预填
            </Button>
          )}
          <Button size="small" onClick={formatJson}>格式化并校验 JSON</Button>
        </Space>

        <Form.Item
          name="json"
          label="选择器 JSON 配置"
          extra="要求为 JSON 对象：键为点分路径字符串（如 search.input、comment.submit），值为对应的选择器字符串。仅需填写要覆盖的键，其余键执行端会保留内置默认值。"
          rules={[
            {
              validator: (_, val) => {
                const res = validateSelectorJson(val ?? '')
                return res.ok ? Promise.resolve() : Promise.reject(new Error(res.error))
              },
            },
          ]}
        >
          <Input.TextArea
            rows={16}
            spellCheck={false}
            style={{ fontFamily: 'Consolas, Monaco, monospace', fontSize: 12 }}
            placeholder={'{\n  "search.input": "input#search-input",\n  "comment.submit": "button.submit"\n}'}
          />
        </Form.Item>

        <Form.Item name="note" label="版本备注" extra="说明改版位置或修复的问题，便于后续回溯">
          <Input placeholder="例：适配小红书网页端搜索框改版" maxLength={200} />
        </Form.Item>
      </Form>
    </Drawer>
  )
}

function ViewSelectorModal({ version, onClose }: { version: SelectorVersion; onClose: () => void }) {
  const jsonText = JSON.stringify(version.config ?? {}, null, 2)
  return (
    <Modal
      open
      title={`${PLATFORM_NAME[version.platform] ?? version.platform} · 版本 v${version.version}`}
      footer={
        <Space>
          <Button icon={<CopyOutlined />} onClick={() => copyText(jsonText, '已复制选择器 JSON')}>复制 JSON</Button>
          <Button type="primary" onClick={onClose}>关闭</Button>
        </Space>
      }
      onCancel={onClose}
      width={640}
    >
      <Space orientation="vertical" size={12} style={{ width: '100%' }}>
        {version.note && <Typography.Text type="secondary">备注：{version.note}</Typography.Text>}
        <pre style={{ margin: 0, padding: 12, maxHeight: 440, overflow: 'auto', borderRadius: 6, background: 'rgba(128,128,128,0.1)', whiteSpace: 'pre-wrap', wordBreak: 'break-all', fontSize: 12 }}>
          {jsonText}
        </pre>
      </Space>
    </Modal>
  )
}

function DiffSelectorDrawer({
  platform,
  versions,
  onClose,
}: {
  platform: string
  versions: SelectorVersion[]
  onClose: () => void
}) {
  const defaultAfter = versions.find((v) => v.enabled)?.id ?? versions[0].id
  const defaultBefore = versions.find((v) => v.id !== defaultAfter)?.id ?? versions[versions.length - 1].id

  const [beforeId, setBeforeId] = useState<number>(defaultBefore)
  const [afterId, setAfterId] = useState<number>(defaultAfter)
  const [showSame, setShowSame] = useState(false)

  const beforeVer = versions.find((v) => v.id === beforeId)
  const afterVer = versions.find((v) => v.id === afterId)

  const allRows = useMemo(
    () => diffConfigs(beforeVer?.config ?? {}, afterVer?.config ?? {}),
    [beforeVer, afterVer],
  )

  const counts = useMemo(() => ({
    added: allRows.filter((r) => r.kind === 'added').length,
    removed: allRows.filter((r) => r.kind === 'removed').length,
    changed: allRows.filter((r) => r.kind === 'changed').length,
    same: allRows.filter((r) => r.kind === 'same').length,
  }), [allRows])

  const shownRows = showSame ? allRows : allRows.filter((r) => r.kind !== 'same')

  const options = versions.map((v) => ({
    value: v.id,
    label: `v${v.version}${v.enabled ? '（当前启用）' : ''}${v.note ? ` · ${v.note}` : ''}`,
  }))

  return (
    <Drawer
      open
      onClose={onClose}
      size={760}
      title={`版本差异对比 · ${PLATFORM_NAME[platform] ?? platform}`}
    >
      <Space orientation="vertical" size={16} style={{ width: '100%' }}>
        <Space wrap size={12}>
          <Space>
            <span>基准版本（旧）：</span>
            <Select style={{ width: 240 }} value={beforeId} onChange={setBeforeId} options={options} />
          </Space>
          <Space>
            <span>对比版本（新）：</span>
            <Select style={{ width: 240 }} value={afterId} onChange={setAfterId} options={options} />
          </Space>
        </Space>

        <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
          <Space size={8} wrap>
            <Tag color="green">新增 {counts.added}</Tag>
            <Tag color="orange">修改 {counts.changed}</Tag>
            <Tag color="red">删除 {counts.removed}</Tag>
            <Tag>未变 {counts.same}</Tag>
          </Space>
          <Space size={6}>
            <Typography.Text type="secondary" style={{ fontSize: 13 }}>显示未变更键</Typography.Text>
            <Switch size="small" checked={showSame} onChange={setShowSame} />
          </Space>
        </Space>

        <Table
          size="small"
          rowKey="key"
          pagination={false}
          dataSource={shownRows}
          locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="这两个版本的选择器内容完全一致" /> }}
          columns={[
            { title: '变更', width: 84, render: (_, r) => {
              if (r.kind === 'added') return <Tag color="green">新增</Tag>
              if (r.kind === 'removed') return <Tag color="red">删除</Tag>
              if (r.kind === 'changed') return <Tag color="orange">修改</Tag>
              return <Tag>未变</Tag>
            } },
            { title: '选择器键（点分路径）', width: 200, render: (_, r) => <Typography.Text code>{r.key}</Typography.Text> },
            { title: `基准版本（v${beforeVer?.version ?? '-'}）`, render: (_, r) => (
              r.before !== undefined
                ? <Typography.Text code style={{ wordBreak: 'break-all', fontSize: 12 }} delete={r.kind === 'removed'}>{r.before}</Typography.Text>
                : <Typography.Text type="secondary">-</Typography.Text>
            ) },
            { title: `对比版本（v${afterVer?.version ?? '-'}）`, render: (_, r) => (
              r.after !== undefined
                ? <Typography.Text code style={{ wordBreak: 'break-all', fontSize: 12 }}>{r.after}</Typography.Text>
                : <Typography.Text type="secondary">-</Typography.Text>
            ) },
          ]}
        />
      </Space>
    </Drawer>
  )
}
