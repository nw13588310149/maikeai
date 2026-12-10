/**
 * 把品牌定位卡画成一张图（1080 宽，高度随内容），底部带注册二维码，方便访客存到相册、发给朋友。
 * 全部在浏览器里画，不上传、不经过服务器。二维码指向注册页，带 utm_source=card，统计页能看到从分享图来的注册。
 */

import QRCode from 'qrcode'

import { PLATFORM_NAMES } from './labels'
import type { BrandCard, Profile } from './studio'

const W = 1080
const PAD = 72
const FONT = '"Noto Sans SC Variable", "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif'
const C = { brand: '#1f5eff', ink: '#0b2f9e', wash: '#f2f6ff', tint: '#e4ecff', navy: '#0e1a33', navy2: '#4a5873', navy3: '#5f6d88', mist: '#e3eaf6', sun: '#ff7a1a' }

export interface CardImageInput {
  profile: Pick<Profile, 'brand_name' | 'industry' | 'platforms' | 'region'>
  card: BrandCard
  brand: string
  registerUrl: string
}

function font(size: number, weight = 400) {
  return `${weight} ${size}px ${FONT}`
}

/** 中文按字断行，英文单词尽量不拆开。 */
function wrap(ctx: CanvasRenderingContext2D, text: string, width: number): string[] {
  const lines: string[] = []
  for (const para of text.split('\n')) {
    let line = ''
    const tokens = para.match(/[A-Za-z0-9.,%+\-_/]+|\s+|./gu) ?? []
    for (const token of tokens) {
      const next = line + token
      if (ctx.measureText(next).width <= width || !line) {
        line = next
        continue
      }
      lines.push(line.trimEnd())
      line = token.trimStart()
    }
    if (line) lines.push(line)
  }
  return lines
}

function roundRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.arcTo(x + w, y, x + w, y + h, r)
  ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r)
  ctx.arcTo(x, y, x + w, y, r)
  ctx.closePath()
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = reject
    img.src = src
  })
}

function today(): string {
  const d = new Date()
  return `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}`
}

