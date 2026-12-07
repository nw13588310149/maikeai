"""初始化套餐、充值档位、代理比例和首个管理员。"""
import os
from sqlalchemy import select
from sqlalchemy.orm import Session
from .core.crypto import hash_password, random_code
from .models import AgentRate, Plan, RechargePackage, User
PLANS = [{'code': 'trial',
  'name': '试用',
  'days': 7,
  'price_cents': 0,
  'tier': 0,
  'local_seats': 2,
  'cloud_seats': 0,
  'ai_units': 1500,
  'features': ['基础线索筛选'],
  'enabled': False,
  'sort_order': 0},
 {'code': 'starter_30',
  'name': '入门版',
  'days': 30,
  'price_cents': 19900,
  'tier': 1,
  'local_seats': 2,
  'cloud_seats': 0,
  'ai_units': 5000,
  'features': ['评论线索', 'AI 评估'],
  'sort_order': 1},
 {'code': 'pro_30',
  'name': '专业版',
  'days': 30,
  'price_cents': 49900,
  'tier': 2,
  'local_seats': 6,
  'cloud_seats': 0,
  'ai_units': 20000,
  'features': ['评论线索', 'AI 评估', '私信触达'],
  'sort_order': 2},
 {'code': 'team_30',
  'name': '团队版',
  'days': 30,
  'price_cents': 129900,
  'tier': 3,
  'local_seats': 20,
  'cloud_seats': 0,
  'ai_units': 80000,
  'features': ['团队获客', '高额 AI 额度'],
  'sort_order': 3},
 {'code': 'starter_365',
  'name': '入门版·年付',
  'days': 365,
  'price_cents': 199000,
  'tier': 1,
  'local_seats': 2,
  'cloud_seats': 0,
  'ai_units': 5000,
  'features': ['评论线索', 'AI 评估'],
  'sort_order': 4},
 {'code': 'pro_365',
  'name': '专业版·年付',
  'days': 365,
  'price_cents': 499000,
  'tier': 2,
  'local_seats': 6,
  'cloud_seats': 0,
  'ai_units': 20000,
  'features': ['评论线索', 'AI 评估', '私信触达'],
  'sort_order': 5}]
RECHARGES = [(5000, 0), (10000, 500), (20000, 1500), (50000, 5000)]
RATES = [(1, 3000, '一级代理'), (2, 2000, '二级代理'), (3, 1000, '三级代理')]

def seed(db: Session):
    if db.scalar(select(Plan.id).limit(1)) is None:
        for p in PLANS:
            db.add(Plan(**p))
    if db.scalar(select(RechargePackage.id).limit(1)) is None:
        for i, (a, b) in enumerate(RECHARGES):
            db.add(RechargePackage(amount_cents=a, bonus_cents=b, sort_order=i))
    for level, bp, label in RATES:
        if db.get(AgentRate, level) is None:
            db.add(AgentRate(level=level, rate_bp=bp, label=label))
    phone = os.getenv('ADMIN_PHONE')
    password = os.getenv('ADMIN_PASSWORD')
    if phone and password and (db.scalar(select(User).where(User.phone == phone)) is None):
        db.add(User(phone=phone, password_hash=hash_password(password), nickname='管理员', role='admin', invite_code=random_code(8)))
    db.commit()
