"""假平台站的进程内状态。"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from fakesite.data import user_ref


def iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


SURFACES = ("web", "creator")
SCAN_STATES = ("waiting", "scanned", "confirmed")
ENGAGE_KINDS = ("like", "favorite", "follow")
# 登录页的二维码默认多久换一张（秒）；点了「模拟扫码」之后默认停在「已扫码待确认」多久（秒）。
QR_REFRESH_S = 30.0
CONFIRM_DELAY_S = 0.5
LOGIN_BOOLS = ("hide_qr", "phone_first", "two_surfaces")
LOGIN_SECONDS = ("qr_refresh", "qr_expire", "confirm_delay")


def _seconds(value, default: float) -> float:
    try:
        return min(3600.0, max(0.0, float(value or 0)))
    except (TypeError, ValueError):
        return default


class SiteState:
    def __init__(self):
        self.lock = threading.Lock()
        self.outbox: list[dict] = []
        self.user_comments: list[dict] = []
        self.dm_threads: dict[str, dict] = {}
        self.note_threads: dict[str, dict] = {}
        self.search_done: list[dict] = []
        self.posts: dict[str, dict] = {}
        self.published: list[dict] = []
        # 点赞、收藏按帖子编号记，关注按对方的用户编号记；值是发生的时间。
        self.engaged: dict[str, dict[str, str]] = {kind: {} for kind in ENGAGE_KINDS}
        self._defaults()

    def _defaults(self) -> None:
        self.captcha = False
        self.rate_limited = False
        self.logged_out = False
        self.fail_send = False
        self.silent_drop = False
        self.probe: dict = {}
        self.submit_count = 0
        self.search_current = 0
        self.search_peak = 0
        self.search_delay = 0.0
        self.upload_delay = 0.0
        self.seq = 1
        # 登录页：二维码多久自动换一张、多久过期（0 表示不过期）、扫码后多久自动确认。
        self.qr_refresh = QR_REFRESH_S
        self.qr_expire = 0.0
        self.confirm_delay = CONFIRM_DELAY_S
        # hide_qr：登录页上没有二维码元素；phone_first：默认是手机号登录，要先点「扫码登录」。
        self.hide_qr = False
        self.phone_first = False
        # two_surfaces：创作中心要单独扫一次码（模拟两个面登录态不互通）。
        self.two_surfaces = False
        self.scan = dict.fromkeys(SURFACES, "waiting")
        # 推荐流给出这么多批之后出现验证码（0 表示不出现）。
        self.feed_risk_after = 0
        self.feed_served = 0

    def reset(self) -> None:
        with self.lock:
            self.outbox.clear()
            self.user_comments.clear()
            self.dm_threads.clear()
            self.note_threads.clear()
            self.search_done.clear()
            self.posts.clear()
            self.published.clear()
            for bucket in self.engaged.values():
                bucket.clear()
            self._defaults()

    def flags(self) -> dict:
        with self.lock:
            return {
                "captcha": self.captcha,
                "rate_limited": self.rate_limited,
                "logged_out": self.logged_out,
                "fail_send": self.fail_send,
                "silent_drop": self.silent_drop,
            }

    def login_options(self) -> dict:
        with self.lock:
            return {
                "qr_refresh": self.qr_refresh,
                "qr_expire": self.qr_expire,
                "confirm_delay": self.confirm_delay,
                "hide_qr": self.hide_qr,
                "phone_first": self.phone_first,
                "two_surfaces": self.two_surfaces,
            }

    def update_flags(self, body: dict) -> dict:
        with self.lock:
            for key in ("captcha", "rate_limited", "logged_out", "fail_send", "silent_drop") + LOGIN_BOOLS:
                if key in body:
                    setattr(self, key, bool(body[key]))
            if "search_delay" in body:
                try:
                    self.search_delay = max(0.0, float(body.get("search_delay") or 0))
                except (TypeError, ValueError):
                    self.search_delay = 0.0
            if "upload_delay" in body:
                # 发布页「正在上传」至少持续多少秒（测试用），最长 60 秒。
                try:
                    self.upload_delay = min(60.0, max(0.0, float(body.get("upload_delay") or 0)))
                except (TypeError, ValueError):
                    self.upload_delay = 0.0
            for key in LOGIN_SECONDS:
                if key in body:
                    setattr(self, key, _seconds(body.get(key), 0.0))
            if "feed_risk_after" in body:
                try:
                    self.feed_risk_after = max(0, int(body.get("feed_risk_after") or 0))
                except (TypeError, ValueError):
                    self.feed_risk_after = 0
                self.feed_served = 0
            return {
                "captcha": self.captcha,
                "rate_limited": self.rate_limited,
                "logged_out": self.logged_out,
                "fail_send": self.fail_send,
                "silent_drop": self.silent_drop,
                "hide_qr": self.hide_qr,
                "phone_first": self.phone_first,
                "two_surfaces": self.two_surfaces,
                "qr_refresh": self.qr_refresh,
                "qr_expire": self.qr_expire,
                "confirm_delay": self.confirm_delay,
                "feed_risk_after": self.feed_risk_after,
            }

    def scan_state(self, surface: str) -> str:
        with self.lock:
            return self.scan.get(surface, "waiting")

    def set_scan(self, surface: str, state: str) -> None:
        """模拟手机端：waiting 没扫（或扫了又取消）、scanned 已扫码待确认、confirmed 已在手机上确认。"""
        with self.lock:
            if surface in self.scan and state in SCAN_STATES:
                self.scan[surface] = state

    def feed_blocked(self) -> bool:
        """推荐流又被要了一批。超过设定的批数就出验证码，之后全站的页面都带验证码遮罩。"""
        with self.lock:
            self.feed_served += 1
            if self.feed_risk_after and self.feed_served > self.feed_risk_after:
                self.captcha = True
                return True
            return False

    def is_engaged(self, kind: str, key: str) -> bool:
        with self.lock:
            return key in self.engaged[kind]

    def set_engaged(self, kind: str, key: str, on: bool) -> int:
        """点赞 / 收藏 / 关注，或者取消。返回这一类现在一共有多少个。"""
        with self.lock:
            bucket = self.engaged[kind]
            if on:
                bucket.setdefault(key, iso_now())
            else:
                bucket.pop(key, None)
            return len(bucket)

    def engaged_snapshot(self, kind: str) -> list[dict]:
        with self.lock:
            return [{"key": key, "at": at} for key, at in self.engaged[kind].items()]

    def next_id(self, prefix: str) -> str:
        with self.lock:
            value = f"{prefix}-{self.seq}"
            self.seq += 1
            return value

    def bump_submit(self) -> None:
        with self.lock:
            self.submit_count += 1

    def add_outbox(self, item: dict) -> None:
        with self.lock:
            self.outbox.append(item)

    def outbox_snapshot(self) -> list[dict]:
        with self.lock:
            return list(self.outbox)

    def add_user_comment(self, item: dict) -> None:
        with self.lock:
            self.user_comments.append(item)

    def comments_for(self, post_id: str) -> list[dict]:
        with self.lock:
            return [c for c in self.user_comments if c.get("_post_id") == post_id]

    def enter_search(self, q: str) -> dict:
        with self.lock:
            self.search_current += 1
            self.search_peak = max(self.search_peak, self.search_current)
            rec = {"q": q, "start": time.time(), "end": None}
            return rec

    def leave_search(self, rec: dict) -> None:
        with self.lock:
            self.search_current = max(0, self.search_current - 1)
            rec["end"] = time.time()
            self.search_done.append(dict(rec))

    def delay(self) -> float:
        with self.lock:
            return float(self.search_delay)

    def remember_posts(self, posts: list[dict]) -> None:
        with self.lock:
            for post in posts:
                pid = str(post.get("platform_item_id") or "")
                if pid:
                    self.posts[pid] = dict(post)

    def get_post(self, post_id: str) -> dict | None:
        with self.lock:
            found = self.posts.get(post_id)
            return dict(found) if found else None

    def upload_wait(self) -> float:
        with self.lock:
            return float(self.upload_delay)

    def add_published(self, record: dict) -> None:
        with self.lock:
            self.published.append(_copy_published(record))

    def published_snapshot(self) -> list[dict]:
        """发布页发出来的全部帖子，按发布顺序。"""
        with self.lock:
            return [_copy_published(item) for item in self.published]

    def get_published(self, post_id: str) -> dict | None:
        with self.lock:
            for item in self.published:
                if item.get("id") == post_id:
                    return _copy_published(item)
        return None

    def published_matching(self, keyword: str) -> list[dict]:
        """标题、正文或话题里含关键词的已发布帖子，新的在前；关键词为空时全部返回。"""
        needle = (keyword or "").strip().lower()
        with self.lock:
            found = []
            for item in reversed(self.published):
                texts = [str(item.get("title") or ""), str(item.get("body") or "")]
                texts.extend(str(tag) for tag in item.get("tags") or [])
                if not needle or any(needle in text.lower() for text in texts):
                    found.append(_copy_published(item))
            return found

    def metrics(self) -> dict:
        with self.lock:
            return {
                "submit_count": self.submit_count,
                "search_peak": self.search_peak,
                "search_current": self.search_current,
                "searches": list(self.search_done),
            }

    def set_probe(self, payload: dict) -> None:
        with self.lock:
            self.probe = dict(payload)

    def get_probe(self) -> dict:
        with self.lock:
            return dict(self.probe)

    def clear_probe(self) -> None:
        with self.lock:
            self.probe = {}

    def _append(self, bucket: dict, thread_id: str, kind: str, peer: dict, item, message: dict) -> None:
        thread = bucket.get(thread_id)
        if thread is None:
            thread = {
                "kind": kind,
                "platform_thread_id": thread_id,
                "peer": peer,
                "item": item,
                "messages": [],
            }
            bucket[thread_id] = thread
        thread["messages"].append(message)
        if peer and not thread.get("peer"):
            thread["peer"] = peer

    def add_dm(self, *, base: str, uid: str, name: str | None, text: str, direction: str) -> dict:
        message = {
            "platform_msg_id": self.next_id("m"),
            "direction": direction,
            "text": text,
            "sent_at": iso_now(),
        }
        peer = user_ref(base, uid, name)
        with self.lock:
            self._append(self.dm_threads, f"dm:{uid}", "dm", peer, None, message)
        return message

    def add_note(
        self,
        *,
        base: str,
        uid: str,
        name: str | None,
        text: str,
        post_id: str | None,
        comment_id: str | None,
        title: str | None,
    ) -> dict:
        message = {
            "platform_msg_id": self.next_id("n"),
            "direction": "in",
            "text": text,
            "sent_at": iso_now(),
        }
        peer = user_ref(base, uid, name)
        thread_id = f"comment:{post_id or 'post'}:{comment_id or uid}"
        item = None
        if post_id:
            item = {
                "platform_item_id": post_id,
                "url": f"{base}/post/{post_id}",
                "title": title or "",
            }
        with self.lock:
            self._append(self.note_threads, thread_id, "comment", peer, item, message)
        return message

    def threads(self, kind: str) -> list[dict]:
        with self.lock:
            source = self.dm_threads if kind == "dm" else self.note_threads
            return [_copy_thread(t) for t in source.values()]


def _copy_published(record: dict) -> dict:
    copied = dict(record)
    copied["tags"] = list(record.get("tags") or [])
    copied["files"] = [dict(item) for item in record.get("files") or []]
    copied["cover"] = dict(record["cover"]) if record.get("cover") else None
    return copied


def _copy_thread(thread: dict) -> dict:
    return {
        "kind": thread["kind"],
        "platform_thread_id": thread["platform_thread_id"],
        "peer": dict(thread.get("peer") or {}),
        "item": dict(thread["item"]) if thread.get("item") else None,
        "messages": [dict(m) for m in thread.get("messages") or []],
    }


STATE = SiteState()
