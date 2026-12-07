/** 页面出错时的兜底：只换掉出错的那一块，不让整个应用变成白屏。换到别的页面后自动恢复。 */
import { useQueryClient } from '@tanstack/react-query'
import { AlertCircle, RefreshCw } from 'lucide-react'
import { Component, type ErrorInfo, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'

import { Button, buttonClass } from '@/components/ui/button'
import { Empty } from '@/components/ui/feedback'
import { hardReload } from '@/lib/version'

export function isChunkError(error: unknown): boolean {
  const message = String((error as { message?: unknown } | null)?.message ?? error)
  return /dynamically imported module|Importing a module script failed|Unable to preload CSS|\/assets\/\S+\.(?:js|css)/i.test(message)
}

interface Props {
  resetKey?: unknown
  onRetry?: () => void
  children: ReactNode
}

interface State { failed: boolean; error: unknown; resetKey: unknown }

/** 整页出错时的样子：居中，一个红底块图标，一句人话，下面是出路。 */
function Fallback({ title, desc, action }: { title: string; desc: string; action: ReactNode }) {
  return (
    <div className="flex min-h-[70vh] items-center justify-center px-4 py-10" role="alert">
      <Empty size="lg" tone="danger" icon={<AlertCircle />} title={title} desc={desc} action={action} />
    </div>
  )
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { failed: false, error: null, resetKey: this.props.resetKey }

  static getDerivedStateFromError(error: unknown): Partial<State> {
    return { failed: true, error }
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    return props.resetKey === state.resetKey ? null : { failed: false, error: null, resetKey: props.resetKey }
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error('页面渲染出错', error, info.componentStack)
  }

  retry = () => {
    this.props.onRetry?.()
    this.setState({ failed: false, error: null })
  }

  render() {
    if (!this.state.failed) return this.props.children
    if (isChunkError(this.state.error)) {
      return (
        <Fallback
          title="页面没有加载出来"
          desc="可能是刚更新了版本，或者网络不太稳。刷新一下就能接着用。"
          action={<Button icon={<RefreshCw className="h-4 w-4" />} onClick={hardReload}>刷新页面</Button>}
        />
      )
    }
    return (
      <Fallback
        title="这个页面出了点问题"
        desc="不是你操作错了，其他页面也不受影响。先回首页接着用；也可以在这一页再试一次。"
        action={
          <div className="flex flex-wrap justify-center gap-2.5">
            <Button variant="outline" icon={<RefreshCw className="h-4 w-4" />} onClick={this.retry}>再试一次</Button>
            {/* 用普通链接整页跳转：就算出错的是路由本身，也回得去 */}
            <a href="/" className={buttonClass('primary')}>回首页</a>
          </div>
        }
      />
    )
  }
}

export function PageBoundary({ children }: { children: ReactNode }) {
  const { key } = useLocation()
  const qc = useQueryClient()
  return <ErrorBoundary resetKey={key} onRetry={() => qc.removeQueries({ type: 'inactive' })}>{children}</ErrorBoundary>
}
