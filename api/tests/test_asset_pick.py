from api.content.models import Asset, ContentItem
from api.content.pipeline import _asset_score


def _asset(name, tags):
    return Asset(name=name, tags=tags)


def test_chinese_title_matches_tag_inside_title():
    item = ContentItem(title="硅矿托管实录：每天自动收3次", brief={})
    silicon = _asset("fkssj-feature-silicon.png", ["硅矿", "游戏界面", "舰队管理"])
    citywar = _asset("fkssj-feature-citywar.png", ["城战", "城战设置", "舰队配置"])
    assert _asset_score(item, silicon) > _asset_score(item, citywar)
    assert _asset_score(item, silicon) >= 3


def test_partial_tag_counts_but_generic_pairs_do_not():
    item = ContentItem(title="城战托管实录：自动集结", brief={})
    assert _asset_score(item, _asset("a.png", ["城战设置"])) == 1
    # 「游戏界面」「托管系统」里的两个字几乎处处都有，不算相关
    assert _asset_score(item, _asset("b.png", ["游戏界面", "托管系统"])) == 0


def test_topic_and_file_name_are_used():
    item = ContentItem(title="每天省下1小时", brief={"topic": "海商王跑船"})
    assert _asset_score(item, _asset("海商王-设置.png", [])) >= 3
