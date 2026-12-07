import { ChevronLeft } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'

import { useSite } from '@/lib/auth'

import { AuthReader } from './AuthLayout'

const TITLES: Record<string, string> = {
  user: '用户协议',
  privacy: '隐私政策',
  risk: '风险告知书',
}

export default function Agreement() {
  const { kind = 'user' } = useParams()
  const nav = useNavigate()
  const { data, isLoading } = useSite()
  const text =
    kind === 'risk'
      ? data?.risk?.notice
      : data?.agreements?.[kind as 'user' | 'privacy']

  return (
    <AuthReader
      back={
        <button
          type="button"
          onClick={() => nav(-1)}
          className="hit inline-flex h-9 items-center gap-0.5 rounded-full bg-white/75 pl-2.5 pr-4 text-[14px] font-medium text-navy backdrop-blur-md hover:bg-white cursor-pointer"
        >
          <ChevronLeft className="h-4 w-4" aria-hidden />
          <span>返回</span>
        </button>
      }
    >
      <h1 className="sky-display text-[26px] leading-9 text-navy">{TITLES[kind] || '服务条款'}</h1>
      {isLoading ? (
        <div className="mt-6 space-y-3" aria-busy aria-label="正在加载">
          <div className="skeleton h-4 w-full" />
          <div className="skeleton h-4 w-11/12" />
          <div className="skeleton h-4 w-4/5" />
        </div>
      ) : (
        <article className="mt-5 max-w-[42em] whitespace-pre-wrap text-[15px] leading-7 text-navy">
          {text || '这份文件的正文还没有填写。有疑问可以到「帮助与客服」找我们。'}
        </article>
      )}
    </AuthReader>
  )
}
