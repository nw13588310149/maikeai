/** 演示用的图片：现场拼 SVG，转成 data URL。不引用任何外部图片。 */

const PALETTES: [string, string, string][] = [
  ['#F3E3C8', '#D9A86C', '#5A3A1A'],
  ['#F7EDE2', '#E3B5A4', '#6B3B2E'],
  ['#E8EFE3', '#9DB89A', '#2F4A35'],
  ['#EDE6F2', '#B7A3CF', '#3F2E57'],
  ['#E4EEF5', '#8FB3CF', '#22405A'],
  ['#FBEFD5', '#F0B860', '#6A4310'],
  ['#F2E4E1', '#C98479', '#5B2A23'],
  ['#E9E4DA', '#A89880', '#3D3326'],
]

const FONT = "'PingFang SC','Microsoft YaHei','Noto Sans SC',sans-serif"

function esc(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}

function toDataUrl(svg: string): string {
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}

function hash(s: string): number {
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0
  return h
}

/** 按字数折行（中文按字计） */
function wrap(text: string, per: number, maxLines: number): string[] {
  const lines: string[] = []
  let rest = text
  while (rest && lines.length < maxLines) {
    lines.push(rest.slice(0, per))
    rest = rest.slice(per)
  }
  if (rest && lines.length) lines[lines.length - 1] = lines[lines.length - 1].slice(0, per - 1) + '…'
  return lines
}

/** 画面中间的简笔画：面包、杯子、店面、圆点，按文字挑一种 */
function motif(kind: number, cx: number, cy: number, s: number, fg: string, mid: string): string {
  switch (kind % 4) {
    case 0:
      return `<ellipse cx="${cx}" cy="${cy}" rx="${s * 1.25}" ry="${s * 0.7}" fill="${mid}" stroke="${fg}" stroke-opacity=".35" stroke-width="${s * 0.05}"/>
        ${[-0.5, 0, 0.5].map((d) => `<path d="M${cx + d * s - s * 0.18} ${cy - s * 0.32} q${s * 0.22} ${s * 0.3} ${s * 0.36} ${s * 0.6}" stroke="${fg}" stroke-opacity=".45" stroke-width="${s * 0.07}" fill="none" stroke-linecap="round"/>`).join('')}`
    case 1:
      return `<rect x="${cx - s * 0.7}" y="${cy - s * 0.6}" width="${s * 1.4}" height="${s * 1.3}" rx="${s * 0.22}" fill="${mid}" stroke="${fg}" stroke-opacity=".35" stroke-width="${s * 0.05}"/>
        <path d="M${cx + s * 0.7} ${cy - s * 0.25} h${s * 0.25} a${s * 0.3} ${s * 0.3} 0 0 1 0 ${s * 0.6} h-${s * 0.25}" stroke="${fg}" stroke-opacity=".4" stroke-width="${s * 0.1}" fill="none"/>
        <path d="M${cx - s * 0.3} ${cy - s * 0.9} q${s * 0.15} -${s * 0.2} 0 -${s * 0.4} M${cx + s * 0.1} ${cy - s * 0.9} q${s * 0.15} -${s * 0.2} 0 -${s * 0.4}" stroke="${fg}" stroke-opacity=".3" stroke-width="${s * 0.06}" fill="none" stroke-linecap="round"/>`
    case 2:
      return `<path d="M${cx - s * 1.2} ${cy + s * 0.8} v-${s * 1.1} a${s * 1.2} ${s * 0.8} 0 0 1 ${s * 2.4} 0 v${s * 1.1} z" fill="${mid}" stroke="${fg}" stroke-opacity=".35" stroke-width="${s * 0.05}"/>
        <rect x="${cx - s * 0.32}" y="${cy - s * 0.05}" width="${s * 0.64}" height="${s * 0.85}" fill="${fg}" fill-opacity=".25"/>
        <rect x="${cx - s * 1.0}" y="${cy - s * 0.2}" width="${s * 0.5}" height="${s * 0.45}" fill="#fff" fill-opacity=".55"/>
        <rect x="${cx + s * 0.5}" y="${cy - s * 0.2}" width="${s * 0.5}" height="${s * 0.45}" fill="#fff" fill-opacity=".55"/>`
    default:
      return [0, 1, 2, 3, 4].map((i) => `<circle cx="${cx + Math.cos(i * 1.26) * s * 0.75}" cy="${cy + Math.sin(i * 1.26) * s * 0.55}" r="${s * (0.28 + (i % 2) * 0.12)}" fill="${i % 2 ? mid : fg}" fill-opacity="${i % 2 ? 0.9 : 0.22}"/>`).join('')
  }
}

