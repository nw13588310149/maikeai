/**
 * 助手页：常规的对话界面。左边对话列表，右边对话区（消息、输入框）。
 * 对话区用 assistant-ui 搭（pages/assistant/），消息状态仍然在 lib/chat.ts。
 * 当前对话写在地址里（/?thread={id}，契约第 25.1 节），刷新不丢；不带参数就是主对话。
 */

import { MessagesSquare } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { FirstPublishedMoment } from '@/components/studio/FirstPublished'
import { Button } from '@/components/ui/button'
import { Empty, ErrorState, PageLoading, toast } from '@/components/ui/feedback'
import { Drawer, useConfirm } from '@/components/ui/overlay'
import { ApiError, isNotOpen, NOT_OPEN_TEXT } from '@/lib/api'
import { useAssistantChat } from '@/lib/chat'
import { showApiError, useWorkspace } from '@/lib/queries'
import type { Thread } from '@/lib/studio'
import { useCreateThread, useDeleteThread, useRenameThread, useThreads } from '@/lib/threads'

import { AssistantRuntime } from './assistant/runtime'
import { ThreadView } from './assistant/Thread'
import { ThreadList } from './assistant/ThreadList'

/** 对话区顶上那一条：手机上打开列表的按钮、当前对话的标题、剩余的 AI 额度 */
function Header({ title, onOpenList }: { title: string; onOpenList: () => void }) {
  const { data: ws } = useWorkspace()
  const sub = ws?.subscription
  const left = sub ? Math.max(0, sub.ai_units - sub.ai_used) : null
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 px-3 lg:h-11 lg:px-8">
      <button
        type="button"
        aria-label="对话列表"
        title="对话列表"
        onClick={onOpenList}
        className="pressable hit flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-navy-2 hover:bg-ground-2 hover:text-navy lg:hidden cursor-pointer"
      >
        <MessagesSquare className="h-5 w-5" aria-hidden />
      </button>
      <h1 className="sky-display min-w-0 flex-1 truncate text-[18px] leading-7 text-navy lg:text-[20px]">{title}</h1>
      {left !== null && (
        <Link
          to="/plan"
          title="看套餐与用量"
          className="pressable hit tech-mono flex h-7 shrink-0 items-center gap-1.5 rounded-full bg-white px-2.5 ring-1 ring-inset ring-mist hover:text-brand-deep hover:ring-brand"
        >
          AI 额度 <span className="text-navy">{left.toLocaleString('zh-CN')}</span>
        </Link>
      )}
    </header>
  )
}

