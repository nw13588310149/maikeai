import { MessageSquareText } from 'lucide-react'
import { useState } from 'react'

import { ChecklistView } from '@/components/studio/cards'
import { ContentDrawer } from '@/components/studio/ContentDrawer'
import { LinkButton } from '@/components/ui/button'
import { CardSkeleton, EmptyState, Skeleton } from '@/components/ui/feedback'
import { useAuth } from '@/lib/auth'
import { useChecklist, useTeam } from '@/lib/studioQueries'

import { HealthCard } from './overview/HealthCard'
import { BlockError, firstLoading } from './overview/parts'
import { PendingCard } from './overview/PendingCard'
import { QuotaCard } from './overview/QuotaCard'
import { ReportPanel } from './overview/ReportPanel'
import { TeamRelay } from './overview/TeamRelay'
import { Greeting, TodayHero } from './overview/TodayHero'

/** 宽屏两栏：左宽右窄。两栏各按自己的内容高度排（items-start），不互相撑高，免得卡片下半截空着。 */
const TWO_COL = 'lg:grid lg:grid-cols-[minmax(0,1fr)_320px] lg:items-start xl:grid-cols-[minmax(0,1fr)_340px]'

/** 团队还没搭：这一页没东西可看，引导回助手，不摆一堆空卡片。 */
function Setup({ name }: { name: string }) {
  return (
    <div className="space-y-5">
      <Greeting name={name} />
      <section aria-label="先搭团队" className="card px-5 py-6 lg:py-12">
        <EmptyState
          size="lg"
          icon={<MessageSquareText />}
          title="团队还没搭起来"
          desc="和助手聊几句你的生意，它会把策划、创作、发布、获客这几个岗位搭好。搭好之后，这里每天告诉你三件事：今天最该做什么、团队做了什么、有什么等你拍板。"
          action={
            <LinkButton to="/" size="lg">
              去和助手聊聊
            </LinkButton>
          }
        />
      </section>
    </div>
  )
}

function PageSkeleton() {
  return (
    <div className="space-y-5" role="status" aria-label="加载中">
      <div className="space-y-2.5">
        <Skeleton className="h-4 w-48" />
        <Skeleton className="h-9 w-[min(320px,80%)]" />
        <Skeleton className="h-4 w-[min(420px,95%)]" />
      </div>
      <div className={`flex flex-col gap-5 ${TWO_COL}`}>
        <Skeleton className="h-[212px] rounded-2xl lg:col-span-2" />
        <CardSkeleton rows={3} />
        <div className="space-y-5">
          <Skeleton className="h-[88px] rounded-2xl" />
          <Skeleton className="h-[116px] rounded-2xl" />
        </div>
      </div>
    </div>
  )
}

/**
 * 商家端总览：每天打开来看的第一屏，回答三件事：今天最该做的一件事、团队今天做了什么、有什么在等我。
 *
 * 版式：战报横跨在上；下面左宽右窄，左边是等你拍板，右边一列是启动清单、账号和脉客助手、AI 额度；
 * 团队接力要排开五个以上的人，横跨在最下面。
 * 手机单栏，顺序是：这一件事、战报、等你拍板、启动清单、团队接力、账号、额度。右边那一列在手机上用
 * `display: contents` 拆开，再用 order 排出这个顺序（清单要紧跟在等你拍板后面，账号和额度排在接力后面）。
 *
 * 每个区块自己取数（契约第 25.3 节列的已有接口）、自己处理加载和出错，互不影响。
 */
export default function Overview() {
  const { user } = useAuth()
  const teamQ = useTeam()
  const checklistQ = useChecklist()
  const [previewId, setPreviewId] = useState<number | null>(null)

  const checklist = checklistQ.data
  const unfinished = !!checklist && checklist.done < checklist.total
  // 团队搭没搭：以 /team 为准；它还没回来（或出错）时，看启动清单里「搭建团队」那一步
  const built = teamQ.data ? teamQ.data.workflow_status !== 'none' : checklist?.steps.find((s) => s.key === 'team')?.done

  let body
  if (built === undefined && (firstLoading(teamQ) || firstLoading(checklistQ))) {
    // 还不知道团队搭没搭，先给骨架，免得先闪一屏空卡片再换成引导
    body = <PageSkeleton />
  } else if (built === false) {
    body = <Setup name={user?.nickname || user?.username || ''} />
  } else {
    body = (
      <div className="space-y-5">
        <TodayHero onPreview={setPreviewId} />
        <div className={`flex flex-col gap-5 ${TWO_COL}`}>
          <ReportPanel className="order-1 lg:col-span-2" />
          <PendingCard className="order-2" onPreview={setPreviewId} />
          <div className="contents lg:order-3 lg:flex lg:min-w-0 lg:flex-col lg:gap-5">
            {unfinished && <ChecklistView className="order-3 p-5" checklist={checklist} quiet />}
            {!checklist && !!checklistQ.error && (
              <section aria-label="启动清单" className="card order-3 p-5">
                <BlockError what="启动清单" error={checklistQ.error} onRetry={() => void checklistQ.refetch()} />
              </section>
            )}
            <HealthCard className="order-5" />
            <QuotaCard className="order-6" />
          </div>
          <TeamRelay className="order-4 lg:col-span-2" />
        </div>
      </div>
    )
  }

  return (
    <>
      <h1 className="sr-only">总览</h1>
      {body}
      <ContentDrawer id={previewId} onClose={() => setPreviewId(null)} />
    </>
  )
}
