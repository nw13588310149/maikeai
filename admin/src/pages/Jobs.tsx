import { CopyOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Descriptions, Drawer, Empty, Input, Select, Skeleton, Space, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useState } from 'react'

import { Toolbar } from '@/components/Toolbar'
import { copyText } from '@/lib/feedback'
import { dateTime } from '@/lib/format'
import { useAdminGet, useAdminTable } from '@/lib/hooks'
import { errorCodeText, JOB_KIND_TEXT, JOB_REF_TYPE_TEXT, JOB_STATUS, jobKindText, jobStatusMeta, PLATFORM_NAME, type AdminJob } from '@/lib/types'

export default function Jobs() {
  const [status, setStatus] = useState('')
  const [kind, setKind] = useState('')
  const [runnerId, setRunnerId] = useState('')
  const [accountId, setAccountId] = useState('')
  const [openJob, setOpenJob] = useState<AdminJob | null>(null)

  const t = useAdminTable<AdminJob>('/jobs', {
    status: status || undefined,
    kind: kind || undefined,
    runner_id: /^\d+$/.test(runnerId) ? Number(runnerId) : undefined,
    account_id: /^\d+$/.test(accountId) ? Number(accountId) : undefined,
  })

  const columns: ColumnsType<AdminJob> = [
    { title: 'ID', dataIndex: 'id', width: 80 },
    { title: '任务种类', width: 150, render: (_, j) => (
      <Space size={4} wrap>
        <Typography.Text strong>{jobKindText(j.kind)}</Typography.Text>
        {j.platform && <Tag>{PLATFORM_NAME[j.platform] ?? '其他平台'}</Tag>}
      </Space>
    ) },
    { title: '状态', width: 110, render: (_, j) => {
      const st = jobStatusMeta(j.status)
      return <Tag color={st.color}>{st.text}</Tag>
    } },
    { title: '账号', width: 150, render: (_, j) => {
      if (j.account_id == null) return '-'
      return j.account_nickname ? `${j.account_nickname} (#${j.account_id})` : `#${j.account_id}`
    } },
    { title: '执行端', width: 150, render: (_, j) => {
      if (j.runner_id == null) return '-'
      return j.runner_name ? `${j.runner_name} (#${j.runner_id})` : `#${j.runner_id}`
    } },
    { title: '尝试次数', width: 95, align: 'right', render: (_, j) => `${j.attempts ?? 0} / ${j.max_attempts ?? 1}` },
    { title: '错误原因', ellipsis: true, render: (_, j) => {
      if (!j.error_code && !j.error) return '-'
      const codeText = errorCodeText(j.error_code)
      const full = [codeText, j.error].filter(Boolean).join('：')
      return <Typography.Text type="danger" ellipsis={{ tooltip: full }}>{full}</Typography.Text>
    } },
    { title: '创建 / 完成时间', width: 190, render: (_, j) => (
      <Space orientation="vertical" size={0} style={{ fontSize: 12 }}>
        <span>建：{dateTime(j.created_at, true)}</span>
        <Typography.Text type="secondary">完：{dateTime(j.finished_at, true)}</Typography.Text>
      </Space>
    ) },
    { title: '', width: 90, fixed: 'right', render: (_, j) => (
      <Button type="link" size="small" onClick={() => setOpenJob(j)}>查看详情</Button>
    ) },
  ]

  return (
    <Card>
      <Toolbar>
        <Select
          style={{ width: 145 }}
          value={status}
          onChange={setStatus}
          options={[
            { value: '', label: '全部状态' },
            ...Object.entries(JOB_STATUS).map(([value, meta]) => ({ value, label: meta.text })),
          ]}
        />
        <Select
          style={{ width: 155 }}
          value={kind}
          onChange={setKind}
          options={[
            { value: '', label: '全部任务种类' },
            ...Object.entries(JOB_KIND_TEXT).map(([value, label]) => ({ value, label })),
          ]}
        />
        <Input
          allowClear
          value={runnerId}
          onChange={(e) => setRunnerId(e.target.value.trim())}
          placeholder="执行端 ID"
          style={{ width: 130 }}
        />
        <Input
          allowClear
          value={accountId}
          onChange={(e) => setAccountId(e.target.value.trim())}
          placeholder="平台账号 ID"
          style={{ width: 130 }}
        />
      </Toolbar>

      <Table
        rowKey="id"
        columns={columns}
        dataSource={t.rows}
        loading={t.loading}
        pagination={t.pagination}
        scroll={{ x: 1160 }}
        onRow={(j) => ({ onDoubleClick: () => setOpenJob(j) })}
        locale={{ emptyText: <Empty description="没有符合条件的队列任务" /> }}
      />

      {openJob && <JobDetailDrawer job={openJob} onClose={() => setOpenJob(null)} />}
    </Card>
  )
}