export function pictureSvg(opts: { label: string; sub?: string; tone?: number; width?: number | null; height?: number | null }): string {
  const w = opts.width && opts.width > 0 ? opts.width : 900
  const h = opts.height && opts.height > 0 ? opts.height : 1200
  const scale = 600 / Math.max(w, h)
  const W = Math.round(w * scale)
  const H = Math.round(h * scale)
  const seed = hash(opts.label)
  const [bg, mid, fg] = PALETTES[(opts.tone ?? seed) % PALETTES.length]
  const s = Math.min(W, H) * 0.2
  const lines = wrap(opts.label, Math.max(6, Math.floor(W / 46)), 2)
  const fontSize = Math.round(Math.min(W, H) * 0.075)
  const textY = H * 0.74
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${bg}"/><stop offset="1" stop-color="${mid}" stop-opacity=".55"/></linearGradient></defs>
  <rect width="${W}" height="${H}" fill="url(#g)"/>
  <circle cx="${W * 0.86}" cy="${H * 0.12}" r="${s * 0.9}" fill="#fff" fill-opacity=".35"/>
  <circle cx="${W * 0.1}" cy="${H * 0.9}" r="${s * 1.2}" fill="${mid}" fill-opacity=".25"/>
  ${motif(seed, W / 2, H * 0.42, s, fg, mid)}
  ${lines.map((l, i) => `<text x="${W / 2}" y="${textY + i * fontSize * 1.35}" text-anchor="middle" font-family="${FONT}" font-size="${fontSize}" font-weight="700" fill="${fg}">${esc(l)}</text>`).join('')}
  ${opts.sub ? `<text x="${W / 2}" y="${textY + lines.length * fontSize * 1.35 + fontSize * 0.2}" text-anchor="middle" font-family="${FONT}" font-size="${Math.round(fontSize * 0.55)}" fill="${fg}" fill-opacity=".7">${esc(opts.sub)}</text>` : ''}
</svg>`
  return toDataUrl(svg)
}

/** 发布截图：模仿手机里创作者后台「发布成功」那一屏 */
export function screenshotSvg(opts: { title: string; platform: string; nickname: string; when: string }): string {
  const W = 390
  const H = 760
  const brandColor = opts.platform === 'douyin' ? '#161823' : '#FF2442'
  const platformName = opts.platform === 'douyin' ? '抖音创作者中心' : opts.platform === 'xhs' ? '小红书创作服务平台' : '创作者后台'
  const lines = wrap(opts.title, 14, 2)
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">
  <rect width="${W}" height="${H}" fill="#F5F5F5"/>
  <rect width="${W}" height="56" fill="#fff"/>
  <text x="20" y="35" font-family="${FONT}" font-size="16" font-weight="700" fill="${brandColor}">${esc(platformName)}</text>
  <rect x="20" y="80" width="${W - 40}" height="150" rx="12" fill="#fff"/>
  <circle cx="${W / 2}" cy="130" r="24" fill="#22A06B"/>
  <path d="M${W / 2 - 11} 130 l8 8 l15 -16" stroke="#fff" stroke-width="4" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
  <text x="${W / 2}" y="185" text-anchor="middle" font-family="${FONT}" font-size="18" font-weight="700" fill="#222">发布成功</text>
  <text x="${W / 2}" y="210" text-anchor="middle" font-family="${FONT}" font-size="12" fill="#888">${esc(opts.when)} · ${esc(opts.nickname)}</text>
  <rect x="20" y="250" width="${W - 40}" height="440" rx="12" fill="#fff"/>
  <rect x="36" y="266" width="${W - 72}" height="300" rx="8" fill="#F3E3C8"/>
  ${motif(hash(opts.title), W / 2, 400, 60, '#5A3A1A', '#D9A86C')}
  ${lines.map((l, i) => `<text x="36" y="${600 + i * 26}" font-family="${FONT}" font-size="17" font-weight="700" fill="#222">${esc(l)}</text>`).join('')}
  <text x="36" y="670" font-family="${FONT}" font-size="12" fill="#999">作品已进入审核，通过后对所有人可见</text>
</svg>`
  return toDataUrl(svg)
}

export function captchaSvg(code: string): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="120" height="40" viewBox="0 0 120 40">
  <rect width="120" height="40" fill="#F4F1EA"/>
  <path d="M5 30 Q40 5 70 25 T115 12" stroke="#C9BFAE" stroke-width="2" fill="none"/>
  ${code.split('').map((c, i) => `<text x="${18 + i * 26}" y="${28 + (i % 2) * 3}" font-family="Georgia,serif" font-size="24" font-weight="700" fill="#3D3326" transform="rotate(${(i % 2 ? 8 : -8)} ${18 + i * 26} 22)">${esc(c)}</text>`).join('')}
</svg>`
  return toDataUrl(svg)
}
