/**
 * 团队页：五个岗位加自己加的员工排成一条接力线，顺序就是一条内容走过的路（策划 → 创作 → 你来拍板 → 发布 → 获客）。
 * 每张卡片写着这一位此刻在做什么、今天做了多少、怎么干活。
 * 干法可以在这里改（普通模式的表单），也可以进高级模式看每一步、加自己的要求；每次改动都留记录，可以撤销。
 * 地址：/team?role=<岗位> 打开那个岗位的表单；/team?role=<岗位、员工 id 或 team>&advanced=1 是高级模式。
 */

import { useQueryClient } from '@tanstack/react-query'
import { History, MessageSquareText, Pause, Play, Plus } from 'lucide-react'
import { lazy, Suspense, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { PageHeader } from '@/components/shell/AppShell'
import { FirstPublishedMoment } from '@/components/studio/FirstPublished'
import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { Button, LinkButton } from '@/components/ui/button'
import { Tabs } from '@/components/ui/controls'
import { ErrorState, Skeleton, toast } from '@/components/ui/feedback'
import { useConfirm } from '@/components/ui/overlay'
import { api } from '@/lib/api'
import { showApiError, useAccounts, usePlatforms } from '@/lib/queries'
import { MAX_STAFF, type Role, type RoleKey, type Staff } from '@/lib/studio'
import { useTeam, useWorkflow } from '@/lib/studioQueries'

import { ReportTab } from './team/ReportTab'
import { RevisionDrawer } from './team/RevisionDrawer'
import { RoleCard, type RolePower } from './team/RoleCard'
import { RoleEditor } from './team/RoleEditors'
import {
  CARD_ROWS,
  configLine,
  isRoleKey,
  memberName,
  membersOf,
  refreshTeam,
  roleAction,
  roleCustomSteps,
  ROLE_GRID,
  roleGridClass,
  staffEffect,
  staffOf,
  staffSteps,
  useApplyOps,
  WHOLE_TEAM,
} from './team/shared'
import { StaffCard } from './team/StaffCard'
import { StaffSheet, type StaffSheetTarget } from './team/StaffSheet'
import { TeamChain } from './team/TeamChain'
import { UndoBar } from './team/UndoBar'

// 画布用到 React Flow，体积不小；只有进高级模式才加载，不拖慢团队页的首屏
const AdvancedMode = lazy(() => import('./team/canvas'))

/** 团队是什么，搭之前和搭好之后说的是同一句话 */
const TEAM_LINE = '四个 AI 岗位替你干活，你来拍板。'

/** 还没搭团队时，先让人看到会有哪几个岗位、各管什么。 */
const PREVIEW: { key: RoleKey; name: string; does: string }[] = [
  { key: 'planner', name: '策划', does: '每周排好选题' },
  { key: 'creator', name: '创作', does: '写文案，做图和视频' },
  { key: 'publisher', name: '发布', does: '按时发到你的账号' },
  { key: 'engager', name: '获客', does: '在评论区找想买的人' },
]

/** 策划、创作、发布停不了的原因（契约第 26.3 节：停掉其中一个，整条链就断了） */
const CANNOT_STOP: Partial<Record<RoleKey, string>> = {
  planner: '策划停了，创作就没有题目可写，后面的岗位都得跟着停。',
  creator: '创作停了，就没有内容可以确认、可以发。',
  publisher: '发布停了，做好的内容发不出去，前面的活就白干了。',
}

function TeamSkeleton() {
  return (
    <>
      <PageHeader title="团队" />
      <Skeleton className="mb-5 h-10 w-[148px] rounded-full" />
      <div className={ROLE_GRID} aria-label="正在加载团队">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className={`card p-5 ${CARD_ROWS}`}>
            <div className="flex flex-col items-center">
              <Skeleton className="h-16 w-16 rounded-full" />
              <Skeleton className="mt-3 h-5 w-16" />
              <Skeleton className="mt-2 h-5 w-20 rounded-full" />
            </div>
      <div>
              <Skeleton className="h-4 w-full" />
              <Skeleton className="mt-2 h-4 w-2/3" />
            </div>
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-[88px] w-full rounded-xl" />
            <Skeleton className="h-11 w-full rounded-xl" />
            <Skeleton className="h-8 w-full" />
          </div>
        ))}
      </div>
    </>
  )
}

function CanvasLoading() {
  return (
    <div role="status" aria-label="正在打开高级模式">
      <Skeleton className="h-8 w-40 rounded-full" />
      <Skeleton className="mt-4 h-12 w-72" />
      <Skeleton className="mt-5 h-[520px] w-full rounded-2xl" />
    </div>
  )
}

