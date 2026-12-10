import { Alert, Button, Card, Col, Empty, Progress, Row, Segmented, Skeleton, Space, Statistic, Table, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useState } from 'react'

import { useAdminGet } from '@/lib/hooks'

/** 获客转化（接口 GET /admin/growth/funnel，代码在 api/growth）。 */
interface Step {
  key: string
  label: string
  count: number
}
interface TrendRow {
  day: string
  visit: number
  chat_start: number
  card_ready: number
  register: number
}
interface SourceRow {
  source: string
  visitors: number
  signups: number
}
interface FunnelOut {
  days: number
  steps: Step[]
  card_saves: number
  trend: TrendRow[]
  sources: SourceRow[]
  landings: { landing: string; signups: number }[]
  signups: number
  invited_signups: number
}

function pct(a: number, b: number): string {
  if (!b) return '-'
  return `${Math.round((a / b) * 1000) / 10}%`
}

/** 来源归类的名字：utm:xxx 是链接里带的推广参数，ref:xxx 是来源网站，direct 是直接打开或拿不到来源。 */
function sourceName(s: string): string {
  if (s.startsWith('utm:')) return s.slice(4) === 'card' ? '定位卡分享图（扫码）' : `推广参数 ${s.slice(4)}`
  if (s.startsWith('ref:')) return `来自 ${s.slice(4)}`
  return '直接打开 / 没有来源'
}

export default function Growth() {
  const [days, setDays] = useState(30)
  const q = useAdminGet<FunnelOut>('/growth/funnel', { days })
  const d = q.data

  const sourceCols: ColumnsType<SourceRow> = [
    { title: '来源', dataIndex: 'source', render: (v: string) => <span title={v}>{sourceName(v)}</span> },
    { title: '打开首页的访客', dataIndex: 'visitors', width: 150, align: 'right', sorter: (a, b) => a.visitors - b.visitors },
    { title: '注册', dataIndex: 'signups', width: 100, align: 'right', defaultSortOrder: 'descend', sorter: (a, b) => a.signups - b.signups },
    { title: '注册 / 访客', key: 'rate', width: 120, align: 'right', render: (_, r) => pct(r.signups, r.visitors) },
  ]
  const trendCols: ColumnsType<TrendRow> = [
    { title: '日期', dataIndex: 'day', width: 120 },
    { title: '打开首页', dataIndex: 'visit', align: 'right' },
    { title: '开始聊', dataIndex: 'chat_start', align: 'right' },
    { title: '拿到定位卡', dataIndex: 'card_ready', align: 'right' },
    { title: '注册', dataIndex: 'register', align: 'right' },
  ]

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Card>
        <Space style={{ width: '100%', justifyContent: 'space-between', flexWrap: 'wrap' }}>
          <Segmented
            value={days}
            onChange={(v) => setDays(Number(v))}
            options={[
              { label: '最近 7 天', value: 7 },
              { label: '最近 30 天', value: 30 },
              { label: '最近 90 天', value: 90 },
            ]}
          />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            每个访客每种事件每天只记一次；访客是浏览器里随机生成的编号，换浏览器、清缓存算新访客。
          </Typography.Text>
        </Space>
      </Card>

      {q.isLoading ? (
        <Card>
          <Skeleton active paragraph={{ rows: 6 }} />
        </Card>
      ) : q.isError || !d ? (
        <Alert
          type="error"
          showIcon
          title="加载获客统计失败"
          description={(q.error as Error)?.message}
          action={<Button onClick={() => void q.refetch()}>重试</Button>}
        />
      ) : (
        <>
          <Card title="首页漏斗">
            <Row gutter={[16, 16]}>
              {d.steps.map((s, i) => (
                <Col key={s.key} xs={12} md={6}>
                  <Card size="small">
                    <Statistic title={s.label} value={s.count} />
                    {i > 0 && (
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        上一步的 {pct(s.count, d.steps[i - 1].count)}
                      </Typography.Text>
                    )}
                    {i > 0 && d.steps[0].count > 0 && (
                      <Progress percent={Math.min(100, Math.round((s.count / d.steps[0].count) * 100))} size="small" showInfo={false} />
                    )}
                  </Card>
                </Col>
              ))}
            </Row>
            <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0, fontSize: 12 }}>
              「注册」包括没经过首页、直接打开注册页或扫码注册的人，所以可能比「拿到定位卡」多。同期定位卡存成图片 {d.card_saves} 次；
              新注册用户 {d.signups} 人，其中填了邀请码的 {d.invited_signups} 人。
            </Typography.Paragraph>
          </Card>

          <Row gutter={[16, 16]}>
            <Col xs={24} xl={14}>
              <Card title="按来源">
                <Table
                  rowKey="source"
                  size="small"
                  columns={sourceCols}
                  dataSource={d.sources}
                  pagination={false}
                  locale={{ emptyText: <Empty description="这段时间还没有记录" /> }}
                />
                <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0, fontSize: 12 }}>
                  投放链接加上 ?utm_source=渠道名（比如 xhs、douyin、wechat），这里就能分开统计。只记来源网站的域名，不记完整网址。
                </Typography.Paragraph>
              </Card>
            </Col>
            <Col xs={24} xl={10}>
              <Card title="注册用户的落地页">
                <Table
                  rowKey="landing"
                  size="small"
                  columns={[
                    { title: '第一次打开的页面', dataIndex: 'landing' },
                    { title: '注册', dataIndex: 'signups', width: 90, align: 'right' },
                  ]}
                  dataSource={d.landings}
                  pagination={false}
                  locale={{ emptyText: <Empty description="这段时间还没有记录" /> }}
                />
              </Card>
            </Col>
          </Row>

          <Card title="每天">
            <Table
              rowKey="day"
              size="small"
              columns={trendCols}
              dataSource={[...d.trend].reverse()}
              pagination={{ pageSize: 15, hideOnSinglePage: true }}
              scroll={{ x: 600 }}
            />
          </Card>
        </>
      )}
    </Space>
  )
}
