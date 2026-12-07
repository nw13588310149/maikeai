/**
 * 登录、注册、协议页共用的外框：一整屏的晴空，上面浮着一块磨砂玻璃面板。
 * 做法参照 iOS：天气里的天空和材质、设置里的分组列表、分段控件、大标题。
 * 登录和注册共用一个外框（AuthShell），来回切换时天空和面板不重建，只换里面的表单。
 */

import { ArrowLeft } from 'lucide-react'
import {
  forwardRef,
  Suspense,
  useEffect,
  useRef,
  type CSSProperties,
  type FormEvent,
  type InputHTMLAttributes,
  type ReactNode,
} from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'

import { BrandMark } from '@/components/brand/BrandMark'
import { RoleAvatar } from '@/components/studio/RoleAvatar'
import { useSite } from '@/lib/auth'
import { cn } from '@/lib/cn'
import { DAY_SAMPLE } from '@/pages/sky/samples'
import { SampleTag } from '@/pages/sky/ui'

/** 天空本身：渐变、暖光、四团云。固定铺满，内容在它上面滚动。 */
function Sky() {
  const cloud = (style: CSSProperties) => <div className="auth-cloud" style={style} />
  return (
    <div className="auth-sky" aria-hidden>
      {cloud({ left: '-10vw', bottom: '-14vh', width: '70vw', height: '34vh', opacity: 0.95 })}
      {cloud({ right: '-12vw', bottom: '-10vh', width: '62vw', height: '30vh', opacity: 0.9, animationDuration: '58s', animationDirection: 'alternate-reverse' })}
      {cloud({ left: '22vw', bottom: '7vh', width: '44vw', height: '16vh', opacity: 0.55, animationDuration: '70s' })}
      {cloud({ right: '6vw', top: '24vh', width: '26vw', height: '7vh', opacity: 0.32, animationDuration: '84s', animationDirection: 'alternate-reverse' })}
    </div>
  )
}

/** 鼠标移动时，漂着的小组件跟着轻轻错开一点，有前后层次。触屏和「减少动态效果」下不启用。 */
function useParallax<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  useEffect(() => {
    const el = ref.current
    if (!el || !window.matchMedia('(pointer: fine)').matches || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    let frame = 0
    const onMove = (e: PointerEvent) => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        el.style.setProperty('--mx', ((e.clientX / window.innerWidth) * 2 - 1).toFixed(3))
        el.style.setProperty('--my', ((e.clientY / window.innerHeight) * 2 - 1).toFixed(3))
      })
    }
    window.addEventListener('pointermove', onMove, { passive: true })
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('pointermove', onMove)
    }
  }, [])
  return ref
}

/** 小组件的位移：depth 越大离得越近，动得越多。 */
const drift = (depth: number): CSSProperties => ({
  translate: `calc(var(--mx, 0) * ${depth}px) calc(var(--my, 0) * ${depth}px)`,
})

/**
 * 两边漂着的四个小组件：登录后会看到的东西（战报、团队、等你拍板、获客）。
 * 内容是示例，每块都标了「示例」；纯装饰，读屏跳过。只在够宽的屏幕上出现。
 */
