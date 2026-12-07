"""视频合成：用本机的 ffmpeg 现场造素材、真的合成一遍，再核对成片。没装 ffmpeg 时整组跳过（最后两个用例除外）。"""

from __future__ import annotations

import os
import shutil
import tempfile

import pytest
from PIL import Image, ImageChops, ImageDraw

import api.media as media
import api.media.edit as edit
from api.media.tests.helpers import (
    fake_cfg,
    grab_frame,
    make_audio,
    make_video,
    mean_volume,
    requires_ffmpeg,
    wav_bytes,
)

WIDTH, HEIGHT, FPS = 360, 640, 15
SILENCE_DB = -70.0


@pytest.fixture
def assets(tmp_path):
    """两段测试视频（一段横屏带声音、一段竖屏没声音）、一张图片、几段配音和一段背景音乐。"""
    folder = tmp_path / "素材 目录"
    folder.mkdir()
    picture = Image.new("RGB", (1200, 900), (40, 90, 140))
    drawing = ImageDraw.Draw(picture)
    drawing.ellipse([450, 300, 750, 600], fill=(240, 200, 80))
    drawing.rectangle([0, 0, 120, 120], fill=(200, 60, 60))
    photo = folder / "产品图 100%.jpg"
    picture.save(photo, quality=92)
    long_voice = folder / "voice-long.wav"
    long_voice.write_bytes(media.synthesize_speech(fake_cfg(), "这是一段比画面更长的配音内容一共二十个字").data)
    short_voice = folder / "voice-short.wav"
    short_voice.write_bytes(media.synthesize_speech(fake_cfg(), "短配音").data)
    return {
        "landscape": make_video(folder / "横屏素材 a'b.mp4", size="640x360", seconds=4.0, fps=25, audio=True),
        "portrait": make_video(folder / "竖屏素材.mp4", size="360x640", seconds=3.0, fps=30, audio=False, source="smptebars"),
        "photo": str(photo),
        "long_voice": str(long_voice),
        "short_voice": str(short_voice),
        "bgm": make_audio(folder / "bgm.mp3", seconds=1.0),
        "folder": str(folder),
    }


def spec_of(*segments, **options) -> media.ComposeSpec:
    data = {"width": WIDTH, "height": HEIGHT, "fps": FPS}
    data.update(options)
    return media.ComposeSpec(segments=tuple(segments), **data)


def segment(path, kind, start_ms=0, duration_ms=2000, caption="", audio="") -> media.Segment:
    return media.Segment(path=path, kind=kind, start_ms=start_ms, duration_ms=duration_ms, caption=caption, audio=audio)


def bottom_band(frame: Image.Image) -> Image.Image:
    """字幕所在的那一条：画面下方、底边之上。"""
    return frame.crop((0, int(HEIGHT * 0.7), WIDTH, int(HEIGHT * 0.92)))


def changed_pixels(first: Image.Image, second: Image.Image) -> int:
    difference = ImageChops.difference(first, second).convert("L")
    return sum(1 for value in difference.getdata() if value > 80)


# ---------- 整体：分辨率、时长、音轨 ----------


@requires_ffmpeg
def test_compose_videos_image_voice_and_captions(assets, tmp_path):
    target = tmp_path / "输出" / "成片.mp4"
    spec = spec_of(
        # 配音 5 秒，比 2 秒的画面长：这一段延长到 5.2 秒
        segment(assets["landscape"], "video", start_ms=500, duration_ms=2000, caption="第一段：横屏素材配长配音", audio=assets["long_voice"]),
        # 配音 1 秒，比画面短：这一段还是 2 秒
        segment(assets["photo"], "image", duration_ms=2000, caption="第二段是一张图片", audio=assets["short_voice"]),
        # 没有配音也没有原声的视频
        segment(assets["portrait"], "video", duration_ms=1500, caption="第三段"),
    )
    info = media.compose(spec, str(target))
    assert info == media.probe(str(target))
    assert info.kind == "video"
    assert (info.width, info.height) == (WIDTH, HEIGHT)
    assert info.has_audio is True
    assert info.mime == "video/mp4"
    assert info.duration_ms == pytest.approx(5200 + 2000 + 1500, abs=150)
    # 配音从各自片段的开头开始播：第一段全程有声，第二段前 1 秒有声、后面静音，第三段静音
    assert mean_volume(target, 0.3, 4.4) > -40
    assert mean_volume(target, 5.3, 0.8) > -40
    assert mean_volume(target, 6.5, 0.6) < SILENCE_DB
    assert mean_volume(target, 7.4, 1.0) < SILENCE_DB


