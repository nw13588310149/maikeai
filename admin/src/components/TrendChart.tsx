import { Column } from '@ant-design/charts'

import { useThemeMode } from '@/lib/theme'

export interface TrendPoint { date: string; type: string; value: number }

/** 趋势柱状图，支持金额（元）或数量维度 */
export default function TrendChart({ data, unit = 'yuan' }: { data: TrendPoint[]; unit?: 'yuan' | 'count' }) {
  const { dark } = useThemeMode()
  const isYuan = unit === 'yuan'
  return (
    <Column
      data={data}
      xField="date"
      yField="value"
      colorField="type"
      group
      height={280}
      theme={dark ? 'classicDark' : 'classic'}
      scale={{ color: { range: ['#475569', '#d97706', '#64748b'] } }}
      axis={{
        x: { labelAutoRotate: false, labelFormatter: (d: string) => d.slice(5) },
        y: { labelFormatter: (v: number) => (isYuan ? `¥${v}` : String(v)) },
      }}
      tooltip={{
        items: [{ channel: 'y', valueFormatter: (v: number) => (isYuan ? `¥${v.toFixed(2)}` : `${v}`) }],
      }}
      legend={{ color: { position: 'top' } }}
      style={{ maxWidth: 18, radiusTopLeft: 3, radiusTopRight: 3 }}
    />
  )
}
