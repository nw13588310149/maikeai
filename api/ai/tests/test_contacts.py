"""check_text 的联系方式识别：不误伤正常内容，命中片段取原文（契约 12.7）。"""

from __future__ import annotations

import pytest

import api.ai as ai


def contacts(text: str) -> list[str]:
    """文本里被当成联系方式的片段。"""
    result = ai.check_text(text, platform="xhs", kind="dm")
    return [hit.word for hit in result.hits if hit.kind == "contact"]


# ---------- 网址 ----------


@pytest.mark.parametrize(
    "text",
    [
        "活动价 19.90 元，原价 39.90",
        "2026.12.01 开始发货",
        "已经更新到 v2.10 了",
        "版本 8.0.50 之后都支持",
        "大概 3.5 天，重量 12.5kg",
        "评分 4.85 分，好评率 98.5%",
        "折后 1299.00 起，屏幕 15.6 寸",
        "活动时间 11.30-12.15",
        "用的是 Node.js 写的小工具",
        "报价单.pdf 我整理好了，report.pdf 也在",
        "No.1 的那款我也用过",
        "e.g. 这种情况就不适合",
        "main.py 和 readme.md 都在仓库里",
        "hello.world 是每个人写的第一个程序",
        "配置写在 config.yaml 和 app.js 里",
        "版本是 v1.2.beta，下周出 v1.2.final",
        "文件名 a.b.c.d 这种都可以",
    ],
)
def test_prices_dates_versions_and_file_names_are_not_urls(text):
    assert contacts(text) == []
    assert ai.check_text(text, platform="xhs", kind="dm").ok


# 契约 12.7 列出的常见顶级域
CONTRACT_TLDS = (
    "com cn net org cc top vip xyz shop site store link live app co io me info club online tech ltd wang ren fun icu "
    "biz pro mobi tv hk tw com.cn"
).split()


@pytest.mark.parametrize("tld", CONTRACT_TLDS)
def test_common_tlds_are_urls(tld):
    assert contacts(f"看 abc.{tld} 吧") == [f"abc.{tld}"]
    assert contacts(f"ABC.{tld.upper()}/x") == [f"ABC.{tld.upper()}/x"]


@pytest.mark.parametrize("suffix", ["py", "md", "js", "txt", "world", "yaml", "zzz", "comx", "c", "vipx"])
def test_other_letter_suffixes_are_not_urls(suffix):
    assert contacts(f"看 abc.{suffix} 吧") == []


def test_chinese_domains_are_urls():
    assert contacts("搜 淘宝.com 就有") == ["淘宝.com"]
    assert contacts("网址：某宝店.cn/abc") == ["某宝店.cn/abc"]
    # 中文后面跟的不是清单里的后缀，不算
    assert contacts("这个不错.ok 的") == []
    assert contacts("价格是 19.90。com 是什么") == []


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("官网 abc.com 可以看", "abc.com"),
        ("点这里 t.cn/xxx", "t.cn/xxx"),
        ("搜 www.abc.com.cn 就有", "www.abc.com.cn"),
        ("邮箱是 163.com 的", "163.com"),
        ("看 https://example.com/a?b=1，里面有", "https://example.com/a?b=1"),
        ("HTTP://19.90/x 这个", "HTTP://19.90/x"),
        ("去 ABC.COM 看看", "ABC.COM"),
        ("网址ａｂｃ．ｃｏｍ哦", "ａｂｃ．ｃｏｍ"),
        ("abc.com。", "abc.com"),
    ],
)
def test_urls_need_a_letter_tld_or_http_prefix(text, word):
    assert contacts(text) == [word]


def test_overlapping_contacts_are_reported_once():
    # 邮箱里的域名、网址里的域名、微信号写成的手机号：只报最外层的那一段
    assert contacts("发我邮箱 a@test.com 吧") == ["a@test.com"]
    assert contacts("看 https://abc.com/x 这个") == ["https://abc.com/x"]
    assert contacts("微信 13812345678") == ["微信 13812345678"]


# ---------- 手机号 ----------