export default function Assistant() {
  const [params, setParams] = useSearchParams()
  const confirm = useConfirm()
  const { data: ws } = useWorkspace()
  const [listOpen, setListOpen] = useState(false)

  // 主对话的状态和外壳里的 AssistantProvider 是同一份（同一个缓存、同一个流），所以切到别的页面再回来不会丢
  const main = useAssistantChat()
  const mainId = main.state?.session_id ?? null
  const wanted = Number(params.get('thread')) || null
  // 地址里写的是主对话的 id，或者没写：都是主对话
  const otherId = wanted && mainId !== null && wanted !== mainId ? wanted : null
  const other = useAssistantChat(otherId)
  const chat = otherId === null ? main : other

  const ready = main.state?.phase === 'ready'
  const threadsQuery = useThreads(!!main.state)
  const notOpen = isNotOpen(threadsQuery.error)
  const create = useCreateThread()
  const rename = useRenameThread()
  const remove = useDeleteThread()

  // 列表接口还没上线（真实后端这一轮没有）时，只显示主对话这一条
  const mainRow: Thread | null = main.state
    ? { id: main.state.session_id, title: '主对话', is_main: true, phase: main.state.phase, last_text: '', updated_at: '' }
    : null
  const threads = threadsQuery.data ?? (mainRow ? [mainRow] : [])
  const current = threads.find((t) => (otherId === null ? t.is_main : t.id === otherId))
  const title = current?.is_main || otherId === null ? '主对话' : current?.title || '新对话'

  const goto = (id: number | null) => {
    const next = new URLSearchParams(params)
    if (id === null || id === mainId) next.delete('thread')
    else next.set('thread', String(id))
    setParams(next)
    setListOpen(false)
  }

  // 地址里的对话不存在了（被删了，或者功能还没开放）：回到主对话
  const otherMissing = otherId !== null && other.loadError instanceof ApiError && other.loadError.status === 404
  useEffect(() => {
    if (!otherMissing) return
    toast('这条对话不在了，回到主对话')
    const next = new URLSearchParams(params)
    next.delete('thread')
    setParams(next, { replace: true })
  }, [otherMissing]) // eslint-disable-line react-hooks/exhaustive-deps

  const onCreate = () => {
    // 已经在一条还没说话的新对话里，就不再多开一条
    if (otherId !== null && other.state && !other.state.messages.some((m) => m.role === 'user')) {
      setListOpen(false)
      return
    }
    create.mutate(
      {},
      {
        onSuccess: (state) => goto(state.session_id),
        onError: (e) => (isNotOpen(e) ? toast(`${NOT_OPEN_TEXT}：现在只有主对话这一条`) : showApiError(e)),
      },
    )
  }

  const onRename = (t: Thread, next: string) => rename.mutate({ id: t.id, title: next }, { onError: showApiError })

  const onDelete = async (t: Thread) => {
    const ok = await confirm.ask({
      title: '删除这条对话',
      body: `「${t.title}」里的聊天记录会一起删掉，不能恢复。在这条对话里对团队做过的修改不受影响。`,
      danger: true,
      confirmText: '删除',
    })
    if (!ok) return
    remove.mutate(t.id, {
      onSuccess: () => {
        toast.success('对话已删除')
        if (t.id === otherId) goto(null)
      },
      onError: showApiError,
    })
  }

  if (!main.state) {
    if (main.loadError) {
      return (
        <div className="px-4 pt-20">
          <ErrorState error={main.loadError} onRetry={main.reload} />
        </div>
      )
    }
    return (
      <div className="px-4 pt-6 lg:px-8">
        <PageLoading />
      </div>
    )
  }

  const createHint = !ready ? '先把团队搭好，就能开新的对话' : notOpen ? `${NOT_OPEN_TEXT}，现在只有主对话` : undefined
  const list = (
    <ThreadList
      threads={threads}
      loading={threadsQuery.isLoading}
      activeId={otherId ?? mainId}
      canCreate={ready && !notOpen}
      createHint={createHint}
      creating={create.isPending}
      onCreate={onCreate}
      onSelect={(t) => goto(t.is_main ? null : t.id)}
      onRename={onRename}
      onDelete={(t) => void onDelete(t)}
    />
  )

  const shopName = ws?.name && ws.name !== '我的工作区' ? ws.name : chat.state?.profile?.brand_name || ''

  return (
    <div className="flex min-h-0 flex-1 lg:gap-2 lg:py-4 lg:pl-5">
      <FirstPublishedMoment />
      {confirm.node}
      <aside className="tech-panel hidden w-[260px] shrink-0 flex-col lg:flex">{list}</aside>
      <Drawer open={listOpen} onOpenChange={setListOpen} title="对话" widthClass="sm:w-[360px]">
        <div className="-mx-5 -mt-1 flex min-h-0 flex-col">{list}</div>
      </Drawer>

      <section className="flex min-h-0 min-w-0 flex-1 flex-col" aria-label={title}>
        {otherId !== null && !other.state ? (
          other.loadError && !otherMissing ? (
            <div className="px-4 pt-16">
              <ErrorState error={other.loadError} onRetry={other.reload} />
            </div>
          ) : otherMissing ? (
            <Empty title="这条对话不在了" desc="可能已经删除。" action={<Button variant="secondary" onClick={() => goto(null)}>回到主对话</Button>} className="pt-20" />
          ) : (
            <div className="px-4 pt-6 lg:px-8">
              <PageLoading />
            </div>
          )
        ) : (
          // 换一条对话就换一个运行时：输入框里的字、选好的图不带到别的对话里
          <AssistantRuntime key={otherId ?? 'main'} chat={chat}>
            <ThreadView shopName={shopName} header={<Header title={title} onOpenList={() => setListOpen(true)} />} />
          </AssistantRuntime>
        )}
      </section>
    </div>
  )
}
