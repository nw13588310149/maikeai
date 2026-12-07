import { Alert, Badge, Button, Card, Descriptions, Drawer, Empty, Form, InputNumber, Modal, Progress, Select, Skeleton, Space, Table, Tabs, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { SearchInput, Toolbar } from '@/components/Toolbar'
import { api } from '@/lib/api'
import { useIsAdmin } from '@/lib/auth'
import { confirmDanger } from '@/lib/feedback'
import { dateTime } from '@/lib/format'
import { useAdminAction, useAdminGet, useAdminTable } from '@/lib/hooks'
import {
  ACTION_KIND_TEXT, accountStateMeta, actionStateMeta, errorCodeText, PLATFORM_NAME, RUNTIME_TEXT, tierText,
  type Plan, type WorkspaceDetail, type WorkspaceRow,
} from '@/lib/types'

export default function Workspaces() {
  const [params, setParams] = useSearchParams()
  const initQ = params.get('q') ?? ''
  const openParam = params.get('open')
  const grantParam = params.get('grant') === '1'

  const [q, setQ] = useState(initQ)
  const [openId, setOpenId] = useState<number | null>(() => (openParam && /^\d+$/.test(openParam) ? Number(openParam) : null))
  const [autoGrant, setAutoGrant] = useState(grantParam)

  useEffect(() => {
    const nextOpen = params.get('open')
    const nextGrant = params.get('grant') === '1'
    if (nextOpen && /^\d+$/.test(nextOpen)) {
      setOpenId(Number(nextOpen))
      setAutoGrant(nextGrant)
    }
  }, [params])

  const closeDrawer = () => {
    setOpenId(null)
    setAutoGrant(false)
    if (params.has('open') || params.has('grant')) {
      const next = new URLSearchParams(params)
      next.delete('open')
      next.delete('grant')
      setParams(next, { replace: true })
    }
  }

  const onSearchChange = (val: string) => {
    setQ(val)
    const next = new URLSearchParams(params)
    if (val) next.set('q', val)
    else next.delete('q')
    setParams(next, { replace: true })
  }

  const t = useAdminTable<WorkspaceRow>('/workspaces', { q: q || undefined })

  useEffect(() => {
    if (!params.get('open') && params.get('grant') === '1' && !t.loading && t.rows.length === 1) {
      setOpenId(t.rows[0].id)
      setAutoGrant(true)
    }
  }, [params, t.loading, t.rows])

  const columns: ColumnsType<WorkspaceRow> = [
    { title: 'ID', dataIndex: 'id', width: 76 },
    { title: '工作区', render: (_, w) => (
      <Space size={6} wrap>
        <Typography.Text strong>{w.name}</Typography.Text>
        {w.status === 2 && <Tag color="red">已停用</Tag>}
      </Space>
    ) },
    { title: '所有者', width: 170, render: (_, w) => (
      <Space orientation="vertical" size={0}>
        <span>{w.owner?.nickname || w.owner?.phone || `用户 #${w.owner?.id}`}</span>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>ID {w.owner?.id} · {w.owner?.phone ?? '-'}</Typography.Text>
      </Space>
    ) },
    { title: '当前套餐', width: 160, render: (_, w) => {
      if (!w.plan_name) return <Typography.Text type="secondary">未开通</Typography.Text>
      return (
        <Space size={4} wrap>
          <span>{w.plan_name}</span>
          {w.tier != null && <Tag>{tierText(w.tier)}</Tag>}
          {!w.active && <Tag color="orange">已到期</Tag>}
        </Space>
      )
    } },
    { title: '到期时间', width: 150, render: (_, w) => dateTime(w.expire_at) },
    { title: '平台账号', dataIndex: 'accounts', width: 90, align: 'right' },
    { title: '在线节点', dataIndex: 'runners_online', width: 90, align: 'right' },
    { title: '本月 AI 用量', width: 170, render: (_, w) => {
      const used = w.ai_used ?? 0
      const total = w.ai_units ?? 0
      const pct = total > 0 ? Math.min(100, Math.round((used / total) * 100)) : 0
      return (
        <Space orientation="vertical" size={2} style={{ width: '100%' }}>
          <span style={{ fontSize: 12 }}>{used.toLocaleString()} / {total.toLocaleString()}</span>
          {total > 0 && <Progress percent={pct} size="small" showInfo={false} status={used >= total ? 'exception' : 'normal'} />}
        </Space>
      )
    } },
    { title: '创建时间', width: 150, render: (_, w) => dateTime(w.created_at) },
    { title: '', width: 80, fixed: 'right', render: (_, w) => (
      <Button type="link" size="small" onClick={() => { setOpenId(w.id); setAutoGrant(false) }}>详情</Button>
    ) },
  ]

  return (
    <Card>
      <Toolbar>
        <SearchInput value={q} onChange={onSearchChange} placeholder="工作区名称 / 手机号 / 昵称 / ID" width={320} />
      </Toolbar>
      <Table
        rowKey="id"
        columns={columns}
        dataSource={t.rows}
        loading={t.loading}
        pagination={t.pagination}
        scroll={{ x: 1180 }}
        onRow={(w) => ({ onDoubleClick: () => { setOpenId(w.id); setAutoGrant(false) } })}
        locale={{ emptyText: <Empty description="没有找到工作区" /> }}
      />
      {openId !== null && (
        <WorkspaceDrawer
          id={openId}
          defaultOpenGrant={autoGrant}
          onClose={closeDrawer}
        />
      )}
    </Card>
  )
}

function WorkspaceDrawer({ id, defaultOpenGrant, onClose }: { id: number; defaultOpenGrant?: boolean; onClose: () => void }) {
  const q = useAdminGet<WorkspaceDetail>(`/workspaces/${id}`)
  const isAdmin = useIsAdmin()
  const [grantOpen, setGrantOpen] = useState(!!defaultOpenGrant)

  useEffect(() => {
    if (defaultOpenGrant && isAdmin) setGrantOpen(true)
  }, [defaultOpenGrant, isAdmin])

  const toggleStatus = useAdminAction(
    (nextStatus: number) => api.post(`/admin/workspaces/${id}/status`, { status: nextStatus }),
    (_, ) => '工作区状态已更新',
  )

  const d = q.data
  const sub = d?.subscription
  const planName = sub?.plan_name ?? d?.plan_name ?? null
  const tier = sub?.tier ?? d?.tier ?? null
  const expireAt = sub?.expire_at ?? d?.expire_at ?? null
  const active = sub?.active ?? d?.active ?? false
  const localSeats = sub?.local_seats ?? d?.local_seats
  const cloudSeats = sub?.cloud_seats ?? d?.cloud_seats
  const aiUsed = sub?.ai_used ?? d?.ai_used ?? 0
  const aiUnits = sub?.ai_units ?? d?.ai_units ?? 0

  const handleToggleStatus = () => {
    if (!d) return
    const disabling = d.status !== 2
    confirmDanger({
      title: disabling ? '停用工作区' : '恢复工作区',
      okText: disabling ? '确认停用' : '确认恢复',
      danger: disabling,
      content: disabling
        ? `停用「${d.name}」后，该工作区的关键词扫描、AI 评估起草和触达发送将立即停止，商家无法在控制台进行写操作。确认停用吗？`
        : `恢复「${d.name}」后，若套餐仍在有效期内，任务调度与控制台操作将恢复正常。`,
      onOk: () => toggleStatus.mutateAsync(disabling ? 2 : 1).catch(() => undefined),
    })
  }

  return (
    <Drawer
      open
      onClose={onClose}
      size={780}
      title={d ? `${d.name} · ID ${d.id}` : `工作区 #${id}`}
      extra={isAdmin && d && (
        <Space>
          <Button type="primary" onClick={() => setGrantOpen(true)}>赠送/调整套餐</Button>
          <Button danger={d.status !== 2} onClick={handleToggleStatus}>
            {d.status === 2 ? '恢复工作区' : '停用工作区'}
          </Button>
        </Space>
      )}
    >
      {q.isLoading ? <Skeleton active paragraph={{ rows: 8 }} /> : q.isError || !d ? (
        <Alert type="error" showIcon title="加载工作区详情失败" description={(q.error as Error)?.message} />
      ) : (
        <Space orientation="vertical" size={16} style={{ width: '100%' }}>
          {d.status === 2 && <Alert type="error" showIcon title="该工作区已停用，所有调度任务与写操作已暂停" />}

          <Descriptions column={{ xs: 1, sm: 2 }} size="small" bordered>
            <Descriptions.Item label="所有者">
              {d.owner?.nickname || d.owner?.phone || `用户 #${d.owner?.id}`}（ID {d.owner?.id} · {d.owner?.phone ?? '-'}）
            </Descriptions.Item>
            <Descriptions.Item label="行业">{d.industry || '-'}</Descriptions.Item>
            <Descriptions.Item label="当前套餐">
              {planName ? (
                <Space size={4} wrap>
                  <Typography.Text strong>{planName}</Typography.Text>
                  {tier != null && <Tag>{tierText(tier)}</Tag>}
                  {active ? <Tag color="green">生效中</Tag> : <Tag color="orange">已到期</Tag>}
                </Space>
              ) : '未开通'}
            </Descriptions.Item>
            <Descriptions.Item label="到期时间">{dateTime(expireAt)}</Descriptions.Item>
            <Descriptions.Item label="执行位额度">
              {localSeats != null || cloudSeats != null
                ? `本地位 ${sub?.seats_used ? `${sub.seats_used.local} / ` : ''}${localSeats ?? 0} · 云端位 ${sub?.seats_used ? `${sub.seats_used.cloud} / ` : ''}${cloudSeats ?? 0}`
                : '-'}
            </Descriptions.Item>
            <Descriptions.Item label="本月 AI 用量">
              {aiUsed.toLocaleString()} / {aiUnits.toLocaleString()} 点
            </Descriptions.Item>
            <Descriptions.Item label="活跃时段">
              {d.settings?.active_start && d.settings?.active_end
                ? `${d.settings.active_start} – ${d.settings.active_end}（北京时间）`
                : '默认（09:00 – 22:30）'}
            </Descriptions.Item>
            <Descriptions.Item label="默认发送模式">
              {d.settings?.default_mode === 'auto' ? '自动发送' : '人工审核后发送'}
            </Descriptions.Item>
            <Descriptions.Item label="风险告知">
              {d.risk_ack_version
                ? `已确认（第 ${d.risk_ack_version} 版${d.risk_ack_at ? ` · ${dateTime(d.risk_ack_at)}` : ''}）`
                : d.risk_acked ? '已确认' : '尚未确认'}
            </Descriptions.Item>
            <Descriptions.Item label="创建时间">{dateTime(d.created_at)}</Descriptions.Item>
          </Descriptions>

          <Tabs items={[
            {
              key: 'accounts',
              label: `平台账号 ${d.accounts?.length ?? 0}`,
              children: (
                <Table
                  size="small"
                  rowKey="id"
                  pagination={false}
                  dataSource={d.accounts ?? []}
                  locale={{ emptyText: '该工作区还没有添加平台账号' }}
                  columns={[
                    { title: 'ID', dataIndex: 'id', width: 64 },
                    { title: '平台', width: 96, render: (_, a) => PLATFORM_NAME[a.platform] ?? '其他平台' },
                    { title: '账号', render: (_, a) => (
                      <Space orientation="vertical" size={0}>
                        <Typography.Text strong>{a.nickname || a.label || `账号 #${a.id}`}</Typography.Text>
                        {a.label && a.nickname && <Typography.Text type="secondary" style={{ fontSize: 12 }}>备注：{a.label}</Typography.Text>}
                      </Space>
                    ) },
                    { title: '运行位置', width: 100, render: (_, a) => RUNTIME_TEXT[a.runtime] ?? '本地执行端' },
                    { title: '状态与风控', render: (_, a) => {
                      const st = accountStateMeta(a.state)
                      return (
                        <Space size={4} wrap>
                          <Tag color={st.color}>{st.text}</Tag>
                          {a.risk_code && <Typography.Text type="danger" style={{ fontSize: 12 }}>{errorCodeText(a.risk_code)}</Typography.Text>}
                          {a.status_note && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{a.status_note}</Typography.Text>}
                        </Space>
                      )
                    } },
                    { title: '最后操作', width: 145, render: (_, a) => dateTime(a.last_action_at) },
                  ]}
                />
              ),
            },
            {
              key: 'runners',
              label: `执行端 ${d.runners?.length ?? 0}`,
              children: (
                <Table
                  size="small"
                  rowKey="id"
                  pagination={false}
                  dataSource={d.runners ?? []}
                  locale={{ emptyText: '该工作区还没有配对本地执行端' }}
                  columns={[
                    { title: 'ID', dataIndex: 'id', width: 64 },
                    { title: '名称', render: (_, r) => <Space size={4}><Typography.Text strong>{r.name}</Typography.Text>{r.hostname && <Typography.Text type="secondary" style={{ fontSize: 12 }}>({r.hostname})</Typography.Text>}</Space> },
                    { title: '类型', width: 80, render: (_, r) => (r.kind === 'cloud' ? <Tag color="purple">云端</Tag> : <Tag>本地</Tag>) },
                    { title: '系统 / 版本', width: 130, render: (_, r) => `${r.os || '-'} · ${r.version || '-'}` },
                    { title: '承载账号', width: 84, align: 'right', render: (_, r) => r.accounts ?? 0 },
                    { title: '状态', width: 86, render: (_, r) => (r.online ? <Badge status="success" text="在线" /> : <Badge status="default" text="离线" />) },
                    { title: '最后在线', width: 145, render: (_, r) => dateTime(r.last_seen_at) },
                  ]}
                />
              ),
            },
            {
              key: 'actions',
              label: `最近触达 ${d.actions?.length ?? 0}`,
              children: (
                <Table
                  size="small"
                  rowKey="id"
                  pagination={false}
                  dataSource={d.actions ?? []}
                  locale={{ emptyText: '最近没有触达记录' }}
                  columns={[
                    { title: '时间', width: 145, render: (_, a) => dateTime(a.sent_at || a.created_at) },
                    { title: '平台 / 类型', width: 140, render: (_, a) => `${PLATFORM_NAME[a.platform] ?? '其他平台'} · ${ACTION_KIND_TEXT[a.kind] ?? '其他触达'}` },
                    { title: '目标用户', width: 110, ellipsis: true, render: (_, a) => a.target_name || '-' },
                    { title: '话术内容', ellipsis: true, render: (_, a) => <Typography.Text ellipsis={{ tooltip: a.text }}>{a.text}</Typography.Text> },
                    { title: '状态', width: 150, render: (_, a) => {
                      const st = actionStateMeta(a.state)
                      return (
                        <Space size={4} wrap>
                          <Tag color={st.color}>{st.text}</Tag>
                          {a.error_code && <Typography.Text type="danger" style={{ fontSize: 12 }}>{errorCodeText(a.error_code)}</Typography.Text>}
                        </Space>
                      )
                    } },
                  ]}
                />
              ),
            },
          ]} />
        </Space>
      )}

      {grantOpen && (
        <GrantWorkspaceModal
          workspaceId={id}
          workspaceName={d?.name ?? `工作区 #${id}`}
          currentTier={active ? tier : null}
          currentPlanName={active ? planName : null}
          onClose={() => setGrantOpen(false)}
        />
      )}
    </Drawer>
  )
}

function GrantWorkspaceModal({
  workspaceId,
  workspaceName,
  currentTier,
  currentPlanName,
  onClose,
}: {
  workspaceId: number
  workspaceName: string
  currentTier: number | null
  currentPlanName: string | null
  onClose: () => void
}) {
  const plans = useAdminGet<{ items: Plan[] }>('/plans')
  const [form] = Form.useForm<{ plan_id: number; days: number }>()
  const selectedPlanId = Form.useWatch('plan_id', form)
  const days = Form.useWatch('days', form)

  const selectedPlan = useMemo(
    () => (plans.data?.items ?? []).find((p) => p.id === selectedPlanId) ?? null,
    [plans.data?.items, selectedPlanId],
  )

  const effectSummary = useMemo(() => {
    if (!selectedPlan || !days || days <= 0) {
      return { type: 'info' as const, text: '请选择套餐并填写赠送天数，提交前这里会说明生效方式。' }
    }
    if (currentTier === null) {
      return {
        type: 'info' as const,
        text: `该工作区当前没有生效中的订阅，提交后将立即开通「${selectedPlan.name}」，有效期 ${days} 天。`,
      }
    }
    if (selectedPlan.tier === currentTier) {
      return {
        type: 'info' as const,
        text: `所选套餐与当前「${currentPlanName ?? '套餐'}」同属${tierText(selectedPlan.tier)}，提交后到期时间将顺延 ${days} 天，执行位与月度 AI 额度更新为新套餐标准。`,
      }
    }
    if (selectedPlan.tier > currentTier) {
      if (currentTier === 0) {
        return {
          type: 'info' as const,
          text: `所选套餐高于当前「${currentPlanName ?? '试用套餐'}」（${tierText(currentTier)} → ${tierText(selectedPlan.tier)}），试用时长不折算，提交后将立即切换为新套餐并生效 ${days} 天。`,
        }
      }
      return {
        type: 'info' as const,
        text: `所选套餐高于当前「${currentPlanName ?? '套餐'}」（${tierText(currentTier)} → ${tierText(selectedPlan.tier)}），提交后将立即切换套餐，当前剩余时长按单价比例折算后叠加到 ${days} 天之上。`,
      }
    }
    return {
      type: 'warning' as const,
      text: `所选套餐档位（${tierText(selectedPlan.tier)}）低于当前未到期套餐（${tierText(currentTier)}）；按计费规则未到期前不能降档，提交将被拒绝。`,
    }
  }, [selectedPlan, days, currentTier, currentPlanName])

  const m = useAdminAction(
    (v: { plan_id: number; days: number }) => api.post(`/admin/workspaces/${workspaceId}/grant`, { plan_id: v.plan_id, days: v.days }),
    '套餐赠送/调整已生效',
    onClose,
  )

  return (
    <Modal
      open
      title={`赠送 / 调整套餐 · ${workspaceName}`}
      okText="确认提交"
      onCancel={onClose}
      confirmLoading={m.isPending}
      onOk={() => form.submit()}
      destroyOnHidden
    >
      <Alert
        type={effectSummary.type}
        showIcon
        style={{ marginBottom: 16 }}
        title={effectSummary.text}
      />
      <Form
        form={form}
        layout="vertical"
        initialValues={{ days: 30 }}
        onFinish={(v) => m.mutate(v)}
      >
        <Form.Item name="plan_id" label="目标套餐" rules={[{ required: true, message: '请选择套餐' }]}>
          <Select
            placeholder="请选择套餐"
            loading={plans.isLoading}
            onChange={(pid: number) => {
              const found = (plans.data?.items ?? []).find((x) => x.id === pid)
              if (found) form.setFieldValue('days', found.days)
            }}
            options={(plans.data?.items ?? []).map((p) => ({
              value: p.id,
              label: `${p.name}（${tierText(p.tier)} · 默认 ${p.days} 天 · 本地 ${p.local_seats} 位 / AI ${p.ai_units} 点）${p.enabled ? '' : ' [已下架]'}`,
            }))}
          />
        </Form.Item>
        <Form.Item name="days" label="增加天数" extra="此次发放的有效天数，操作会写入审计日志" rules={[{ required: true, message: '请填写天数' }]}>
          <InputNumber min={1} max={3650} precision={0} style={{ width: '100%' }} suffix="天" />
        </Form.Item>
      </Form>
    </Modal>
  )
}
