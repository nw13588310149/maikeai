/** 获客回复的默认附图：从素材库挑 1 张图片，存的是素材 id；不选就是不附图。 */

import { ImagePlus, X } from 'lucide-react'
import { useState } from 'react'

import { Button, IconButton } from '@/components/ui/button'
import { mediaUrl } from '@/lib/api'
import { AssetPicker } from '@/pages/assistant/AssetPicker'

import { Group } from './fields'

export function ReplyImageControl({
  label,
  hint,
  error,
  value,
  onChange,
}: {
  label: string
  hint?: string
  error?: string | null
  value: number | null
  onChange: (v: number | null) => void
}) {
  const [picking, setPicking] = useState(false)
  return (
    <Group label={label} hint={hint} error={error}>
      {value ? (
        <div className="flex items-center gap-3">
          <span className="relative block h-20 w-20 overflow-hidden rounded-xl bg-ground-2">
            <img src={mediaUrl(`/api/v1/assets/${value}/file?thumb=1`)} alt="回复默认附图" className="h-full w-full object-cover" />
          </span>
          <Button variant="outline" size="sm" onClick={() => setPicking(true)}>
            换一张
          </Button>
          <IconButton label="不附图" onClick={() => onChange(null)}>
            <X className="h-4 w-4" />
          </IconButton>
        </div>
      ) : (
        <Button variant="outline" size="sm" icon={<ImagePlus className="h-4 w-4" />} onClick={() => setPicking(true)}>
          从素材库选一张
        </Button>
      )}
      <AssetPicker open={picking} onOpenChange={setPicking} room={1} taken={[]} kinds={['image']} onPick={(items) => items[0] && onChange(items[0].id)} />
    </Group>
  )
}
