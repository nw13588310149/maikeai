"""站点设置。llm 仅供专用接口使用，不进入公共或通用后台设置。"""
from __future__ import annotations
import copy, json
from typing import Any
from sqlalchemy.orm import Session
from ..content import defaults as content_defaults
from ..flow import defaults as flow_defaults
from ..mk.defaults import PRIVATE_KEYS as MK_PRIVATE_KEYS, SETTING_DEFAULTS
from ..models import SiteSetting
from .errors import AppError

# 隐私政策的默认正文。「访问统计」一节和 api/growth/service.py 实际收集的内容一一对应，改统计代码时要同步改这里。
PRIVACY_DEFAULT = """我们收集哪些信息、用来做什么

一、账号信息
注册时你填写的手机号（或用户名）和密码。密码只保存加密后的结果，我们看不到原文。手机号用来登录和发送异常提醒，不会公开。

二、登录和安全记录
每次登录的时间、IP 地址、设备名称和浏览器信息。用来让你在「登录设备」里查看和下线设备，以及发现异常登录。

三、你的生意和内容
你和 AI 聊到的生意情况、品牌定位卡、上传的照片和视频、生成的图文和视频、发布记录、评论区找到的客户和回复草稿。这些只用来为你提供服务，只有你和获得授权处理问题的客服能看到。

四、平台账号
抖音、小红书的登录在你自己电脑上的「脉客助手」里完成，登录状态只保存在那台电脑上，我们拿不到你的平台密码。

五、访问统计
为了知道大家从哪里来、首页哪一步走不下去，我们会记录：
1. 浏览器里随机生成的访客编号（存在你的浏览器本地，清除浏览器数据就会换一个，不是设备指纹）；
2. 打开首页、开始聊天、拿到定位卡、保存定位卡图片、注册这几件事发生的日期；
3. 你第一次来时链接里带的推广参数（utm_source 等）、来源网站的域名（不含完整网址）和第一次打开的页面路径。
这些统计不记录 IP 地址，不使用第三方统计服务，不用来给你推送广告。注册时，第 3 项会和你的账号一起保存，用来统计各个渠道带来了多少用户。

六、交给第三方的信息
生成文案、图片、视频和配音时，需要把相关的文字和素材发给提供 AI 模型的服务商处理；付款时，订单信息会交给支付服务商。除此之外，不会把你的信息提供给其他人，法律法规要求的除外。

七、保存和删除
账号存续期间保存上述信息。你可以随时删除自己的内容和素材；需要注销账号、导出或更正信息，到「帮助与客服」联系我们处理。

八、联系我们
对本政策有疑问，到「帮助与客服」找我们。"""

