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
DEFAULTS = {'brand': {'name': '脉客星球', 'slogan': 'AI 社媒获客助手', 'logo_text': '脉客'},
 'contact': {'wechat': '', 'qq': '', 'hours': '每天 10:00–22:00', 'note': '', 'shop_url': ''},
 'announcement': {'enabled': False, 'text': ''},
 'register': {'enabled': True,
              'require_invite': False,
              'captcha': True,
              'trial_days': 7,
              'invite_gift_days': 0},
 'agreements': {'user': '用户协议正文待运营方填写。', 'privacy': '隐私政策正文待运营方填写。'},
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
