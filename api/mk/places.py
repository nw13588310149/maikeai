"""评论 IP 属地归一成省份。和 web/src/lib/province.ts 保持同一份名单。"""

from __future__ import annotations

# 平台评论上的属地多半是省、直辖市、自治区，偶尔是城市。
PROVINCES: tuple[str, ...] = (
    "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江",
    "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南",
    "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州",
    "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆", "台湾",
    "香港", "澳门",
)
OVERSEAS = "海外"

# 评论里写成城市时，归到所在的省。只收平台上常见的写法。
CITIES: tuple[tuple[str, str], ...] = (
    ("杭州", "浙江"), ("宁波", "浙江"), ("温州", "浙江"), ("嘉兴", "浙江"), ("绍兴", "浙江"), ("金华", "浙江"), ("台州", "浙江"),
    ("南京", "江苏"), ("苏州", "江苏"), ("无锡", "江苏"), ("常州", "江苏"), ("南通", "江苏"), ("徐州", "江苏"),
    ("广州", "广东"), ("深圳", "广东"), ("东莞", "广东"), ("佛山", "广东"), ("珠海", "广东"), ("惠州", "广东"), ("中山", "广东"),
    ("成都", "四川"), ("绵阳", "四川"),
    ("武汉", "湖北"), ("宜昌", "湖北"),
    ("长沙", "湖南"), ("株洲", "湖南"),
    ("郑州", "河南"), ("洛阳", "河南"),
    ("青岛", "山东"), ("济南", "山东"), ("烟台", "山东"),
    ("厦门", "福建"), ("福州", "福建"), ("泉州", "福建"),
    ("西安", "陕西"),
    ("合肥", "安徽"),
    ("南昌", "江西"),
    ("昆明", "云南"),
    ("贵阳", "贵州"),
    ("南宁", "广西"), ("桂林", "广西"),
    ("海口", "海南"), ("三亚", "海南"),
    ("沈阳", "辽宁"), ("大连", "辽宁"),
    ("哈尔滨", "黑龙江"),
    ("长春", "吉林"),
    ("石家庄", "河北"), ("唐山", "河北"),
    ("太原", "山西"),
    ("呼和浩特", "内蒙古"), ("包头", "内蒙古"),
    ("兰州", "甘肃"),
    ("银川", "宁夏"),
    ("西宁", "青海"),
    ("乌鲁木齐", "新疆"),
    ("拉萨", "西藏"),
    ("台北", "台湾"), ("高雄", "台湾"),
)

FOREIGN: tuple[str, ...] = (
    "海外", "美国", "日本", "韩国", "英国", "法国", "德国", "加拿大", "澳大利亚", "新加坡",
    "马来西亚", "泰国", "越南", "印度尼西亚", "印尼", "印度", "俄罗斯", "意大利", "西班牙",
    "巴西", "菲律宾", "新西兰", "荷兰", "瑞士", "瑞典",
)

_PROVINCE_SET = set(PROVINCES)
_BY_LENGTH_PROVINCE = tuple(sorted(PROVINCES, key=len, reverse=True))
_BY_LENGTH_CITY = tuple(sorted(CITIES, key=lambda item: len(item[0]), reverse=True))
_BY_LENGTH_FOREIGN = tuple(sorted(FOREIGN, key=len, reverse=True))


def _clean(raw: str | None) -> str:
    text = str(raw or "").strip()
    for noise in ("IP属地", "ip属地", "属地", "来自"):
        text = text.replace(noise, "")
    return text.replace("：", "").replace(":", "").replace(" ", "").strip()


def province_of(raw: str | None) -> str | None:
    """把「IP属地：广东」「杭州」「美国」收成省份名；认不出返回 None。海外各国都收成「海外」。"""
    text = _clean(raw)
    if not text:
        return None
    for name in _BY_LENGTH_PROVINCE:
        if name in text:
            return name
    for city, province in _BY_LENGTH_CITY:
        if city in text:
            return province
    for name in _BY_LENGTH_FOREIGN:
        if name in text:
            return OVERSEAS
    return None


def location_needles(province: str) -> list[str]:
    """筛这个省时，IP 属地里出现这些词就算。不认识的省份返回空列表。"""
    name = (province or "").strip()
    if name == OVERSEAS:
        return list(dict.fromkeys(FOREIGN))
    if name not in _PROVINCE_SET:
        return []
    cities = [city for city, prov in CITIES if prov == name]
    return [name, *cities]