function Widgets() {
  const d = DAY_SAMPLE
  const pending = d.pending[0]
  return (
    <div className="pointer-events-none absolute inset-0 hidden select-none xl:block" aria-hidden>
      <div className="absolute left-[6%] top-[19%] w-[264px]" style={drift(14)}>
        <div className="auth-tile auth-float rounded-[26px] p-5">
          <div className="flex items-center justify-between">
            <span className="text-[13px] font-semibold text-navy-2">今日战报</span>
            <SampleTag />
          </div>
          <p className="mt-3 text-[15px] font-semibold leading-7 text-navy">
            做好 <span className="sky-num text-[30px] leading-none text-brand">{d.produced}</span> 条，发出{' '}
            <span className="sky-num text-[30px] leading-none text-brand">{d.published}</span> 条
          </p>
          <p className="mt-1.5 text-[13px] text-navy-2">替你省下{d.savedLabel}</p>
        </div>
      </div>

      <div className="absolute left-[10%] top-[60%] w-[216px]" style={drift(24)}>
        <div className="auth-tile auth-float rounded-[26px] p-4" style={{ animationDuration: '10s', animationDelay: '-3s' }}>
          <div className="flex -space-x-2.5">
            {(['planner', 'creator', 'publisher', 'engager'] as const).map((r) => (
              <RoleAvatar key={r} role={r} size={40} className="ring-2 ring-white" />
            ))}
          </div>
          <p className="mt-3 text-[14px] font-semibold text-navy">策划、创作、发布、获客</p>
          <p className="mt-0.5 flex items-center gap-1.5 text-[13px] text-navy-2">
            <span className="h-1.5 w-1.5 rounded-full bg-brand" />
            四个岗位在干活
          </p>
        </div>
      </div>

      <div className="absolute right-[5%] top-[24%] w-[272px]" style={drift(20)}>
        <div className="auth-tile auth-float rounded-[26px] p-4" style={{ animationDuration: '9s', animationDelay: '-5s' }}>
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-[13px] font-semibold text-sun-deep">
              <span className="h-2 w-2 rounded-full bg-sun" />
              等你拍板
            </span>
            <SampleTag />
          </div>
          <div className="mt-3 flex items-center gap-3">
            <img src={pending.image} alt="" className="h-14 w-14 shrink-0 rounded-xl object-cover" />
            <div className="min-w-0">
              <p className="line-clamp-2 text-[14px] font-semibold leading-5 text-navy">{pending.title}</p>
              <p className="mt-1 text-[12px] text-navy-2">{pending.meta}</p>
            </div>
          </div>
          <div className="mt-3 flex h-9 items-center justify-center rounded-full bg-brand text-[14px] font-semibold text-white">确认发布</div>
        </div>
      </div>

      <div className="absolute right-[9%] top-[63%] w-[236px]" style={drift(10)}>
        <div className="auth-tile auth-float rounded-[26px] p-4" style={{ animationDuration: '11s', animationDelay: '-7s' }}>
          <div className="flex items-center gap-2.5">
            <RoleAvatar role="engager" size={36} />
            <div className="min-w-0 flex-1">
              <p className="text-[13px] font-semibold text-navy">获客</p>
              <p className="text-[12px] text-navy-2">{d.feed[3].time}</p>
            </div>
            <SampleTag />
          </div>
          <p className="mt-2.5 text-[14px] leading-[22px] text-navy">{d.feed[3].text}</p>
        </div>
      </div>
    </div>
  )
}

/** 天空 + 顶栏 + 底部链接。中间放什么由调用方决定。 */
function Scene({ children, widgets, back }: { children: ReactNode; widgets?: boolean; back?: ReactNode }) {
  const { data: site } = useSite()
  const brand = site?.brand?.name || '脉客星球'
  const ref = useParallax<HTMLDivElement>()
  return (
    <div ref={ref} className="relative min-h-screen">
      <Sky />
      {widgets && <Widgets />}
      <div className="relative z-10 flex min-h-[100dvh] flex-col">
        <header className="flex h-16 shrink-0 items-center justify-between px-5 sm:px-8" style={{ marginTop: 'var(--safe-top)' }}>
          <Link to="/" className="flex items-center gap-2.5 rounded-full" aria-label={`${brand} 首页`}>
            <BrandMark size={30} tone="field" />
            <span className="sky-display text-[20px] leading-none text-white">{brand}</span>
          </Link>
          {back ?? (
            <Link
              to="/welcome"
              className="hit inline-flex h-9 items-center gap-1 rounded-full bg-white/75 pl-3 pr-4 text-[14px] font-medium text-navy backdrop-blur-md hover:bg-white"
            >
              <ArrowLeft className="h-4 w-4" aria-hidden />
              <span>产品介绍</span>
            </Link>
          )}
        </header>
        <main className="flex flex-1 items-center justify-center px-4 pb-6 pt-2 sm:px-6">{children}</main>
        <footer className="flex shrink-0 flex-wrap items-center justify-center gap-x-4 gap-y-1 px-4 pb-5 text-[13px] text-navy-2">
          <Link to="/agreement/user" className="hit hover:text-navy">用户协议</Link>
          <Link to="/agreement/privacy" className="hit hover:text-navy">隐私政策</Link>
          <Link to="/help" className="hit hover:text-navy">帮助与客服</Link>
        </footer>
      </div>
    </div>
  )
}

