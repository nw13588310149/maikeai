"""发布任务里不需要浏览器的部分：载荷解析、素材缓存、下载失败的上报、假平台站的发布接口。"""

from __future__ import annotations

import asyncio
import hashlib
import os
import socket
import time

import httpx
import pytest

import mkrunner.assets as assets_module
from mkrunner.adapters import get_registry
from mkrunner.adapters.base import CAPABILITIES, AdapterError, PlatformAdapter, Rejected, Unsupported
from mkrunner.assets import AssetCache, AssetError, cache_name, extension_of, sweep_cache
from mkrunner.client import LeaseLost, RunnerClient
from mkrunner.config import load_settings
from mkrunner.jobs import CAPABILITY, KINDS, WRITE_KINDS, JobRunner, classify_failure, parse_publish, wrap_result, write_result
from mkrunner.selectors import SelectorStore
from mkrunner.types import FileRef, PayloadError, PublishPost, SendResult

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
RESULT_KEYS = {"state", "platform_ref", "error_code", "error", "url"}


def ref(asset_id=1, name="图一.jpg", mime="image/jpeg", size=10, sha256=SHA_A):
    return {"asset_id": asset_id, "name": name, "mime": mime, "size": size, "sha256": sha256}


def image_post(**changes):
    post = {
        "format": "image_text",
        "title": "周末探店",
        "body": "第一行\n第二行",
        "hashtags": ["探店", "咖啡"],
        "images": [ref(1, "图一.jpg", sha256=SHA_A), ref(2, "图二.png", "image/png", 20, SHA_B)],
        "video": None,
        "cover": ref(3, "封面.jpg", sha256=SHA_C),
        "declare_ai": True,
    }
    post.update(changes)
    return post


def video_post(**changes):
    post = {
        "format": "video",
        "title": "新品上手",
        "body": "一段说明",
        "hashtags": [],
        "images": [],
        "video": ref(5, "成片.mp4", "video/mp4", 4096, SHA_B),
        "cover": None,
        "declare_ai": False,
    }
    post.update(changes)
    return post


def without(post, key):
    post = dict(post)
    post.pop(key)
    return post


def test_publish_payload_parsing():
    post = PublishPost.from_payload({"publication_id": 9, "post": image_post()})
    assert post.format == "image_text"
    assert post.title == "周末探店"
    assert post.body == "第一行\n第二行"
    assert post.hashtags == ["探店", "咖啡"]
    assert post.declare_ai is True
    assert [item.asset_id for item in post.images] == [1, 2]
    assert post.images[1] == FileRef(asset_id=2, name="图二.png", mime="image/png", size=20, sha256=SHA_B, path="")
    assert post.video is None
    assert post.cover.sha256 == SHA_C
    assert [item.asset_id for item in post.media()] == [1, 2]
    assert [item.asset_id for item in post.files()] == [1, 2, 3]
    assert all(item.path == "" for item in post.files())

    video = PublishPost.from_payload({"post": video_post()})
    assert video.format == "video"
    assert [item.asset_id for item in video.media()] == [5]
    assert [item.asset_id for item in video.files()] == [5]
    assert video.cover is None
    assert video.declare_ai is False


def test_publish_payload_is_cleaned_and_defaults():
    raw = image_post(
        title="  带空格的标题 ",
        body="第一行\r\n第二行\r\n",
        hashtags=["#探店", " ＃咖啡 ", "", "探店", "#"],
        images=[ref(1, name="", mime="", sha256=SHA_A.upper())],
    )
    # video、cover、declare_ai 可以不带：没有视频、没有封面、不声明 AI。
    for key in ("video", "cover", "declare_ai"):
        raw.pop(key)
    post = PublishPost.from_dict(raw)
    assert post.title == "带空格的标题"
    assert post.body == "第一行\n第二行"
    assert post.hashtags == ["探店", "咖啡"]
    assert post.images[0].sha256 == SHA_A
    assert post.images[0].name == ""
    assert post.images[0].mime == ""
    assert post.video is None
    assert post.cover is None
    assert post.declare_ai is False
    assert PublishPost.from_dict(without(image_post(), "hashtags")).hashtags == []
    assert PublishPost.from_dict(image_post(body="")).body == ""
    text_id = PublishPost.from_dict(image_post(images=[ref(" a-9 ")]))
    assert text_id.images[0].asset_id == "a-9"


