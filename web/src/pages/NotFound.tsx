/** 地址不对时的页面：说清楚没找到，给两条回去的路。 */
import { Compass } from 'lucide-react'
import { useNavigate } from 'react-router-dom'

import { Button, LinkButton } from '@/components/ui/button'

export default function NotFound() {
  const navigate = useNavigate()
  return (
    <div className="mx-auto flex max-w-md flex-col items-center px-4 py-20 text-center">
      <span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-tint text-brand" aria-hidden>
        <Compass className="h-7 w-7" />
      </span>
      <h1 className="mt-5 text-[22px] font-bold leading-8 text-navy">没有找到这个页面</h1>
      <p className="mt-2 text-[15px] leading-6 text-navy-2">地址可能打错了，或者这个页面已经搬走了。</p>
      <div className="mt-6 flex flex-wrap justify-center gap-3">
        <Button variant="outline" onClick={() => navigate(-1)}>
          返回上一页
        </Button>
        <LinkButton to="/">回到助手</LinkButton>
      </div>
    </div>
  )
}
