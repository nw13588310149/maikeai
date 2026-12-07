/** 素材列表的分页读取：「加载更多」把后面的页接在已有的后面。 */

import { useInfiniteQuery } from '@tanstack/react-query'

import { api, getToken } from './api'
import type { AssetFilters } from './assets'
import type { Asset } from './studio'
import { studioKeys } from './studioQueries'
import type { Paged } from './types'

export const ASSET_PAGE_SIZE = 24

/** 键挂在 studioKeys.assets 下面，别处让素材缓存失效时这里也会刷新。有素材在识别时每 3 秒刷新一次。 */
export function useAssetPages(filters: AssetFilters) {
  return useInfiniteQuery({
    queryKey: [...studioKeys.assets, 'pages', filters],
    enabled: !!getToken(),
    initialPageParam: 1,
    queryFn: ({ pageParam }) =>
      api.get<Paged<Asset>>('/assets', {
        kind: filters.kind || undefined,
        source: filters.source || undefined,
        q: filters.q || undefined,
        page: pageParam,
        size: ASSET_PAGE_SIZE,
      }),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.items.length, 0)
      return loaded < last.total && last.items.length > 0 ? pages.length + 1 : undefined
    },
    refetchInterval: (q) => (q.state.data?.pages.some((page) => page.items.some((a) => a.status === 'processing')) ? 3_000 : false),
  })
}
