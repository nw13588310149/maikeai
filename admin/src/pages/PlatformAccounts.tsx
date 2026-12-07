import { Badge, Button, Card, Empty, Select, Space, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { SearchInput, Toolbar } from '@/components/Toolbar'
import { dateTime } from '@/lib/format'
import { useAdminTable } from '@/lib/hooks'
import {
  accountStateMeta, errorCodeText, PLATFORM_ACCOUNT_STATE, PLATFORM_LIST, PLATFORM_NAME, RUNTIME_TEXT,
  type AdminPlatformAccount,
} from '@/lib/types'

function formatSentToday(a: AdminPlatformAccount): string {
  if (typeof a.sent_today === 'number') return `${a.sent_today} 条`
  if (typeof a.used_today === 'number') return `${a.used_today} 条`
  if (a.used_today && typeof a.used_today === 'object') {
    const r = a.used_today.reply ?? 0
    const c = a.used_today.comment ?? 0
    const d = a.used_today.dm ?? 0
    return `回 ${r} / 评 ${c} / 私 ${d}`
  }
  return '0'
}

export default function PlatformAccounts() {
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [platform, setPlatform] = useState('')
  const [state, setState] = useState('')
  const [runtime, setRuntime] = useState('')

  const t = useAdminTable<AdminPlatformAccount>('/platform-accounts', {
    platform: platform || undefined,
    state: state || undefined,
    runtime: runtime || undefined,
    q: q || undefined,
  })

  const columns: ColumnsType<AdminPlatformAccount> = [
    { title: 'ID', dataIndex: 'id', width: 70 },
    { title: '平台', width: 110, render: (_, a) => <Tag>{PLATFORM_NAME[a.platform] ?? '其他平台'}</Tag> },
    { title: '昵称 / 备注', render: (_, a) => (
      <Space orientation="vertical" size={0}>
        <Typography.Text strong>{a.nickname || a.label || '未获取昵称'}</Typography.Text>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {[a.label && a.nickname ? `备注：${a.label}` : null, a.platform_uid ? `平台账号 ID：${a.platform_uid}` : null].filter(Boolean).join(' · ') || '-'}
        </Typography.Text>
      </Space>
    ) },
    { title: '所属工作区', width: 160, render: (_, a) => (
      <Button type="link" size="small" style={{ padding: 0, height: 'auto' }} onClick={() => nav(`/workspaces?open=${a.workspace_id}`)}>
        {a.workspace_name || `工作区 #${a.workspace_id}`}
      </Button>
    ) },
    { title: '运行位置', width: 110, render: (_, a) => RUNTIME_TEXT[a.runtime] ?? '本地执行端' },
    { title: '执行端', width: 150, render: (_, a) => {
      if (!a.runner_id && !a.runner_name) return <Typography.Text type="secondary">未绑定</Typography.Text>
      const name = a.runner_name || `节点 #${a.runner_id}`
      if (a.runner_online !== undefined) {
        return <Badge status={a.runner_online ? 'success' : 'default'} text={name} />
      }
      return name
    } },
    { title: '状态与风控原因', width: 220, render: (_, a) => {
      const st = accountStateMeta(a.state)
      return (
        <Space orientation="vertical" size={2}>
          <Space size={4} wrap>
            <Tag color={st.color}>{st.text}</Tag>
            {a.risk_code && <Tag color="volcano">{errorCodeText(a.risk_code)}</Tag>}
          </Space>
          {a.status_note && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{a.status_note}</Typography.Text>}
        </Space>
      )
    } },
    { title: '今日已发', width: 150, align: 'right', render: (_, a) => formatSentToday(a) },
    { title: '最后操作时间', width: 155, render: (_, a) => dateTime(a.last_action_at) },
  ]

  return (
    <Card>
      <Toolbar>
        <SearchInput value={q} onChange={setQ} placeholder="账号昵称 / 备注 / UID / 工作区" />
        <Select
          style={{ width: 140 }}
          value={platform}
          onChange={setPlatform}
          options={[
            { value: '', label: '全部平台' },
            ...PLATFORM_LIST.map((p) => ({ value: p.code, label: p.name })),
          ]}
        />
        <Select
          style={{ width: 140 }}
          value={state}
          onChange={setState}
          options={[
            { value: '', label: '全部状态' },
            ...Object.entries(PLATFORM_ACCOUNT_STATE).map(([value, meta]) => ({ value, label: meta.text })),
          ]}
        />
        <Select
          style={{ width: 140 }}
          value={runtime}
          onChange={setRuntime}
          options={[
            { value: '', label: '全部运行位置' },
            { value: 'local', label: '本地执行端' },
            { value: 'cloud', label: '云端节点' },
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
        locale={{ emptyText: <Empty description="没有符合条件的平台账号" /> }}
      />
    </Card>
  )
}
