import { RefreshCw } from 'lucide-react'
import { forwardRef, useCallback, useEffect, useId, useImperativeHandle, useState } from 'react'

import { api } from '@/lib/api'

import { AuthInput, AuthRow } from './AuthLayout'

export interface CaptchaHandle {
  refresh: () => void
}

/**
 * 图形验证码：分组列表里的一行，右边是验证码图，点一下换一张。
 * 放在 `AuthGroup` 里用；出错的句子交给分组统一显示（传 `describedBy` 指过去）。
 */
export const CaptchaField = forwardRef<
  CaptchaHandle,
  { value: string; onChange: (v: string) => void; onId: (id: string) => void; error?: string | null; describedBy?: string }
>(function CaptchaField({ value, onChange, onId, error, describedBy }, ref) {
  const id = useId()
  const [img, setImg] = useState<string | null>(null)
  const load = useCallback(() => {
    setImg(null)
    onChange('')
    api
      .get<{ id: string; image: string }>('/auth/captcha')
      .then((r) => {
        setImg(r.image)
        onId(r.id)
      })
      .catch(() => setImg(''))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    load()
  }, [load])
  useImperativeHandle(ref, () => ({ refresh: load }), [load])

  return (
    <AuthRow
      label="验证码"
      htmlFor={id}
      invalid={!!error}
      trailing={
        <button
          type="button"
          onClick={load}
          aria-label="看不清，换一张验证码"
          title="看不清，换一张"
          className="pressable relative flex h-10 w-[108px] shrink-0 items-center justify-center overflow-hidden rounded-xl bg-white shadow-[inset_0_0_0_1px_rgb(14_26_51/0.12)] cursor-pointer"
        >
          {img ? (
            <img src={img} alt="验证码图片" className="h-full w-full object-contain" />
          ) : img === '' ? (
            <span className="flex items-center gap-1 text-[13px] text-navy-2">
              <RefreshCw className="h-3.5 w-3.5" aria-hidden />
              点这里重试
            </span>
          ) : (
            <span className="h-full w-full bg-ground-2" aria-label="验证码加载中" />
          )}
        </button>
      }
    >
      <AuthInput
        id={id}
        aria-describedby={describedBy}
        invalid={!!error}
        value={value}
        onChange={(e) => onChange(e.target.value.trim())}
        inputMode="text"
        autoComplete="off"
        autoCapitalize="off"
        maxLength={6}
        placeholder="右边的字符"
      />
    </AuthRow>
  )
})
