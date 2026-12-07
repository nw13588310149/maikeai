import { Eye, EyeOff } from 'lucide-react'
import { useId, useRef, useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { api, ApiError, deviceId } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { User } from '@/lib/types'

import { AuthAlert, AuthForm, AuthGroup, AuthInput, AuthRow, AuthTitle } from './AuthLayout'
import { CaptchaField, type CaptchaHandle } from './Captcha'

export function safeNext(next: string | null) {
  return next && next.startsWith('/') && !next.startsWith('//') ? next : '/'
}

/** 演示模式下的测试账号（见 demo/handlers/account.ts）：用它登录是一个数据齐全的工作台。 */
const DEMO = import.meta.env.VITE_DEMO === '1'
const DEMO_ACCOUNT = '13800000000'
const DEMO_PASSWORD = 'maike2026'

/** 显示 / 隐藏密码的小按钮，登录和注册共用。 */
export function PasswordToggle({ show, onToggle }: { show: boolean; onToggle: () => void }) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-label={show ? '隐藏密码' : '显示密码'}
      className="hit flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-navy-3 hover:text-navy cursor-pointer"
    >
      {show ? <EyeOff className="h-[18px] w-[18px]" /> : <Eye className="h-[18px] w-[18px]" />}
    </button>
  )
}

export default function Login() {
  const { user, login } = useAuth()
  const [params] = useSearchParams()
  const nav = useNavigate()
  const next = safeNext(params.get('next'))
  const uid = useId()
  const [account, setAccount] = useState('')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [needCaptcha, setNeedCaptcha] = useState(false)
  const [captchaId, setCaptchaId] = useState('')
  const [captchaCode, setCaptchaCode] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState('')
  const [busy, setBusy] = useState(false)
  const captchaRef = useRef<CaptchaHandle>(null)

  if (user) return <Navigate to={next} replace />

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const errs: Record<string, string> = {}
    if (!account.trim()) errs.account = '请输入手机号或用户名'
    if (!password) errs.password = '请输入密码'
    if (needCaptcha && !captchaCode) errs.captcha_code = '请输入验证码'
    setErrors(errs)
    setFormError('')
    if (Object.keys(errs).length) return
    setBusy(true)
    try {
      const r = await api.post<{ token: string; user: User }>('/auth/login', {
        account: account.trim(),
        password,
        captcha_id: needCaptcha ? captchaId : undefined,
        captcha_code: needCaptcha ? captchaCode : undefined,
        device_id: deviceId(),
      })
      login(r.token, r.user)
      nav(next, { replace: true })
    } catch (err) {
      const ae = err as ApiError
      if (ae.code === 'captcha_required') {
        if (needCaptcha) captchaRef.current?.refresh()
        setNeedCaptcha(true)
      }
      setErrors(ae.fields || {})
      setFormError(ae.code === 'captcha_required' && !ae.fields ? `${ae.message}，请输入图形验证码` : ae.message)
    } finally {
      setBusy(false)
    }
  }

  const errId = `${uid}-err`
  return (
    <>
      <AuthTitle title="欢迎回来">团队今天做了什么、有什么等你拍板，登录就能看到。</AuthTitle>
      <AuthForm onSubmit={submit}>
        {formError && <AuthAlert>{formError}</AuthAlert>}
        <AuthGroup id={errId} errors={[errors.account, errors.password, errors.captcha_code]}>
          <AuthRow label="账号" htmlFor={`${uid}-account`} invalid={!!errors.account}>
            <AuthInput
              id={`${uid}-account`}
              aria-describedby={errId}
              invalid={!!errors.account}
              value={account}
              onChange={(e) => setAccount(e.target.value)}
              autoComplete="username"
              autoCapitalize="off"
              placeholder="手机号或用户名"
            />
          </AuthRow>
          <AuthRow
            label="密码"
            htmlFor={`${uid}-password`}
            invalid={!!errors.password}
            trailing={<PasswordToggle show={showPw} onToggle={() => setShowPw((v) => !v)} />}
          >
            <AuthInput
              id={`${uid}-password`}
              aria-describedby={errId}
              invalid={!!errors.password}
              type={showPw ? 'text' : 'password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              placeholder="登录密码"
            />
          </AuthRow>
          {needCaptcha && (
            <CaptchaField
              ref={captchaRef}
              value={captchaCode}
              onChange={setCaptchaCode}
              onId={setCaptchaId}
              error={errors.captcha_code}
              describedBy={errId}
            />
          )}
        </AuthGroup>
        <Button type="submit" size="lg" block loading={busy} className="h-[52px] text-[16px]">
          登录
        </Button>
      </AuthForm>

      <div className="mt-4 text-center">
        <Link to="/help" className="hit inline-flex min-h-[40px] items-center text-[14px] font-medium text-brand hover:text-brand-deep">
          忘记密码？联系客服
        </Link>
      </div>

      {DEMO && (
        <div className="mt-3 flex items-center gap-3 rounded-2xl bg-white/70 py-2.5 pl-4 pr-2.5 shadow-[inset_0_0_0_1px_rgb(14_26_51/0.08)]">
          <p className="min-w-0 flex-1 text-[13px] leading-5 text-navy-2">
            <span className="whitespace-nowrap">演示测试账号</span>{' '}
            <span className="whitespace-nowrap font-semibold tabular-nums text-navy">{DEMO_ACCOUNT}</span>
            <span className="block text-navy-3">密码不校验，填什么都行</span>
          </p>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              setAccount(DEMO_ACCOUNT)
              setPassword(DEMO_PASSWORD)
              setErrors({})
              setFormError('')
            }}
          >
            一键填入
          </Button>
        </div>
      )}
    </>
  )
}