DEFAULTS = {'brand': {'name': '脉客星球', 'slogan': 'AI 社媒获客助手', 'logo_text': '脉客'},
 'contact': {'wechat': '', 'qq': '', 'hours': '每天 10:00–22:00', 'note': '', 'shop_url': ''},
 'announcement': {'enabled': False, 'text': ''},
 'register': {'enabled': True,
              'require_invite': False,
              'captcha': True,
              'trial_days': 7,
              'invite_gift_days': 0},
 'agreements': {'user': '用户协议正文待运营方填写。', 'privacy': PRIVACY_DEFAULT},
 'risk': {'require_ack': True,
          'notice': '自动评论和私信属于第三方自动化工具，违反各平台用户协议，平台可能对账号限流或封禁，后果由账号持有人承担；默认发送节奏保守，请勿调高。',
          'version': 1},
 'bank': {'enabled': False,
          'account_name': '',
          'account_no': '',
          'bank_name': '',
          'alipay_account': '',
          'note': '转账时请填写订单备注码。'},
 'qrpay': {'enabled': False, 'wechat': '', 'alipay': '', 'note': '付款时请填写备注码。'},
 'billing': {'order_timeout_minutes': 30,
             # 收银台只用支付宝：微信、银行转账、余额支付都不显示，也不能发起
             'alipay_only': True,
             'remind_days': [3, 1, 0],
             'refund_prorate': True,
             'balance_pay_enabled': True,
             'recharge_enabled': True,
             'min_recharge_cents': 1000,
             'max_recharge_cents': 500000,
             'cloud_seat_cents_30d': 9900},
 'agent': {'enabled': True,
           'max_levels': 3,
           'mode': 'nearest',
           'settle_days': 7,
           'withdraw_min_cents': 10000,
           'self_apply': True},
 'alerts': {'webhook_url': ''},
 'faq': [{'q': '支持哪些平台？', 'a': '平台能力以控制台展示为准。'}, {'q': '账号有风险吗？', 'a': '自动化操作可能导致限流或封禁，请使用保守节奏。'}],
 'features': [{'icon': 'search', 'title': '智能识别线索', 'desc': '从社媒评论中筛选高意向客户'},
              {'icon': 'message', 'title': '辅助触达', 'desc': '起草自然的评论回复与私信'},
              {'icon': 'review', 'title': '人工审核', 'desc': '发送前可审核和修改内容'},
              {'icon': 'workspace', 'title': '工作区隔离', 'desc': '账号、任务和数据按商家隔离'}],
}
PUBLIC_KEYS = ('brand', 'contact', 'announcement', 'register', 'faq', 'features', 'agreements', 'risk')
# 营销域的设置：limits、platform_switch、runner、llm、risk_words（默认值在 api/mk/defaults.py，这里不再另写一份）
DEFAULTS.update(SETTING_DEFAULTS)
# 运营工作台的设置：assistant（通用）与 media（私有，只走专门的管理接口）
DEFAULTS.update(flow_defaults.SETTING_DEFAULTS)
DEFAULTS.update(content_defaults.SETTING_DEFAULTS)


def _with_publish_limits(limits: dict) -> dict:
    """把发布节奏的默认值并进 limits（契约第 18 节）：营销域的默认值不带发布键，这里补上，已有的键不动。"""
    publish = content_defaults.PUBLISH_LIMIT_DEFAULTS
    out = copy.deepcopy(limits)
    for platform, values in out.get('platforms', {}).items():
        values.setdefault('daily_publish', publish['daily_publish'].get(platform, publish['daily_publish']['*']))
        values.setdefault('publish_gap_s', publish['publish_gap_s'])
    out.setdefault('max', {}).setdefault('daily_publish', publish['daily_publish_max'])
    return out


DEFAULTS['limits'] = _with_publish_limits(DEFAULTS['limits'])
PRIVATE_KEYS = MK_PRIVATE_KEYS | flow_defaults.PRIVATE_KEYS | content_defaults.PRIVATE_KEYS

def get(db: Session, key: str) -> Any:
    row = db.get(SiteSetting, key)
    base = copy.deepcopy(DEFAULTS.get(key))
    if not row:
        return base
    value = json.loads(row.value)
    if isinstance(base, dict) and isinstance(value, dict):
        base.update(value)
        return base
    return value

def put(db: Session, key: str, value: Any) -> Any:
    if key not in DEFAULTS or key in PRIVATE_KEYS:
        raise KeyError(key)
    row = db.get(SiteSetting, key)
    data = json.dumps(value, ensure_ascii=False)
    if row is None:
        db.add(SiteSetting(key=key, value=data))
    else:
        row.value = data
    db.flush()
    return get(db, key)

def all_settings(db: Session) -> dict[str, Any]:
    return {k: get(db, k) for k in DEFAULTS if k not in PRIVATE_KEYS}

def public(db: Session) -> dict[str, Any]:
    return {k: get(db, k) for k in PUBLIC_KEYS}

def check_risk_ack(db: Session, ack: bool | None) -> dict[str, Any]:
    risk = get(db, 'risk')
    if risk['require_ack'] and ack is not True:
        raise AppError('请先阅读并确认风险告知', code='risk_ack_required', status=409)
    return risk
