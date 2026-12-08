/**
 * 回复引导话里的网址（契约第 12.7 节）：商家自己写在引导话里的网址，检查时不拦、只提醒（命中种类 own_link）。
 * 这里只用来在设置页上当场提醒风险，认得比后端宽松一点也没关系：真正算数的是后端 api/ai/checking.py 的 own_links_in。
 */
const TLDS = 'com|cn|net|org|cc|top|vip|xyz|shop|site|store|link|live|app|co|io|me|info|club|online|tech|ltd|wang|ren|fun|icu|biz|pro|mobi|tv|hk|tw|ink|work|xin|art|cloud|group|red|asia|ai'
// 不用「向后查看」的写法：支持范围里的旧版 Safari 不认，会在加载时直接报错。域名前面那个字符用一个不捕获的组吃掉，域名本身放在第 1 组
const LINK_RE = new RegExp(`https?://[!-~]+|(?:^|[^a-z0-9])([a-z0-9][a-z0-9-]*(?:\\.[a-z0-9-]+)*\\.(?:${TLDS})(?![a-z0-9])(?:/[!-~]*)?)`, 'i')

/** 引导话里写的第一个网址；没有返回 null */
export function ctaLink(text: string | null | undefined): string | null {
  const hit = LINK_RE.exec((text ?? '').normalize('NFKC'))
  if (!hit) return null
  return (hit[1] ?? hit[0]).replace(/[，。！？、,.!?;；）)]+$/, '')
}

/** 引导话里带网址时，设置页上要说清楚的风险 */
export function ctaLinkRisk(link: string): string {
  return `引导话里带了网址 ${link}，每条回复都会带上它。平台对评论里的网址管得很严：带网址的评论更容易被删、被限流，严重时会限制账号。检查不会拦这个网址，但每条回复上都会有一句提醒。`
}