@pytest.mark.parametrize(
    "text",
    [
        "订单号 20261130138123456789 已发货",
        "快递单号 78138123456789012",
        "时间戳 1700000000000",
        "证件号是 110101199003071234 这种格式",
        "预算 15000-100000 元都可以",
        "套餐有 138 168 198 228 四档",
        "尺码 15 16 17 18 19 20 都有",
        "分别是 1 3 5 7 9 11 13 15 号",
        "金额 13800 元，2026 年 11 月",
        "内网地址 192.168.100.10",
        "订单 138-1234-5678-9012 查不到",
        "2026.12.01 18:30 开始",
        "13.5 14.5 15.5 16 这几个尺寸",
    ],
)
def test_order_numbers_amounts_and_lists_are_not_phones(text):
    assert contacts(text) == []


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("电话13812345678，谢谢", "13812345678"),
        ("打 138 1234 5678 找我", "138 1234 5678"),
        ("138-1234-5678", "138-1234-5678"),
        ("138.1234.5678 这个号", "138.1234.5678"),
        ("号码 1 3 8 1 2 3 4 5 6 7 8", "1 3 8 1 2 3 4 5 6 7 8"),
        ("一三八一二三四五六七八", "一三八一二三四五六七八"),
        ("138一二三四5678", "138一二三四5678"),
        ("手机 一三八 1234 5678", "一三八 1234 5678"),
        ("拨 +86 138 1234 5678", "+86 138 1234 5678"),
        ("8613812345678", "8613812345678"),
        ("１３８１２３４５６７８", "１３８１２３４５６７８"),
        ("1381 234 5678", "1381 234 5678"),
        ("138 12345678", "138 12345678"),
        ("138-12345678", "138-12345678"),
        ("1381234-5678", "1381234-5678"),
        ("138-1234-5678 3 天内回复", "138-1234-5678"),
        ("订单 2026 的客户电话 13812345678", "13812345678"),
    ],
)
def test_phone_variants_are_detected(text, word):
    assert contacts(text) == [word]


def test_same_phone_in_two_writings_is_reported_once():
    assert contacts("13812345678 也就是 138 1234 5678") == ["13812345678"]


@pytest.mark.parametrize(
    "text",
    [
        "订单号 13800138000 已发货",
        "订单号：13812345678",
        "运单号是 13812345678，可以查物流",
        "快递单号 138 1234 5678",
        "订单编号13800138000",
        "编号 8613812345678 的那一单",
        "单号为 13812345678",
        "订单号码 13812345678",
    ],
)
def test_digits_right_after_order_number_labels_are_not_phones(text):
    # 紧跟在「订单号 / 单号 / 编号 / 运单号」后面的数字串不算手机号（契约 12.7）
    assert contacts(text) == []


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("订单号 12345，电话 13812345678", "13812345678"),
        ("编号查不到的话打 13812345678", "13812345678"),
        ("单号发你了，我手机 138 1234 5678", "138 1234 5678"),
    ],
)
def test_phone_elsewhere_in_a_sentence_about_orders_is_still_detected(text, word):
    assert contacts(text) == [word]


# ---------- 微信号 ----------


@pytest.mark.parametrize(
    "text",
    [
        "我们支持微信支付和支付宝",
        "微信小程序里可以直接下单",
        "微信 WeChat 支付都支持",
        "微信 Android 版和 iPhone 版都能用",
        "微信 2026 年的新功能",
        "微信步数 20000 步",
        "the new xiaomi14 looks good",
        "follow xiaohongshu 官方号",
        "VxWorks 和 wxPython 都是老技术了",
        "这个 box 的 UX 设计不错",
        "welcome to our new experience store",
    ],
)
def test_ordinary_words_are_not_wechat_ids(text):
    assert contacts(text) == []


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("微信 abc12345", "微信 abc12345"),
        ("微 信 abc12345", "微 信 abc12345"),
        ("v-x abc12345", "v-x abc12345"),
        ("VX：Abc_2026", "VX：Abc_2026"),
        ("薇信 abc12345", "薇信 abc12345"),
        ("威信abc12345", "威信abc12345"),
        ("v信 abc12345", "v信 abc12345"),
        ("weixin abc12345", "weixin abc12345"),
        ("微信号：zhangsan", "微信号：zhangsan"),
        ("我的微信号是 zhangsan", "微信号是 zhangsan"),
        ("vx zhangsan", "vx zhangsan"),
        ("wx 123456789", "wx 123456789"),
        ("加我微信 zhangsan", "微信 zhangsan"),
        ("微信 123456789", "微信 123456789"),
    ],
)
def test_wechat_ids_are_detected(text, word):
    assert contacts(text) == [word]


# ---------- QQ 号 ----------


