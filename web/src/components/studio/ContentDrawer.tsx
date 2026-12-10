/**
 * 一条内容的详情：看成品、改文案、一句话让它改、通过排期、处理发布结果。
 * 发出去之后显示执行端留下的真实截图。
 *
 * 版式：正文在抽屉中间自己滚动；「说一句让它改」的输入框和通过、不要、删除这一排固定在抽屉底部，
 * 任何高度的屏幕上都完整露着。底部这一块用到 Body 里的状态，所以由 Body 用 portal 画进抽屉的 footer 槽里。
 */

import { useQueryClient } from '@tanstack/react-query'
import { Check, Copy, ExternalLink, RefreshCw, Send, Trash2, Wand2 } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/controls'
import { ErrorState, PageLoading, toast } from '@/components/ui/feedback'
import { Input, TagInput, Textarea } from '@/components/ui/form'
import { useImageViewer } from '@/components/ui/ImageViewer'
import { Drawer, useConfirm } from '@/components/ui/overlay'
import { api, artifactUrl, mediaUrl } from '@/lib/api'
import { whenLabel } from '@/lib/calendar'
import { cn } from '@/lib/cn'
import { HOST_EFFECT, hostRoleOf, isRoleKey } from '@/lib/flowNodes'
import { studioPath } from '@/lib/gen'
import { AssetVideo } from '@/pages/studio/GenMedia'
import { friendlyError } from '@/lib/labels'
import { showApiError, usePlatforms } from '@/lib/queries'
import { FORMAT_NAMES, PUBLICATION_STATE_NAMES, ROLE_NAMES, type Content, type ContentFlowNote, type Publication, type RoleKey, type Staff } from '@/lib/studio'
import { studioKeys, useContent, useTeam } from '@/lib/studioQueries'

import PublishSheet from '@/components/content/PublishSheet'
import { ProgressSteps, StagePill } from './bits'

const IS_DEMO = import.meta.env.VITE_DEMO === '1'

const CHECK_KIND_NAMES: Record<string, string> = {
  banned: '禁用词',
  sensitive: '敏感词',
  diversion: '站外导流',
  contact: '联系方式',
  absolute: '绝对化用语',
  length: '长度',
}

function pad(n: number) {
  return String(n).padStart(2, '0')
}

