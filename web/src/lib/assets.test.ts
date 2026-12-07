import { describe, expect, it } from 'vitest'

import { ApiError } from './api'
import {
  assetKindForFile,
  durationLabel,
  formatBytes,
  matchesAssetFilters,
  mergeAssets,
  parseAssetFilters,
  pickUploadsToStart,
  splitAssetFiles,
  topTags,
  uploadErrorMessage,
  validateAssetFile,
  writeAssetFilters,
} from './assets'
import type { Asset } from './studio'

const MB = 1024 * 1024

function fakeFile(name: string, size: number, type = ''): Pick<File, 'name' | 'size' | 'type'> {
  return { name, size, type }
}

function asset(id: number, patch: Partial<Asset> = {}): Asset {
  return {
    id,
    kind: 'image',
    source: 'upload',
    name: `素材${id}`,
    mime: 'image/jpeg',
    size: 1000,
    width: null,
    height: null,
    duration_ms: null,
    tags: [],
    description: '',
    status: 'ready',
    url: `/api/v1/assets/${id}/file`,
    thumb_url: null,
    used: 0,
    created_at: '2026-12-03T00:00:00',
    ...patch,
  }
}

describe('素材种类与大小显示', () => {
  it('按扩展名认出三种素材，大小写不敏感', () => {
    expect(assetKindForFile(new File(['x'], '店面.JPG', { type: 'image/jpeg' }))).toBe('image')
    expect(assetKindForFile(fakeFile('门店.mov', 1))).toBe('video')
    expect(assetKindForFile(fakeFile('配音.m4a', 1))).toBe('audio')
    expect(assetKindForFile(fakeFile('动图.gif', 1, 'image/gif'))).toBeNull()
    expect(assetKindForFile(fakeFile('没有扩展名', 1))).toBeNull()
  })

  it('用人话的单位显示大小', () => {
    expect(formatBytes(0)).toBe('0 KB')
    expect(formatBytes(300)).toBe('1 KB')
    expect(formatBytes(20 * MB)).toBe('20 MB')
    expect(formatBytes(1.5 * MB)).toBe('1.5 MB')
    expect(formatBytes(412 * MB)).toBe('412 MB')
    expect(formatBytes(5 * 1024 * MB)).toBe('5 GB')
  })

  it('时长显示成分:秒', () => {
    expect(durationLabel(null)).toBe('')
    expect(durationLabel(0)).toBe('')
    expect(durationLabel(65_000)).toBe('1:05')
    expect(durationLabel(400)).toBe('0:01')
    expect(durationLabel(3_725_000)).toBe('1:02:05')
  })
})

describe('素材上传前校验', () => {
  it('合格的文件不拦', () => {
    expect(validateAssetFile(fakeFile('招牌菜.png', 3 * MB, 'image/png'))).toBeNull()
    expect(validateAssetFile(fakeFile('探店.mp4', 300 * MB, 'video/mp4'))).toBeNull()
    expect(validateAssetFile(fakeFile('口播.wav', 20 * MB, 'audio/wav'))).toBeNull()
  })

  it('超过上限时说清楚多大、最大多少', () => {
    expect(validateAssetFile(fakeFile('大片.mp4', 412 * MB, 'video/mp4'))).toBe('这个视频有 412 MB，最大 300 MB。')
    expect(validateAssetFile(fakeFile('高清.jpg', 21 * MB, 'image/jpeg'))).toBe('这个图片有 21 MB，最大 20 MB。')
    expect(validateAssetFile(fakeFile('录音.mp3', 25 * MB, 'audio/mpeg'))).toContain('最大 20 MB')
  })

  it('格式不对时按种类告诉商家支持哪些', () => {
    expect(validateAssetFile(fakeFile('动图.gif', MB, 'image/gif'))).toBe('图片只支持 jpg、png、webp，这个是 GIF 格式。')
    expect(validateAssetFile(fakeFile('录屏.avi', MB, 'video/x-msvideo'))).toContain('视频只支持 mp4、mov')
    expect(validateAssetFile(fakeFile('脚本.exe', MB, 'application/octet-stream'))).toContain('放不进素材库')
    expect(validateAssetFile(fakeFile('照片', MB, 'image/jpeg'))).toContain('没有扩展名')
  })

  it('空文件不传', () => {
    expect(validateAssetFile(fakeFile('空.jpg', 0, 'image/jpeg'))).toContain('空的')
  })

  it('一批文件分成能传的和不能传的，不能传的带原因', () => {
    const ok = fakeFile('a.jpg', MB)
    const bad = fakeFile('b.exe', MB)
    const big = fakeFile('c.mov', 301 * MB)
    const result = splitAssetFiles([ok, bad, big])
    expect(result.accepted).toEqual([ok])
    expect(result.rejected.map((r) => r.file)).toEqual([bad, big])
    expect(result.rejected[1].reason).toContain('最大 300 MB')
  })
})

