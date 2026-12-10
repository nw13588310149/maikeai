import { Check } from 'lucide-react'
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { api, ApiError, deviceId } from '@/lib/api'
import { useAuth, useSite } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { signupSource, visitorId } from '@/lib/track'
import type { User } from '@/lib/types'

import { AuthAlert, AuthForm, AuthGroup, AuthInput, AuthRow, AuthTitle } from './AuthLayout'
import { CaptchaField, type CaptchaHandle } from './Captcha'
import { PasswordToggle, safeNext } from './Login'

const INVITE_KEY = 'mk_invite'

function pwStrength(pw: string): string | null {
  if (!pw) return '请设置密码'
  if (pw.length < 8 || pw.length > 64) return '密码长度要在 8 到 64 位之间'
  if (/^\d+$/.test(pw) || /^[a-zA-Z]+$/.test(pw)) return '密码要同时有字母和数字'
  return null
}

export default function Register() {
  const { user, login } = useAuth()
  const { data: site } = useSite()
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))
  const uid = useId()
  const [phone, setPhone] = useState('')
  const [password, setPassword] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [invite, setInvite] = useState(() => {
    const fromUrl = params.get('invite') || params.get('i')
    try {
      return (fromUrl || localStorage.getItem(INVITE_KEY) || '').toUpperCase()
    } catch {
      return fromUrl || ''
    }
  })
  const [inviteOpen, setInviteOpen] = useState(false)
  const [agree, setAgree] = useState(false)
  const [captchaId, setCaptchaId] = useState('')
  const [captchaCode, setCaptchaCode] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState('')
  const [busy, setBusy] = useState(false)
  const captchaRef = useRef<CaptchaHandle>(null)
  const inviteLocked = !!(params.get('invite') || params.get('i'))

  useEffect(() => {
    const code = params.get('invite') || params.get('i')
    if (code) {
      try { localStorage.setItem(INVITE_KEY, code.toUpperCase()) } catch { /* 忽略 */ }
    }
  }, [params])

  if (user) return <Navigate to={next} replace />

  const cfg = site?.register
  if (cfg && !cfg.enabled) {
    return (
      <>
        <AuthTitle title="暂时不能自助注册" />
        <AuthAlert tone="warning">
          现在还没有开放自助注册。想开通的话，到
          <Link to="/help" className="mx-1 font-semibold underline">帮助与客服</Link>
          找我们。
        </AuthAlert>
      </>
    )
  }

  const trialDays = cfg?.trial_days ?? 0
  const giftDays = cfg?.invite_gift_days ?? 0
  // 邀请码：必填、链接里带了、或者之前存过，就直接摆出来；否则收在一个「我有邀请码」后面，表单短一点
  const showInvite = !!cfg?.require_invite || inviteLocked || !!invite || inviteOpen

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    const errs: Record<string, string> = {}
    if (!/^1[3-9]\d{9}$/.test(phone)) errs.phone = '请输入 11 位手机号'
    const pw = pwStrength(password)
    if (pw) errs.password = pw
    if (cfg?.require_invite && !invite.trim()) errs.invite_code = '请填写邀请码'
    if (cfg?.captcha !== false && !captchaCode) errs.captcha_code = '请输入验证码'
    if (!agree) errs.agree = '请先阅读并勾选同意协议'
    setErrors(errs)
    setFormError('')
    if (Object.keys(errs).length) return
    setBusy(true)
    try {
      const r = await api.post<{ token: string; user: User }>('/auth/register', {
        phone,
        password,
        invite_code: invite.trim() || undefined,
        captcha_id: captchaId,
        captcha_code: captchaCode,
        device_id: deviceId(),
        agree,
        source: signupSource(),
        visitor_id: visitorId(),
      })
      try { localStorage.removeItem(INVITE_KEY) } catch { /* 忽略 */ }
      // 注册成功后进入助手页（/），由上面的 Navigate 跳转
      login(r.token, r.user)
    } catch (err) {
      const ae = err as ApiError
      setErrors(ae.fields || {})
      setFormError(ae.message)
      if (ae.code === 'captcha_invalid' || cfg?.captcha !== false) captchaRef.current?.refresh()
    } finally {
      setBusy(false)
    }
  }

  const errId = `${uid}-err`
  const inviteErrId = `${uid}-invite-err`
  return (
    <>
      <AuthTitle title="注册，团队马上开工">
        {trialDays > 0 ? `送 ${trialDays} 天试用。` : ''}聊几句你的生意，团队当场搭好。
      </AuthTitle>
      <AuthForm onSubmit={submit}>
        {formError && <AuthAlert>{formError}</AuthAlert>}
        <AuthGroup
          id={errId}
          errors={[errors.phone, errors.password, errors.captcha_code]}
          note="手机号用来登录和接收异常提醒，不会公开。密码 8 位以上，要有字母和数字。"
        >
          <AuthRow label="手机号" htmlFor={`${uid}-phone`} invalid={!!errors.phone}>
            <AuthInput
              id={`${uid}-phone`}
              aria-describedby={errId}
              invalid={!!errors.phone}
              value={phone}
              onChange={(e) => setPhone(e.target.value.replace(/\D/g, '').slice(0, 11))}
              type="tel"
              inputMode="numeric"
              autoComplete="tel"
              placeholder="11 位手机号"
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
              onBlur={() => password && setErrors((x) => ({ ...x, password: pwStrength(password) || '' }))}
              autoComplete="new-password"
              placeholder="设一个登录密码"
            />
          </AuthRow>
          {cfg?.captcha !== false && (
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

        {showInvite ? (
          <AuthGroup
            id={inviteErrId}
            errors={[errors.invite_code]}
            note={giftDays > 0 ? `填了邀请码，你和邀请你的人各多得 ${giftDays} 天。` : undefined}
          >
            <AuthRow label="邀请码" htmlFor={`${uid}-invite`} invalid={!!errors.invite_code}>
              <AuthInput
                id={`${uid}-invite`}
                aria-describedby={inviteErrId}
                invalid={!!errors.invite_code}
                value={invite}
                readOnly={inviteLocked}
                onChange={(e) => setInvite(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 12))}
                autoCapitalize="characters"
                autoComplete="off"
                autoFocus={inviteOpen}
                placeholder={cfg?.require_invite ? '朋友给你的邀请码' : '选填，没有可以不填'}
              />
            </AuthRow>
          </AuthGroup>
        ) : (
          <button
            type="button"
            onClick={() => setInviteOpen(true)}
            className="hit ml-4 inline-flex min-h-[32px] items-center text-[14px] font-medium text-brand hover:text-brand-deep cursor-pointer"
          >
            我有邀请码
          </button>
        )}

        <div>
          <label className="flex min-h-[44px] cursor-pointer items-start gap-3 px-1 py-2 text-[14px] leading-[22px] text-navy-2">
            <input
              type="checkbox"
              className="peer sr-only"
              checked={agree}
              onChange={(e) => setAgree(e.target.checked)}
              aria-invalid={!!errors.agree || undefined}
              aria-describedby={errors.agree ? `${uid}-agree-err` : undefined}
            />
            <span
              aria-hidden
              className={cn(
                'mt-px flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full transition-colors duration-150',
                'peer-focus-visible:outline peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-brand',
                agree
                  ? 'bg-brand text-white'
                  : cn('bg-white/80 text-transparent', errors.agree ? 'shadow-[inset_0_0_0_1.5px_#d92d20]' : 'shadow-[inset_0_0_0_1.5px_#7b8cab]'),
              )}
            >
              <Check className="h-3.5 w-3.5 stroke-[3]" />
            </span>
            <span>
              我已阅读并同意
              <Link to="/agreement/user" className="mx-0.5 font-medium text-brand hover:text-brand-deep">《用户协议》</Link>
              和
              <Link to="/agreement/privacy" className="ml-0.5 font-medium text-brand hover:text-brand-deep">《隐私政策》</Link>
            </span>
          </label>
          {errors.agree && (
            <p id={`${uid}-agree-err`} role="alert" className="px-1 text-[13px] leading-5 text-danger-deep">{errors.agree}</p>
          )}
        </div>

        <Button type="submit" size="lg" block loading={busy} className="h-[52px] text-[16px]">
          注册并进入工作台
        </Button>
      </AuthForm>
    </>
  )
}
