import asyncio
import logging
from types import SimpleNamespace

from mkrunner.adaptive import ai_supported, semantic_locator
from mkrunner.adapters.base import ai_locator


class _Hit:
    async def count(self):
        return 1

    def nth(self, _index):
        return self

    @property
    def first(self):
        return self

    async def is_visible(self):
        return True


class _Page:
    def locator(self, _selector):
        return _Hit()


def _ctx(calls):
    async def resolver(key, _scope):
        calls.append(key)
        return ["body > div"]

    return SimpleNamespace(ai_resolver=resolver, ai_selectors={}, page=_Page(), log=logging.getLogger("test"))


def test_presence_checks_never_ask_ai():
    calls: list[str] = []
    ctx = _ctx(calls)
    for key in ("captcha.mask", "login.wall", "login.verify", "toast.error", "nav.avatar", "post.liked", "user.following", "comments.empty"):
        assert not ai_supported(key)
        assert asyncio.run(ai_locator(ctx, key)) is None
    assert calls == []


def test_action_keys_still_use_ai():
    calls: list[str] = []
    ctx = _ctx(calls)
    assert asyncio.run(ai_locator(ctx, "comments.item")) is not None
    assert calls == ["comments.item"]


def test_toasts_skip_semantic_text_match():
    assert asyncio.run(semantic_locator(_Page(), "toast.error")) is None