describe('上传失败的说法', () => {
  it('服务端的话原样展示，容量满了补一句怎么办', () => {
    expect(uploadErrorMessage(new ApiError(400, 'bad_file', '文件内容和扩展名对不上'))).toBe('文件内容和扩展名对不上')
    const full = uploadErrorMessage(new ApiError(400, 'storage_full', '素材库满了。'))
    expect(full.startsWith('素材库满了。')).toBe(true)
    expect(full).toContain('删掉一些不用的素材')
    expect(uploadErrorMessage(new Error('boom'))).toBe('没传上去，请稍后再试。')
  })
})

describe('上传排队', () => {
  it('同时最多 3 个，按加入顺序补位', () => {
    const items = [
      { id: 'a', state: 'uploading' as const },
      { id: 'b', state: 'done' as const },
      { id: 'c', state: 'queued' as const },
      { id: 'd', state: 'queued' as const },
      { id: 'e', state: 'queued' as const },
      { id: 'f', state: 'rejected' as const },
    ]
    expect(pickUploadsToStart(items)).toEqual(['c', 'd'])
    expect(pickUploadsToStart(items.map((i) => (i.id === 'a' ? { ...i, state: 'failed' as const } : i)))).toEqual(['c', 'd', 'e'])
    const full = [1, 2, 3].map((n) => ({ id: String(n), state: 'uploading' as const }))
    expect(pickUploadsToStart([...full, { id: 'x', state: 'queued' as const }])).toEqual([])
  })
})

describe('素材筛选条件与地址栏', () => {
  it('默认看我上传的，source=all 表示全部，认不出的值回到默认', () => {
    expect(parseAssetFilters(new URLSearchParams(''))).toEqual({ kind: '', source: 'upload', q: '' })
    expect(parseAssetFilters(new URLSearchParams('kind=video&source=all&q=%20门头%20'))).toEqual({ kind: 'video', source: '', q: '门头' })
    expect(parseAssetFilters(new URLSearchParams('kind=pdf&source=hack'))).toEqual({ kind: '', source: 'upload', q: '' })
    expect(parseAssetFilters(new URLSearchParams('source=render')).source).toBe('render')
  })

  it('写回地址栏时默认值不写，其他参数保留，来回一致', () => {
    const base = new URLSearchParams('foo=1&kind=image')
    expect(writeAssetFilters(base, { kind: '', source: 'upload', q: '' }).toString()).toBe('foo=1')
    const next = writeAssetFilters(base, { kind: 'audio', source: '', q: '配音' })
    expect(next.get('foo')).toBe('1')
    expect(next.get('source')).toBe('all')
    expect(parseAssetFilters(next)).toEqual({ kind: 'audio', source: '', q: '配音' })
  })

  it('刚传好的只在符合筛选时插到最前面，接口返回的版本优先', () => {
    expect(matchesAssetFilters(asset(1), { kind: '', source: 'upload', q: '' })).toBe(true)
    expect(matchesAssetFilters(asset(1), { kind: 'video', source: 'upload', q: '' })).toBe(false)
    expect(matchesAssetFilters(asset(1), { kind: '', source: 'ai', q: '' })).toBe(false)
    expect(matchesAssetFilters(asset(1), { kind: '', source: '', q: '门头' })).toBe(false)

    const fresh = [asset(9, { status: 'processing' })]
    const server = [asset(5), asset(9, { status: 'ready', tags: ['门头'] })]
    const merged = mergeAssets(fresh, server)
    expect(merged.map((a) => a.id)).toEqual([9, 5])
    expect(merged[0].status).toBe('ready')
  })

  it('数出最常见的标签', () => {
    const list = [asset(1, { tags: ['门头', '夜景'] }), asset(2, { tags: ['门头', '夜景'] }), asset(3, { tags: ['门头', '菜品'] })]
    expect(topTags(list, 2)).toEqual(['门头', '夜景'])
    expect(topTags(list)).toHaveLength(3)
  })
})