function NoTeam() {
  return (
    <>
      <PageHeader title="团队" subtitle={TEAM_LINE} />
      <section className="card flex flex-col items-center px-5 py-10 text-center lg:py-14">
        <ul className="grid w-full max-w-[640px] grid-cols-2 gap-x-4 gap-y-6 sm:grid-cols-4">
          {PREVIEW.map((p) => (
            <li key={p.key} className="flex flex-col items-center">
              <RoleAvatar role={p.key} size={64} />
              <div className="mt-2.5 text-[15px] font-bold leading-6 text-navy">{p.name}</div>
              <div className="text-[13px] leading-5 text-navy-2">{p.does}</div>
            </li>
          ))}
        </ul>
        <h2 className="sky-display mt-9 text-[22px] leading-8 text-navy">团队还没搭起来</h2>
        <p className="mt-2 max-w-[30em] text-[14px] leading-[22px] text-navy-2">
          去助手那里聊几句你的生意：卖什么、卖给谁、想在哪个平台做。定位清楚了，这几个岗位当场就能搭好。
        </p>
        <LinkButton to="/" size="lg" className="mt-6" icon={<MessageSquareText className="h-[18px] w-[18px]" />}>
          去和助手聊聊
        </LinkButton>
      </section>
    </>
  )
}