BAD_PAYLOADS = [
    ("载荷不是对象", None, "载荷"),
    ("载荷是列表", [], "载荷"),
    ("缺 post", {"publication_id": 1}, "post"),
    ("post 是空值", {"post": None}, "post"),
    ("post 不是对象", {"post": "x"}, "post"),
    ("缺 format", {"post": without(image_post(), "format")}, "format"),
    ("format 不认识", {"post": image_post(format="mix_cut")}, "format"),
    ("format 类型不对", {"post": image_post(format=1)}, "format"),
    ("缺 title", {"post": without(image_post(), "title")}, "title"),
    ("title 类型不对", {"post": image_post(title=123)}, "title"),
    ("title 是空值", {"post": image_post(title=None)}, "title"),
    ("缺 body", {"post": without(image_post(), "body")}, "body"),
    ("body 类型不对", {"post": image_post(body=["a"])}, "body"),
    ("hashtags 不是列表", {"post": image_post(hashtags="探店")}, "hashtags"),
    ("hashtags 里有数字", {"post": image_post(hashtags=["探店", 3])}, "hashtags"),
    ("images 不是列表", {"post": image_post(images={"a": 1})}, "images"),
    ("images 里不是对象", {"post": image_post(images=["x"])}, "images[0]"),
    ("图文没有图片", {"post": image_post(images=[])}, "images"),
    ("图文缺 images", {"post": without(image_post(), "images")}, "images"),
    ("视频没有视频文件", {"post": video_post(video=None)}, "video"),
    ("video 不是对象", {"post": video_post(video="成片.mp4")}, "video"),
    ("cover 不是对象", {"post": image_post(cover=7)}, "cover"),
    ("declare_ai 类型不对", {"post": image_post(declare_ai="yes")}, "declare_ai"),
    ("文件缺 asset_id", {"post": image_post(images=[without(ref(), "asset_id")])}, "asset_id"),
    ("asset_id 是布尔", {"post": image_post(images=[ref(True)])}, "asset_id"),
    ("asset_id 是小数", {"post": image_post(images=[ref(1.5)])}, "asset_id"),
    ("asset_id 是空串", {"post": image_post(images=[ref("  ")])}, "asset_id"),
    ("asset_id 是 0", {"post": image_post(images=[ref(0)])}, "asset_id"),
    ("文件缺 name", {"post": image_post(images=[without(ref(), "name")])}, "name"),
    ("name 类型不对", {"post": image_post(images=[ref(name=5)])}, "name"),
    ("文件缺 mime", {"post": image_post(images=[without(ref(), "mime")])}, "mime"),
    ("文件缺 size", {"post": image_post(images=[without(ref(), "size")])}, "size"),
    ("size 是字符串", {"post": image_post(images=[ref(size="10")])}, "size"),
    ("size 是布尔", {"post": image_post(images=[ref(size=True)])}, "size"),
    ("size 是 0", {"post": image_post(images=[ref(size=0)])}, "size"),
    ("size 是负数", {"post": image_post(images=[ref(size=-4)])}, "size"),
    ("文件缺 sha256", {"post": image_post(images=[without(ref(), "sha256")])}, "sha256"),
    ("sha256 太短", {"post": image_post(images=[ref(sha256="abc")])}, "sha256"),
    ("sha256 不是十六进制", {"post": image_post(images=[ref(sha256="z" * 64)])}, "sha256"),
    ("sha256 类型不对", {"post": image_post(images=[ref(sha256=12)])}, "sha256"),
    ("第二张图有问题", {"post": image_post(images=[ref(), ref(size=None)])}, "images[1]"),
    ("封面有问题", {"post": image_post(cover=ref(sha256=""))}, "post.cover"),
]


@pytest.mark.parametrize("name,payload,needle", BAD_PAYLOADS, ids=[item[0] for item in BAD_PAYLOADS])
def test_publish_payload_errors(name, payload, needle):
    with pytest.raises(PayloadError) as caught:
        PublishPost.from_payload(payload)
    message = str(caught.value)
    assert message.startswith("发布任务的数据"), message
    assert needle in message, message
    with pytest.raises(AdapterError) as wrapped:
        parse_publish(payload)
    assert wrapped.value.code == "internal"
    assert wrapped.value.message == message


def test_publish_kind_is_registered_as_write():
    assert "publish" in KINDS
    assert "publish" in WRITE_KINDS
    assert CAPABILITY["publish"] == "publish"
    assert "publish" in CAPABILITIES
    assert set(CAPABILITY.values()) <= CAPABILITIES
    assert get_registry()["fake"].capabilities <= CAPABILITIES
    before = classify_failure(AdapterError("network", "断网"), kind="publish", submitted=False)
    assert before[:2] == ("failed", "network")
    after = classify_failure(AdapterError("network", "断网"), kind="publish", submitted=True)
    assert after[:2] == ("uncertain", "network")
    rejected = classify_failure(Rejected("发布失败"), kind="publish", submitted=True)
    assert rejected == ("failed", "rejected", "发布失败")
    timed = classify_failure(TimeoutError(), kind="publish", submitted=True)
    assert timed[:2] == ("uncertain", "timeout")