function JobDetailDrawer({ job, onClose }: { job: AdminJob; onClose: () => void }) {
  const needDetailFetch = job.payload === undefined && job.result === undefined
  const detailQuery = useAdminGet<AdminJob>(`/jobs/${job.id}`, undefined, needDetailFetch)
  const j = detailQuery.data ?? job

  const payloadJson = JSON.stringify(j.payload ?? null, null, 2)
  const resultJson = JSON.stringify(j.result ?? null, null, 2)
  const st = jobStatusMeta(j.status)
  const refLabel = j.ref_type
    ? `${JOB_REF_TYPE_TEXT[j.ref_type] ?? '关联记录'}${j.ref_id != null ? ` #${j.ref_id}` : ''}`
    : '-'

  return (
    <Drawer open onClose={onClose} size={680} title={`任务详情 · #${j.id}`}>
      <Space orientation="vertical" size={16} style={{ width: '100%' }}>
        <Descriptions column={{ xs: 1, sm: 2 }} size="small" bordered>
          <Descriptions.Item label="任务种类">{jobKindText(j.kind)}</Descriptions.Item>
          <Descriptions.Item label="状态"><Tag color={st.color}>{st.text}</Tag></Descriptions.Item>
          <Descriptions.Item label="平台">{j.platform ? (PLATFORM_NAME[j.platform] ?? '其他平台') : '-'}</Descriptions.Item>
          <Descriptions.Item label="工作区">{j.workspace_id ? (j.workspace_name || `#${j.workspace_id}`) : '-'}</Descriptions.Item>
          <Descriptions.Item label="平台账号">{j.account_id ? (j.account_nickname ? `${j.account_nickname} (#${j.account_id})` : `#${j.account_id}`) : '-'}</Descriptions.Item>
          <Descriptions.Item label="执行端">{j.runner_id ? (j.runner_name ? `${j.runner_name} (#${j.runner_id})` : `#${j.runner_id}`) : '-'}</Descriptions.Item>
          <Descriptions.Item label="尝试次数">{j.attempts ?? 0} / {j.max_attempts ?? 1}</Descriptions.Item>
          <Descriptions.Item label="关联对象">{refLabel}</Descriptions.Item>
          <Descriptions.Item label="创建时间">{dateTime(j.created_at, true)}</Descriptions.Item>
          <Descriptions.Item label="完成时间">{dateTime(j.finished_at, true)}</Descriptions.Item>
          {(j.error_code || j.error) && (
            <Descriptions.Item label="错误原因" span={2}>
              <Typography.Text type="danger">
                {[errorCodeText(j.error_code), j.error].filter(Boolean).join('：')}
              </Typography.Text>
            </Descriptions.Item>
          )}
        </Descriptions>

        {needDetailFetch && detailQuery.isLoading ? (
          <Skeleton active />
        ) : needDetailFetch && detailQuery.isError ? (
          <Alert type="warning" showIcon title="未能获取完整任务载荷" description={(detailQuery.error as Error)?.message} />
        ) : (
          <>
            <Card
              size="small"
              title="入参载荷（payload）"
              extra={<Button size="small" icon={<CopyOutlined />} onClick={() => copyText(payloadJson, '已复制 payload')}>复制</Button>}
            >
              <pre style={{ margin: 0, maxHeight: 300, overflow: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-all', fontSize: 12 }}>
                {payloadJson}
              </pre>
            </Card>

            <Card
              size="small"
              title="执行结果（result）"
              extra={<Button size="small" icon={<CopyOutlined />} onClick={() => copyText(resultJson, '已复制 result')}>复制</Button>}
            >
              <pre style={{ margin: 0, maxHeight: 300, overflow: 'auto', whiteSpace: 'pre-wrap', wordBreak: 'break-all', fontSize: 12 }}>
                {resultJson}
              </pre>
            </Card>
          </>
        )}
      </Space>
    </Drawer>
  )
}
