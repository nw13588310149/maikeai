import { LockOutlined, ReloadOutlined, SafetyOutlined, UserOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Form, Input, Space, Typography, theme } from 'antd'
import { useCallback, useEffect, useState } from 'react'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'

import { api, ApiError, deviceId, setToken } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { Me } from '@/lib/types'

interface Values { account: string; password: string; captcha_code?: string }

function safeNext(next: string | null) {
  return next && next.startsWith('/') && !next.startsWith('//') && !next.startsWith('/login') ? next : '/'
}

export default function Login() {
  const { user, login } = useAuth()
  const [params] = useSearchParams()
  const nav = useNavigate()
  const { token } = theme.useToken()
  const [form] = Form.useForm<Values>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [captcha, setCaptcha] = useState<{ id: string; image: string } | null>(null)
  const [needCaptcha, setNeedCaptcha] = useState(false)
  const site = useQuery({
    queryKey: ['site'],
    queryFn: () => api.get<{ brand: { name: string; logo_text?: string } }>('/site'),
    staleTime: 300_000,
  })

  const loadCaptcha = useCallback(() => {
    setCaptcha(null)
    form.setFieldValue('captcha_code', '')
    api.get<{ id: string; image: string }>('/auth/captcha').then(setCaptcha).catch(() => setCaptcha({ id: '', image: '' }))
  }, [form])
  useEffect(() => { if (needCaptcha) loadCaptcha() }, [needCaptcha, loadCaptcha])

  if (user && user.role !== 'user') return <Navigate to={safeNext(params.get('next'))} replace />

  const submit = async (v: Values) => {
    setBusy(true)
    setError('')
    try {
      const r = await api.post<{ token: string; user: Me }>('/auth/login', {
        account: v.account.trim(), password: v.password, device_id: deviceId(),
        captcha_id: needCaptcha ? captcha?.id : undefined, captcha_code: needCaptcha ? v.captcha_code : undefined,
      })
      if (r.user.role === 'user') {
        setToken(r.token)
        await api.post('/auth/logout').catch(() => undefined)
        setToken(null)
        setError('这个账号没有后台权限，请使用管理员或客服账号')
        return
      }
      login(r.token, r.user)
      nav(safeNext(params.get('next')), { replace: true })
    } catch (e) {
      const ae = e as ApiError
      if (ae.code === 'captcha_required') {
        if (needCaptcha) loadCaptcha()
        setNeedCaptcha(true)
      }
      setError(ae.code === 'captcha_required' && !ae.fields ? `${ae.message}，请输入图形验证码` : ae.message)
    } finally {
      setBusy(false)
    }
  }

  const brandName = site.data?.brand?.name || '脉客星球'
  const logoText = (site.data?.brand?.logo_text || brandName || '脉').slice(0, 2)
  useEffect(() => {
    document.title = `${brandName} · 管理后台`
  }, [brandName])

  return (
    <div style={{
      minHeight: '100vh', display: 'grid', placeItems: 'center', padding: 16,
      background: `radial-gradient(1200px 600px at 10% -10%, ${token.colorPrimaryBg}, transparent), ${token.colorBgLayout}`,
    }}>
      <Card style={{ width: '100%', maxWidth: 400, boxShadow: token.boxShadowTertiary }} styles={{ body: { padding: 32 } }}>
        <Space orientation="vertical" size={4} style={{ marginBottom: 24 }}>
          <span style={{ minWidth: 44, height: 44, paddingInline: 8, borderRadius: 12, background: token.colorPrimary, color: '#fff', display: 'grid', placeItems: 'center', fontWeight: 700, fontSize: 18 }}>{logoText}</span>
          <Typography.Title level={3} style={{ margin: '12px 0 0' }}>管理后台</Typography.Title>
          <Typography.Text type="secondary">{brandName} · 仅限管理员和客服</Typography.Text>
        </Space>
        {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 16 }} />}
        <Form form={form} layout="vertical" requiredMark={false} onFinish={submit} size="large" autoComplete="on">
          <Form.Item name="account" rules={[{ required: true, whitespace: true, message: '请输入手机号或用户名' }]}>
            <Input prefix={<UserOutlined />} placeholder="手机号 / 用户名" autoComplete="username" />
          </Form.Item>
          <Form.Item name="password" rules={[{ required: true, message: '请输入密码' }]}>
            <Input.Password prefix={<LockOutlined />} placeholder="密码" autoComplete="current-password" />
          </Form.Item>
          {needCaptcha && (
            <Form.Item>
              <Space.Compact style={{ width: '100%' }}>
                <Form.Item name="captcha_code" noStyle rules={[{ required: true, message: '请输入验证码' }]}>
                  <Input prefix={<SafetyOutlined />} placeholder="图形验证码" maxLength={6} autoComplete="off" />
                </Form.Item>
                <Button onClick={loadCaptcha} style={{ width: 128, padding: 0, overflow: 'hidden', background: '#fff' }} aria-label="换一张验证码">
                  {captcha?.image ? <img src={captcha.image} alt="验证码" style={{ height: '100%', width: '100%', objectFit: 'contain' }} /> : <ReloadOutlined />}
                </Button>
              </Space.Compact>
            </Form.Item>
          )}
          <Button type="primary" htmlType="submit" block loading={busy}>登录</Button>
        </Form>
        <Typography.Paragraph type="secondary" style={{ marginTop: 20, marginBottom: 0, fontSize: 12 }}>
          后台与商家控制台账号体系相同、登录状态分开。忘记密码请让其他管理员在“用户”里重置。
        </Typography.Paragraph>
      </Card>
    </div>
  )
}
