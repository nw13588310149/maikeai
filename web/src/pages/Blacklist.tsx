import { Ban, Plus, Trash2 } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { PageHeader } from '@/components/shell/AppShell'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { Pill } from '@/components/ui/data'
import { CardSkeleton, Empty, ErrorState } from '@/components/ui/feedback'
import { Field, Input, NativeSelect } from '@/components/ui/form'
import { Sheet } from '@/components/ui/overlay'
import { api } from '@/lib/api'
import { dateTime } from '@/lib/format'
import { platformName } from '@/lib/labels'
import { keys, useBlacklist, useMutateAction } from '@/lib/queries'

export default function Blacklist() {
  const listQ = useBlacklist()
  const items = listQ.data ?? []

  const [addOpen, setAddOpen] = useState(false)
  const [kind, setKind] = useState<'keyword' | 'user'>('keyword')
  const [platform, setPlatform] = useState('')
  const [keyword, setKeyword] = useState('')
  const [uid, setUid] = useState('')
  const [note, setNote] = useState('')
  const [err, setErr] = useState('')

  const addMut = useMutateAction(
    (payload: Record<string, unknown>) => api.post('/blacklist', payload),
    { invalidate: [keys.blacklist], success: '已添加到黑名单' },
  )

  const delMut = useMutateAction(
    (id: number) => api.del(`/blacklist/${id}`),
    { invalidate: [keys.blacklist], success: '已移出黑名单' },
  )

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setErr('')
    if (kind === 'keyword' && !keyword.trim()) {
      setErr('请填写需要跳过的关键词')
      return
    }
    if (kind === 'user' && !uid.trim()) {
      setErr('请填写需要屏蔽的平台用户 ID')
      return
    }
    await addMut.mutateAsync({
      platform: platform || null,
      keyword: kind === 'keyword' ? keyword.trim() : null,
      platform_uid: kind === 'user' ? uid.trim() : null,
      note: note.trim() || null,
    })
    setKeyword('')
    setUid('')
    setNote('')
    setAddOpen(false)
  }

  return (
    <div>
      <PageHeader
        back="/leads"
        title="黑名单"
        subtitle="名单上的人和词，找客户时直接跳过，不会出现在客户列表里，也不花 AI 额度。"
        actions={
          <Button variant="primary" size="md" icon={<Plus className="h-4 w-4" />} onClick={() => setAddOpen(true)}>
            添加黑名单
          </Button>
        }
      />

      {listQ.isLoading ? (
        <CardSkeleton rows={4} />
      ) : listQ.isError ? (
        <ErrorState error={listQ.error} onRetry={() => listQ.refetch()} />
      ) : items.length === 0 ? (
        <Empty
          icon={<Ban className="h-6 w-6" />}
          title="黑名单还是空的"
          desc="把同行的广告词、竞争对手的账号、明显不会买的关键词加进来，找到的客户会更准，也省 AI 额度。"
          action={
            <Button variant="outline" size="sm" icon={<Plus className="h-3.5 w-3.5" />} onClick={() => setAddOpen(true)}>
              添加一条规则
            </Button>
          }
        />
      ) : (
        <div className="card overflow-hidden">
          <div className="hidden overflow-x-auto sm:block">
            <table className="mk-table">
              <thead>
                <tr>
                  <th>类型</th>
                  <th>匹配规则</th>
                  <th>生效平台</th>
                  <th>备注</th>
                  <th>添加时间</th>
                  <th className="text-right">操作</th>
                </tr>
              </thead>
              <tbody>
                {items.map((it) => (
                  <tr key={it.id}>
                    <td>
                      <Pill tone={it.keyword ? 'neutral' : 'warning'}>
                        {it.keyword ? '关键词屏蔽' : '平台用户'}
                      </Pill>
                    </td>
                    <td className="font-medium text-navy">
                      {it.keyword ? it.keyword : <span className="font-mono text-[13px]">{it.platform_uid}</span>}
                    </td>
                    <td className="text-navy-2">{platformName(it.platform)}</td>
                    <td className="text-navy-2">{it.note || '—'}</td>
                    <td className="text-navy-3 num">{dateTime(it.created_at)}</td>
                    <td className="text-right">
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<Trash2 className="h-3.5 w-3.5 text-danger" />}
                        loading={delMut.isPending && delMut.variables === it.id}
                        onClick={() => delMut.mutate(it.id)}
                      >
                        <span className="text-danger">移除</span>
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <ul className="divide-y divide-mist sm:hidden">
            {items.map((it) => (
              <li key={it.id} className="flex items-start justify-between gap-3 p-4">
                <div className="min-w-0 space-y-1">
                  <div className="flex items-center gap-2">
                    <Pill tone={it.keyword ? 'neutral' : 'warning'}>{it.keyword ? '关键词' : '用户'}</Pill>
                    <span className="truncate font-medium text-navy">{it.keyword || it.platform_uid}</span>
                  </div>
                  <div className="text-[12px] text-navy-2">
                    {platformName(it.platform)}
                    {it.note ? ` · ${it.note}` : ''}
                  </div>
                </div>
                <Button size="sm" variant="ghost" onClick={() => delMut.mutate(it.id)}>
                  <span className="text-danger">移除</span>
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <Sheet
        open={addOpen}
        onOpenChange={setAddOpen}
        title="添加黑名单规则"
        footer={
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setAddOpen(false)}>取消</Button>
            <Button variant="primary" loading={addMut.isPending} onClick={(e) => void submit(e as unknown as FormEvent)}>
              确认添加
            </Button>
          </div>
        }
      >
        <form onSubmit={submit} className="space-y-4">
          <Field label="屏蔽方式">
            {() => (
              <Segmented
                value={kind}
                onChange={(v) => {
                  setKind(v)
                  setErr('')
                }}
                options={[
                  { value: 'keyword', label: '按关键词（昵称或内容）' },
                  { value: 'user', label: '按平台用户 ID' },
                ]}
              />
            )}
          </Field>

          <Field label="生效平台">
            {(fid) => (
              <NativeSelect
                id={fid}
                value={platform}
                onChange={setPlatform}
                options={[
                  { value: '', label: '全部平台' },
                  { value: 'xhs', label: '小红书' },
                  { value: 'douyin', label: '抖音' },
                ]}
              />
            )}
          </Field>

          {kind === 'keyword' ? (
            <Field label="过滤关键词" required error={err} hint="用户昵称或评论内容包含这个词时直接跳过">
              {(fid) => (
                <Input
                  id={fid}
                  maxLength={60}
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="例如：厂家批发、同行引流"
                />
              )}
            </Field>
          ) : (
            <Field label="平台用户 ID" required error={err} hint="也可以在客户列表里直接点「拉黑」，会自动填好">
              {(fid) => (
                <Input
                  id={fid}
                  maxLength={80}
                  value={uid}
                  onChange={(e) => setUid(e.target.value)}
                  placeholder="输入目标用户在平台的唯一标识"
                />
              )}
            </Field>
          )}

          <Field label="备注（选填）">
            {(fid) => (
              <Input
                id={fid}
                maxLength={200}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="例如：同行小号、广告词"
              />
            )}
          </Field>
        </form>
      </Sheet>
    </div>
  )
}
