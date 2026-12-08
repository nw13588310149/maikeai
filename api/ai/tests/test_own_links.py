"""商家写在回复引导话里的自家网址：检查时不拦，记一条提醒；别的联系方式照旧拦（契约第 12.7 节）。"""

from __future__ import annotations

from api.ai import LlmConfig, ProductBrief, check_text, draft_message, own_links_in

CTA = "注册送1天，到 jinhangyun.cn 就能试"


def _check(text: str, own: tuple[str, ...] = ()):
    return check_text(text, platform="douyin", kind="reply", own_links=own)


def test_only_urls_are_taken_from_the_cta():
    assert own_links_in(CTA) == ("jinhangyun.cn",)
    assert own_links_in("到JinHangYun.CN就能试") == ("jinhangyun.cn",)
    assert own_links_in("加微信 abc12345 或者打 13800138000") == ()
    assert own_links_in("") == ()


def test_own_link_is_a_warning_not_a_block():
    result = _check("托管能自动跑硅矿。" + CTA, own_links_in(CTA))
    assert result.ok
    assert [(hit.word, hit.kind, hit.level) for hit in result.hits] == [("jinhangyun.cn", "own_link", "warn")]


def test_url_is_still_blocked_when_it_is_not_in_the_cta():
    result = _check("托管能自动跑硅矿。" + CTA)
    assert not result.ok
    assert [(hit.kind, hit.level) for hit in result.hits] == [("contact", "block")]


def test_other_contacts_are_still_blocked():
    own = own_links_in(CTA)
    assert not _check("去 other-site.com 看看", own).ok
    assert not _check("发邮件到 a@jinhangyun.cn", own).ok
    mixed = _check("打 13800138000，或者到 jinhangyun.cn", own)
    assert not mixed.ok
    assert {(hit.kind, hit.level) for hit in mixed.hits} == {("contact", "block"), ("own_link", "warn")}


def test_drafted_reply_with_the_cta_link_passes_with_a_warning():
    """引导话里带自家网址：起草出来的回复能过检查（能自动发），命中里留一条提醒。"""
    product = ProductBrief(name="托管", selling_points="自动跑硅矿和万吨巨轮", cta=CTA)
    cfg = LlmConfig(base_url="", api_key="", model_score="", model_draft="", fake=True)
    draft = draft_message(cfg, product, platform="douyin", kind="reply", comment_text="打得好累啊 缺这缺那的", append_cta=True)
    assert draft.text.endswith(CTA)
    assert draft.check.ok
    assert [(hit.kind, hit.level) for hit in draft.check.hits] == [("own_link", "warn")]