/** 登录 / 注册的外框（路由用）。面板顶上是分段控件，下面是各自的表单。 */
export function AuthShell() {
  const loc = useLocation()
  const onRegister = loc.pathname.startsWith('/register')
  const tab = (to: string, label: string, active: boolean) => (
    <Link
      to={{ pathname: to, search: loc.search }}
      replace
      aria-current={active ? 'page' : undefined}
      className={cn(
        'relative z-10 flex h-9 items-center justify-center rounded-full text-[15px] transition-colors duration-200',
        active ? 'font-semibold text-navy' : 'text-navy-2 hover:text-navy',
      )}
    >
      {label}
    </Link>
  )
  return (
    <Scene widgets>
      <section className="auth-glass w-full max-w-[440px] animate-sky-rise rounded-[32px] p-6 sm:p-8">
        <nav aria-label="登录或注册" className="relative grid grid-cols-2 rounded-full bg-navy/[0.07] p-1">
          <span
            aria-hidden
            className={cn(
              'absolute left-1 top-1 h-9 w-[calc(50%-4px)] rounded-full bg-white shadow-[0_1px_3px_rgb(14_26_51/0.14),0_3px_10px_-4px_rgb(14_26_51/0.18)] transition-transform duration-300 ease-out',
              onRegister && 'translate-x-full',
            )}
          />
          {tab('/login', '登录', !onRegister)}
          {tab('/register', '注册', onRegister)}
        </nav>
        <div key={onRegister ? 'register' : 'login'} className="animate-sky-swap pt-7">
          <Suspense fallback={<div className="h-[300px]" aria-busy />}>
            <Outlet />
          </Suspense>
        </div>
      </section>
    </Scene>
  )
}

/** 协议这类只读页面：同一片天空，一块更宽的面板。 */
export function AuthReader({ children, back }: { children: ReactNode; back?: ReactNode }) {
  return (
    <Scene back={back}>
      <section className="auth-glass w-full max-w-[720px] animate-sky-rise rounded-[32px] p-6 sm:p-10">{children}</section>
    </Scene>
  )
}

/** 大标题和一句说明。 */
export function AuthTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-6">
      <h1 className="sky-display text-[30px] leading-[38px] text-navy">{title}</h1>
      {children && <p className="mt-2 text-[15px] leading-6 text-navy-2">{children}</p>}
    </div>
  )
}

export function AuthForm({ onSubmit, children }: { onSubmit: (e: FormEvent) => void; children: ReactNode }) {
  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {children}
    </form>
  )
}

/**
 * 分组列表：几行输入框装在一个圆角容器里，行与行之间一条细线（iOS 设置的样子）。
 * `errors` 里非空的句子显示在分组下面；`note` 是分组下面的说明。
 */
export function AuthGroup({
  children,
  errors = [],
  note,
  id,
}: {
  children: ReactNode
  errors?: (string | null | undefined)[]
  note?: ReactNode
  id?: string
}) {
  const shown = errors.filter((e): e is string => !!e)
  return (
    <div>
      <div className="divide-y divide-navy/[0.08] rounded-2xl bg-white/85 shadow-[inset_0_0_0_1px_rgb(14_26_51/0.08)]">{children}</div>
      {shown.length > 0 ? (
        <div id={id} role="alert" className="mt-2 space-y-0.5 px-4 text-[13px] leading-5 text-danger-deep">
          {shown.map((e) => (
            <p key={e}>{e}</p>
          ))}
        </div>
      ) : note ? (
        <p id={id} className="mt-2 px-4 text-[13px] leading-5 text-navy-2">{note}</p>
      ) : null}
    </div>
  )
}

/** 分组里的一行：左边是标签，中间是输入框，右边可以放一个小东西（显示密码、验证码图）。 */
export function AuthRow({
  label,
  htmlFor,
  invalid,
  trailing,
  children,
}: {
  label: string
  htmlFor: string
  invalid?: boolean
  trailing?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="flex min-h-[52px] items-center gap-2 pl-4 pr-2 transition-shadow duration-150 first:rounded-t-2xl last:rounded-b-2xl focus-within:bg-white focus-within:shadow-[inset_0_0_0_2px_#1f5eff]">
      <label htmlFor={htmlFor} className={cn('w-[4.2em] shrink-0 text-[15px] font-medium', invalid ? 'text-danger-deep' : 'text-navy')}>
        {label}
      </label>
      {children}
      {trailing}
    </div>
  )
}

/** 行里的输入框：没有边框，字号 16（手机上聚焦不会放大页面）。聚焦的样子由整行来表现。 */
export const AuthInput = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }>(
  function AuthInput({ className, invalid, ...rest }, ref) {
    return (
      <input
        ref={ref}
        aria-invalid={invalid || undefined}
        className={cn(
          'h-[52px] min-w-0 flex-1 bg-transparent pr-2 text-[16px] text-navy outline-none placeholder:text-navy-3',
          className,
        )}
        {...rest}
      />
    )
  },
)

/** 表单上方的一条提示：出错（红）或需要留意（橙）。 */
export function AuthAlert({ tone = 'error', children }: { tone?: 'error' | 'warning'; children: ReactNode }) {
  return (
    <div
      role="alert"
      className={cn(
        'rounded-2xl px-4 py-3 text-[14px] leading-[22px]',
        tone === 'error' ? 'bg-danger-wash text-danger-deep' : 'bg-sun-tint text-sun-deep',
      )}
    >
      {children}
    </div>
  )
}
