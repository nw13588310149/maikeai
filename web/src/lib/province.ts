/** 评论 IP 属地归一成省份。和 api/mk/places.py 保持同一份名单。 */

export const PROVINCES = [
  '北京', '天津', '河北', '山西', '内蒙古', '辽宁', '吉林', '黑龙江',
  '上海', '江苏', '浙江', '安徽', '福建', '江西', '山东', '河南',
  '湖北', '湖南', '广东', '广西', '海南', '重庆', '四川', '贵州',
  '云南', '西藏', '陕西', '甘肃', '青海', '宁夏', '新疆', '台湾',
  '香港', '澳门',
] as const

export const OVERSEAS = '海外'

const CITIES: [string, string][] = [
  ['杭州', '浙江'], ['宁波', '浙江'], ['温州', '浙江'], ['嘉兴', '浙江'], ['绍兴', '浙江'], ['金华', '浙江'], ['台州', '浙江'],
  ['南京', '江苏'], ['苏州', '江苏'], ['无锡', '江苏'], ['常州', '江苏'], ['南通', '江苏'], ['徐州', '江苏'],
  ['广州', '广东'], ['深圳', '广东'], ['东莞', '广东'], ['佛山', '广东'], ['珠海', '广东'], ['惠州', '广东'], ['中山', '广东'],
  ['成都', '四川'], ['绵阳', '四川'],
  ['武汉', '湖北'], ['宜昌', '湖北'],
  ['长沙', '湖南'], ['株洲', '湖南'],
  ['郑州', '河南'], ['洛阳', '河南'],
  ['青岛', '山东'], ['济南', '山东'], ['烟台', '山东'],
  ['厦门', '福建'], ['福州', '福建'], ['泉州', '福建'],
  ['西安', '陕西'],
  ['合肥', '安徽'],
  ['南昌', '江西'],
  ['昆明', '云南'],
  ['贵阳', '贵州'],
  ['南宁', '广西'], ['桂林', '广西'],
  ['海口', '海南'], ['三亚', '海南'],
  ['沈阳', '辽宁'], ['大连', '辽宁'],
  ['哈尔滨', '黑龙江'],
  ['长春', '吉林'],
  ['石家庄', '河北'], ['唐山', '河北'],
  ['太原', '山西'],
  ['呼和浩特', '内蒙古'], ['包头', '内蒙古'],
  ['兰州', '甘肃'],
  ['银川', '宁夏'],
  ['西宁', '青海'],
  ['乌鲁木齐', '新疆'],
  ['拉萨', '西藏'],
  ['台北', '台湾'], ['高雄', '台湾'],
]

const FOREIGN = [
  '海外', '美国', '日本', '韩国', '英国', '法国', '德国', '加拿大', '澳大利亚', '新加坡',
  '马来西亚', '泰国', '越南', '印度尼西亚', '印尼', '印度', '俄罗斯', '意大利', '西班牙',
  '巴西', '菲律宾', '新西兰', '荷兰', '瑞士', '瑞典',
]

const PROVINCE_BY_LENGTH = [...PROVINCES].sort((a, b) => b.length - a.length)
const CITY_BY_LENGTH = [...CITIES].sort((a, b) => b[0].length - a[0].length)
const FOREIGN_BY_LENGTH = [...FOREIGN].sort((a, b) => b.length - a.length)

export const PROVINCE_FILTERS: { value: string; label: string }[] = [
  { value: '', label: '全部省份' },
  ...PROVINCES.map((name) => ({ value: name, label: name })),
  { value: OVERSEAS, label: OVERSEAS },
]

function strip(text: string, token: string): string {
  return text.split(token).join('')
}

function clean(raw: string | null | undefined): string {
  let text = (raw || '').trim()
  for (const noise of ['IP属地', 'ip属地', '属地', '来自']) text = strip(text, noise)
  return strip(strip(strip(text, '：'), ':'), ' ').trim()
}

/** 认不出时返回空字符串。海外各国都收成「海外」。 */
export function provinceOf(raw: string | null | undefined): string {
  const text = clean(raw)
  if (!text) return ''
  for (const name of PROVINCE_BY_LENGTH) {
    if (text.includes(name)) return name
  }
  for (const [city, province] of CITY_BY_LENGTH) {
    if (text.includes(city)) return province
  }
  for (const name of FOREIGN_BY_LENGTH) {
    if (text.includes(name)) return OVERSEAS
  }
  return ''
}