@requires_ffmpeg
def test_output_encoding_and_faststart(assets, tmp_path):
    import json
    import subprocess

    target = tmp_path / "out.mp4"
    media.compose(spec_of(segment(assets["landscape"], "video", duration_ms=1000)), str(target))
    raw = subprocess.run(["ffprobe", "-v", "error", "-of", "json", "-show_streams", str(target)], capture_output=True, check=False)
    streams = {stream["codec_type"]: stream for stream in json.loads(raw.stdout)["streams"]}
    assert streams["video"]["codec_name"] == "h264"
    assert streams["video"]["pix_fmt"] == "yuv420p"
    assert streams["video"]["r_frame_rate"] == f"{FPS}/1"
    assert streams["audio"]["codec_name"] == "aac"
    # faststart：索引（moov）排在媒体数据（mdat）前面，边下边播
    data = target.read_bytes()
    assert 0 < data.find(b"moov") < data.find(b"mdat")


@requires_ffmpeg
def test_voice_longer_than_picture_extends_the_segment(assets, tmp_path):
    for kind, path in (("video", assets["portrait"]), ("image", assets["photo"])):
        target = tmp_path / f"extended-{kind}.mp4"
        info = media.compose(spec_of(segment(path, kind, duration_ms=1000, audio=assets["long_voice"])), str(target))
        # 配音 5 秒：画面延长到配音结束，再留 200 毫秒的尾巴
        assert info.duration_ms == pytest.approx(5200, abs=120)
        assert mean_volume(target, 4.0, 0.9) > -40
        # 延长的部分有画面：视频定格在最后一帧，图片继续推近
        assert max(grab_frame(target, 4.8).convert("L").getextrema()) > 60


@requires_ffmpeg
def test_voice_shorter_than_picture_keeps_segment_length(assets, tmp_path):
    target = tmp_path / "short-voice.mp4"
    info = media.compose(spec_of(segment(assets["portrait"], "video", duration_ms=2500, audio=assets["short_voice"])), str(target))
    assert info.duration_ms == pytest.approx(2500, abs=120)
    assert mean_volume(target, 0.1, 0.8) > -40
    assert mean_volume(target, 1.4, 1.0) < SILENCE_DB


# ---------- 画面：裁切、图片推近 ----------