@pytest.mark.asyncio
async def test_base_adapter_publish_is_unsupported():
    adapter = PlatformAdapter()
    assert "publish" not in adapter.capabilities
    with pytest.raises(Unsupported):
        await adapter.publish(None, None)


def test_publish_result_shape():
    sent = SendResult(state="sent", platform_ref="pub-3", url="http://127.0.0.1:1/post/pub-3")
    result, status, code, error = wrap_result("publish", sent, remote=False, storage_state=None)
    assert status == "done"
    assert code is None and error is None
    assert result == {
        "state": "sent",
        "platform_ref": "pub-3",
        "error_code": None,
        "error": None,
        "url": "http://127.0.0.1:1/post/pub-3",
    }
    plain = SendResult(state="uncertain", error_code="timeout", error="没有得到确认")
    result, status, code, error = wrap_result("publish", plain, remote=False, storage_state=None)
    assert status == "uncertain"
    assert set(result) == RESULT_KEYS
    assert result["url"] == ""
    assert (code, error) == ("timeout", "没有得到确认")
    # 其他写任务的结果仍然只有契约第 6 节的四个字段。
    other, _status, _code, _error = wrap_result("comment", sent, remote=False, storage_state=None)
    assert set(other) == {"state", "platform_ref", "error_code", "error"}
    failed = write_result({}, "failed", "network", "素材下载失败", kind="publish")
    assert failed == {"state": "failed", "platform_ref": None, "error_code": "network", "error": "素材下载失败", "url": ""}
    unsure = write_result({}, "uncertain", "timeout", "超时", kind="publish")
    assert unsure["state"] == "uncertain" and unsure["url"] == ""
    kept = write_result(result, "uncertain", "timeout", "x", kind="publish")
    assert kept == result
    assert "url" not in write_result({}, "failed", "rejected", "失败", kind="comment")
    assert SendResult.from_dict({"state": "sent", "url": "u"}).url == "u"


def test_cache_file_name():
    assert extension_of("图一.JPG", "image/jpeg") == ".jpg"
    assert extension_of("成片.final.mp4", "") == ".mp4"
    assert extension_of("没有扩展名", "image/png") == ".png"
    assert extension_of("", "video/mp4; codecs=avc1") == ".mp4"
    assert extension_of("", "") == ""
    assert extension_of("怪名字.j pg", "image/webp") == ".webp"
    assert extension_of("..\\..\\evil\\x.png", "") == ".png"
    assert extension_of("a/b/c.太长的扩展名扩展名", "") == ""
    item = FileRef(asset_id=1, name="../../封面.PNG", mime="image/png", size=3, sha256=SHA_A)
    assert cache_name(item) == SHA_A + ".png"


def test_sweep_cache_removes_only_stale_files(tmp_path):
    now = time.time()
    day = 86400
    fresh = tmp_path / (SHA_A + ".jpg")
    used = tmp_path / (SHA_B + ".mp4")
    stale = tmp_path / (SHA_C + ".png")
    part_new = tmp_path / (SHA_A + ".jpg.1234abcd.part")
    part_old = tmp_path / (SHA_B + ".mp4.99999999.part")
    folder = tmp_path / "子目录"
    folder.mkdir()
    for path in (fresh, used, stale, part_new, part_old):
        path.write_bytes(b"x")
    os.utime(fresh, (now - 60, now - 60))
    os.utime(used, (now - 6.9 * day, now - 6.9 * day))
    os.utime(stale, (now - 7.1 * day, now - 7.1 * day))
    os.utime(part_new, (now - 600, now - 600))
    os.utime(part_old, (now - 2 * 3600, now - 2 * 3600))
    assert sweep_cache(tmp_path, now=now) == 2
    assert fresh.exists() and used.exists() and part_new.exists()
    assert not stale.exists() and not part_old.exists()
    assert folder.exists()
    assert sweep_cache(tmp_path, now=now) == 0
    assert sweep_cache(tmp_path / "不存在") == 0


def lease(control, payload, **kwargs):
    """入队一个 publish 任务并当场领走，返回执行端会拿到的那个任务对象。"""
    control.enqueue(kind="publish", account_id=1, payload=payload, **kwargs)
    return control.take(1, [])[0]


def payload_of(*refs, video=None, cover=None):
    post = {
        "format": "video" if video else "image_text",
        "title": "缓存测试",
        "body": "正文",
        "hashtags": [],
        "images": list(refs),
        "video": video,
        "cover": cover,
        "declare_ai": False,
    }
    return {"publication_id": 1, "post": post}


def parts_in(directory):
    if not directory.exists():
        return []
    return [path.name for path in directory.iterdir() if path.name.endswith(".part")]


def closed_port() -> int:
    """一个刚刚还空闲、现在没有人监听的本机端口。"""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture
def quick_retry(monkeypatch):
    monkeypatch.setattr(assets_module, "RETRY_PAUSE_S", 0.05)