export default function Team() {
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const view = params.get('view') === 'report' ? 'report' : 'roles'
  const roleParam = params.get('role')
  const advanced = params.get('advanced') === '1'
  // 正在调整哪个岗位记在地址上：别处可以用 /team?role=engager 直接打开获客的设置
  const editing = !advanced && isRoleKey(roleParam) ? roleParam : null
  const { data: team, isLoading, error, refetch } = useTeam()
  const { data: wf } = useWorkflow()
  const { data: accounts } = useAccounts()
  const { data: platforms } = usePlatforms()
  const [historyOpen, setHistoryOpen] = useState(false)
  const [toggling, setToggling] = useState(false)
  const [staffSheet, setStaffSheet] = useState<StaffSheetTarget | null>(null)
  const confirm = useConfirm()
  const { apply, busy: applying } = useApplyOps()

  const paused = team?.workflow_status === 'paused'
  const missing = team?.workflow_status === 'none'
  const roles = useMemo(() => team?.roles ?? [], [team])
  const staff = useMemo(() => staffOf(team, wf), [team, wf])
  const members = useMemo(() => membersOf(roles, staff), [roles, staff])
  const full = staff.length >= MAX_STAFF

  // 这一屏的主按钮只有一个：先给等你拍板的内容，其次是卡住的岗位，再其次是等你确认的回复
  const primaryKey = useMemo(() => {
    if (paused) return null
    const pick =
      roles.find((r) => r.key === 'reviewer' && r.state === 'waiting') ??
      roles.find((r) => r.blocker) ??
      roles.find((r) => r.state === 'waiting' && roleAction(r))
    return pick?.key ?? null
  }, [roles, paused])

  /** 改地址上的参数。进高级模式是往前走一步（返回键能退出来），其余都是原地替换 */
  const patchParams = (patch: Record<string, string | null>, push = false) => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        for (const [k, v] of Object.entries(patch)) {
          if (v === null) next.delete(k)
          else next.set(k, v)
        }
        return next
      },
      { replace: !push },
    )
  }
  const setEditing = (key: RoleKey | null) => patchParams({ role: key, advanced: null })
  const openAdvanced = (target: string) => patchParams({ role: target, advanced: '1', view: null }, !advanced)
  const closeAdvanced = () => patchParams({ role: null, advanced: null })
  const setView = (v: string) => patchParams({ view: v === 'report' ? 'report' : null, role: null, advanced: null })

  const pauseNow = async (next: boolean) => {
    setToggling(true)
    try {
      await api.post(next ? '/workflow/pause' : '/workflow/resume')
      toast.success(next ? '团队已暂停' : '团队接着干活了')
      refreshTeam(qc)
    } catch (e) {
      showApiError(e)
    } finally {
      setToggling(false)
    }
  }

  const pauseEffects = (
    <>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li>不再出新选题、做新内容</li>
        <li>已经排好时间的内容不会发出去</li>
        <li>不再去评论区找客户、回复评论</li>
      </ul>
      <p className="mt-2">做好的内容、素材和记录都还在。随时可以恢复，恢复后接着干。</p>
    </>
  )

  const setPaused = async (next: boolean) => {
    if (next) {
      const ok = await confirm.ask({
        title: '暂停团队',
        body: (
          <>
            <p>暂停之后，团队会先停下这几件事：</p>
            {pauseEffects}
          </>
        ),
        confirmText: '暂停团队',
      })
      if (!ok) return
    }
    await pauseNow(next)
  }

  /** 岗位卡片右下角的按钮：获客和你来拍板能停，策划、创作、发布停不了（点了说明原因） */
  const powerOf = (r: Role): RolePower | null => {
    if (paused) return null
    if (r.key === 'engager') {
      if (r.config?.enabled === false) {
        return { label: '让它替我做', tone: 'start', onClick: () => void apply([{ op: 'set', path: 'engage.enabled', value: true }]) }
      }
      return {
        label: '停用',
        tone: 'stop',
        onClick: async () => {
          const ok = await confirm.ask({
            title: '停用获客',
            body: '停用之后，不再去评论区找客户，也不再起草回复。已经找到的客人和记录都还在，随时可以再打开。',
            confirmText: '停用获客',
          })
          if (ok) void apply([{ op: 'set', path: 'engage.enabled', value: false }])
        },
      }
    }
    if (r.key === 'reviewer') {
      if (r.config?.mode === 'auto') {
        return { label: '改回我来拍板', tone: 'start', onClick: () => void apply([{ op: 'set', path: 'review.mode', value: 'manual' }]) }
      }
      return {
        label: '让它替我做',
        tone: 'stop',
        onClick: async () => {
          const ok = await confirm.ask({
            title: '以后不用你拍板，做好就直接发',
            body: (
              <>
                <p>这等于停用「你来拍板」这一岗：检查没问题的内容会直接排期发出去，不再等你确认。</p>
                <p className="mt-2 font-semibold text-navy">发出去之后撤不回来，想清楚再开。</p>
                <p className="mt-2">随时可以在这张卡片上改回来。</p>
              </>
            ),
            confirmText: '让它替我做',
          })
          if (ok) void apply([{ op: 'set', path: 'review.mode', value: 'auto' }])
        },
      }
    }
    return {
      label: '停用',
      tone: 'stop',
      onClick: async () => {
        const ok = await confirm.ask({
          title: `${r.name}不能单独停用`,
          body: (
            <>
              <p>{CANNOT_STOP[r.key]}</p>
              <p className="mt-2">想让团队先停下来，可以暂停整个团队。暂停之后：</p>
              {pauseEffects}
            </>
          ),
          confirmText: '暂停整个团队',
        })
        if (ok) void pauseNow(true)
      },
    }
  }

  const toggleStaff = (s: Staff, enabled: boolean) => void apply([{ op: 'set', path: `staff.${s.id}.enabled`, value: enabled }])

  const removeStaff = async (s: Staff) => {
    const steps = staffSteps(s.id, team, wf).total
    const followed = staff.some((x) => x.after === s.id)
    const ok = await confirm.ask({
      title: `撤掉员工「${s.name}」`,
      body: (
        <>
          <p>
            {steps ? `它的 ${steps} 条要求会一起删除。` : '它还没有要求，撤掉不影响别的岗位。'}
            {followed && '排在它后面的员工会改接到它前面那一位后面。'}
          </p>
          <p className="mt-2">撤掉之后想找回来，可以马上点「撤销」，或者到「改动记录」里撤销。</p>
        </>
      ),
      danger: true,
      confirmText: '撤掉',
    })
    if (ok) void apply([{ op: 'remove', path: 'staff', value: s.id }])
  }

  if (isLoading) return <TeamSkeleton />
  if (error) {
    return (
      <>
        <PageHeader title="团队" />
        <ErrorState error={error} onRetry={() => void refetch()} />
      </>
    )
  }
  if (missing || !team) return <NoTeam />

  const overlays = (
    <>
      {staffSheet && <StaffSheet key={staffSheet.mode === 'edit' ? staffSheet.id : `add:${staffSheet.after}`} target={staffSheet} members={members} staff={staff} onClose={() => setStaffSheet(null)} />}
      <RevisionDrawer open={historyOpen} onOpenChange={setHistoryOpen} />
      <UndoBar />
      {confirm.node}
    </>
  )

  if (advanced) {
    return (
      <>
        <Suspense fallback={<CanvasLoading />}>
          <AdvancedMode
            team={team}
            wf={wf}
            target={roleParam || WHOLE_TEAM}
            members={members}
            staff={staff}
            accounts={accounts}
            platforms={platforms}
            paused={paused}
            onSwitch={openAdvanced}
            onExit={closeAdvanced}
            onAddStaff={(after) => setStaffSheet({ mode: 'add', after })}
            onEditStaff={(id) => setStaffSheet({ mode: 'edit', id })}
            onHistory={() => setHistoryOpen(true)}
          />
        </Suspense>
        {overlays}
      </>
    )
  }

  return (
    <>
      <FirstPublishedMoment />
      <PageHeader
        title="团队"
        subtitle={`${TEAM_LINE}想改干法点「调整」，也可以加自己的员工。`}
        actions={
          <>
            <Button variant="outline" icon={<History className="h-4 w-4" />} onClick={() => setHistoryOpen(true)}>
              改动记录
            </Button>
            {!paused && (
              <Button variant="ghost" icon={<Pause className="h-4 w-4" />} loading={toggling} onClick={() => void setPaused(true)}>
                暂停团队
              </Button>
            )}
          </>
        }
      />

      {paused && (
        <section role="status" className="card mb-5 flex flex-wrap items-center gap-x-4 gap-y-3 p-4 lg:px-5">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-ground-2 text-navy-2" aria-hidden>
            <Pause className="h-5 w-5" />
          </span>
          <div className="min-w-0 flex-1 basis-[260px]">
            <h2 className="text-[16px] font-bold leading-6 text-navy">团队暂停中</h2>
            <p className="text-[14px] leading-[22px] text-navy-2">
              现在不做新内容，排好的不会发，也不去找客户。内容和记录都还在，恢复后接着干。
            </p>
          </div>
          <Button icon={<Play className="h-4 w-4" />} loading={toggling} onClick={() => void setPaused(false)}>
            恢复团队
          </Button>
        </section>
      )}

      <Tabs
        className="mb-5"
        value={view}
        onChange={setView}
        items={[
          { value: 'roles', label: '岗位' },
          { value: 'report', label: '战报' },
        ]}
      />

      {view === 'report' ? (
        <ReportTab />
      ) : (
        <>
          <TeamChain
            members={members}
            paused={paused}
            full={full}
            activeSteps={(id) => staffSteps(id, team, wf).active}
            onPick={(m) => (m.kind === 'role' ? setEditing(m.id) : setStaffSheet({ mode: 'edit', id: m.id }))}
            onInsert={(after) => setStaffSheet({ mode: 'add', after })}
            onAdd={() => setStaffSheet({ mode: 'add', after: 'creator' })}
          />

          {/* 手机上没有上面那条接力线：卡片从上到下就是一条链，加号在卡片之间 */}
          <div className="mb-4 flex items-center justify-between gap-3 sm:hidden">
            <p className="min-w-0 text-[13px] leading-5 text-navy-2">
              {full ? `最多加 ${MAX_STAFF} 个员工，已经加满了。` : '点两张卡片之间的加号，可以在那里加一个自己的员工。'}
            </p>
            {!full && (
              <Button variant="secondary" size="sm" icon={<Plus className="h-4 w-4" />} onClick={() => setStaffSheet({ mode: 'add', after: 'creator' })}>
                加一个员工
              </Button>
            )}
          </div>

          <ol className={roleGridClass(members.length)}>
            {members.map((m, i) => {
              const last = i === members.length - 1
              const insert = full ? undefined : () => setStaffSheet({ mode: 'add', after: m.id })
              if (m.kind === 'role') {
                const r = m.role
                return (
                  <RoleCard
                    key={r.key}
                    role={r}
                    index={i}
                    total={members.length}
                    last={last}
                    paused={paused}
                    summary={configLine(r.key, wf, accounts, platforms)}
                    primary={primaryKey === r.key}
                    power={powerOf(r)}
                    customActive={roleCustomSteps(r.key, team, wf).active}
                    onAdjust={() => setEditing(r.key)}
                    onAdvanced={() => openAdvanced(r.key)}
                    onInsertAfter={insert}
                  />
                )
              }
              const s = m.staff
              const effect = staffEffect(s.id, staff)
              return (
                <StaffCard
                  key={s.id}
                  staff={s}
                  index={i}
                  total={members.length}
                  last={last}
                  paused={paused}
                  afterName={memberName(members[i - 1]?.id ?? s.after, staff)}
                  effect={effect.text}
                  noteOnly={effect.noteOnly}
                  steps={staffSteps(s.id, team, wf)}
                  busy={applying}
                  onToggle={(v) => toggleStaff(s, v)}
                  onEdit={() => setStaffSheet({ mode: 'edit', id: s.id })}
                  onRemove={() => void removeStaff(s)}
                  onAdvanced={() => openAdvanced(s.id)}
                  onInsertAfter={insert}
                />
              )
            })}
        </ol>
        </>
      )}

      {editing && wf && view === 'roles' && (
        <RoleEditor
          key={editing}
          roleKey={editing}
          wf={wf}
          accounts={accounts}
          platforms={platforms}
          onClose={() => setEditing(null)}
          onAdvanced={() => openAdvanced(editing)}
        />
      )}
      {overlays}
    </>
  )
}
