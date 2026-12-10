/**
 * 构建时的预渲染（不加依赖，只拼 HTML 字符串）：
 *
 * - 首页 index.html：<head> 里换上标题、描述、canonical、分享标签和结构化数据；#root 里放一段静态内容
 *   （标题、介绍、启动五步、常见问题、行业链接），爬虫和没跑 JS 的分享预览看这段，React 跑起来后整段被替换。
 * - 行业页 for/<行业>/index.html：同一个 index.html 换成那个行业的标题、描述和静态内容。
 * - robots.txt、sitemap.xml。
 *
 * 文字都来自 src/seo/pages.ts，和页面组件用同一份。站点地址取环境变量 SITE_URL，默认 https://maikeai.cn。
 * 部署时 Nginx 要能按目录找到 index.html：try_files $uri $uri/index.html /index.html。
 */

import fs from 'node:fs'
import path from 'node:path'

import type { Plugin, ResolvedConfig } from 'vite'

import { FAQ, HOME_META, INDUSTRY_PAGES, SITE_NAME, type IndustryPage } from './src/seo/pages'

const SITE_URL = (process.env.SITE_URL || 'https://maikeai.cn').replace(/\/+$/, '')
const HEAD_RE = /<!--seo-head-->[\s\S]*?<!--\/seo-head-->/
const BODY_RE = /<!--seo-body-->[\s\S]*?<!--\/seo-body-->/

const START_STEPS = ['聊清定位：几句话，拿到你的品牌定位卡', '团队搭好：注册后按定位自动搭好，当场送你一周选题和 3 条图文', '接上账号：在自己电脑上装「脉客助手」，扫码登录抖音或小红书', '确认内容：看一眼，点通过；不对就说一句', '发出第一条：到点自动发出去，截图留档']

function esc(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
}

function head(title: string, description: string, pathname: string, extra = ''): string {
  const url = `${SITE_URL}${pathname}`
  const image = `${SITE_URL}/og.png`
  return [
    '<!--seo-head-->',
    `<title>${esc(title)}</title>`,
    `<meta name="description" content="${esc(description)}" />`,
    `<link rel="canonical" href="${url}" />`,
    '<meta property="og:type" content="website" />',
    `<meta property="og:site_name" content="${SITE_NAME}" />`,
    `<meta property="og:title" content="${esc(title)}" />`,
    `<meta property="og:description" content="${esc(description)}" />`,
    `<meta property="og:url" content="${url}" />`,
    `<meta property="og:image" content="${image}" />`,
    '<meta property="og:image:width" content="1200" />',
    '<meta property="og:image:height" content="630" />',
    '<meta name="twitter:card" content="summary_large_image" />',
    // QQ、微信内置浏览器读 itemprop
    `<meta itemprop="name" content="${esc(title)}" />`,
    `<meta itemprop="description" content="${esc(description)}" />`,
    `<meta itemprop="image" content="${image}" />`,
    extra,
    '<!--/seo-head-->',
  ]
    .filter(Boolean)
    .join('\n    ')
}

function jsonLd(data: unknown): string {
  return `<script type="application/ld+json">${JSON.stringify(data).replace(/</g, '\\u003c')}</script>`
}

const STYLE = 'max-width:960px;margin:0 auto;padding:32px 20px;font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;color:#0e1a33;line-height:1.75'

function industryLinks(except?: string): string {
  return INDUSTRY_PAGES.filter((p) => p.key !== except)
    .map((p) => `<li><a href="/for/${p.key}">${esc(p.headline)}</a></li>`)
    .join('')
}

function body(inner: string): string {
  return `<!--seo-body--><div id="seo-static" style='${STYLE}'>${inner}</div><!--/seo-body-->`
}

function homeBody(): string {
  return body(
    [
      `<header><a href="/"><strong>${SITE_NAME}</strong></a> · <a href="/login">登录</a> · <a href="/register">免费试用</a></header>`,
      '<main>',
      '<h1>给小商家的 AI 营销团队</h1>',
      `<p>${esc(HOME_META.description)}</p>`,
      '<p>选题、写文案、做图、剪视频、发布、找客户，一支团队替你做完。不用注册就能先聊，聊完拿到一张自己的品牌定位卡。</p>',
      '<h2>团队里有谁</h2>',
      '<ul><li>策划：按你的定位，排好这一周每天发什么</li><li>创作：写文案、配图、剪视频，优先用你传的真实素材</li><li>你：每条发之前先过你的眼，不对就说一句</li><li>发布：到点用你自己的账号发到抖音、小红书，每条留截图</li><li>获客：看评论区，找出想买的人，替你起草回复</li></ul>',
      '<h2>怎么开始</h2>',
      `<ol>${START_STEPS.map((s) => `<li>${esc(s)}</li>`).join('')}</ol>`,
      '<h2>按行业看</h2>',
      `<ul>${industryLinks()}</ul>`,
      '<h2>常见问题</h2>',
      `<dl>${FAQ.map((f) => `<dt><strong>${esc(f.q)}</strong></dt><dd>${esc(f.a)}</dd>`).join('')}</dl>`,
      '</main>',
      '<footer><a href="/agreement/user">用户协议</a> · <a href="/agreement/privacy">隐私政策</a> · <a href="/help">帮助与客服</a></footer>',
    ].join(''),
  )
}