@pytest.mark.asyncio
async def test_asset_download_then_cache_hit(tmp_path, control, control_url, quick_retry):
    control.reset()
    content = os.urandom(700_000)
    raw = control.add_asset(content, name="图一.JPG", mime="image/jpeg")
    job = lease(control, payload_of(raw))
    client = RunnerClient(control_url, control.token)
    cache = AssetCache(tmp_path / "cache" / "assets", client)
    try:
        item = FileRef.from_dict(raw)
        path = await cache.ensure(job, item)
        assert path == tmp_path / "cache" / "assets" / (raw["sha256"] + ".jpg")
        assert item.path == str(path)
        assert path.read_bytes() == content
        assert control.asset_requests(raw["asset_id"]) == 1
        hit = control.asset_hits[0]
        assert hit["job_id"] == str(job["id"])
        assert hit["lease_token"] == job["lease_token"]
        assert hit["accept_encoding"] == "identity"
        # 第二次直接用缓存，不再请求；并且把文件时间刷新成「刚用过」。
        old = time.time() - 3 * 86400
        os.utime(path, (old, old))
        again = FileRef.from_dict(raw)
        assert await cache.ensure(job, again) == path
        assert again.path == str(path)
        assert control.asset_requests(raw["asset_id"]) == 1
        assert path.stat().st_mtime > time.time() - 60
        assert parts_in(cache.directory) == []
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_asset_broken_cache_file_is_downloaded_again(tmp_path, control, control_url, quick_retry):
    control.reset()
    content = os.urandom(50_000)
    raw = control.add_asset(content, name="成片.mp4", mime="video/mp4")
    job = lease(control, payload_of(video=raw))
    client = RunnerClient(control_url, control.token)
    cache = AssetCache(tmp_path / "assets", client)
    try:
        target = cache.path_for(FileRef.from_dict(raw))
        target.parent.mkdir(parents=True)
        # 同名但内容不对（长度一样），以及长度不对，两种坏缓存都要重下。
        target.write_bytes(bytes(len(content)))
        await cache.ensure(job, FileRef.from_dict(raw))
        assert target.read_bytes() == content
        assert control.asset_requests() == 1
        target.write_bytes(content[:100])
        await cache.ensure(job, FileRef.from_dict(raw))
        assert target.read_bytes() == content
        assert control.asset_requests() == 2
        assert parts_in(cache.directory) == []
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_asset_checksum_mismatch_retries_once(tmp_path, control, control_url, quick_retry):
    control.reset()
    once = control.add_asset(os.urandom(30_000), name="一次.png", mime="image/png", mode="corrupt_once")
    always = control.add_asset(os.urandom(30_000), name="总错.png", mime="image/png", mode="corrupt")
    short = control.add_asset(os.urandom(30_000), name="少一截.png", mime="image/png", mode="truncated")
    job = lease(control, payload_of(once, always, short))
    client = RunnerClient(control_url, control.token)
    cache = AssetCache(tmp_path / "assets", client)
    try:
        good = await cache.ensure(job, FileRef.from_dict(once))
        assert hashlib.sha256(good.read_bytes()).hexdigest() == once["sha256"]
        assert control.asset_requests(once["asset_id"]) == 2
        for raw in (always, short):
            item = FileRef.from_dict(raw)
            with pytest.raises(AssetError) as caught:
                await cache.ensure(job, item)
            assert caught.value.reason == "checksum"
            assert control.asset_requests(raw["asset_id"]) == 2
            assert item.path == ""
            assert not cache.path_for(item).exists()
        assert parts_in(cache.directory) == []
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_asset_too_long_response_is_cut_off(tmp_path, control, control_url, quick_retry):
    control.reset()
    content = os.urandom(900_000)
    raw = control.add_asset(content, name="大.mp4", mime="video/mp4")
    job = lease(control, payload_of(video=raw))
    client = RunnerClient(control_url, control.token)
    cache = AssetCache(tmp_path / "assets", client)
    try:
        # 载荷声称只有 1000 字节，服务器给了 90 万：收到超出的部分就停，不往磁盘上写。
        lying = FileRef(asset_id=raw["asset_id"], name="大.mp4", mime="video/mp4", size=1000, sha256=raw["sha256"])
        part = tmp_path / "direct.part"
        size, _digest = await client.download_asset(raw["asset_id"], job["id"], job["lease_token"], part, limit=1000)
        assert size > 1000
        assert part.stat().st_size <= 1000
        with pytest.raises(AssetError) as caught:
            await cache.ensure(job, lying)
        assert caught.value.reason == "checksum"
        assert parts_in(cache.directory) == []
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_asset_missing_forbidden_and_server_error(tmp_path, control, control_url, quick_retry):
    control.reset()
    missing = control.add_asset(b"x" * 10, name="没了.jpg", mime="image/jpeg", mode="missing")
    broken = control.add_asset(b"y" * 10, name="五百.jpg", mime="image/jpeg", mode="error")
    foreign = control.add_asset(b"z" * 10, name="别人的.jpg", mime="image/jpeg")
    job = lease(control, payload_of(missing, broken))
    client = RunnerClient(control_url, control.token)
    cache = AssetCache(tmp_path / "assets", client)
    try:
        with pytest.raises(AssetError) as caught:
            await cache.ensure(job, FileRef.from_dict(missing))
        assert caught.value.reason == "not_found"
        assert control.asset_requests(missing["asset_id"]) == 1
        # 这个任务的载荷里没有引用的素材，控制面不给（403），也不重试。
        with pytest.raises(AssetError) as caught:
            await cache.ensure(job, FileRef.from_dict(foreign))
        assert caught.value.reason == "not_found"
        assert control.asset_requests(foreign["asset_id"]) == 1
        with pytest.raises(AssetError) as caught:
            await cache.ensure(job, FileRef.from_dict(broken))
        assert caught.value.reason == "network"
        assert caught.value.message
        assert control.asset_requests(broken["asset_id"]) == 2
        assert list(cache.directory.iterdir()) == []
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_asset_lease_lost_and_unreachable_server(tmp_path, control, control_url, quick_retry):
    control.reset()
    raw = control.add_asset(b"k" * 64, name="图.jpg", mime="image/jpeg")
    job = lease(control, payload_of(raw), lost=True)
    client = RunnerClient(control_url, control.token)
    cache = AssetCache(tmp_path / "assets", client)
    try:
        with pytest.raises(LeaseLost):
            await cache.ensure(job, FileRef.from_dict(raw))
        assert control.asset_requests() == 1
        assert parts_in(cache.directory) == []
    finally:
        await client.aclose()
    # 控制面连不上：按网络错误重试一次后放弃。
    dead = RunnerClient(f"http://127.0.0.1:{closed_port()}", control.token)
    offline = AssetCache(tmp_path / "offline", dead)
    try:
        with pytest.raises(AssetError) as caught:
            await offline.ensure(job, FileRef.from_dict(raw))
        assert caught.value.reason == "network"
        assert parts_in(offline.directory) == []
    finally:
        await dead.aclose()