/** 时间戳转成 datetime-local 控件要的本地时间写法。 */
function toLocalInput(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

function Section({ title, children, extra }: { title: string; children: ReactNode; extra?: ReactNode }) {
  return (
    <section className="border-t border-mist py-4">
      <div className="mb-2.5 flex items-center justify-between gap-3">
        <h3 className="text-[14px] font-semibold text-navy">{title}</h3>
        {extra}
      </div>
      {children}
    </section>
  )
}

function useContentActions(id: number | null) {
  const qc = useQueryClient()
  const [busy, setBusy] = useState<string | null>(null)

  const refresh = () => {
    for (const key of ['contents', 'content-counts', 'publications', 'team', 'checklist', 'report', 'topics']) {
      void qc.invalidateQueries({ queryKey: [key] })
    }
  }

  const run = async <T,>(key: string, fn: () => Promise<T>, success?: string): Promise<T | null> => {
    setBusy(key)
    try {
      const res = await fn()
      if (id && res && typeof res === 'object' && 'id' in res && 'stage' in res) qc.setQueryData(studioKeys.content(id), res)
      refresh()
      if (success) toast.success(success)
      return res
    } catch (e) {
      showApiError(e)
      return null
    } finally {
      setBusy(null)
    }
  }
  return { busy, run }
}

function PublicationRow({ pub, run, busy }: { pub: Publication; run: ReturnType<typeof useContentActions>['run']; busy: string | null }) {
  const { data: platforms } = usePlatforms()
  const [editingTime, setEditingTime] = useState(false)
  const [time, setTime] = useState(() => toLocalInput(pub.scheduled_at))
  const viewer = useImageViewer()
  const platformName = platforms?.find((p) => p.code === pub.platform)?.name || pub.platform
  const key = (name: string) => `pub-${pub.id}-${name}`
  const tone =
    pub.state === 'published'
      ? 'pill pill-positive'
      : pub.state === 'failed' || pub.state === 'uncertain'
        ? 'pill pill-negative'
        : 'pill'

  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className={tone}>{PUBLICATION_STATE_NAMES[pub.state]}</span>
        <span className="text-[14px] font-medium text-navy">{pub.account.nickname || `账号 ${pub.account.id}`}</span>
        <span className="text-[13px] text-navy-2">{platformName}</span>
        <span className="ml-auto text-[13px] text-navy-2 num">
          {pub.state === 'published' ? whenLabel(pub.published_at) : pub.state === 'cancelled' ? '' : whenLabel(pub.scheduled_at)}
        </span>
      </div>

      {pub.state === 'scheduled' && pub.wait_reason && <p className="mt-1.5 text-[13px] leading-5 text-sun-deep">{pub.wait_reason}</p>}
      {pub.state === 'failed' && <p className="mt-1.5 text-[13px] leading-5 text-danger-deep">{friendlyError(pub.error_code, pub.error, '没发出去，可以点下面的「再发一次」')}</p>}
      {pub.state === 'uncertain' && (
        <p className="mt-1.5 text-[13px] leading-5 text-danger-deep">
          没能确认这条发出去没有。为了不发重，系统不会自己再发一遍。请打开平台看一眼，再告诉我结果。
        </p>
      )}

      {pub.state === 'published' && (
        <div className="mt-2.5">
          {pub.artifact_id && (
            <button
              type="button"
              onClick={() => viewer.open([{ src: artifactUrl(pub.artifact_id!), alt: '发布成功时的页面截图' }])}
              aria-label="全屏看发布成功时的截图"
              title="点开看大图"
              className="block max-w-[320px] cursor-zoom-in border border-mist focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand"
            >
              <img src={artifactUrl(pub.artifact_id)} alt="发布成功时的页面截图" loading="lazy" className="block w-full" />
            </button>
          )}
          {viewer.node}
          <div className="mt-1.5 flex flex-wrap items-center gap-x-4 text-[13px] text-navy-2">
            {pub.artifact_id && <span>脉客助手发完时截的图</span>}
            {pub.url && (
              <a href={pub.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-navy underline">
                去平台上看
                <ExternalLink className="h-3.5 w-3.5" aria-hidden />
              </a>
            )}
          </div>
        </div>
      )}

      {editingTime && (
        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <input
            type="datetime-local"
            value={time}
            onChange={(e) => setTime(e.target.value)}
            aria-label="发布时间"
            className="h-9 rounded-xl border border-mist-3 bg-white px-2.5 text-[14px] num focus:border-navy focus:outline-none"
          />
          <Button
            size="sm"
            loading={busy === key('time')}
            disabled={!time}
            onClick={async () => {
              const res = await run(key('time'), () => api.put(`/publications/${pub.id}`, { scheduled_at: new Date(time).toISOString() }), '时间改好了')
              if (res !== null) setEditingTime(false)
            }}
          >
            保存
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setEditingTime(false)}>
            取消
          </Button>
        </div>
      )}

      <div className="mt-2 flex flex-wrap gap-2 empty:hidden">
        {pub.state === 'scheduled' && !editingTime && (
          <>
            <Button size="sm" variant="outline" onClick={() => setEditingTime(true)}>
              改时间
            </Button>
            <Button
              size="sm"
              variant="outline"
              loading={busy === key('now')}
              onClick={async () => {
                const res = await run(key('now'), () => api.post<Publication>(`/publications/${pub.id}/now`))
                if (!res) return
                if (res.wait_reason) toast(`已改为现在发，但${res.wait_reason}`, 'info')
                else toast.success('已改成现在发，一两分钟内会开始')
              }}
            >
              现在发
            </Button>
          </>
        )}
        {(pub.state === 'scheduled' || pub.state === 'queued') && !editingTime && (
          <Button size="sm" variant="ghost" loading={busy === key('cancel')} onClick={() => void run(key('cancel'), () => api.post(`/publications/${pub.id}/cancel`), '已取消这次发布')}>
            取消发布
          </Button>
        )}
        {pub.state === 'failed' && (
          <Button size="sm" loading={busy === key('retry')} onClick={() => void run(key('retry'), () => api.post(`/publications/${pub.id}/retry`), '已重新排期')}>
            再发一次
          </Button>
        )}
        {pub.state === 'uncertain' && (
          <>
            <Button size="sm" loading={busy === key('ok')} onClick={() => void run(key('ok'), () => api.post(`/publications/${pub.id}/resolve`, { result: 'published' }), '已记为发出去了')}>
              平台上有，发出去了
            </Button>
            <Button size="sm" variant="outline" loading={busy === key('no')} onClick={() => void run(key('no'), () => api.post(`/publications/${pub.id}/resolve`, { result: 'failed' }), '已记为没发出去')}>
              平台上没有
            </Button>
          </>
        )}
      </div>
    </li>
  )
}