@requires_ffmpeg
def test_landscape_video_is_scaled_to_cover_and_center_cropped(assets, tmp_path):
    bars = make_video(tmp_path / "bars.mp4", size="640x360", seconds=1.0, audio=False, source="smptebars")
    target = tmp_path / "cropped.mp4"
    media.compose(spec_of(segment(bars, "video", duration_ms=1000)), str(target))
    frame = grab_frame(target, 0.5)
    assert frame.size == (WIDTH, HEIGHT)
    # 铺满画面：上下左右都没有黑边
    for point in [(5, 5), (WIDTH - 5, 5), (5, HEIGHT // 2), (WIDTH - 5, HEIGHT // 2), (WIDTH // 2, 5)]:
        assert max(frame.getpixel(point)) > 60, point


@requires_ffmpeg
def test_image_segment_slowly_zooms_in(assets, tmp_path):
    target = tmp_path / "zoom.mp4"
    media.compose(spec_of(segment(assets["photo"], "image", duration_ms=4000)), str(target))
    early = grab_frame(target, 0.1)
    late = grab_frame(target, 3.8)

    def yellow_width(frame: Image.Image) -> int:
        row = [frame.getpixel((x, HEIGHT // 2)) for x in range(WIDTH)]
        return sum(1 for red, green, blue in row if red > 180 and green > 150 and blue < 140)

    # 画面中间的黄色圆一直在，而且越来越大（推近了）
    assert yellow_width(early) > 20
    assert yellow_width(late) > yellow_width(early) * 1.04


@requires_ffmpeg
def test_image_with_exif_orientation_is_uprighted(tmp_path):
    # 存成横的、EXIF 标着要转 90 度的竖图：上半红、下半蓝
    upright = Image.new("RGB", (300, 600), (220, 40, 40))
    ImageDraw.Draw(upright).rectangle([0, 300, 300, 600], fill=(40, 40, 220))
    stored = upright.transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[0x0112] = 6
    path = tmp_path / "phone-photo.jpg"
    stored.save(path, quality=92, exif=exif)
    assert media.probe(str(path)).width == 300
    target = tmp_path / "upright.mp4"
    media.compose(spec_of(segment(str(path), "image", duration_ms=1000)), str(target))
    frame = grab_frame(target, 0.5)
    top = frame.getpixel((WIDTH // 2, HEIGHT // 6))
    bottom = frame.getpixel((WIDTH // 2, HEIGHT * 5 // 6))
    assert top[0] > 150 and top[2] < 100
    assert bottom[2] > 150 and bottom[0] < 100


@requires_ffmpeg
def test_start_offset_and_short_source(assets, tmp_path):
    # 起点写在素材之外、要的时长比素材长：都不报错，不够的部分定格补足
    target = tmp_path / "offsets.mp4"
    spec = spec_of(
        segment(assets["portrait"], "video", start_ms=99000, duration_ms=1000),
        segment(assets["portrait"], "video", start_ms=2500, duration_ms=2000),
        segment(assets["landscape"], "video", start_ms=1000, duration_ms=0),
    )
    info = media.compose(spec, str(target))
    # 第三段时长写 0：从起点取到素材结束（3 秒）
    assert info.duration_ms == pytest.approx(1000 + 2000 + 3000, abs=200)
    assert max(grab_frame(target, 2.8).convert("L").getextrema()) > 60


@requires_ffmpeg
def test_kind_is_corrected_by_actual_content(assets, tmp_path):
    target = tmp_path / "kinds.mp4"
    spec = spec_of(segment(assets["photo"], "video", duration_ms=1000), segment(assets["portrait"], "image", duration_ms=1000))
    assert media.compose(spec, str(target)).duration_ms == pytest.approx(2000, abs=120)


# ---------- 声音：原声、背景音乐 ----------


@requires_ffmpeg
def test_original_sound_is_kept_without_voice_and_dropped_with_voice(assets, tmp_path):
    silent_voice = tmp_path / "silent-voice.wav"
    silent_voice.write_bytes(wav_bytes(1.0, volume=0.0))
    kept = tmp_path / "kept.mp4"
    media.compose(spec_of(segment(assets["landscape"], "video", duration_ms=1500)), str(kept))
    dropped = tmp_path / "dropped.mp4"
    media.compose(spec_of(segment(assets["landscape"], "video", duration_ms=1500, audio=str(silent_voice))), str(dropped))
    original = mean_volume(assets["landscape"], 0.2, 1.0)
    # 没有配音：保留原声，音量压低了一些；有配音：原声丢弃（这里的配音是静音，所以成片也是静音）
    assert original - 6 < mean_volume(kept, 0.2, 1.0) < original - 1
    assert mean_volume(dropped, 0.2, 1.0) < SILENCE_DB


@requires_ffmpeg
def test_background_music_loops_over_whole_video_and_fades_out(assets, tmp_path):
    without = tmp_path / "no-bgm.mp4"
    media.compose(spec_of(segment(assets["portrait"], "video", duration_ms=3000)), str(without))
    assert mean_volume(without, 0.5, 2.0) < SILENCE_DB
    target = tmp_path / "bgm.mp4"
    info = media.compose(spec_of(segment(assets["portrait"], "video", duration_ms=3000), bgm=assets["bgm"], bgm_volume=0.5), str(target))
    assert info.duration_ms == pytest.approx(3000, abs=120)
    # 背景音乐只有 1 秒，循环铺到了第 2 秒以后；结尾淡出，最后一小段比中间轻
    middle = mean_volume(target, 1.2, 0.8)
    assert middle > -40
    assert mean_volume(target, 2.9, 0.1) < middle - 6
    quiet = tmp_path / "bgm-quiet.mp4"
    media.compose(spec_of(segment(assets["portrait"], "video", duration_ms=3000), bgm=assets["bgm"], bgm_volume=0.05), str(quiet))
    # 音量按 bgm_volume 压低：0.05 比 0.5 轻 20 分贝左右
    assert mean_volume(quiet, 1.2, 0.8) == pytest.approx(middle - 20, abs=3)


@requires_ffmpeg
def test_background_music_is_mixed_under_voice(assets, tmp_path):
    target = tmp_path / "voice-and-bgm.mp4"
    spec = spec_of(segment(assets["portrait"], "video", duration_ms=2000, audio=assets["short_voice"]), bgm=assets["bgm"], bgm_volume=0.15)
    media.compose(spec, str(target))
    alone = tmp_path / "voice-only.mp4"
    media.compose(spec_of(segment(assets["portrait"], "video", duration_ms=2000, audio=assets["short_voice"])), str(alone))
    # 配音的音量不因为混了背景音乐而变轻
    assert mean_volume(target, 0.1, 0.8) >= mean_volume(alone, 0.1, 0.8) - 1.5
    # 配音播完之后还有背景音乐
    assert mean_volume(target, 1.2, 0.5) > SILENCE_DB + 10


# ---------- 字幕 ----------


@requires_ffmpeg
def test_caption_is_burned_only_during_its_segment(assets, tmp_path):
    plain = tmp_path / "plain.mp4"
    media.compose(
        spec_of(segment(assets["photo"], "image", duration_ms=2000), segment(assets["photo"], "image", duration_ms=2000)),
        str(plain),
    )
    captioned = tmp_path / "captioned.mp4"
    spec = spec_of(
        segment(assets["photo"], "image", duration_ms=2000, caption="这一段有字幕"),
        segment(assets["photo"], "image", duration_ms=2000),
    )
    media.compose(spec, str(captioned))
    first_plain, first_captioned = grab_frame(plain, 1.0), grab_frame(captioned, 1.0)
    second_plain, second_captioned = grab_frame(plain, 3.0), grab_frame(captioned, 3.0)
    # 第一段：底部那一条多出了字；画面上半部分没有变化
    assert changed_pixels(bottom_band(first_plain), bottom_band(first_captioned)) > 400
    assert changed_pixels(first_plain.crop((0, 0, WIDTH, HEIGHT // 2)), first_captioned.crop((0, 0, WIDTH, HEIGHT // 2))) < 50
    # 第二段没有字幕
    assert changed_pixels(bottom_band(second_plain), bottom_band(second_captioned)) < 50
    # 字幕确实烧在底部，并且覆盖范围横跨画面中部。
    band = bottom_band(first_captioned)
    assert changed_pixels(bottom_band(first_plain), band) > 400
    changed_columns = [
        x
        for x in range(band.width)
        if any(
            sum(
                abs(a - b)
                for a, b in zip(
                    first_plain.getpixel((x, y + int(HEIGHT * 0.7))),
                    first_captioned.getpixel((x, y + int(HEIGHT * 0.7))),
                )
            )
            > 80
            for y in range(band.height)
        )
    ]
    assert changed_columns
    assert min(changed_columns) < WIDTH * 0.4
    assert max(changed_columns) > WIDTH * 0.6


@requires_ffmpeg
def test_captions_with_special_characters(assets, tmp_path):
    captions = [
        '他说："这个 50% 的折扣，太划算了！"',
        "路径 C:\\Users\\demo\\a.mp4 和 {\\an8}花括号 [方括号] 'single' ; , = %{eif} \\N \\h",
        "第一行\n第二行\r\n第三行\t制表符",
        "冒号: 分号; 逗号, 百分号 100% 美元 $9.9 井号 #话题 @某人 & < > | ^ ~ ` ! ?",
        "英文 mixed with 中文 and numbers 12345 and a very long sentence that needs wrapping somewhere",
    ]
    target = tmp_path / "special.mp4"
    spec = spec_of(*[segment(assets["photo"], "image", duration_ms=700, caption=caption) for caption in captions])
    info = media.compose(spec, str(target))
    assert info.duration_ms == pytest.approx(700 * len(captions), abs=200)
    plain = tmp_path / "special-plain.mp4"
    media.compose(spec_of(*[segment(assets["photo"], "image", duration_ms=700) for _ in captions]), str(plain))
    # 每一段的字幕都真的画出来了（特殊字符没有让整条字幕消失）
    for index in range(len(captions)):
        moment = 0.7 * index + 0.35
        assert changed_pixels(bottom_band(grab_frame(plain, moment)), bottom_band(grab_frame(target, moment))) > 300, captions[index]


def test_caption_text_is_escaped_for_subtitle_file():
    pages = edit.caption_pages("{\\an8}顶部\\N换行 C:\\a", 0.0, 2.0)
    text = "".join(page for _, _, page in pages)
    # 花括号和反斜杠换成了全角的同形字符，不会被当成样式指令
    assert "{" not in text and "}" not in text
    assert "\\an8" not in text and "\\a" not in text.replace("\\N", "")
    assert "｛＼an8｝" in text


def test_long_caption_is_wrapped_and_paged():
    caption = "这是一段特别长的字幕，用来测试自动换行以及分屏显示是否正常工作，每一屏最多两行。"
    pages = edit.caption_pages(caption, 10.0, 16.0)
    assert len(pages) >= 2
    assert pages[0][0] == 10.0 and pages[-1][1] == pytest.approx(16.0)
    for (begin, end, page), following in zip(pages, pages[1:] + [None]):
        lines = page.split("\\N")
        # 一屏最多两行，每行最多约 14 个汉字
        assert len(lines) <= 2
        assert all(edit.text.display_units(line) <= 14 for line in lines)
        assert end > begin
        if following is not None:
            assert following[0] == pytest.approx(end)
    assert "".join(page.replace("\\N", "") for _, _, page in pages) == caption
    assert edit.caption_pages("", 0.0, 2.0) == []
    assert edit.caption_pages("   ", 0.0, 2.0) == []
    assert len(edit.caption_pages("短字幕", 0.0, 2.0)) == 1


@requires_ffmpeg
def test_captions_need_a_chinese_font(assets, tmp_path, monkeypatch):
    import api.media.fonts as fonts

    monkeypatch.setattr(fonts, "CANDIDATES", ())
    with pytest.raises(media.MediaUnavailable) as caught:
        media.compose(spec_of(segment(assets["photo"], "image", duration_ms=500, caption="有字幕")), str(tmp_path / "x.mp4"))
    assert str(caught.value) == "服务器没有安装中文字体"
    # 没有字幕的片子不需要字体
    assert media.compose(spec_of(segment(assets["photo"], "image", duration_ms=500)), str(tmp_path / "y.mp4")).kind == "video"


# ---------- 失败与清理 ----------


@requires_ffmpeg
def test_empty_segments(tmp_path):
    with pytest.raises(media.MediaFailed) as caught:
        media.compose(media.ComposeSpec(segments=()), str(tmp_path / "x.mp4"))
    assert str(caught.value) == "没有可以合成的片段"
    assert not (tmp_path / "x.mp4").exists()


@requires_ffmpeg
def test_missing_files(assets, tmp_path):
    missing = os.path.join(assets["folder"], "不存在的素材.mp4")
    cases = [
        (spec_of(segment(missing, "video")), "片段文件不存在：不存在的素材.mp4"),
        (spec_of(segment(assets["photo"], "image"), segment(missing, "image")), "片段文件不存在：不存在的素材.mp4"),
        (spec_of(segment(assets["photo"], "image", audio=missing)), "配音文件不存在：不存在的素材.mp4"),
        (spec_of(segment(assets["photo"], "image"), bgm=missing), "背景音乐文件不存在：不存在的素材.mp4"),
        (spec_of(segment("", "image")), "片段文件不存在"),
    ]
    for spec, message in cases:
        with pytest.raises(media.MediaFailed) as caught:
            media.compose(spec, str(tmp_path / "x.mp4"))
        assert str(caught.value) == message
        # 报错里只有文件名，没有本机路径
        assert assets["folder"] not in str(caught.value)
    assert not (tmp_path / "x.mp4").exists()


@requires_ffmpeg
def test_broken_or_wrong_kind_files(assets, tmp_path):
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"\x13\x37" * 400)
    with pytest.raises(media.MediaFailed) as caught:
        media.compose(spec_of(segment(str(broken), "video")), str(tmp_path / "x.mp4"))
    assert str(caught.value) == "片段文件损坏，读不出内容：broken.mp4"
    with pytest.raises(media.MediaFailed) as caught:
        media.compose(spec_of(segment(assets["bgm"], "video")), str(tmp_path / "x.mp4"))
    assert str(caught.value) == "片段不是视频或图片：bgm.mp3"
    with pytest.raises(media.MediaFailed) as caught:
        media.compose(spec_of(segment(assets["photo"], "image", audio=assets["photo"])), str(tmp_path / "x.mp4"))
    assert "配音文件里没有声音" in str(caught.value)
    with pytest.raises(media.MediaFailed):
        media.compose(spec_of(segment(assets["photo"], "image"), width=0, height=0), str(tmp_path / "x.mp4"))


@requires_ffmpeg
def test_temp_files_are_cleaned_up(assets, tmp_path, monkeypatch):
    created = []
    original = tempfile.mkdtemp

    def recording_mkdtemp(*args, **kwargs):
        path = original(*args, **kwargs)
        created.append(path)
        return path

    monkeypatch.setattr(edit.tempfile, "mkdtemp", recording_mkdtemp)
    out_dir = tmp_path / "out"
    media.compose(spec_of(segment(assets["photo"], "image", duration_ms=600, caption="字幕"), bgm=assets["bgm"]), str(out_dir / "ok.mp4"))
    assert len(created) == 1 and not os.path.exists(created[0])
    assert os.listdir(out_dir) == ["ok.mp4"]


@requires_ffmpeg
def test_ffmpeg_failure_is_media_failed_and_cleans_up(assets, tmp_path, monkeypatch):
    created = []
    original = tempfile.mkdtemp

    def recording_mkdtemp(*args, **kwargs):
        path = original(*args, **kwargs)
        created.append(path)
        return path

    monkeypatch.setattr(edit.tempfile, "mkdtemp", recording_mkdtemp)
    # 让最后一遍编码必然失败：换成一个不存在的编码预设
    monkeypatch.setattr(edit, "FINAL_PRESET", "no-such-preset")
    out_dir = tmp_path / "out"
    with pytest.raises(media.MediaFailed) as caught:
        media.compose(spec_of(segment(assets["photo"], "image", duration_ms=600)), str(out_dir / "bad.mp4"))
    error = caught.value
    assert error.message == "视频合成失败"
    # 错误信息只留 ffmpeg 报错的最后几行，并且不带本机路径
    assert error.detail and len(error.detail) <= 420
    assert len(error.detail.split(" | ")) <= 3
    assert created[0] not in str(error) and str(tmp_path) not in str(error) and tempfile.gettempdir() not in str(error)
    # 临时目录清掉了，输出目录里也没有留下半成品
    assert len(created) == 1 and not os.path.exists(created[0])
    assert os.listdir(out_dir) == []


@requires_ffmpeg
def test_existing_output_is_replaced_only_on_success(assets, tmp_path, monkeypatch):
    target = tmp_path / "final.mp4"
    target.write_bytes(b"previous version")
    with monkeypatch.context() as patch:
        patch.setattr(edit, "FINAL_PRESET", "no-such-preset")
        with pytest.raises(media.MediaFailed):
            media.compose(spec_of(segment(assets["photo"], "image", duration_ms=500)), str(target))
    assert target.read_bytes() == b"previous version"
    media.compose(spec_of(segment(assets["photo"], "image", duration_ms=500)), str(target))
    assert media.probe(str(target)).kind == "video"


def test_compose_without_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setenv("FFMPEG_BIN", "no-such-ffmpeg-binary")
    picture = tmp_path / "a.jpg"
    Image.new("RGB", (100, 100), (1, 2, 3)).save(picture)
    with pytest.raises(media.MediaUnavailable) as caught:
        media.compose(spec_of(segment(str(picture), "image")), str(tmp_path / "x.mp4"))
    assert str(caught.value) == "服务器没有安装 ffmpeg，暂时合成不了视频"


def test_error_tail_hides_local_paths():
    import api.media.ffmpeg as ffmpeg_module

    stderr = (
        "ffmpeg version 9.0\n"
        "line one\n"
        "Error opening input file D:\\桌面\\my videos\\素材 a.mp4.\n"
        "[in#0 @ 000001] Error opening input: /home/user/media dir/clip.mov: No such file or directory\n"
        "C:\\Users\\Administrator\\AppData\\Local\\Temp\\mkcompose-abc\\seg000.mov: Invalid data found\n"
    ).encode("utf-8")
    tail = ffmpeg_module.error_tail(stderr)
    assert "桌面" not in tail and "Administrator" not in tail and "/home/user" not in tail
    assert "素材 a.mp4" in tail and "seg000.mov" in tail
    assert "line one" not in tail and "ffmpeg version" not in tail
    assert ffmpeg_module.error_tail(b"") == "" and ffmpeg_module.error_tail(None) == ""
    assert shutil.which("definitely-not-a-real-binary") is None
