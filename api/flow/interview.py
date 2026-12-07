"""访谈消息与定位卡的流式处理。"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from sqlalchemy.orm import Session

from ..ai import ChatImage, ChatTurn, build_brand_card, interview_turn
from ..mk import aiquota
from ..mk.aiquota import llm_config
from ..mk.phase2_service import check_ai_quota
from . import consts
from .models import ChatSession
from .profile import apply_session_profile, brief_from_profile
from .sessions import add_message, assistant_state, history, message_out
from .sse import encode, stream_call

CARD_STEP = {"key": "card", "label": "整理品牌定位"}
GUEST_CARD_REPLY = "定位已经整理好了。注册之后我马上把你的团队搭起来，并送你一周选题和 3 条可以直接发的图文。"


def _usage(result: Any, extra: Any = None) -> dict[str, Any]:
    out = {"model": result.model, "units": result.usage.units, "tokens_in": result.usage.tokens_in, "tokens_out": result.usage.tokens_out}
    if extra is not None:
        out.update(units=out["units"] + extra.units, tokens_in=out["tokens_in"] + extra.tokens_in, tokens_out=out["tokens_out"] + extra.tokens_out)
    return out


def run_interview(
    db: Session,
    session: ChatSession,
    text: str,
    workspace_id: int | None = None,
    *,
    guest: bool = False,
    attachments: Sequence[dict[str, Any]] = (),
    images: Sequence[ChatImage] = (),
) -> Iterator[str]:
    """访谈的一轮：落用户消息、调访谈模型（回复边生成边送），问完了就在同一个流里生成定位卡。

    访谈和出定位卡不计额度（契约第 13.4 节）；带的图片或视频真的交给了看图模型时，同日常对话每个计 2。
    定位卡已出之后：未注册的访客不再调模型，固定回复引导注册；已登录的可以接着说要改什么，改完重新出卡。
    """
    cfg = llm_config(db)
    seen = sum(1 for image in images if image.pictures) if (cfg.model_vision or "").strip() else 0
    if seen and workspace_id is not None:
        check_ai_quota(db, workspace_id, consts.AI_UNITS_CHAT_IMAGE * seen)
    add_message(db, session.id, consts.ROLE_USER, text, attachments=list(attachments) or None)
    session.turns = int(session.turns or 0) + 1
    db.commit()
    if session.phase == consts.PHASE_CARD and guest:
        assistant = add_message(db, session.id, consts.ROLE_ASSISTANT, GUEST_CARD_REPLY, cards=[{"type": consts.CARD_BRAND, "brand_card": (session.profile or {}).get("card")}])
        db.commit()
        yield encode(consts.EVENT_DELTA, {"text": GUEST_CARD_REPLY})
        yield encode(consts.EVENT_MESSAGE, {"message": message_out(assistant)})
        return
    brief = brief_from_profile(session.profile)
    # 历史不含刚落库的这一句：它作为 text 单独传
    turns = [ChatTurn(role=item["role"], text=item["text"]) for item in history(db, session.id, consts.HISTORY_TURNS + 1)[:-1]]
    result = None
    for kind, value in stream_call(lambda on_delta: interview_turn(cfg, brief, turns, text, on_delta=on_delta, images=images)):
        if kind == "delta":
            yield encode(consts.EVENT_DELTA, {"text": value})
        else:
            result = value
    if result.saw_images and seen and workspace_id is not None:
        aiquota.charge(db, workspace_id, consts.AI_UNITS_CHAT_IMAGE * seen)
    apply_session_profile(session, result.brief)
    cards: list[dict[str, Any]] = []
    usage = _usage(result)
    if result.ready:
        yield encode(consts.EVENT_STEP, {**CARD_STEP, "state": consts.STEP_RUNNING})
        try:
            card, card_usage = build_brand_card(cfg, result.brief)
        except Exception as exc:
            # 卡没出来：这一轮的回答照样记下，下一句话再试着出卡
            db.commit()
            assistant = add_message(db, session.id, consts.ROLE_ASSISTANT, result.reply, cards=[], usage=usage)
            db.commit()
            yield encode(consts.EVENT_STEP, {**CARD_STEP, "state": consts.STEP_FAILED})
            yield encode(consts.EVENT_MESSAGE, {"message": message_out(assistant)})
            yield encode(consts.EVENT_ERROR, {"code": getattr(exc, "code", "ai_error"), "message": "定位卡暂时没有生成，再发一句话我重新整理"})
            return
        apply_session_profile(session, result.brief, card)
        session.phase = consts.PHASE_CARD
        cards = [{"type": consts.CARD_BRAND, "brand_card": card}]
        usage = _usage(result, card_usage)
        db.commit()
        yield encode(consts.EVENT_STEP, {**CARD_STEP, "state": consts.STEP_DONE})
    assistant = add_message(db, session.id, consts.ROLE_ASSISTANT, result.reply, cards=cards, usage=usage)
    db.commit()
    yield encode(consts.EVENT_STATE, assistant_state(db, session, workspace_id))
    yield encode(consts.EVENT_MESSAGE, {"message": message_out(assistant)})