function Media({
  content,
  editable,
  onRemove,
  removingId,
}: {
  content: Content
  editable: boolean
  onRemove: (id: number) => void
  removingId: number | null
}) {
  const viewer = useImageViewer()
  if (content.format !== 'image_text') {
    if (!content.video) return null
    const { width, height } = content.video
    // 演示模式下视频没有真实文件，AssetVideo 会在点播放时现录一段示意片段；正式环境就是普通的播放器
    return (
      <div className="mx-auto h-[440px] max-w-full overflow-hidden rounded-xl bg-navy" style={{ aspectRatio: width && height ? `${width} / ${height}` : '9 / 16' }}>
        <AssetVideo asset={content.video} fit="contain" />
      </div>
    )
  }
  const images = content.cover && !content.images.some((i) => i.id === content.cover?.id) ? [content.cover, ...content.images] : content.images
  if (!images.length) return null
  return (
    <section aria-labelledby="content-media" className="pb-4">
      <div className="mb-2.5 flex items-baseline justify-between gap-3">
        <h3 id="content-media" className="text-[14px] font-semibold text-navy">
          配图
          <span className="num ml-1.5 font-medium text-navy-3">{images.length} 张</span>
        </h3>
        {images.length > 2 && <span className="text-[13px] leading-5 text-navy-3">左右滑动看全部</span>}
      </div>
      <div className="relative -mx-6">
        <ul className="scrollbar-none flex snap-x snap-mandatory scroll-px-6 gap-3 overflow-x-auto px-6 pb-1">
          {images.map((img, index) => {
            const isCover = img.id === content.cover?.id
            const removing = removingId === img.id
            return (
              <li key={img.id} className="w-[168px] shrink-0 snap-start">
                <div className="group relative overflow-hidden rounded-xl bg-ground-2">
                  <button
                    type="button"
                    onClick={() => viewer.open(images.map((x, i) => ({ src: mediaUrl(x.url), alt: `第 ${i + 1} 张配图` })), index)}
                    className="block w-full cursor-zoom-in focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand"
                    aria-label={`全屏看第 ${index + 1} 张原图`}
                  >
                    <img
                      src={mediaUrl(img.thumb_url || img.url)}
                      alt=""
                      loading="lazy"
                      className={cn('block aspect-[3/4] w-full object-cover transition-opacity', removing && 'opacity-40')}
                    />
                  </button>
                  {isCover && (
                    <span className="pointer-events-none absolute left-2 top-2 rounded-full bg-navy/80 px-2 py-0.5 text-[12px] font-medium leading-5 text-white">
                      封面
                    </span>
                  )}
                  {editable && (
                    <button
                      type="button"
                      onClick={() => onRemove(img.id)}
                      disabled={removingId !== null}
                      aria-label={isCover ? '删掉封面' : `删掉第 ${index + 1} 张`}
                      title={isCover ? '删掉封面' : '删掉这张'}
                      className={cn(
                        'pressable absolute right-2 top-2 flex h-8 w-8 items-center justify-center rounded-full bg-white/95 text-navy-2 shadow-[0_1px_3px_rgba(14,26,51,0.2)]',
                        'cursor-pointer transition-colors hover:bg-danger-wash hover:text-danger-deep',
                        'focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand',
                        'disabled:cursor-not-allowed disabled:opacity-60',
                      )}
                    >
                      {removing ? <RefreshCw className="h-4 w-4 animate-spin" aria-hidden /> : <Trash2 className="h-4 w-4" aria-hidden />}
                    </button>
                  )}
                </div>
                <Link
                  to={studioPath({ kind: 'image', ref: img.id, prompt: content.title })}
                  className="hit mt-2 inline-flex items-center gap-1 text-[13px] font-medium leading-5 text-brand hover:text-brand-deep"
                >
                  <Wand2 className="h-3.5 w-3.5" aria-hidden />
                  接着生成
                </Link>
              </li>
            )
          })}
        </ul>
        <div className="pointer-events-none absolute inset-y-0 left-0 w-6 bg-gradient-to-r from-white to-transparent" aria-hidden />
        <div className="pointer-events-none absolute inset-y-0 right-0 w-6 bg-gradient-to-l from-white to-transparent" aria-hidden />
      </div>
      {viewer.node}
    </section>
  )
}

