import { Input, Space } from 'antd'
import { useEffect, useState, type ReactNode } from 'react'

/** 列表上方的筛选条：左侧搜索，右侧其它筛选和按钮 */
export function Toolbar({ children, extra }: { children?: ReactNode; extra?: ReactNode }) {
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center', marginBottom: 16 }}>
      <Space wrap size={12} style={{ flex: 1, minWidth: 0 }}>{children}</Space>
      {extra && <Space wrap>{extra}</Space>}
    </div>
  )
}

/** 停顿 400ms 后才提交的搜索框 */
export function SearchInput({ value, onChange, placeholder, width = 280 }: { value: string; onChange: (v: string) => void; placeholder: string; width?: number }) {
  const [v, setV] = useState(value)
  useEffect(() => { setV(value) }, [value])
  useEffect(() => {
    const t = window.setTimeout(() => { if (v.trim() !== value) onChange(v.trim()) }, 400)
    return () => window.clearTimeout(t)
  }, [v, value, onChange])
  return <Input.Search allowClear value={v} onChange={(e) => setV(e.target.value)} onSearch={(s) => onChange(s.trim())} placeholder={placeholder} style={{ width, maxWidth: '100%' }} />
}
