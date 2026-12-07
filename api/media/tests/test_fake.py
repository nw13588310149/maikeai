"""假实现（cfg.fake=True）：结果确定、不发网络请求。没装假上游时任何请求都会让用例失败（见 conftest）。"""

from __future__ import annotations

import io
import time
import wave

import pytest
from PIL import Image

import api.media as media
import api.media.fake as fake
from api.media.tests.helpers import fake_cfg, requires_ffmpeg

# ---------- 配图 ----------


def test_fake_image_opens_and_uses_configured_size():
    result = media.generate_image(fake_cfg(image_size="600*800", image_model="some-model"), "一杯放在窗台上的手冲咖啡")
    assert result.mime == "image/jpeg"
    assert (result.width, result.height) == (600, 800)
    assert result.model == "some-model"
    opened = Image.open(io.BytesIO(result.data))
    assert opened.format == "JPEG"
    assert opened.size == (600, 800)


def test_fake_image_default_size_and_explicit_size():
    assert media.generate_image(fake_cfg(), "海边的日落").width == 1104
    assert media.generate_image(fake_cfg(), "海边的日落").height == 1472
    square = media.generate_image(fake_cfg(), "海边的日落", size="512*512")
    assert (square.width, square.height) == (512, 512)


def test_fake_image_is_deterministic_and_depends_on_prompt():
    first = media.generate_image(fake_cfg(image_size="320*400"), "春天的樱花")
    again = media.generate_image(fake_cfg(image_size="320*400"), "春天的樱花")
    other = media.generate_image(fake_cfg(image_size="320*400"), "冬天的雪山")
    assert first.data == again.data
    assert first.data != other.data
    # 底色由提示词的哈希决定：两张图左上角的颜色不一样
    corner_first = Image.open(io.BytesIO(first.data)).getpixel((2, 2))
    corner_other = Image.open(io.BytesIO(other.data)).getpixel((2, 2))
    assert corner_first != corner_other


def test_fake_image_has_gradient():
    result = media.generate_image(fake_cfg(image_size="200*400"), "")
    opened = Image.open(io.BytesIO(result.data)).convert("RGB")
    # 没有文字时整张图只有渐变：最上面和最下面的颜色明显不同
    assert opened.getpixel((100, 5)) != opened.getpixel((100, 395))


def test_fake_image_without_font_still_works(monkeypatch):
    import api.media.fonts as fonts

    monkeypatch.setattr(fonts, "CANDIDATES", ())
    result = media.generate_image(fake_cfg(image_size="200*300"), "没有字体也要出图")
    assert (result.width, result.height) == (200, 300)


# ---------- 配音 ----------