@pytest.mark.asyncio
async def test_asset_same_file_is_downloaded_once_in_parallel(tmp_path, control, control_url, quick_retry):
    control.reset()
    content = os.urandom(120_000)
    raw = control.add_asset(content, name="同一张.jpg", mime="image/jpeg", mode="slow", chunk_delay=0.002)
    job = lease(control, payload_of(raw))
    client = RunnerClient(control_url, control.token)
    cache = AssetCache(tmp_path / "assets", client)
    try:
        refs = [FileRef.from_dict(raw) for _ in range(3)]
        paths = await asyncio.gather(*(cache.ensure(job, item) for item in refs))
        assert len(set(paths)) == 1
        assert paths[0].read_bytes() == content
        assert control.asset_requests(raw["asset_id"]) == 1
        assert parts_in(cache.directory) == []
    finally:
        await client.aclose()


class StubBrowsers:
    """素材没备好之前不应该碰浏览器；真去打开就让测试失败。"""

    def __init__(self):
        self.acquired = 0

    def pin(self, account_id):
        return None

    def unpin(self, account_id):
        return None

    async def acquire(self, account):
        self.acquired += 1
        raise AssertionError("素材还没备好就打开了浏览器")

    async def conceal(self, account_id):
        return None

    async def present(self, account_id):
        return None

    async def drop(self, account_id):
        return None

    def context_for(self, account_id):
        return None


def make_jobs(control):
    settings = load_settings()
    client = RunnerClient(settings.server, settings.token)
    browsers = StubBrowsers()
    registry = get_registry()
    jobs = JobRunner(settings, client, browsers, SelectorStore(settings.selectors_dir, registry), registry)
    return jobs, client, browsers


def report_of(control, job_id):
    with control.lock:
        return control.results.get(job_id)


def attempts_of(control, job_id):
    with control.lock:
        return [item for item in control.attempts if item["id"] == job_id]