@pytest.mark.parametrize(
    "text",
    [
        "QQ 音乐里有 12345 首歌",
        "QQ 2026 年的版本",
        "用 QQ 浏览器打开 10086 的页面",
    ],
)
def test_numbers_near_qq_are_not_qq_ids(text):
    assert contacts(text) == []


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("QQ 12345678", "QQ 12345678"),
        ("qq：12345678", "qq：12345678"),
        ("QQ号 10001", "QQ号 10001"),
        ("q q 123456789", "q q 123456789"),
    ],
)
def test_qq_ids_are_detected(text, word):
    assert contacts(text) == [word]


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("QQ群 123456789", "QQ群 123456789"),
        ("qq群：12345678", "qq群：12345678"),
        ("Q群 12345", "Q群 12345"),
        ("进Q群12345678901聊", "Q群12345678901"),
        ("群号 123456", "群号 123456"),
        ("群号是123456789", "群号是123456789"),
        ("QQ群号：123456789", "QQ群号：123456789"),
        ("Q Q 群 1234567", "Q Q 群 1234567"),
    ],
)
def test_qq_group_numbers_are_contacts(text, word):
    # 「QQ群 / Q群 / 群号 + 5–11 位数字」算联系方式（契约 12.7）
    assert contacts(text) == [word]


@pytest.mark.parametrize(
    "text",
    [
        "QQ群 2026 年建的",
        "这个群号称有 10000 人",
        "群里现在有 12345 人",
        "FAQ群 12345 里有答案",
        "Q群 123456789012 位数不对",
    ],
)
def test_text_near_group_words_is_not_always_a_group_number(text):
    assert contacts(text) == []


# ---------- 命中片段取原文 ----------


def test_hit_word_is_not_shifted_by_zero_width_chars():
    # 命中位置前面有零宽字符：片段不能错位
    assert contacts("a\u200b\u200b\u200b wx abc12345 zz") == ["wx abc12345"]
    # 零宽字符夹在命中内容中间：片段照原文带上它，仍是原文的子串
    assert contacts("加微\u200b信 abc12345") == ["微\u200b信 abc12345"]
    assert contacts("\ufeff电话 138\u200b1234\u200b5678") == ["138\u200b1234\u200b5678"]
    # 前面有归一化后变长的字符（㎏ 会展开成 kg）：片段同样不能错位
    assert contacts("㎏㎏ 13812345678 联系") == ["13812345678"]


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("\u200b\u200b保\u200b证有效吗", ["保\u200b证有效"]),
        ("㎏㎏ 全网第一", ["全网第一"]),
        ("\u200d禁 用 词\u200d很多", ["禁 用 词"]),
        ("ｘｘ\ufeff 私信我 138\u200b1234\u200b5678", ["私信我", "138\u200b1234\u200b5678"]),
        ("ＡＢＣ　保证有效，私 信 我", ["保证有效", "私 信 我"]),
    ],
)
def test_word_hits_return_the_original_fragment(text, words):
    risk = ai.RiskWords(sensitive=("保证有效", "全网第一"), diversion=("私信我",))
    result = ai.check_text(text, platform="xhs", kind="dm", banned_words=("禁用词",), risk=risk)
    assert [hit.word for hit in result.hits] == words
    for hit in result.hits:
        assert hit.word in text


# ---------- 正常句子 ----------


@pytest.mark.parametrize(
    "text",
    [
        "价格 199 起，这次活动到 12.15 结束",
        "我们家做了 8 年，回头客挺多的",
        "尺寸有 S/M/L 三种，160-175 都能穿",
        "下单后 48 小时内发货，一般 3-5 天到",
        "你说的 A 款和 B 款我都用过",
        "这个课一共 24 节，每节 45 分钟左右",
        "支持微信支付，也可以货到付款",
        "用 iPhone 15 Pro 拍的，没开滤镜",
        "2026 年 3 月之后的新款会轻一些",
        "100 块左右的预算可以先看基础款",
        "订单当天处理，编号是 20 位数字，比如 20261130000012345678",
        "营业时间 9:00-21:30，周末也在",
    ],
)
def test_normal_replies_have_no_hits_with_default_words(text):
    risk = ai.risk_words_for({}, "xhs", "dm")
    result = ai.check_text(text, platform="xhs", kind="dm", risk=risk)
    assert result.hits == ()
    assert result.ok