interface OwnedNote extends ContentFlowNote {
  /** 挂在谁名下，写给商家看的叫法 */
  who: string
  /** 交给了哪个固定岗位的 AI 执行 */
  host: RoleKey
  byStaff: boolean
}

/**
 * 一条要求挂在谁名下、交给了哪个固定岗位执行。
 * 接口只给了所属的岗位或员工（`role`）；员工交给谁按现在的团队算，员工已经撤掉时按创作算（只影响说法，不影响原文）。
 */
function ownNote(note: ContentFlowNote, staff: Staff[] | undefined): OwnedNote {
  if (isRoleKey(note.role)) return { ...note, who: ROLE_NAMES[note.role], host: note.role, byStaff: false }
  const s = staff?.find((x) => x.id === note.role)
  // 团队数据还没取到时先不说它是谁，免得闪一下「已撤掉」
  const who = s ? `员工「${s.name}」` : staff ? '已撤掉的员工' : '你加的员工'
  return { ...note, who, host: s && staff ? hostRoleOf(s.id, staff) : 'creator', byStaff: true }
}

/** 制作记录：真实走过的制作步骤，加上开始制作时生效的要求（名称和原文）。 */
function MakingRecord({ content, notes }: { content: Content; notes: OwnedNote[] }) {
  const steps = content.progress.filter((p) => p.state === 'done')
  if (!steps.length && !notes.length) return null
  return (
    <Section title="制作记录">
      {steps.length > 0 && (
        <ol className="flex flex-wrap gap-1.5" aria-label="做这条内容走过的步骤">
          {steps.map((p) => (
            <li key={p.key} className="inline-flex max-w-full items-center gap-1 rounded-full bg-ground px-2.5 text-[13px] leading-6 text-navy-2">
              <Check className="h-3.5 w-3.5 shrink-0 text-ok" strokeWidth={3} aria-hidden />
              <span className="min-w-0 truncate">{p.label}</span>
            </li>
          ))}
        </ol>
      )}
      {notes.length > 0 && (
        <div className={cn(steps.length > 0 && 'mt-4')}>
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-[13px] font-semibold leading-5 text-navy">
              做这条时生效的要求 <span className="sky-num">{notes.length}</span> 条
            </h4>
            {IS_DEMO && <span className="pill">演示</span>}
          </div>
          {IS_DEMO && <p className="mt-1 text-[13px] leading-5 text-navy-3">演示里只把要求记下来，不会真的按它改写文案。</p>}
          <ul className="mt-2 space-y-2">
            {notes.map((n, i) => (
              <li key={i} className="rounded-xl bg-ground p-3.5">
                <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                  <span className="break-words text-[14px] font-semibold leading-[22px] text-navy">{n.name}</span>
                  <span className="text-[13px] leading-5 text-navy-2">
                    {n.who}
                    {n.byStaff && `，交给${n.host === 'reviewer' ? '「你来拍板」这一岗' : ROLE_NAMES[n.host]}`}，{HOST_EFFECT[n.host].does}
                  </span>
                </div>
                <p className="mt-1 whitespace-pre-wrap break-words text-[14px] leading-[22px] text-navy">{n.instruction}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Section>
  )
}

function Body({ content, onClose, footerEl }: { content: Content; onClose: () => void; footerEl: HTMLElement | null }) {
  const { busy, run } = useContentActions(content.id)
  const qc = useQueryClient()
  const confirm = useConfirm()
  // 只有带了要求的内容才需要团队数据（员工叫什么、它的要求交给谁）
  const { data: team } = useTeam(!!content.flow_notes?.length)
  const notes = (content.flow_notes ?? []).map((n) => ownNote(n, team ? (team.staff ?? []) : undefined))
  // 交给「你来拍板」这一岗的要求：做好之后在检查提示里各留一行
  const reviewNotes = content.status === 'generating' || content.status === 'failed' ? [] : notes.filter((n) => n.host === 'reviewer')
  const [title, setTitle] = useState(content.title)
  const [body, setBody] = useState(content.body)
  const [tags, setTags] = useState(content.hashtags)
  const [instruction, setInstruction] = useState('')
  const [target, setTarget] = useState<'text' | 'video'>('text')
  const [publishOpen, setPublishOpen] = useState(false)

  // 后端改完（改写、重新生成）之后，把表单同步成新的内容。只认更新时间：轮询拿回同一份内容时不冲掉正在输入的字
  const synced = `${content.updated_at}`
  useEffect(() => {
    setTitle(content.title)
    setBody(content.body)
    setTags(content.hashtags)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [synced])

  const isVideo = content.format !== 'image_text'
  // 直接用一段现成视频做的内容（契约第 27 节的 video_asset_id）没有分镜，也就没有可以重剪、重做的画面
  const canRecut = isVideo && !!content.script?.shots.length
  const generating = content.status === 'generating'
  const live = content.publications.filter((p) => p.state !== 'cancelled')
  const locked = live.some((p) => p.state === 'queued' || p.state === 'publishing' || p.state === 'published' || p.state === 'uncertain')
  const editable = content.status === 'draft' || (content.status === 'approved' && !locked)
  const dirty = title !== content.title || body !== content.body || JSON.stringify(tags) !== JSON.stringify(content.hashtags)
  const blocked = content.check?.hits.some((h) => h.level === 'block') ?? false
  const firstPublished = live.find((p) => p.state === 'published')

  const save = () => run('save', () => api.put<Content>(`/contents/${content.id}`, { title, body, hashtags: tags }), '已保存')

  const ask = async () => {
    const text = instruction.trim()
    if (!text) return
    const path = canRecut && target === 'video' ? 'recut' : 'rewrite'
    const res = await run('ask', () => api.post<Content>(`/contents/${content.id}/${path}`, { instruction: text }), path === 'recut' ? '正在按你说的重剪' : '改好了')
    if (res) setInstruction('')
  }

  const remove = async () => {
    const ok = await confirm.ask({ title: '删除这条内容？', body: '还没发出去的排期会一起取消。已经发到平台上的不受影响。', danger: true, confirmText: '删除' })
    if (!ok) return
    const res = await run('delete', () => api.del(`/contents/${content.id}`), '已删除')
    if (res !== null) {
      qc.removeQueries({ queryKey: studioKeys.content(content.id) })
      onClose()
    }
  }

  const removeImage = async (imageId: number) => {
    if (!editable || busy) return
    const image = [...(content.cover ? [content.cover] : []), ...content.images].find((item) => item.id === imageId)
    if (!image) return
    const ok = await confirm.ask({
      title: `删掉「${image.id === content.cover?.id ? '封面' : '这张图片'}」？`,
      body: '只会从这条内容里移除，素材库里的原图还在。',
      danger: true,
      confirmText: '删掉',
    })
    if (!ok) return
    // 封面可能不在 image_ids 里；删封面时只换 cover_id，删配图时从 image_ids 去掉，两者都要考虑
    const remaining = content.images.filter((item) => item.id !== imageId)
    const removingCover = content.cover?.id === imageId
    const nextCover = removingCover ? remaining[0]?.id ?? null : content.cover?.id && content.cover.id !== imageId ? content.cover.id : remaining[0]?.id ?? null
    const updated = await run(
      `image-${imageId}`,
      () => api.put<Content>(`/contents/${content.id}`, { image_ids: remaining.map((item) => item.id), cover_id: nextCover }),
      '图片已移除',
    )
    if (!updated) return
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 pb-4">
        <StagePill stage={content.stage} />
        <span className="text-[13px] text-navy-2">{FORMAT_NAMES[content.format]}</span>
        {content.origin === 'gift' && <span className="text-[13px] text-navy-2">· 见面礼</span>}
        {content.declare_ai && <span className="text-[13px] text-navy-2">· 发布时会声明由 AI 生成</span>}
      </div>

      {firstPublished && (
        <div className="mb-4 border border-brand bg-brand-wash px-4 py-3.5">
          <p className="sky-display text-[22px] leading-7 text-brand-deep">发出去了</p>
          <p className="mt-1 text-[14px] leading-6 text-navy">
            {whenLabel(firstPublished.published_at)}，这条内容已经发到了{firstPublished.account.nickname || '你的账号'}。下面是执行端发完时截的图。
          </p>
        </div>
      )}

      {generating && (
        <div className="mb-4 border border-mist bg-brand-wash px-4 py-3.5">
          <ProgressSteps progress={content.progress} />
          <p className="mt-2 text-[13px] leading-5 text-navy-2">做好之后会出现在「等你拍板」里，不用守着。</p>
        </div>
      )}

      {content.status === 'failed' && (
        <div role="alert" className="mb-4 border border-danger bg-danger-wash px-4 py-3.5">
          <p className="text-[14px] font-medium leading-6 text-danger-deep">这条没做成</p>
          <p className="text-[14px] leading-6 text-danger-deep">{content.error || '制作过程中出了问题。'}</p>
          <Button className="mt-2.5" size="sm" loading={busy === 'regen-all'} onClick={() => void run('regen-all', () => api.post<Content>(`/contents/${content.id}/regenerate`, { part: 'all' }), '已重新开始做')}>
            重新做
          </Button>
        </div>
      )}

      <Media
        content={content}
        editable={editable}
        onRemove={(imageId) => void removeImage(imageId)}
        removingId={busy?.startsWith('image-') ? Number(busy.slice('image-'.length)) : null}
      />

      <Section title="文案">
        <div className="space-y-2.5">
          <Input value={title} onChange={(e) => setTitle(e.target.value)} disabled={!editable} maxLength={60} aria-label="标题" placeholder="标题" />
          <Textarea value={body} onChange={(e) => setBody(e.target.value)} disabled={!editable} rows={8} aria-label="正文" placeholder="正文" />
          {editable ? (
            <TagInput values={tags} onChange={setTags} maxItems={10} maxLength={20} placeholder="话题，输入后回车" />
          ) : (
            !!tags.length && <p className="text-[14px] leading-6 text-brand-deep">{tags.map((t) => `#${t}`).join(' ')}</p>
          )}
          {dirty && editable && (
            <div className="flex gap-2">
              <Button size="sm" loading={busy === 'save'} onClick={() => void save()}>
                保存修改
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setTitle(content.title)
                  setBody(content.body)
                  setTags(content.hashtags)
                }}
              >
                放弃修改
              </Button>
            </div>
          )}
        </div>
        {(!!content.check?.hits.length || reviewNotes.length > 0) && (
          <ul className="mt-3 space-y-1 text-[13px] leading-5" aria-label="检查提示">
            {content.check?.hits.map((h, i) => (
              <li key={i} className={cn(h.level === 'block' ? 'text-danger-deep' : 'text-navy-2')}>
                {h.level === 'block' ? '必须改：' : '建议改：'}
                {CHECK_KIND_NAMES[h.kind] || h.kind}「{h.word}」
              </li>
            ))}
            {/* 只说明这条要求交给了看稿的 AI；演示里没有真的检查，所以不写检查结论，并标「演示」 */}
            {reviewNotes.map((n, i) => (
              <li key={`note-${i}`} className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-navy-2">
                <span className="break-words">按你的要求看过：{n.name}</span>
                {IS_DEMO && <span className="pill">演示</span>}
              </li>
            ))}
          </ul>
        )}
      </Section>

      {editable && !generating && (
        <Section title="整篇重做">
          <p className="mb-2.5 text-[13px] leading-5 text-navy-2">只想改一两处，在最下面的输入框里说一句就行。</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" icon={<RefreshCw className="h-3.5 w-3.5" />} loading={busy === 'regen-text'} onClick={() => void run('regen-text', () => api.post<Content>(`/contents/${content.id}/regenerate`, { part: 'text' }), '正在重写文案')}>
              文案整篇重写
            </Button>
            {isVideo ? (
              canRecut && <Button size="sm" variant="outline" icon={<RefreshCw className="h-3.5 w-3.5" />} loading={busy === 'regen-video'} onClick={() => void run('regen-video', () => api.post<Content>(`/contents/${content.id}/regenerate`, { part: 'video' }), '正在重做视频')}>
                视频重做
              </Button>
            ) : (
              <Button size="sm" variant="outline" icon={<RefreshCw className="h-3.5 w-3.5" />} loading={busy === 'regen-images'} onClick={() => void run('regen-images', () => api.post<Content>(`/contents/${content.id}/regenerate`, { part: 'images' }), '正在换图')}>
                换一组图
              </Button>
            )}
          </div>
        </Section>
      )}

      {isVideo && !!content.script?.shots.length && (
        <Section title="分镜">
          <ol className="divide-y divide-mist border-y border-mist">
            {content.script.shots.map((s, i) => (
              <li key={i} className="grid grid-cols-[28px_minmax(0,1fr)_auto] gap-x-3 py-2.5 text-[13px] leading-5">
                <span className="sky-num pt-0.5 text-[18px] text-navy-2">{i + 1}</span>
                <div className="min-w-0">
                  <p className="text-navy">{s.narration || s.caption || s.prompt}</p>
                  <p className="text-navy-2">{s.source === 'asset' ? '用你的素材' : `AI 画面：${s.prompt}`}</p>
                </div>
                <span className="text-navy-2 num">{(s.duration_ms / 1000).toFixed(1)} 秒</span>
              </li>
            ))}
          </ol>
        </Section>
      )}

      {live.length > 0 && (
        <Section title="发布">
          <ul className="divide-y divide-mist">
            {live.map((p) => (
              <PublicationRow key={p.id} pub={p} run={run} busy={busy} />
            ))}
          </ul>
        </Section>
      )}

      {content.status === 'approved' && live.length === 0 && (
        <Section title="发布">
          <p className="text-[14px] leading-6 text-navy-2">
            已经通过，还没排到任何账号。点下面的「选账号发布」挑一个账号；账号还没接的话，接上之后也会自动排期。
            <Link to="/accounts" className="ml-1 font-medium text-navy underline">
              去连接账号
            </Link>
          </p>
        </Section>
      )}

      <MakingRecord content={content} notes={notes} />

      {footerEl &&
        createPortal(
          <div className="space-y-3">
            {editable && !generating && (
              <div>
                {canRecut && (
                  <Segmented
                    value={target}
                    onChange={setTarget}
                    options={[
                      { value: 'text', label: '改文案' },
                      { value: 'video', label: '重剪视频' },
                    ]}
                    className="mb-2"
                  />
                )}
                <div className="flex gap-2">
                  <Input
                    value={instruction}
                    onChange={(e) => setInstruction(e.target.value)}
                    maxLength={200}
                    aria-label="说一句，让它改"
                    placeholder={canRecut && target === 'video' ? '说一句让它改：开头换成门头的镜头' : '说一句让它改：标题口语一点'}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.nativeEvent.isComposing) void ask()
                    }}
                  />
                  {/* 这一屏的主按钮留给「通过，排期发布」，所以这里用浅蓝底的次级按钮 */}
                  <Button variant="secondary" loading={busy === 'ask'} disabled={!instruction.trim()} icon={<Send className="h-4 w-4" />} onClick={() => void ask()} aria-label="按这句话改">
                    改
                  </Button>
                </div>
              </div>
            )}
            <div className="flex flex-wrap items-center gap-2">
              {content.status === 'draft' && (
                <>
                  <Button loading={busy === 'approve'} disabled={blocked || dirty} onClick={() => void run('approve', () => api.post<Content>(`/contents/${content.id}/approve`, {}), '通过了，已经排期')}>
                    通过，排期发布
                  </Button>
                  <Button
                    variant="secondary"
                    disabled={blocked || dirty || busy === 'approve'}
                    title="选发到哪个账号，现在发或者定个时间"
                    onClick={() => setPublishOpen(true)}
                  >
                    选账号发布…
                  </Button>
                  <Button variant="outline" loading={busy === 'reject'} onClick={() => void run('reject', () => api.post<Content>(`/contents/${content.id}/reject`), '这条不发了')}>
                    不要这条
                  </Button>
                </>
              )}
              {content.status === 'approved' && (
                <Button variant={live.length ? 'secondary' : 'primary'} icon={<Send className="h-4 w-4" />} disabled={blocked} onClick={() => setPublishOpen(true)}>
                  {live.length ? '再发到别的账号' : '选账号发布'}
                </Button>
              )}
              {content.status === 'rejected' && <span className="text-[14px] text-navy-2">这条已经决定不发。</span>}
              {/* 平台的自动发布没开放、或者想自己发时，一键复制文案粘到平台上 */}
              {!generating && !!(content.title || content.body) && (
                <Button
                  variant="ghost"
                  icon={<Copy className="h-4 w-4" />}
                  onClick={() =>
                    void navigator.clipboard.writeText(postText(content)).then(
                      () => toast.success('文案复制好了，可以粘到平台上发'),
                      () => toast.error('没复制成功，选中上面的文字手动复制'),
                    )
                  }
                >
                  复制文案
                </Button>
              )}
              {/* 不靠右：桌面上右下角有「演示模式」浮标，靠右会被它压住 */}
              <Button variant="ghost" icon={<Trash2 className="h-4 w-4" />} loading={busy === 'delete'} onClick={() => void remove()}>
                删除
              </Button>
              {blocked && content.status === 'draft' && <span className="basis-full text-[13px] leading-5 text-danger-deep">文案里有必须改的词，改完才能通过。</span>}
              {dirty && content.status === 'draft' && !blocked && <span className="basis-full text-[13px] leading-5 text-navy-2">先保存修改，再通过。</span>}
            </div>
          </div>,
          footerEl,
        )}
      <PublishSheet
        content={content}
        open={publishOpen}
        onOpenChange={setPublishOpen}
        onDone={(res) => qc.setQueryData(studioKeys.content(content.id), res)}
      />
      {confirm.node}
    </div>
  )
}

/** 复制到平台上自己发用的文案：标题、正文、话题，中间空一行 */
export function postText(c: Pick<Content, 'title' | 'body' | 'hashtags'>): string {
  const tags = (c.hashtags ?? []).map((t) => `#${t.replace(/^#/, '')}`).join(' ')
  return [c.title, c.body, tags].map((s) => (s ?? '').trim()).filter(Boolean).join('\n\n')
}

export function ContentDrawer({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { data, isLoading, error, refetch } = useContent(id)
  // 抽屉底部的固定槽：Body 把操作区画进这里（见文件头的说明）
  const [footerEl, setFooterEl] = useState<HTMLElement | null>(null)
  return (
    <Drawer open={id !== null} onOpenChange={(v) => !v && onClose()} title={data?.title || '内容'} widthClass="sm:w-[600px]" footer={data && !error ? <div ref={setFooterEl} /> : undefined}>
      {isLoading ? <PageLoading /> : error ? <ErrorState error={error} onRetry={() => void refetch()} /> : data ? <Body key={data.id} content={data} onClose={onClose} footerEl={footerEl} /> : null}
    </Drawer>
  )
}