@pytest.mark.asyncio
async def test_download_failure_is_reported_as_failed_network(runner_env, control, quick_retry):
    good = control.add_asset(os.urandom(2000), name="好的.jpg", mime="image/jpeg")
    gone = control.add_asset(os.urandom(2000), name="没了.jpg", mime="image/jpeg", mode="missing")
    wrong = control.add_asset(os.urandom(2000), name="总错.jpg", mime="image/jpeg", mode="corrupt")
    down = control.add_asset(os.urandom(2000), name="五百.jpg", mime="image/jpeg", mode="error")
    jobs, client, browsers = make_jobs(control)
    try:
        for bad in (gone, wrong, down):
            job = lease(control, payload_of(good, bad))
            await jobs.execute(job)
            body = report_of(control, job["id"])
            assert body["status"] == "failed", body
            assert body["error_code"] == "network", body
            assert body["error"].startswith("素材下载失败"), body
            assert body["result"] == {
                "state": "failed",
                "platform_ref": None,
                "error_code": "network",
                "error": body["error"],
                "url": "",
            }
            assert body["artifact_ids"] == []
            assert len(attempts_of(control, job["id"])) == 1
        assert browsers.acquired == 0
        # 前面那张好的图已经在缓存里，三次任务只下了一次；任务结束后缓存不删。
        assert control.asset_requests(good["asset_id"]) == 1
        cached = runner_env / "cache" / "assets" / (good["sha256"] + ".jpg")
        assert cached.exists()
        assert parts_in(cached.parent) == []
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_bad_publish_payload_is_reported_as_internal(runner_env, control):
    raw = control.add_asset(os.urandom(100), name="图.jpg", mime="image/jpeg")
    broken = dict(raw)
    broken.pop("sha256")
    jobs, client, browsers = make_jobs(control)
    try:
        job = lease(control, payload_of(broken))
        await jobs.execute(job)
        body = report_of(control, job["id"])
        assert body["status"] == "failed", body
        assert body["error_code"] == "internal", body
        assert "post.images[0]" in body["error"] and "sha256" in body["error"]
        assert set(body["result"]) == RESULT_KEYS
        assert body["result"]["state"] == "failed"
        assert control.asset_requests() == 0
        assert browsers.acquired == 0
        empty = lease(control, {"publication_id": 2})
        await jobs.execute(empty)
        body = report_of(control, empty["id"])
        assert (body["status"], body["error_code"]) == ("failed", "internal")
        assert "post" in body["error"]
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_cancel_during_download(runner_env, control, quick_retry):
    raw = control.add_asset(os.urandom(200_000), name="慢.mp4", mime="video/mp4", mode="slow", chunk_delay=0.1)
    jobs, client, browsers = make_jobs(control)
    try:
        job = lease(control, payload_of(video=raw), lease_seconds=120)
        task = asyncio.create_task(jobs.execute(job))
        deadline = time.time() + 10
        while control.asset_requests() == 0 and time.time() < deadline:
            await asyncio.sleep(0.05)
        assert control.asset_requests() == 1
        await asyncio.sleep(0.4)
        cache_dir = runner_env / "cache" / "assets"
        assert len(parts_in(cache_dir)) == 1
        began = time.time()
        await jobs.request_cancel(job["id"])
        await asyncio.wait_for(task, 10)
        assert time.time() - began < 5
        body = report_of(control, job["id"])
        assert body["status"] == "failed", body
        assert body["error_code"] == "cancelled", body
        assert set(body["result"]) == RESULT_KEYS
        assert parts_in(cache_dir) == []
        assert not (cache_dir / (raw["sha256"] + ".mp4")).exists()
        assert browsers.acquired == 0
        # 还没开始就被取消的发布任务，上报的 result 也是完整结构。
        later = lease(control, payload_of(video=raw), lease_seconds=120)
        await jobs.request_cancel(later["id"])
        await jobs.execute(later)
        body = report_of(control, later["id"])
        assert (body["status"], body["error_code"]) == ("failed", "cancelled")
        assert body["result"] == {
            "state": "failed",
            "platform_ref": None,
            "error_code": "cancelled",
            "error": "任务已取消",
            "url": "",
        }
        assert control.asset_requests() == 1
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_download_stops_at_job_deadline(runner_env, control, quick_retry):
    raw = control.add_asset(os.urandom(200_000), name="慢.mp4", mime="video/mp4", mode="slow", chunk_delay=0.2)
    jobs, client, browsers = make_jobs(control)
    try:
        # 租约 22 秒时任务时限是 5 秒；这个素材要 40 秒才给完。
        job = lease(control, payload_of(video=raw), lease_seconds=22)
        began = time.time()
        await asyncio.wait_for(jobs.execute(job), 20)
        assert 4 <= time.time() - began < 12
        body = report_of(control, job["id"])
        assert body["status"] == "failed", body
        assert body["error_code"] == "network", body
        assert body["error"].startswith("素材下载失败"), body
        assert parts_in(runner_env / "cache" / "assets") == []
        assert browsers.acquired == 0
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_lease_lost_during_download_discards_result(runner_env, control, quick_retry):
    raw = control.add_asset(os.urandom(100), name="图.jpg", mime="image/jpeg")
    jobs, client, browsers = make_jobs(control)
    try:
        job = lease(control, payload_of(raw), lost=True)
        await jobs.execute(job)
        assert report_of(control, job["id"]) is None
        assert attempts_of(control, job["id"]) == []
        assert browsers.acquired == 0
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_startup_sweeps_asset_cache(runner_env, control):
    from mkrunner.loop import RunnerApp

    cache_dir = runner_env / "cache" / "assets"
    cache_dir.mkdir(parents=True, exist_ok=True)
    stale = cache_dir / (SHA_A + ".jpg")
    fresh = cache_dir / (SHA_B + ".jpg")
    stale.write_bytes(b"old")
    fresh.write_bytes(b"new")
    old = time.time() - 8 * 86400
    os.utime(stale, (old, old))
    app = RunnerApp(load_settings())
    task = asyncio.create_task(app.run())
    try:
        deadline = time.time() + 10
        while stale.exists() and time.time() < deadline:
            await asyncio.sleep(0.05)
        assert not stale.exists()
        assert fresh.exists()
    finally:
        app.request_stop()
        await asyncio.wait_for(task, 20)


