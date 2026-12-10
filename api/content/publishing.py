"""发布任务下发和发布结果的唯一处理入口（契约第 18 节）。

执行端上报、租约过期、人工核对都走 `record_result`。处理器在本模块导入时注册到营销域的注册表里，
所以 API 进程和 worker 进程都必须导入本模块：`api/routers.py` 和 `api/worker.py` 里各有一行显式导入，
不靠「恰好被别的模块带进来」。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .. import notify
from ..core.db import utcnow
from ..core.errors import AppError, NotFound
from ..mk import consts as mk_consts
from ..mk import platforms
from ..mk.grants import grants_of
from ..mk.human_errors import human_error
from ..mk.limits import active_now, caps_today, dispatch_capacity, effective_limits, has_open_write_job, is_seat_allowed, risk_cooldown_until, used_today
from ..mk.models import Activity, Artifact, Job, PlatformAccount, Runner
from ..mk.queue import enqueue, register_cancelled_handler, register_lease_expired_handler, register_leased_handler
from ..mk.results import register
from ..mk.usage import bump
from ..mk.utils import is_runner_online
from ..models import Workspace, WorkspaceSubscription
from ..workspaces.service import is_active
from . import consts
from .assets import get_asset
from .models import Asset, ContentItem, Publication
from .prefs import get_prefs
from .scheduling import new_publication


def file_ref(asset: Asset) -> dict[str, Any]:
    """转换为执行端使用的文件引用。"""
    return {"asset_id": asset.id, "name": asset.name, "mime": asset.mime, "size": int(asset.size or 0), "sha256": asset.sha256}


def publish_payload(db: Session, publication: Publication) -> dict[str, Any]:
    """按契约第 18 节构造发布任务载荷。图文的封面排在图片的第一张。"""
    content = db.get(ContentItem, publication.content_id)
    if not content:
        raise NotFound("内容不存在")
    image_ids = [int(value) for value in (content.asset_ids or ())]
    if content.format == consts.FORMAT_IMAGE_TEXT and content.cover_asset_id:
        image_ids = [content.cover_asset_id, *[value for value in image_ids if value != content.cover_asset_id]]
    elif content.format != consts.FORMAT_IMAGE_TEXT:
        image_ids = []
    images = [file_ref(get_asset(db, publication.workspace_id, asset_id)) for asset_id in image_ids[:consts.MAX_IMAGES]]
    video = file_ref(get_asset(db, publication.workspace_id, int(content.video_asset_id))) if content.video_asset_id else None
    cover = file_ref(get_asset(db, publication.workspace_id, int(content.cover_asset_id))) if content.cover_asset_id else None
    post = {
        "format": consts.POST_IMAGE_TEXT if content.format == consts.FORMAT_IMAGE_TEXT else consts.POST_VIDEO,
        "title": content.title,
        "body": content.body,
        "hashtags": list(content.hashtags or ()),
        "images": images,
        "video": video,
        "cover": cover,
        "declare_ai": bool(content.declare_ai),
    }
    return {"publication_id": publication.id, "post": post}


def payload_asset_ids(payload: dict[str, Any] | None) -> set[int]:
    """一个写任务的载荷里引用了哪些素材（执行端只能取这些）。

    发布任务看 `post.images` / `video` / `cover`；评论和回复看顶层的 `images`。
    """
    data = payload or {}
    post = data.get("post") or {}
    refs = [*(post.get("images") or ()), post.get("video"), post.get("cover"), *(data.get("images") or ())]
    return {int(ref["asset_id"]) for ref in refs if isinstance(ref, dict) and ref.get("asset_id")}


def enqueue_publication(db: Session, publication: Publication, now: datetime | None = None) -> Job:
    """把到点的排期记录变成一个 publish 写任务。"""
    now = now or utcnow()
    if publication.state != consts.PUB_SCHEDULED:
        raise AppError("当前发布记录不能下发", code="invalid_state")
    account = db.get(PlatformAccount, publication.account_id)
    if not account or account.state == mk_consts.ACCOUNT_REMOVED:
        raise AppError("发布账号不存在", code="account_unavailable")
    job = enqueue(db, kind=mk_consts.KIND_PUBLISH, account=account, payload=publish_payload(db, publication), ref_type=consts.REF_PUBLICATION, ref_id=publication.id, dedupe_key=f"publish:{publication.id}")
    publication.state = consts.PUB_QUEUED
    publication.job_id = job.id
    publication.queued_at = now
    db.flush()
    return job


def record_result(
    db: Session,
    publication: Publication,
    status: str,
    *,
    job: Job | None = None,
    result: dict[str, Any] | None = None,
    error_code: str | None = None,
    error: str | None = None,
    now: datetime | None = None,
) -> Publication:
    """统一处理执行端上报、租约过期和人工核对的结果。`status` 是任务的外层状态：done / uncertain / failed。"""
    now = now or utcnow()
    result = result or {}
    if status == mk_consts.JOB_DONE:
        publication.state = consts.PUB_PUBLISHED
        publication.published_at = publication.published_at or now
        publication.url = str(result.get("url") or "")[:500] or publication.url
        publication.platform_ref = str(result.get("platform_ref") or "")[:120] or publication.platform_ref
        publication.error_code = None
        publication.error = None
    elif status == mk_consts.JOB_UNCERTAIN:
        publication.state = consts.PUB_UNCERTAIN
        publication.published_at = publication.published_at or now
        publication.error_code = (error_code or "timeout")[:40]
        publication.error = human_error(publication.error_code, error, context="publish", fallback="没能确认是否发出，请打开平台看一眼")[:300]
    elif status == mk_consts.JOB_FAILED:
        publication.state = consts.PUB_FAILED
        publication.error_code = (error_code or "internal")[:40]
        publication.error = human_error(publication.error_code, error, context="publish", fallback="没发出去，请稍后再试")[:300]
    else:
        raise AppError("发布结果不正确", code="invalid_result")
    if job is not None and publication.artifact_id is None:
        # 截图取这个任务自己传上来的第一张，不信上报里写的编号
        publication.artifact_id = db.scalar(select(Artifact.id).where(Artifact.job_id == job.id).order_by(Artifact.id).limit(1))
    if status in (mk_consts.JOB_DONE, mk_consts.JOB_UNCERTAIN) and not publication.counted:
        bump(db, publication.workspace_id, "publish", 1, account_id=publication.account_id, now=now)
        bump(db, publication.workspace_id, "published", 1, now=now)
        publication.counted = True
    if status == mk_consts.JOB_UNCERTAIN:
        owner = _owner_id(db, publication.workspace_id)
        if owner:
            notify.send(db, owner, "marketing", "发布结果需要核对", "脉客助手没有确认这条内容是否已发出，请打开发布记录核对。", f"/content?id={publication.content_id}", f"publication-uncertain:{publication.id}")
    elif status == mk_consts.JOB_DONE:
        owner = _owner_id(db, publication.workspace_id)
        if owner:
            # 每个工作区只发一次：去重键只带工作区
            notify.send(db, owner, "marketing", "第一条内容已经发出去了", "你可以打开内容查看发布记录。", f"/content?id={publication.content_id}", f"first-publication:{publication.workspace_id}")
    publication.updated_at = now
    _record_activity(db, publication, status)
    db.flush()
    return publication


def _record_activity(db: Session, publication: Publication, status: str) -> None:
    """发布也留一条活动记录（契约第 28.2 节），人工核对后跟着改。"""
    account = db.get(PlatformAccount, publication.account_id) if publication.account_id else None
    if account is None:
        return
    state = {mk_consts.JOB_DONE: mk_consts.ACTIVITY_DONE, mk_consts.JOB_UNCERTAIN: mk_consts.ACTIVITY_UNCERTAIN}.get(status, mk_consts.ACTIVITY_FAILED)
    key = f"publication:{publication.id}"
    row = db.scalar(select(Activity).where(Activity.dedupe_key == key))
    if row is None:
        content = db.get(ContentItem, publication.content_id) if publication.content_id else None
        row = Activity(
            workspace_id=publication.workspace_id,
            account_id=account.id,
            platform=account.platform,
            action="publish",
            state=state,
            target={"kind": "post", "title": (content.title if content else "") or "", "author": account.nickname or "", "url": publication.url or ""},
            dedupe_key=key,
        )
        db.add(row)
    row.state = state
    row.artifact_id = publication.artifact_id
    row.error = publication.error if state == mk_consts.ACTIVITY_FAILED else None
    if publication.url and isinstance(row.target, dict):
        row.target = {**row.target, "url": publication.url}


def resolve_publication(db: Session, publication: Publication, result: str, url: str | None = None) -> Publication:
    """人工核对不确定的发布记录。计数在记成不确定时已经加过，这里不再加。"""
    if publication.state != consts.PUB_UNCERTAIN:
        raise AppError("只能核对结果不确定的发布记录", code="invalid_state")
    if result not in (consts.PUB_PUBLISHED, consts.PUB_FAILED):
        raise AppError("核对结果只能是发出去了或没发出去", code="invalid_result")
    status = mk_consts.JOB_DONE if result == consts.PUB_PUBLISHED else mk_consts.JOB_FAILED
    return record_result(db, publication, status, result={"url": (url or "").strip()}, error_code="not_published", error="核对后确认没有发出去")


def retry_publication(db: Session, publication: Publication, now: datetime | None = None) -> Publication:
    """失败的记录重试：新建一条现在就发的排期，原来那条留作记录。"""
    if publication.state != consts.PUB_FAILED:
        raise AppError("只有发布失败的记录可以重试", code="invalid_state")
    item = db.get(ContentItem, publication.content_id)
    account = db.get(PlatformAccount, publication.account_id)
    if item is None or item.status != consts.CONTENT_APPROVED:
        raise AppError("这条内容现在不是已确认的状态，不能重发", code="invalid_state")
    if account is None or account.state == mk_consts.ACCOUNT_REMOVED:
        raise AppError("原来的发布账号已经移除了", code="account_unavailable")
    if db.scalar(select(Publication.id).where(Publication.content_id == item.id, Publication.account_id == account.id, Publication.state.in_(consts.PUB_ONCE_STATES)).limit(1)):
        raise AppError("这条内容在这个账号上已经有一条排期了", code="invalid_state")
    return new_publication(db, item, account, now or utcnow())


def _cn_hhmm(value: datetime, now: datetime) -> str:
    """UTC 时间转为北京时间展示，跨天时带上日期或「明天」。"""
    target_cn = value + timedelta(hours=8)
    now_cn = now + timedelta(hours=8)
    hm = target_cn.strftime("%H:%M")
    days = (target_cn.date() - now_cn.date()).days
    if days <= 0:
        return hm
    if days == 1:
        return f"明天 {hm}"
    return target_cn.strftime("%m-%d %H:%M")


def publish_wait_reason(db: Session, publication: Publication, *, now: datetime | None = None) -> str | None:
    """到点（或刚点「现在发」）但暂未下发时，返回给商家看的中文等待原因；已具备下发条件或未到点返回 None。"""
    if publication.state != consts.PUB_SCHEDULED or publication.scheduled_at is None:
        return None
    now = now or utcnow()
    if publication.scheduled_at > now + timedelta(seconds=60):
        return None
    subscription = db.scalar(select(WorkspaceSubscription).where(WorkspaceSubscription.workspace_id == publication.workspace_id))
    if not is_active(subscription):
        return "当前套餐未生效，续费后会继续发布"
    if get_prefs(db, publication.workspace_id).paused:
        return "自动发布已暂停，恢复后会继续发出"
    account = db.get(PlatformAccount, publication.account_id)
    if not account or account.state == mk_consts.ACCOUNT_REMOVED:
        return "发布账号已移除，无法发送"
    if account.state == mk_consts.ACCOUNT_PAUSED:
        return "账号已暂停，恢复后会继续发布"
    if account.state == mk_consts.ACCOUNT_NEED_LOGIN:
        return "账号登录已失效，重新扫码登录后会继续发布"
    if account.state != mk_consts.ACCOUNT_ACTIVE:
        return "账号当前不可用，请到「账号」页查看状态"
    if not platforms.has_capability(db, account.platform, mk_consts.CAPABILITY_PUBLISH):
        return "这个平台暂未开放自动发布"
    runner = db.get(Runner, account.runner_id) if account.runner_id else None
    if not is_runner_online(runner):
        return "脉客助手未在线，打开电脑上的脉客助手后会自动发布"
    if not grants_of(db, account).get("publish", {}).get("enabled", True):
        return "这个账号关闭了自动发布，到「账号」页打开后会继续发"
    if not is_seat_allowed(db, account):
        return "当前套餐可用账号数不足，升级后可继续发布"
    workspace = db.get(Workspace, publication.workspace_id)
    ws_settings = (workspace.settings or {}) if workspace else {}
    if not active_now(ws_settings, now):
        start = str(ws_settings.get("active_start") or "09:00")
        end = str(ws_settings.get("active_end") or "22:30")
        return f"当前不在工作时段（{start}–{end}），到点后会自动发出"
    if account.next_action_at is not None and account.next_action_at > now:
        return f"账号正在冷却，预计 {_cn_hhmm(account.next_action_at, now)} 后继续发布"
    if dispatch_capacity(db, account, mk_consts.KIND_PUBLISH, now) <= 0:
        cap = caps_today(db, account, now).get("publish", 0)
        used = used_today(db, account, now).get("publish", 0)
        if risk_cooldown_until(account, now) is not None:
            return f"这个账号今天已发满（{used}/{cap} 条，近期触发过平台限制已自动减量），明天会继续"
        return f"这个账号今天已发满（{used}/{cap} 条），明天会自动继续"
    if has_open_write_job(db, account.id):
        return "这个账号正在执行另一条任务，完成后会自动发这条"
    gap = int(effective_limits(db, account).get("publish_gap_s", 1800) or 0)
    if gap > 0:
        last = db.scalar(
            select(Publication.published_at)
            .where(Publication.account_id == account.id, Publication.state.in_((consts.PUB_PUBLISHED, consts.PUB_UNCERTAIN)), Publication.published_at.is_not(None))
            .order_by(Publication.published_at.desc())
            .limit(1)
        )
        if last and (now - last).total_seconds() < gap:
            ready_at = last + timedelta(seconds=gap)
            gap_min = max(1, round(gap / 60))
            return f"为避免频繁发布，同一账号每 {gap_min} 分钟发一条，预计 {_cn_hhmm(ready_at, now)} 自动发出"
    ahead = db.scalar(
        select(func.count())
        .select_from(Publication)
        .where(
            Publication.account_id == account.id,
            Publication.state == consts.PUB_SCHEDULED,
            Publication.scheduled_at <= now,
            or_(
                Publication.scheduled_at < publication.scheduled_at,
                and_(Publication.scheduled_at == publication.scheduled_at, Publication.id < publication.id),
            ),
        )
    ) or 0
    if ahead > 0:
        return f"前面还有 {ahead} 条待发内容排队，轮到后会自动发出"
    return None


def reschedule_publication(db: Session, publication: Publication, when: datetime) -> Publication:
    """改发布时间：只有还没下发的可以改。"""
    if publication.state != consts.PUB_SCHEDULED:
        raise AppError("只有还没开始发的记录可以改时间", code="invalid_state")
    publication.scheduled_at = when
    db.flush()
    return publication


def cancel_publication(db: Session, publication: Publication) -> Publication:
    """取消：已排期的，或已生成任务但执行端还没领的。"""
    if publication.state == consts.PUB_QUEUED:
        job = db.get(Job, publication.job_id) if publication.job_id else None
        if job is not None and job.status != mk_consts.JOB_QUEUED:
            raise AppError("正在发布，无法取消", code="invalid_state")
        if job is not None:
            job.status = mk_consts.JOB_CANCELLED
            job.finished_at = utcnow()
    elif publication.state != consts.PUB_SCHEDULED:
        raise AppError("当前发布记录不能取消", code="invalid_state")
    publication.state = consts.PUB_CANCELLED
    db.flush()
    return publication


def on_leased(db: Session, job: Job) -> None:
    """执行端领取 publish 任务时把发布记录变为 publishing。"""
    publication = _publication_of(db, job)
    if publication and publication.state == consts.PUB_QUEUED:
        publication.state = consts.PUB_PUBLISHING
        db.flush()


def on_expired(db: Session, job: Job) -> None:
    """publish 租约过期时记录不确定。"""
    publication = _publication_of(db, job)
    if publication and publication.state in (consts.PUB_QUEUED, consts.PUB_PUBLISHING):
        record_result(db, publication, mk_consts.JOB_UNCERTAIN, job=job, error_code=job.error_code, error=job.error)


def on_cancelled(db: Session, job: Job) -> None:
    """排队中的发布任务被营销域取消（账号风控暂停、登录失效、换执行端）：发布记录退回已排期，账号恢复后再发。

    账号是被移除的话，这条记录也就发不出去了，直接记取消。旧任务的去重键要清掉，否则再次下发会拿回这个已取消的任务。
    """
    publication = _publication_of(db, job)
    job.dedupe_key = None
    if publication is None or publication.state != consts.PUB_QUEUED:
        return
    account = db.get(PlatformAccount, publication.account_id)
    removed = account is None or account.state == mk_consts.ACCOUNT_REMOVED
    publication.state = consts.PUB_CANCELLED if removed else consts.PUB_SCHEDULED
    publication.job_id = None
    publication.queued_at = None
    db.flush()


def handle_job_result(db: Session, job: Job, result: dict[str, Any]) -> None:
    """接入 mk 结果注册表。以任务的外层状态为准（调用时 `job.status` 已经是上报的终态）。"""
    publication = _publication_of(db, job)
    if not publication:
        return
    # 迟到的结果只接受「不确定 → 明确」；已经有明确结果的记录不再改
    if publication.state not in (consts.PUB_QUEUED, consts.PUB_PUBLISHING, consts.PUB_UNCERTAIN):
        return
    status = job.status if job.status in (mk_consts.JOB_DONE, mk_consts.JOB_FAILED, mk_consts.JOB_UNCERTAIN) else mk_consts.JOB_FAILED
    record_result(db, publication, status, job=job, result=result, error_code=job.error_code, error=job.error)


def _publication_of(db: Session, job: Job) -> Publication | None:
    if job.ref_type != consts.REF_PUBLICATION or not job.ref_id:
        return None
    return db.get(Publication, job.ref_id)


def _owner_id(db: Session, workspace_id: int) -> int | None:
    workspace = db.get(Workspace, workspace_id)
    return workspace.owner_id if workspace else None


register_leased_handler(mk_consts.KIND_PUBLISH, on_leased)
register_lease_expired_handler(mk_consts.KIND_PUBLISH, on_expired)
register_cancelled_handler(mk_consts.KIND_PUBLISH, on_cancelled)
register(mk_consts.KIND_PUBLISH)(handle_job_result)
