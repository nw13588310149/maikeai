/**
 * 账号设置（卡片「更多」里）：名字、挂在哪台电脑上、两次操作之间至少隔多久。
 * 每天做多少、回复怎么发已经挪到「授权设置」里按动作管，这里不再重复。接口沿用 PUT /accounts/{id}。
 */
import { useEffect, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Field, Input, NativeSelect } from '@/components/ui/form'
import { Sheet } from '@/components/ui/overlay'
import { api } from '@/lib/api'
import { formatGapSeconds } from '@/lib/format'
import type { Account, PlatformInfo } from '@/lib/types'

import { accountName, useAccountAction } from './shared'

export function AccountSettingsSheet({
  account,
  platforms,
  runners,
  onClose,
}: {
  /** 打开那一刻的账号，表单以它为准；为空时关着 */
  account: Account | null
  platforms: PlatformInfo[]
  runners: { id: number; name: string; online: boolean }[]
  onClose: () => void
}) {
  const [label, setLabel] = useState('')
  const [runnerId, setRunnerId] = useState('')
  const [minGap, setMinGap] = useState(180)

  const pInfo = platforms.find((p) => p.code === account?.platform)
  const floor = pInfo?.max.min_gap_s ?? 60
  const dflt = pInfo?.defaults.min_gap_s ?? 180

  useEffect(() => {
    if (!account) return
    setLabel(account.label || '')
    setRunnerId(account.runner_id ? String(account.runner_id) : '')
    setMinGap(account.limits.min_gap_s)
  }, [account])

  const gapErr = !Number.isFinite(minGap) || minGap < floor || minGap > 3600 ? `只能填 ${floor} 到 3600 秒（默认 ${dflt} 秒）` : null
  const moved = !!account && !!runnerId && String(account.runner_id ?? '') !== runnerId

  const saveMut = useAccountAction<Account, { id: number; payload: Record<string, unknown> }>(({ id, payload }) => api.put<Account>(`/accounts/${id}`, payload), '账号设置保存好了')

  const save = async () => {
    if (!account || gapErr) return
    try {
      await saveMut.mutateAsync({
        id: account.id,
        payload: { label: label.trim() || null, runner_id: runnerId ? Number(runnerId) : undefined, limits: { min_gap_s: minGap } },
      })
      onClose()
    } catch {
      /* 错误已经提示过 */
    }
  }

  return (
    <Sheet
      open={account !== null}
      onOpenChange={(open) => {
        if (!open && !saveMut.isPending) onClose()
      }}
      title={account ? `「${accountName(account)}」的账号设置` : '账号设置'}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" disabled={saveMut.isPending} onClick={onClose}>
            取消
          </Button>
          <Button loading={saveMut.isPending} disabled={!!gapErr} onClick={() => void save()}>
            保存
          </Button>
        </div>
      }
    >
      <div className="space-y-5">
        <Field label="名字" hint="只在脉客星球里显示，方便你认出这个账号。">
          {(id, d) => <Input id={id} aria-describedby={d} value={label} maxLength={60} onChange={(e) => setLabel(e.target.value)} placeholder="例如：门店主号" />}
        </Field>

        {runners.length > 0 && (
          <Field
            label="在哪台电脑上登录"
            hint={moved ? '换了电脑：登录状态只存在原来那台上，保存后要在新电脑上重新扫码。' : '登录状态只存在这台电脑上，AI 用这个账号做的事也都在这台电脑上完成。'}
          >
            {(id) => (
              <NativeSelect id={id} value={runnerId} onChange={setRunnerId} options={runners.map((r) => ({ value: String(r.id), label: `${r.name}（${r.online ? '在线' : '离线'}）` }))} />
            )}
          </Field>
        )}

        <Field label="两次操作之间至少隔几秒" hint={`默认 ${dflt} 秒（${formatGapSeconds(dflt)}），最少 ${floor} 秒。实际间隔在这个基础上随机拉长。`} error={gapErr}>
          {(id, d) => (
            <Input
              id={id}
              aria-describedby={d}
              type="number"
              inputMode="numeric"
              min={floor}
              max={3600}
              invalid={!!gapErr}
              value={Number.isFinite(minGap) ? minGap : ''}
              onChange={(e) => setMinGap(e.target.value === '' ? NaN : Number(e.target.value))}
              className="num"
            />
          )}
        </Field>
      </div>
    </Sheet>
  )
}