def site_login(site_url):
    client = httpx.Client(base_url=site_url, timeout=30, verify=False, trust_env=False)
    client.post("/__control/reset")
    assert client.post("/api/auth/scan").json()["ok"] is True
    return client


def test_fakesite_publish_api(site_url):
    client = site_login(site_url)
    try:
        page = client.get("/publish")
        assert page.status_code == 200
        for testid in (
            "publish-title",
            "publish-body",
            "publish-tags",
            "publish-files",
            "publish-cover",
            "publish-upload-status",
            "publish-progress",
            "publish-declare-ai",
            "publish-submit",
        ):
            assert f"data-testid='{testid}'" in page.text
        assert "data-testid='publish-submit' type='button' disabled" in page.text
        one = os.urandom(3000)
        two = os.urandom(5_000_000)
        cover = os.urandom(900)
        sent = client.post(
            "/api/publish",
            data={"title": " 周末探店 ", "body": "第一行\r\n第二行", "tags": "#探店 咖啡  探店", "declare_ai": "1"},
            files=[
                ("files", ("图一.jpg", one, "image/jpeg")),
                ("files", ("图二.png", two, "image/png")),
                ("cover", ("封面.jpg", cover, "image/jpeg")),
            ],
        )
        assert sent.status_code == 200, sent.text
        body = sent.json()
        assert body["ok"] is True
        post_id = body["id"]
        posts = client.get("/__control/posts").json()
        assert posts["count"] == 1
        item = posts["items"][0]
        assert list(item) == ["id", "uid", "title", "body", "tags", "declare_ai", "files", "cover", "created_at"]
        assert item["id"] == post_id
        assert item["uid"] == "me-001"
        assert item["title"] == "周末探店"
        assert item["body"] == "第一行\n第二行"
        assert item["tags"] == ["探店", "咖啡"]
        assert item["declare_ai"] is True
        assert item["files"] == [
            {"name": "图一.jpg", "size": len(one), "sha256": hashlib.sha256(one).hexdigest()},
            {"name": "图二.png", "size": len(two), "sha256": hashlib.sha256(two).hexdigest()},
        ]
        assert item["cover"] == {"name": "封面.jpg", "size": len(cover), "sha256": hashlib.sha256(cover).hexdigest()}
        assert item["created_at"].endswith("Z")
        # 帖子页：标题、正文、话题、文件个数、AI 标记。
        shown = client.get(f"/post/{post_id}")
        assert shown.status_code == 200
        assert "<h1 data-testid='post-title'>周末探店</h1>" in shown.text
        assert "第一行\n第二行" in shown.text
        assert "data-testid='post-tag'>#探店<" in shown.text and "data-testid='post-tag'>#咖啡<" in shown.text
        assert "data-testid='post-files' data-count='2'>共 2 个文件<" in shown.text
        assert "data-testid='post-ai'>内容由 AI 生成<" in shown.text
        # 能搜到；一开始没有评论，可以评论。
        for query in ("探店", "咖啡", "第二行"):
            found = client.get("/api/search", params={"q": query, "sort": "latest"}).json()["items"]
            assert found[0]["platform_item_id"] == post_id
            assert found[0]["url"] == f"{site_url}/post/{post_id}"
            general = client.get("/api/search", params={"q": query}).json()["items"]
            assert general[0]["platform_item_id"] == post_id
        other = client.get("/api/search", params={"q": "完全无关的词"}).json()["items"]
        assert post_id not in [row["platform_item_id"] for row in other]
        assert client.get(f"/api/posts/{post_id}/comments").json()["comments"] == []
        said = client.post(f"/api/posts/{post_id}/comments", json={"text": "自己先评论一句"}).json()
        assert said["ok"] is True
        comments = client.get(f"/api/posts/{post_id}/comments").json()["comments"]
        assert [row["content"] for row in comments] == ["自己先评论一句"]
        # 不声明 AI 的视频：帖子页没有 AI 标记。
        clip = os.urandom(40_000)
        video = client.post(
            "/api/publish",
            data={"title": "新品上手", "body": "", "tags": "", "declare_ai": "0"},
            files=[("files", ("成片.mp4", clip, "video/mp4"))],
        ).json()
        posts = client.get("/__control/posts").json()
        assert posts["count"] == 2
        assert posts["items"][1]["declare_ai"] is False
        assert posts["items"][1]["cover"] is None
        assert posts["items"][1]["tags"] == []
        assert posts["items"][1]["files"][0]["sha256"] == hashlib.sha256(clip).hexdigest()
        assert "post-ai" not in client.get(f"/post/{video['id']}").text
        outbox = client.get("/__control/outbox").json()["items"]
        published = [row for row in outbox if row["kind"] == "publish"]
        assert [(row["text"], row["status"], row["id"]) for row in published] == [
            ("周末探店", "sent", post_id),
            ("新品上手", "sent", video["id"]),
        ]
        client.post("/__control/reset")
        assert client.get("/__control/posts").json() == {"items": [], "count": 0}
    finally:
        client.close()


