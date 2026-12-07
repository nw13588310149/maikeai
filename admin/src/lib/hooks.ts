import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { TablePaginationConfig } from 'antd'
import { useEffect, useState } from 'react'

import { api, type ApiError, type Query } from './api'
import { notify } from './feedback'
import type { Paged } from './types'

export function useAdminGet<T>(path: string, query?: Query, enabled = true) {
  return useQuery({ queryKey: ['admin', path, query ?? {}], queryFn: () => api.get<T>(`/admin${path}`, query), enabled })
}

/** 服务端分页列表，直接给 antd Table 用；筛选变化时回到第 1 页 */
export function useAdminTable<T>(path: string, query: Query, defaultSize = 20) {
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(defaultSize)
  const sig = JSON.stringify(query)
  useEffect(() => { setPage(1) }, [sig])
  const q = useQuery({
    queryKey: ['admin', path, query, page, size],
    queryFn: () => api.get<Paged<T>>(`/admin${path}`, { ...query, page, size }),
    placeholderData: keepPreviousData,
  })
  const pagination: TablePaginationConfig = {
    current: page,
    pageSize: size,
    total: q.data?.total ?? 0,
    showSizeChanger: true,
    pageSizeOptions: [10, 20, 50, 100],
    showTotal: (t) => `共 ${t} 条`,
    onChange: (p, s) => { setPage(s !== size ? 1 : p); setSize(s) },
  }
  return { q, rows: q.data?.items ?? [], loading: q.isFetching, pagination }
}

/** 后台写操作：成功提示并刷新全部后台数据 */
export function useAdminAction<V = void, R = unknown>(
  fn: (v: V) => Promise<R>, success?: string | ((r: R) => string), after?: (r: R) => void,
) {
  const qc = useQueryClient()
  return useMutation<R, ApiError, V>({
    mutationFn: fn,
    onSuccess: (r) => {
      if (success) notify.success(typeof success === 'string' ? success : success(r))
      void qc.invalidateQueries({ queryKey: ['admin'] })
      after?.(r)
    },
    onError: (e) => { notify.error(e.message) },
  })
}