@pytest.mark.parametrize(
    "content, seconds",
    [
        ("一二三四五六七八", 2.0),
        ("一二三四五六七八九十一二", 3.0),
        ("你好", 1.0),
        ("", 1.0),
        ("一二 三四\n五六 七八", 2.0),
    ],
)
def test_fake_speech_duration_matches_text_length(content, seconds):
    result = media.synthesize_speech(fake_cfg(), content)
    assert result.mime == "audio/wav"
    assert result.duration_ms == int(seconds * 1000)
    with wave.open(io.BytesIO(result.data), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        assert handle.getnframes() / handle.getframerate() == pytest.approx(seconds, abs=0.01)
        samples = handle.readframes(handle.getnframes())
    # 是低音量的声音，不是全零的静音，也不会很响
    peak = max(abs(int.from_bytes(samples[index : index + 2], "little", signed=True)) for index in range(0, 2000, 2))
    assert 500 < peak < 4000


def test_fake_speech_model_name():
    assert media.synthesize_speech(fake_cfg(), "你好").model == "fake-tts"
    assert media.synthesize_speech(fake_cfg(tts_model="qwen3-tts-flash"), "你好").model == "qwen3-tts-flash"


# ---------- 视频 ----------


def test_fake_video_pending_then_done(monkeypatch):
    clock = [1_800_000_000.0]
    monkeypatch.setattr(fake, "_now", lambda: clock[0])
    task_id = media.start_video(fake_cfg(video_seconds=4), "一只小猫在草地上奔跑")
    assert task_id.startswith("fake-4-")
    first = media.poll_video(fake_cfg(), task_id)
    assert first == media.VideoTask(state="pending")
    # 过了一秒再查：完成，地址以 fake:// 开头
    clock[0] += 1.2
    second = media.poll_video(fake_cfg(), task_id)
    assert second.state == "done"
    assert second.url.startswith("fake://video/4/")
    assert second.error == ""
    assert media.poll_video(fake_cfg(), task_id) == second


def test_fake_video_real_clock_goes_from_pending_to_done(monkeypatch):
    monkeypatch.setattr(fake, "PENDING_SECONDS", 0.2)
    task_id = media.start_video(fake_cfg(), "海浪拍打礁石")
    assert media.poll_video(fake_cfg(), task_id).state == "pending"
    time.sleep(0.3)
    assert media.poll_video(fake_cfg(), task_id).state == "done"


def test_fake_video_task_id_carries_seconds_and_color():
    first = media.start_video(fake_cfg(), "同一个提示词", seconds=6)
    again = media.start_video(fake_cfg(), "同一个提示词", seconds=6)
    other = media.start_video(fake_cfg(), "另一个提示词", seconds=6)
    with_image = media.start_video(fake_cfg(), "同一个提示词", image=b"picture-bytes", seconds=6)
    assert first.split("-")[1] == "6"
    # 颜色由提示词（和图片）决定；任务号本身每次都不同
    assert first.split("-")[2] == again.split("-")[2]
    assert first.split("-")[2] != other.split("-")[2]
    assert first.split("-")[2] != with_image.split("-")[2]
    assert first != again


def test_fake_video_survives_process_restart():
    # 任务号里带着全部信息：换一个进程（这里是手写的旧任务号）照样能查到结果
    task = media.poll_video(fake_cfg(), "fake-3-a1b2c3-1700000000000-9f8e7d")
    assert task == media.VideoTask(state="done", url="fake://video/3/a1b2c3.mp4")


@pytest.mark.parametrize("task_id", ["", "fake-", "fake-x-a1b2c3-1700000000000-aa", "real-task-id", "fake-3-zzzzzz-1700000000000-aa"])
def test_fake_video_bad_task_id_is_failed(task_id):
    task = media.poll_video(fake_cfg(), task_id)
    assert task.state == "failed"
    assert task.error == "视频生成任务号不正确，请重新生成"


@requires_ffmpeg
def test_fake_video_download_is_a_real_mp4(tmp_path):
    data = media.download("fake://video/2/3366cc.mp4", max_bytes=20 * 1024 * 1024)
    assert media.sniff(data[:32]) == ("video", "video/mp4")
    path = tmp_path / "clip.mp4"
    path.write_bytes(data)
    info = media.probe(str(path))
    assert info.kind == "video"
    assert (info.width, info.height) == (720, 1280)
    assert info.duration_ms == pytest.approx(2000, abs=150)
    assert info.has_audio is True


@requires_ffmpeg
def test_fake_video_download_respects_max_bytes():
    with pytest.raises(media.MediaFailed):
        media.download("fake://video/2/3366cc.mp4", max_bytes=100)


@pytest.mark.parametrize("url", ["fake://", "fake://video/2/nothex.mp4", "fake://other/2/3366cc.mp4", "fake://video/2/3366cc.mp4?x=1"])
def test_fake_download_bad_url(url):
    with pytest.raises(media.MediaFailed):
        media.download(url, max_bytes=1024 * 1024)


def test_fake_video_download_without_ffmpeg(monkeypatch):
    monkeypatch.setenv("FFMPEG_BIN", "no-such-ffmpeg-binary")
    with pytest.raises(media.MediaUnavailable) as caught:
        media.download("fake://video/2/3366cc.mp4", max_bytes=1024 * 1024)
    assert "ffmpeg" in str(caught.value)


# ---------- 测试连接 ----------


@pytest.mark.parametrize("kind", ["image", "tts", "video"])
def test_fake_connection_is_ok(kind):
    result = media.test_connection(fake_cfg(), kind)
    assert result["ok"] is True
    assert result["error"] == ""
    assert result["latency_ms"] == 0
    assert result["model"] == "fake"


def test_fake_does_not_need_any_configuration():
    # 假实现不看开关、型号和密钥
    config = fake_cfg(enabled=False)
    assert media.generate_image(config, "测试").width == 1104
    assert media.synthesize_speech(config, "测试一下").duration_ms == 1000
    assert media.start_video(config, "测试", image=b"x").startswith("fake-")
