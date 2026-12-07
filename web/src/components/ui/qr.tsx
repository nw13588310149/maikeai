import QRCode from 'qrcode'
import { useEffect, useState } from 'react'

import { cn } from '@/lib/cn'

/**
 * 二维码：放在白底、16 圆角、细描边的框里。`size` 是整个框的边长。
 * 生成之前是同样大小的骨架块，页面不会跳；生成不出来时在框里说一声。
 * 码本身保持纯黑配纯白，保证各家扫码都认。
 */
export function QR({ value, size = 200, className, label = '二维码' }: { value: string; size?: number; className?: string; label?: string }) {
  const [src, setSrc] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let alive = true
    setFailed(false)
    QRCode.toDataURL(value, { margin: 1, width: size * 2, errorCorrectionLevel: 'M' })
      .then((u) => { if (alive) setSrc(u) })
      .catch(() => {
        if (!alive) return
        setSrc(null)
        setFailed(true)
      })
    return () => { alive = false }
  }, [value, size])
  const box = { width: size, height: size }
  if (failed) {
    return (
      <div
        role="img"
        aria-label={`${label}没有生成出来`}
        style={box}
        className={cn('flex items-center justify-center rounded-2xl border border-mist bg-white p-4 text-center text-[13px] leading-5 text-navy-3', className)}
      >
        二维码没生成出来，刷新页面再试
      </div>
    )
  }
  if (!src) return <div aria-hidden style={box} className={cn('skeleton rounded-2xl', className)} />
  return <img src={src} width={size} height={size} alt={label} style={box} className={cn('rounded-2xl border border-mist bg-white p-2.5', className)} />
}

export async function decodeQrImage(dataUrl: string): Promise<string | null> {
  const { default: jsQR } = await import('jsqr')
  const img = new Image()
  img.src = dataUrl
  await new Promise((ok, fail) => { img.onload = ok; img.onerror = fail })
  const canvas = document.createElement('canvas')
  canvas.width = img.naturalWidth
  canvas.height = img.naturalHeight
  const ctx = canvas.getContext('2d')
  if (!ctx) return null
  ctx.drawImage(img, 0, 0)
  const data = ctx.getImageData(0, 0, canvas.width, canvas.height)
  return jsQR(data.data, data.width, data.height)?.data ?? null
}

export function alipayDeepLink(qrContent: string): string {
  return `alipays://platformapi/startapp?saId=10000007&qrcode=${encodeURIComponent(qrContent)}`
}