/** 画出来，返回 PNG。 */
export async function brandCardImage({ profile, card, brand, registerUrl }: CardImageInput): Promise<Blob> {
  await document.fonts?.ready
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = 6000
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('浏览器不支持画图')
  ctx.textBaseline = 'top'
  const inner = W - PAD * 2

  // 抬头：蓝底白字
  const title = profile.brand_name || profile.industry || '我的品牌'
  ctx.font = font(76, 800)
  const titleLines = wrap(ctx, title, inner)
  ctx.font = font(36, 500)
  const tagLines = card.tagline ? wrap(ctx, card.tagline, inner) : []
  const headH = 96 + titleLines.length * 92 + (tagLines.length ? 20 + tagLines.length * 52 : 0) + 40 + 48 + 72
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(0, 0, W, canvas.height)
  ctx.fillStyle = C.brand
  ctx.fillRect(0, 0, W, headH)
  let y = 96
  ctx.fillStyle = '#ffffff'
  ctx.font = font(76, 800)
  for (const line of titleLines) {
    ctx.fillText(line, PAD, y)
    y += 92
  }
  if (tagLines.length) {
    y += 20
    ctx.font = font(36, 500)
    for (const line of tagLines) {
      ctx.fillText(line, PAD, y)
      y += 52
    }
  }
  y += 40
  ctx.font = font(26, 700)
  const pill = '品牌定位卡'
  const pillW = ctx.measureText(pill).width + 40
  ctx.fillStyle = '#ffffff'
  roundRect(ctx, PAD, y, pillW, 48, 24)
  ctx.fill()
  ctx.fillStyle = C.ink
  ctx.fillText(pill, PAD + 20, y + 10)
  ctx.fillStyle = '#ffffff'
  ctx.font = font(26, 500)
  ctx.fillText(today(), PAD + pillW + 20, y + 10)
  y = headH + 24

  // 正文：一行标签，一段内容
  const rows: { label: string; lines: { text: string; bold?: boolean; muted?: boolean }[] }[] = []
  if (card.positioning) rows.push({ label: '定位', lines: [{ text: card.positioning }] })
  if (card.audience_portrait?.length) rows.push({ label: '卖给谁', lines: card.audience_portrait.map((t) => ({ text: `· ${t}` })) })
  if (card.pillars?.length) {
    rows.push({
      label: '内容方向',
      lines: card.pillars.flatMap((p) => [{ text: p.name, bold: true }, ...(p.why ? [{ text: p.why, muted: true }] : [])]),
    })
  }
  if (card.tone_words?.length) rows.push({ label: '语气', lines: [{ text: card.tone_words.join('、') }] })
  if (card.hooks?.length) rows.push({ label: '开场钩子', lines: card.hooks.map((h) => ({ text: `「${h}」` })) })
  if (profile.platforms?.length) {
    const where = profile.platforms.map((p) => PLATFORM_NAMES[p] || p).join('、') + (profile.region ? ` · ${profile.region}` : '')
    rows.push({ label: '主阵地', lines: [{ text: where }] })
  }

  rows.forEach((row, index) => {
    y += 32
    ctx.fillStyle = C.navy3
    ctx.font = font(26, 700)
    ctx.fillText(row.label, PAD, y)
    y += 46
    for (const part of row.lines) {
      ctx.font = font(32, part.bold ? 700 : 400)
      ctx.fillStyle = part.muted ? C.navy2 : C.navy
      for (const line of wrap(ctx, part.text, inner)) {
        ctx.fillText(line, PAD, y)
        y += 48
      }
      y += part.bold ? 0 : 6
    }
    y += 24
    if (index < rows.length - 1) {
      ctx.fillStyle = C.mist
      ctx.fillRect(PAD, y, inner, 2)
    }
  })

  // 底部：二维码和一句话
  y += 32
  const footTop = y
  const qrSize = 220
  const footH = qrSize + 96
  ctx.fillStyle = C.wash
  ctx.fillRect(0, footTop, W, footH)
  const qr = await loadImage(await QRCode.toDataURL(registerUrl, { margin: 1, width: qrSize * 2, errorCorrectionLevel: 'M' }))
  const qrX = PAD
  const qrY = footTop + 48
  ctx.fillStyle = '#ffffff'
  roundRect(ctx, qrX - 12, qrY - 12, qrSize + 24, qrSize + 24, 20)
  ctx.fill()
  ctx.drawImage(qr, qrX, qrY, qrSize, qrSize)
  const tx = qrX + qrSize + 48
  const tw = W - PAD - tx
  let ty = qrY + 20
  ctx.fillStyle = C.navy
  ctx.font = font(38, 800)
  for (const line of wrap(ctx, '扫码注册，AI 团队按这张卡开工', tw)) {
    ctx.fillText(line, tx, ty)
    ty += 54
  }
  ty += 12
  ctx.fillStyle = C.navy2
  ctx.font = font(28, 500)
  ctx.fillText(`${brand} · 你的 AI 营销团队`, tx, ty)
  ty += 44
  ctx.fillStyle = C.brand
  ctx.font = font(28, 700)
  ctx.fillText(new URL(registerUrl).host, tx, ty)
  // 右下角那个暖橙色的点，和标志一致
  ctx.fillStyle = C.sun
  ctx.beginPath()
  ctx.arc(W - PAD, footTop + footH - 48, 10, 0, Math.PI * 2)
  ctx.fill()

  const out = document.createElement('canvas')
  out.width = W
  out.height = footTop + footH
  out.getContext('2d')!.drawImage(canvas, 0, 0)
  return await new Promise<Blob>((resolve, reject) => out.toBlob((b) => (b ? resolve(b) : reject(new Error('图片生成失败'))), 'image/png'))
}

/** 注册页地址（带渠道标记），二维码和分享都用它。 */
export function cardRegisterUrl(): string {
  return `${window.location.origin}/register?utm_source=card&utm_medium=share`
}
