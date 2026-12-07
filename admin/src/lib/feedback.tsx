/** antd 的 message / modal 需要挂在 <App> 里才能跟随主题；这里把调用句柄转给非组件代码使用。 */
import { App } from 'antd'
import type { MessageInstance } from 'antd/es/message/interface'
import type { HookAPI as ModalApi } from 'antd/es/modal/useModal'
import { useEffect, type ReactNode } from 'react'

let messageApi: MessageInstance | null = null
let modalApi: ModalApi | null = null

export function FeedbackBridge() {
  const { message, modal } = App.useApp()
  useEffect(() => {
    messageApi = message
    modalApi = modal
  }, [message, modal])
  return null
}

export const notify = {
  success: (text: string) => messageApi?.success(text),
  error: (text: string) => messageApi?.error(text),
  warning: (text: string) => messageApi?.warning(text),
  info: (text: string) => messageApi?.info(text),
}

export function confirmDanger(opts: { title: string; content: ReactNode; okText?: string; danger?: boolean; onOk: () => Promise<unknown> | void }) {
  modalApi?.confirm({
    title: opts.title,
    content: opts.content,
    okText: opts.okText ?? '确认',
    okButtonProps: { danger: opts.danger ?? true },
    cancelText: '取消',
    onOk: async () => { await opts.onOk() },
  })
}

export function copyText(text: string, label = '已复制') {
  navigator.clipboard?.writeText(text).then(() => notify.success(label), () => notify.error('复制失败，请手动复制'))
}
