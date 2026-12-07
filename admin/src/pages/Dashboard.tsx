import { AlertOutlined, BankOutlined, FileSearchOutlined, RollbackOutlined } from '@ant-design/icons'
import { Alert, Badge, Button, Card, Col, Empty, Row, Segmented, Skeleton, Space, Statistic, Typography, theme } from 'antd'
import { lazy, Suspense, useMemo, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'

import type { TrendPoint } from '@/components/TrendChart'
import { useIsAdmin } from '@/lib/auth'
import { useDashboard } from '@/lib/dashboard'
import { relative, yuan } from '@/lib/format'

const TrendChart = lazy(() => import('@/components/TrendChart'))

const CRON_JOBS: Record<string, string> = {
  mk_scan: '关键词搜索扫描',
  mk_score: '评论意向评估',
  mk_draft: '话术自动起草',
  mk_dispatch: '触达发送派发',
  mk_leases: '任务租约检查',
  mk_health: '账号与节点巡检',
  mk_inbox: '收件箱同步',
  expiry: '订阅到期提醒',
  orders: '查单与超时关单',
  settle: '佣金结算',
  cleanup: '过期数据清理',
}

export default function Dashboard() {
  const q = useDashboard()
  const isAdmin = useIsAdmin()
  const nav = useNavigate()
  const { token } = theme.useToken()
  const [chartTab, setChartTab] = useState<'ops' | 'paid'>('ops')

  const trendData = useMemo<TrendPoint[]>(() => {
    const list = q.data?.trend ?? []
    if (chartTab === 'paid') {
      return list.map((r) => ({ date: r.day, type: '付费金额', value: r.paid_cents / 100 }))
    }
    return list.flatMap((r) => [
      { date: r.day, type: '新增注册', value: r.new_users },
      { date: r.day, type: '触达发出', value: r.sent },
    ])
  }, [q.data?.trend, chartTab])

  if (q.isLoading) return <Card><Skeleton active paragraph={{ rows: 8 }} /></Card>
  if (q.isError || !q.data) {
    return (
      <Alert
        type="error"
        showIcon
        title="加载失败"
        description={(q.error as Error)?.message}
        action={<Button onClick={() => void q.refetch()}>重试</Button>}
      />
    )
  }
  const d = q.data

  const jobs = new Map<string, { ok?: string | null; fail?: string | null }>()
  for (const j of d.jobs) {
    const cur = jobs.get(j.job) ?? {}
    if (j.ok) cur.ok = j.at
    else cur.fail = j.at
    jobs.set(j.job, cur)
  }

  const todos: { n: number; label: string; to: string; icon: ReactNode }[] = [
    { n: d.todo.transfers, label: '付款待核对', to: '/orders?claimed=1', icon: <FileSearchOutlined /> },
    { n: d.todo.mismatch, label: '金额不一致', to: '/orders?mismatch=1', icon: <AlertOutlined /> },
    ...(isAdmin ? [{ n: d.todo.withdrawals, label: '提现待处理', to: '/withdrawals', icon: <BankOutlined /> }] : []),
    { n: d.todo.refunds_pending, label: '退款处理中', to: '/orders?status=4', icon: <RollbackOutlined /> },
  ]

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Row gutter={[16, 16]}>
        <Col xs={12} md={8} xl={4}>
          <Card hoverable onClick={() => nav('/users')}>
            <Statistic title="今日注册" value={d.today.new_users} suffix="人" />
            <Typography.Text type="secondary">累计 {d.users} 人</Typography.Text>
          </Card>
        </Col>
        <Col xs={12} md={8} xl={4}>
          <Card hoverable onClick={() => nav('/orders')}>
            <Statistic title="今日付费金额" prefix="¥" value={yuan(d.today.paid_cents)} />
            <Typography.Text type="secondary">
              {d.today.orders} 笔付款{d.today.refund_cents ? ` · 退 ¥${yuan(d.today.refund_cents)}` : ''}
            </Typography.Text>
          </Card>
        </Col>
        <Col xs={12} md={8} xl={4}>
          <Card hoverable onClick={() => nav('/workspaces')}>
            <Statistic title="有效工作区" value={d.workspaces_active} />
            <Typography.Text type="secondary">订阅有效期内</Typography.Text>
          </Card>
        </Col>
        <Col xs={12} md={8} xl={4}>
          <Card hoverable onClick={() => nav(isAdmin ? '/runners?online=true' : '/jobs')}>
            <Statistic title="在线执行端" value={d.runners_online} />
            <Typography.Text type="secondary">心跳正常节点</Typography.Text>
          </Card>
        </Col>
        <Col xs={12} md={8} xl={4}>
          <Card>
            <Statistic title="今日触达数" value={d.today.sent} suffix="条" />
            <Typography.Text type="secondary">全站今日发出</Typography.Text>
          </Card>
        </Col>
        <Col xs={12} md={8} xl={4}>
          <Card hoverable={isAdmin} onClick={() => { if (isAdmin) nav('/ai-usage') }}>
            <Statistic title="本月 AI 用量" value={d.ai_units_month} suffix="点" />
            <Typography.Text type="secondary">全站自然月累计</Typography.Text>
          </Card>
        </Col>
      </Row>

      <Card title="待办" size="small">
        <Row gutter={[12, 12]}>
          {todos.map((t) => (
            <Col key={t.label} xs={12} md={6}>
              <Card
                hoverable
                size="small"
                onClick={() => nav(t.to)}
                style={{
                  background: t.n ? token.colorWarningBg : token.colorFillQuaternary,
                  borderColor: t.n ? token.colorWarningBorder : 'transparent',
                }}
              >
                <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                  <Space style={{ color: t.n ? token.colorWarningText : token.colorTextSecondary }}>{t.icon}{t.label}</Space>
                  <Typography.Text strong style={{ fontSize: 20 }}>{t.n}</Typography.Text>
                </Space>
              </Card>
            </Col>
          ))}
        </Row>
      </Card>

      <Card
        title="近 14 天趋势"
        size="small"
        extra={
          <Segmented
            size="small"
            value={chartTab}
            onChange={(v) => setChartTab(v as 'ops' | 'paid')}
            options={[
              { value: 'ops', label: '注册与触达' },
              { value: 'paid', label: '付费金额（元）' },
            ]}
          />
        }
      >
        {!d.trend.length ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无趋势数据" />
        ) : (
          <Suspense fallback={<Skeleton active />}>
            <TrendChart data={trendData} unit={chartTab === 'paid' ? 'yuan' : 'count'} />
          </Suspense>
        )}
      </Card>

      <Card title="定时任务" size="small">
        {!jobs.size ? (
          <Alert type="warning" showIcon title="定时任务还没有运行记录，请确认后台任务进程已启动" />
        ) : (
          <Row gutter={[16, 10]}>
            {[...jobs.entries()].map(([job, j]) => {
              const failedLast = j.fail && (!j.ok || j.fail > j.ok)
              return (
                <Col key={job} xs={24} md={12} xl={8}>
                  <Space
                    style={{
                      width: '100%',
                      justifyContent: 'space-between',
                      padding: '4px 8px',
                      borderRadius: 6,
                      background: token.colorFillQuaternary,
                    }}
                  >
                    <span>{CRON_JOBS[job] ?? '后台调度任务'}</span>
                    {failedLast ? (
                      <Badge status="error" text={`最近失败 ${relative(j.fail)}`} />
                    ) : (
                      <Badge status="success" text={`正常 ${relative(j.ok)}`} />
                    )}
                  </Space>
                </Col>
              )
            })}
          </Row>
        )}
      </Card>
    </Space>
  )
}
