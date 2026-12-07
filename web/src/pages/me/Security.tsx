import { useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'

import { PageHeader } from '@/components/shell/AppShell'
import { Button } from '@/components/ui/button'
import { Notice, toast } from '@/components/ui/feedback'
import { Field, Input, PasswordInput } from '@/components/ui/form'
import { api, ApiError } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { User } from '@/lib/types'

export default function Security() {
  const { user } = useAuth()
  const qc = useQueryClient()
  const [nickname, setNickname] = useState(user?.nickname || '')
  const [savingNick, setSavingNick] = useState(false)
  const [oldPw, setOldPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const [newPw2, setNewPw2] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [formError, setFormError] = useState('')

  const saveNick = async (e: FormEvent) => {
    e.preventDefault()
    if (!nickname.trim()) return
    setSavingNick(true)
    try {
      qc.setQueryData(['me'], await api.patch<User>('/me', { nickname: nickname.trim() }))
      toast.success('昵称已保存')
    } catch (err) {
      toast.error((err as Error).message)
    } finally {
      setSavingNick(false)
    }
  }

  const changePw = async (e: FormEvent) => {
    e.preventDefault()
    const errs: Record<string, string> = {}
    if (!oldPw) errs.old_password = '请输入原密码'
    if (newPw.length < 8) errs.new_password = '新密码至少 8 位'
    else if (/^\d+$/.test(newPw) || /^[a-zA-Z]+$/.test(newPw)) errs.new_password = '不能是纯数字或纯字母'
    if (newPw !== newPw2) errs.new_password2 = '两次输入的新密码不一致'
    setErrors(errs)
    setFormError('')
    if (Object.keys(errs).length) return
    setBusy(true)
    try {
      await api.post('/me/password', { old_password: oldPw, new_password: newPw })
      setOldPw('')
      setNewPw('')
      setNewPw2('')
      toast.success('密码已修改，其他设备已自动下线')
    } catch (err) {
      const ae = err as ApiError
      setErrors(ae.fields ? { ...ae.fields, ...(ae.fields.password ? { new_password: ae.fields.password } : {}) } : {})
      setFormError(ae.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="max-w-[960px]">
      <PageHeader title="账号安全" subtitle="更新个人显示昵称或修改工作台登录密码" />

      {/* 昵称设置 */}
      <section className="grid gap-6 py-2 lg:grid-cols-[300px_1fr] lg:gap-10">
        <div className="pt-1">
          <h2 className="text-[16px] font-medium text-navy">账号昵称</h2>
          <p className="mt-1.5 text-[13px] leading-5 text-navy-2">
            显示在工作台左下角与推广邀请记录中。登录手机号：{user?.phone || user?.username || '—'}。
          </p>
        </div>
        <form onSubmit={saveNick} className="rounded-2xl bg-ground p-5">
          <Field label="显示昵称">
            {(id) => (
              <div className="flex flex-wrap gap-2.5 sm:flex-nowrap">
                <Input
                  id={id}
                  value={nickname}
                  maxLength={30}
                  onChange={(e) => setNickname(e.target.value)}
                  className="flex-1"
                  placeholder="输入你的称呼"
                />
                <Button type="submit" variant="outline" size="md" loading={savingNick} disabled={!nickname.trim() || nickname === user?.nickname}>
                  保存昵称
                </Button>
              </div>
            )}
          </Field>
        </form>
      </section>

      <hr className="my-7 border-mist" />

      {/* 修改登录密码 */}
      <section className="grid gap-6 py-2 lg:grid-cols-[300px_1fr] lg:gap-10">
        <div className="pt-1">
          <h2 className="text-[16px] font-medium text-navy">修改登录密码</h2>
          <p className="mt-1.5 text-[13px] leading-5 text-navy-2">
            修改密码后，其他已登录的浏览器和手机端会自动下线。本地执行端与已启动的获客任务不受影响。
          </p>
        </div>
        <form onSubmit={changePw} noValidate className="rounded-2xl bg-ground p-5 space-y-4">
          {formError && <Notice kind="error">{formError}</Notice>}
          <Field label="原密码" required error={errors.old_password}>
            {(id, d) => (
              <PasswordInput
                id={id}
                aria-describedby={d}
                invalid={!!errors.old_password}
                value={oldPw}
                onChange={(e) => setOldPw(e.target.value)}
                autoComplete="current-password"
              />
            )}
          </Field>
          <Field label="新密码" required error={errors.new_password} hint="8–64 位，不能是纯数字或纯字母">
            {(id, d) => (
              <PasswordInput
                id={id}
                aria-describedby={d}
                invalid={!!errors.new_password}
                value={newPw}
                onChange={(e) => setNewPw(e.target.value)}
                autoComplete="new-password"
              />
            )}
          </Field>
          <Field label="确认新密码" required error={errors.new_password2}>
            {(id, d) => (
              <PasswordInput
                id={id}
                aria-describedby={d}
                invalid={!!errors.new_password2}
                value={newPw2}
                onChange={(e) => setNewPw2(e.target.value)}
                autoComplete="new-password"
              />
            )}
          </Field>
          <div className="flex justify-end border-t border-mist pt-4">
            <Button type="submit" variant="primary" size="md" loading={busy}>
              保存新密码
            </Button>
          </div>
        </form>
      </section>
    </div>
  )
}