function industryBody(p: IndustryPage): string {
  return body(
    [
      `<header><a href="/"><strong>${SITE_NAME}</strong></a> · <a href="/login">登录</a> · <a href="/register">免费试用</a></header>`,
      '<main>',
      `<p>${esc(p.label)}</p>`,
      `<h1>${esc(p.headline)}</h1>`,
      `<p>${esc(p.intro)}</p>`,
      `<p><a href="/?industry=${p.key}">先聊几句，拿定位卡</a>（不用注册） · <a href="/register">免费试用</a></p>`,
      '<h2>团队替你做的事</h2>',
      `<ul>${p.points.map((s) => `<li>${esc(s)}</li>`).join('')}</ul>`,
      `<h2>示例：${esc(p.shop)}</h2>`,
      `<p><strong>${esc(p.title)}</strong></p><p>${esc(p.body)}</p><p>${p.tags.map((t) => `#${esc(t)}`).join(' ')}</p>`,
      '<p>（示例内容，不是真实商家的数据）</p>',
      '<h2>怎么开始</h2>',
      `<ol>${START_STEPS.map((s) => `<li>${esc(s)}</li>`).join('')}</ol>`,
      '<h2>别的行业</h2>',
      `<ul>${industryLinks(p.key)}</ul>`,
      '</main>',
      '<footer><a href="/agreement/user">用户协议</a> · <a href="/agreement/privacy">隐私政策</a> · <a href="/help">帮助与客服</a></footer>',
    ].join(''),
  )
}

function homeHead(): string {
  const ld = [
    jsonLd({ '@context': 'https://schema.org', '@type': 'WebSite', name: SITE_NAME, url: `${SITE_URL}/`, description: HOME_META.description }),
    jsonLd({
      '@context': 'https://schema.org',
      '@type': 'FAQPage',
      mainEntity: FAQ.map((f) => ({ '@type': 'Question', name: f.q, acceptedAnswer: { '@type': 'Answer', text: f.a } })),
    }),
  ].join('\n    ')
  return head(HOME_META.title, HOME_META.description, '/', ld)
}

export function renderHome(html: string): string {
  return html.replace(HEAD_RE, homeHead()).replace(BODY_RE, homeBody())
}

export function renderIndustry(html: string, p: IndustryPage): string {
  return html.replace(HEAD_RE, head(p.seoTitle, p.seoDescription, `/for/${p.key}`)).replace(BODY_RE, industryBody(p))
}

export function robotsTxt(): string {
  return ['User-agent: *', 'Allow: /', 'Disallow: /admin/', 'Disallow: /api/', '', `Sitemap: ${SITE_URL}/sitemap.xml`, ''].join('\n')
}

export function sitemapXml(day: string): string {
  const urls = [{ loc: '/', priority: '1.0' }, ...INDUSTRY_PAGES.map((p) => ({ loc: `/for/${p.key}`, priority: '0.8' }))]
  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ...urls.map((u) => `  <url><loc>${SITE_URL}${u.loc}</loc><lastmod>${day}</lastmod><priority>${u.priority}</priority></url>`),
    '</urlset>',
    '',
  ].join('\n')
}

export function seoPages(): Plugin {
  let config: ResolvedConfig
  return {
    name: 'seo-pages',
    configResolved(resolved) {
      config = resolved
    },
    // 开发和构建都换首页的 head 和静态内容
    transformIndexHtml(html) {
      return renderHome(html)
    },
    // 构建完：从最终的 index.html 派生出各行业页，再写 robots.txt 和 sitemap.xml
    closeBundle() {
      if (config.command !== 'build') return
      const out = path.resolve(config.root, config.build.outDir)
      const indexPath = path.join(out, 'index.html')
      if (!fs.existsSync(indexPath)) return
      const html = fs.readFileSync(indexPath, 'utf8')
      for (const p of INDUSTRY_PAGES) {
        const dir = path.join(out, 'for', p.key)
        fs.mkdirSync(dir, { recursive: true })
        fs.writeFileSync(path.join(dir, 'index.html'), renderIndustry(html, p))
      }
      fs.writeFileSync(path.join(out, 'robots.txt'), robotsTxt())
      fs.writeFileSync(path.join(out, 'sitemap.xml'), sitemapXml(new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 10)))
    },
  }
}
