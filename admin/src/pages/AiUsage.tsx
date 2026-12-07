import { Alert, Button, Card, Col, DatePicker, Empty, Progress, Row, Skeleton, Space, Statistic, Table, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import dayjs, { type Dayjs } from 'dayjs'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { SearchInput, Toolbar } from '@/components/Toolbar'
import { useAdminGet } from '@/lib/hooks'
import type { AiUsageItem, AiUsageOut } from '@/lib/types'

function usageRatio(row: AiUsageItem): number {
  if (row.quota > 0) return row.units / row.quota
  return row.units > 0 ? 1 : 0
}

export default function AiUsage() {
  const nav = useNavigate()
  const [month, setMonth] = useState<Dayjs>(() => dayjs())
  const [kw, setKw] = useState('')
  const monthStr = month.format('YYYY-MM')

  const q = useAdminGet<AiUsageOut>('/ai-usage', { month: monthStr })

  const items = useMemo(() => {
    const raw = q.data?.items ?? []
    if (!kw) return raw
    const lower = kw.toLowerCase()
    return raw.filter(
      (r) => r.workspace_name.toLowerCase().includes(lower) || String(r.workspace_id) === kw,
    )
  }, [q.data?.items, kw])

  const activeWorkspaces = useMemo(
    () => (q.data?.items ?? []).filter((r) => r.units > 0).length,
    [q.data?.items],
  )

  const columns: ColumnsType<AiUsageItem> = [
    {
      title: '工作区',
      render: (_, r) => (
        <Space size={6}>
          <Button type="link" size="small" style={{ padding: 0, height: 'auto' }} onClick={() => nav(`/workspaces?open=${r.workspace_id}`)}>
            {r.workspace_name || `工作区 #${r.workspace_id}`}
          </Button>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>#{r.workspace_id}</Typography.Text>
        </Space>
      ),
    },
    {
      title: '已用 AI 额度',
      dataIndex: 'units',
      width: 140,
      align: 'right',
      defaultSortOrder: 'descend',
      sorter: (a, b) => a.units - b.units,
      render: (v: number) => <Typography.Text strong>{(v ?? 0).toLocaleString()}</Typography.Text>,
    },
    {
      title: '套餐月度额度',
      dataIndex: 'quota',
      width: 140,
      align: 'right',
      sorter: (a, b) => a.quota - b.quota,
      render: (v: number) => (v ?? 0).toLocaleString(),
    },
    {
      title: '额度占比',
      key: 'ratio',
      width: 220,
      sorter: (a, b) => usageRatio(a) - usageRatio(b),
      render: (_, r) => {
        const pctRaw = r.quota > 0 ? Math.round((r.units / r.quota) * 100) : (r.units > 0 ? 100 : 0)
        return (
          <Progress
            percent={Math.min(100, pctRaw)}
            size="small"
            status={pctRaw >= 100 ? 'exception' : 'normal'}
            format={() => (r.quota > 0 ? `${pctRaw}%` : '-')}
          />
        )
      },
    },
    {
      title: '输入 Token',
      dataIndex: 'tokens_in',
      width: 150,
      align: 'right',
      sorter: (a, b) => a.tokens_in - b.tokens_in,
      render: (v: number) => (v ?? 0).toLocaleString(),
    },
    {
      title: '输出 Token',
      dataIndex: 'tokens_out',
      width: 150,
      align: 'right',
      sorter: (a, b) => a.tokens_out - b.tokens_out,
      render: (v: number) => (v ?? 0).toLocaleString(),
    },
  ]

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Card>
        <Toolbar>
          <DatePicker
            picker="month"
            allowClear={false}
            value={month}
            disabledDate={(d) => d.isAfter(dayjs(), 'month')}
            onChange={(d) => { if (d) setMonth(d) }}
          />
          <SearchInput value={kw} onChange={setKw} placeholder="筛选工作区名称或 ID" />
        </Toolbar>

        {q.isLoading ? (
          <Skeleton active paragraph={{ rows: 6 }} />
        ) : q.isError || !q.data ? (
          <Alert
            type="error"
            showIcon
            title="加载 AI 用量统计失败"
            description={(q.error as Error)?.message}
            action={<Button onClick={() => void q.refetch()}>重试</Button>}
          />
        ) : (
          <Space orientation="vertical" size={16} style={{ width: '100%' }}>
            <Row gutter={[16, 16]}>
              <Col xs={12} md={6}>
                <Card size="small">
                  <Statistic title={`${monthStr} 总消耗额度`} value={q.data.total?.units ?? 0} suffix="点" />
                </Card>
              </Col>
              <Col xs={12} md={6}>
                <Card size="small">
                  <Statistic title="总输入 Token" value={q.data.total?.tokens_in ?? 0} />
                </Card>
              </Col>
              <Col xs={12} md={6}>
                <Card size="small">
                  <Statistic title="总输出 Token" value={q.data.total?.tokens_out ?? 0} />
                </Card>
              </Col>
              <Col xs={12} md={6}>
                <Card size="small">
                  <Statistic title="产生用量的工作区" value={activeWorkspaces} suffix={`/ ${q.data.items?.length ?? 0}`} />
                </Card>
              </Col>
            </Row>

            <Table
              rowKey="workspace_id"
              columns={columns}
              dataSource={items}
              pagination={{ pageSize: 20, showSizeChanger: true, showTotal: (t) => `共 ${t} 个工作区` }}
              scroll={{ x: 960 }}
              locale={{ emptyText: <Empty description={`${monthStr} 暂无 AI 用量记录`} /> }}
            />
          </Space>
        )}
      </Card>
    </Space>
  )
}