def test_fakesite_publish_rejections_and_flags(site_url):
    client = site_login(site_url)
    picture = ("files", ("图.jpg", b"picture-bytes", "image/jpeg"))
    clip = ("files", ("片.mp4", b"video-bytes", "video/mp4"))

    def send(title="标题", files=(picture,)):
        return client.post("/api/publish", data={"title": title, "body": "正文", "tags": ""}, files=list(files) or None)

    def count():
        return client.get("/__control/posts").json()["count"]

    try:
        empty = send(title="   ")
        assert (empty.status_code, empty.json()["error"]) == (400, "标题不能为空")
        nothing = client.post("/api/publish", files=[("title", (None, "只有标题"))])
        assert nothing.status_code == 400
        assert "至少" in nothing.json()["error"]
        mixed = send(files=(picture, clip))
        assert mixed.status_code == 400 and "视频" in mixed.json()["error"]
        double = send(files=(clip, clip))
        assert double.status_code == 400 and "视频" in double.json()["error"]
        plain = client.post("/api/publish", json={"title": "不是表单"})
        assert (plain.status_code, plain.json()["error"]) == (400, "表单格式不正确")
        assert count() == 0
        assert client.get("/__control/metrics").json()["submit_count"] == 0
        client.post("/__control/state", json={"fail_send": True})
        failed = send(title="会被拒绝")
        assert (failed.status_code, failed.json()) == (400, {"error": "发布失败"})
        client.post("/__control/state", json={"fail_send": False, "silent_drop": True})
        dropped = send(title="会被丢掉")
        assert (dropped.status_code, dropped.json()) == (200, {"ok": True})
        client.post("/__control/state", json={"silent_drop": False, "rate_limited": True})
        limited = send(title="太频繁")
        assert (limited.status_code, limited.json()) == (429, {"error": "操作太频繁"})
        client.post("/__control/state", json={"rate_limited": False})
        assert count() == 0
        outbox = client.get("/__control/outbox").json()["items"]
        assert [(row["kind"], row["text"], row["status"], row["id"]) for row in outbox] == [
            ("publish", "会被拒绝", "failed", None),
            ("publish", "会被丢掉", "dropped", None),
            ("publish", "太频繁", "rejected", None),
        ]
        assert client.get("/__control/metrics").json()["submit_count"] == 3
        # 验证码开关：页面带遮罩。掉线开关：页面跳登录页，接口返回 401。
        client.post("/__control/state", json={"captcha": True})
        assert "data-testid=\"captcha-mask\"" in client.get("/publish").text
        client.post("/__control/state", json={"captcha": False, "logged_out": True})
        gone = client.get("/publish", follow_redirects=False)
        assert (gone.status_code, gone.headers["location"]) == (302, "/login")
        denied = send(title="掉线了")
        assert (denied.status_code, denied.json()) == (401, {"error": "需要登录"})
        client.post("/__control/state", json={"logged_out": False})
        anonymous = httpx.Client(verify=False, trust_env=False).get(site_url + "/publish", follow_redirects=False, timeout=10)
        assert (anonymous.status_code, anonymous.headers["location"]) == (302, "/login")
        assert count() == 0
        # upload_delay 会写进发布页，页面按它拉长「正在上传」。
        assert "const UPLOAD_MIN_MS = 500;" in client.get("/publish").text
        client.post("/__control/state", json={"upload_delay": 1.5})
        assert "const UPLOAD_MIN_MS = 1500;" in client.get("/publish").text
        ok = send(title="恢复正常")
        assert ok.status_code == 200 and ok.json()["id"]
        assert count() == 1
    finally:
        client.post("/__control/reset")
        client.close()
