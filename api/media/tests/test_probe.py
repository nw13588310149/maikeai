"""按文件头认类型、探测尺寸时长、缩略图、抽帧。"""

from __future__ import annotations

import io
import json
import subprocess

import pytest
from PIL import Image

import api.media as media
from api.media.tests.helpers import ffmpeg, jpeg_bytes, make_audio, make_video, png_bytes, requires_ffmpeg, wav_bytes

# ---------- sniff ----------


@pytest.mark.parametrize(
    "head, expected",
    [
        (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01", ("image", "image/jpeg")),
        (b"\xff\xd8\xff\xe1\x12\x34Exif\x00\x00", ("image", "image/jpeg")),
        (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", ("image", "image/png")),
        (b"RIFF\x24\x00\x00\x00WEBPVP8 ", ("image", "image/webp")),
        (b"RIFF\x24\x08\x00\x00WAVEfmt \x10\x00\x00\x00", ("audio", "audio/wav")),
        (b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2", ("video", "video/mp4")),
        (b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom", ("video", "video/mp4")),
        (b"\x00\x00\x00\x14ftypqt  \x20\x05\x03\x00qt  ", ("video", "video/quicktime")),
        (b"\x00\x00\x00\x08wide\x00\x00\x10\x00mdat", ("video", "video/quicktime")),
        (b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00M4A mp42", ("audio", "audio/mp4")),
        (b"ID3\x04\x00\x00\x00\x00\x00\x23TSSE", ("audio", "audio/mpeg")),
        (b"\xff\xfb\x90\x64\x00\x00\x00\x00", ("audio", "audio/mpeg")),
        (b"\xff\xf3\x48\xc4\x00\x00\x00\x00", ("audio", "audio/mpeg")),
    ],
)
def test_sniff_known_headers(head, expected):
    assert media.sniff(head) == expected


@pytest.mark.parametrize(
    "head",
    [
        b"",
        b"\xff",
        b"GIF89a\x01\x00\x01\x00",
        b"%PDF-1.7\n",
        b"MZ\x90\x00\x03\x00\x00\x00",
        b"PK\x03\x04\x14\x00\x00\x00",
        b"<html><body>hello</body></html>",
        b"RIFF\x24\x00\x00\x00AVI LIST",
        b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic",
        b"\x00\x00\x00\x1cftypavif\x00\x00\x00\x00avifmif1",
        # AAC 的 ADTS 帧头也是 0xFFF 开头，但层号是 0，不是 mp3
        b"\xff\xf1\x50\x80\x00\x1f\xfc",
        # 同步字对了但比特率是保留值
        b"\xff\xfb\xf0\x64",
        b"OggS\x00\x02\x00\x00",
        b"fLaC\x00\x00\x00\x22",
        b"plain text file",
    ],
)
def test_sniff_unknown_headers(head):
    assert media.sniff(head) is None


def test_sniff_real_files(tmp_path):
    assert media.sniff(jpeg_bytes()[:32]) == ("image", "image/jpeg")
    assert media.sniff(png_bytes()[:32]) == ("image", "image/png")
    assert media.sniff(wav_bytes(0.1)[:32]) == ("audio", "audio/wav")
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(buffer, format="WEBP")
    assert media.sniff(buffer.getvalue()[:32]) == ("image", "image/webp")


@requires_ffmpeg
def test_sniff_files_made_by_ffmpeg(tmp_path):
    cases = {
        "a.mp4": ("video", "video/mp4"),
        "a.mov": ("video", "video/quicktime"),
        "a.mp3": ("audio", "audio/mpeg"),
        "a.m4a": ("audio", "audio/mp4"),
        "a.wav": ("audio", "audio/wav"),
    }
    for name, expected in cases.items():
        path = tmp_path / name
        if name.endswith((".mp4", ".mov")):
            make_video(path, seconds=0.5, audio=False)
        else:
            make_audio(path, seconds=0.5)
        assert media.sniff(path.read_bytes()[:32]) == expected, name


# ---------- probe：图片 ----------


def test_probe_images(tmp_path):
    jpg = tmp_path / "a.jpg"
    jpg.write_bytes(jpeg_bytes(120, 80))
    png = tmp_path / "b.png"
    png.write_bytes(png_bytes(64, 96))
    webp = tmp_path / "c.webp"
    Image.new("RGB", (50, 40), (9, 9, 9)).save(webp, format="WEBP")
    assert media.probe(str(jpg)) == media.MediaInfo("image", 120, 80, 0, False, "image/jpeg")
    assert media.probe(str(png)) == media.MediaInfo("image", 64, 96, 0, False, "image/png")
    assert media.probe(str(webp)) == media.MediaInfo("image", 50, 40, 0, False, "image/webp")


@pytest.mark.parametrize("orientation, expected", [(1, (120, 80)), (3, (120, 80)), (6, (80, 120)), (8, (80, 120)), (5, (80, 120))])
def test_probe_image_respects_exif_orientation(tmp_path, orientation, expected):
    path = tmp_path / "rotated.jpg"
    path.write_bytes(jpeg_bytes(120, 80, exif_orientation=orientation))
    info = media.probe(str(path))
    # 返回的是摆正之后的显示宽高
    assert (info.width, info.height) == expected


def test_probe_trusts_content_not_extension(tmp_path):
    path = tmp_path / "actually-a-png.mp4"
    path.write_bytes(png_bytes(30, 20))
    assert media.probe(str(path)).kind == "image"
    gif = tmp_path / "anim.bin"
    Image.new("P", (16, 12)).save(gif, format="GIF")
    info = media.probe(str(gif))
    assert (info.kind, info.width, info.height, info.mime) == ("image", 16, 12, "image/gif")


def test_probe_missing_and_broken_files(tmp_path):
    with pytest.raises(media.MediaFailed) as caught:
        media.probe(str(tmp_path / "nope.jpg"))
    assert str(caught.value) == "文件不存在"
    with pytest.raises(media.MediaFailed):
        media.probe("")
    empty = tmp_path / "empty.jpg"
    empty.write_bytes(b"")
    with pytest.raises(media.MediaFailed):
        media.probe(str(empty))
    truncated = tmp_path / "truncated.jpg"
    truncated.write_bytes(jpeg_bytes(400, 300)[:500])
    with pytest.raises(media.MediaFailed) as caught:
        media.probe(str(truncated))
    assert str(caught.value) == "图片文件损坏，打不开"


# ---------- probe：音视频 ----------


@requires_ffmpeg
def test_probe_video_with_audio(tmp_path):
    path = make_video(tmp_path / "clip.mp4", size="320x180", seconds=2.0, fps=25)
    info = media.probe(path)
    assert info.kind == "video"
    assert (info.width, info.height) == (320, 180)
    assert info.duration_ms == pytest.approx(2000, abs=120)
    assert info.has_audio is True
    assert info.mime == "video/mp4"


@requires_ffmpeg
def test_probe_video_without_audio_and_mov(tmp_path):
    path = make_video(tmp_path / "silent.mov", size="180x320", seconds=1.0, audio=False)
    info = media.probe(path)
    assert (info.kind, info.width, info.height, info.has_audio, info.mime) == ("video", 180, 320, False, "video/quicktime")
    assert info.duration_ms == pytest.approx(1000, abs=120)


@requires_ffmpeg
@pytest.mark.parametrize("rotation, expected", [(90, (180, 320)), (-90, (180, 320)), (180, (320, 180))])
def test_probe_video_with_rotation_metadata(tmp_path, rotation, expected):
    plain = make_video(tmp_path / "plain.mp4", size="320x180", seconds=1.0, audio=False)
    rotated = tmp_path / "rotated.mp4"
    # 手机竖拍的视频：画面存成横的，另带一条旋转信息
    ffmpeg("-display_rotation:v:0", str(rotation), "-i", plain, "-c", "copy", str(rotated))
    raw = subprocess.run(
        ["ffprobe", "-v", "error", "-of", "json", "-show_streams", str(rotated)], capture_output=True, check=False
    )
    stream = json.loads(raw.stdout)["streams"][0]
    if not stream.get("side_data_list") and "rotate" not in (stream.get("tags") or {}):
        pytest.skip("这个版本的 ffmpeg 写不出旋转信息")
    assert (stream["width"], stream["height"]) == (320, 180)
    info = media.probe(str(rotated))
    assert (info.width, info.height) == expected


@requires_ffmpeg
def test_probe_audio_files(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(wav_bytes(1.5))
    info = media.probe(str(wav))
    assert info == media.MediaInfo("audio", 0, 0, 1500, True, "audio/wav")
    mp3 = make_audio(tmp_path / "a.mp3", seconds=2.0)
    info = media.probe(mp3)
    assert (info.kind, info.mime, info.has_audio) == ("audio", "audio/mpeg", True)
    assert info.duration_ms == pytest.approx(2000, abs=120)
    m4a = make_audio(tmp_path / "a.m4a", seconds=1.0)
    assert media.probe(m4a).mime == "audio/mp4"
    assert media.probe(m4a).kind == "audio"


@requires_ffmpeg
def test_probe_mp3_with_cover_art_is_audio(tmp_path):
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(jpeg_bytes(100, 100))
    plain = make_audio(tmp_path / "plain.mp3", seconds=1.0)
    with_art = tmp_path / "with-art.mp3"
    ffmpeg("-i", plain, "-i", str(cover), "-map", "0:a", "-map", "1:v", "-c", "copy", "-disposition:v:0", "attached_pic", str(with_art))
    info = media.probe(str(with_art))
    # 封面图在文件里也是一条视频流，但这仍然是音频文件
    assert (info.kind, info.width, info.height) == ("audio", 0, 0)


@requires_ffmpeg
def test_probe_garbage_is_media_failed(tmp_path):
    path = tmp_path / "garbage.mp4"
    path.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"\x13\x37" * 500)
    with pytest.raises(media.MediaFailed) as caught:
        media.probe(str(path))
    assert caught.value.message == "文件损坏，读不出内容"
    # 报错里不带本机路径
    assert str(tmp_path) not in str(caught.value)
    text_file = tmp_path / "note.txt"
    text_file.write_text("just some text, not media", encoding="utf-8")
    with pytest.raises(media.MediaFailed):
        media.probe(str(text_file))


def test_probe_audio_video_without_ffprobe(tmp_path, monkeypatch):
    monkeypatch.setenv("FFPROBE_BIN", "no-such-ffprobe-binary")
    wav = tmp_path / "a.wav"
    wav.write_bytes(wav_bytes(0.2))
    with pytest.raises(media.MediaUnavailable) as caught:
        media.probe(str(wav))
    assert "ffmpeg" in str(caught.value)
    # 图片不需要 ffprobe
    jpg = tmp_path / "a.jpg"
    jpg.write_bytes(jpeg_bytes(20, 10))
    assert media.probe(str(jpg)).width == 20


def test_ffmpeg_available_follows_environment(monkeypatch):
    monkeypatch.setenv("FFMPEG_BIN", "no-such-ffmpeg-binary")
    assert media.ffmpeg_available() is False
    monkeypatch.delenv("FFMPEG_BIN")
    monkeypatch.setenv("FFPROBE_BIN", "no-such-ffprobe-binary")
    assert media.ffmpeg_available() is False


# ---------- 缩略图 ----------


def test_thumbnail_of_image(tmp_path):
    source = tmp_path / "big.jpg"
    source.write_bytes(jpeg_bytes(1600, 900, exif_orientation=6))
    target = tmp_path / "thumbs" / "big.jpg"
    media.make_thumbnail(str(source), "image", str(target))
    thumb = Image.open(target)
    assert thumb.format == "JPEG"
    # 按 EXIF 摆正（变成竖图），最长边 480
    assert thumb.size == (270, 480)
    assert not [name for name in (tmp_path / "thumbs").iterdir() if name.suffix == ".tmp"]


def test_thumbnail_does_not_enlarge_and_flattens_alpha(tmp_path):
    source = tmp_path / "small.png"
    source.write_bytes(png_bytes(100, 60, (0, 0, 0, 0), mode="RGBA"))
    target = tmp_path / "small-thumb.jpg"
    media.make_thumbnail(str(source), "image", str(target), max_side=480)
    thumb = Image.open(target).convert("RGB")
    assert thumb.size == (100, 60)
    assert min(thumb.getpixel((50, 30))) > 240
    media.make_thumbnail(str(source), "image", str(target), max_side=50)
    assert Image.open(target).size == (50, 30)


@requires_ffmpeg
def test_thumbnail_of_video(tmp_path):
    source = make_video(tmp_path / "clip.mp4", size="640x360", seconds=2.0)
    target = tmp_path / "clip-thumb.jpg"
    media.make_thumbnail(source, "video", str(target), max_side=320)
    thumb = Image.open(target)
    assert thumb.format == "JPEG"
    assert thumb.size == (320, 180)
    # 取到的是有内容的画面，不是一片黑
    assert max(thumb.convert("L").getextrema()) > 100


@requires_ffmpeg
def test_thumbnail_of_rotated_video_is_upright(tmp_path):
    plain = make_video(tmp_path / "plain.mp4", size="320x180", seconds=1.0, audio=False)
    rotated = tmp_path / "rotated.mp4"
    ffmpeg("-display_rotation:v:0", "90", "-i", plain, "-c", "copy", str(rotated))
    if media.probe(str(rotated)).width != 180:
        pytest.skip("这个版本的 ffmpeg 写不出旋转信息")
    target = tmp_path / "rotated-thumb.jpg"
    media.make_thumbnail(str(rotated), "video", str(target), max_side=160)
    assert Image.open(target).size == (90, 160)


def test_thumbnail_errors(tmp_path):
    with pytest.raises(media.MediaFailed):
        media.make_thumbnail(str(tmp_path / "missing.jpg"), "image", str(tmp_path / "t.jpg"))
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"\xff\xd8\xff not really a jpeg")
    with pytest.raises(media.MediaFailed):
        media.make_thumbnail(str(broken), "image", str(tmp_path / "t.jpg"))
    wav = tmp_path / "a.wav"
    wav.write_bytes(wav_bytes(0.2))
    with pytest.raises(media.MediaFailed) as caught:
        media.make_thumbnail(str(wav), "audio", str(tmp_path / "t.jpg"))
    assert str(caught.value) == "这种文件没有画面，做不了缩略图"
    assert not (tmp_path / "t.jpg").exists()


# ---------- 抽帧 ----------


@requires_ffmpeg
def test_extract_frames_from_video(tmp_path):
    source = make_video(tmp_path / "clip.mp4", size="640x360", seconds=3.0)
    frames = media.extract_frames(source, 3, max_side=200)
    assert len(frames) == 3
    sizes = {Image.open(io.BytesIO(frame)).size for frame in frames}
    assert sizes == {(200, 112)}
    assert all(Image.open(io.BytesIO(frame)).format == "JPEG" for frame in frames)
    # testsrc2 的画面一直在动：三帧取自不同的时间点，内容各不相同
    assert len(set(frames)) == 3
    assert len(media.extract_frames(source, 5)) == 5
    assert max(Image.open(io.BytesIO(media.extract_frames(source, 1)[0])).size) == 640


def test_extract_frames_from_image(tmp_path):
    source = tmp_path / "photo.jpg"
    source.write_bytes(jpeg_bytes(1600, 1200, exif_orientation=6))
    frames = media.extract_frames(str(source), 3, max_side=768)
    assert len(frames) == 1
    assert Image.open(io.BytesIO(frames[0])).size == (576, 768)


@requires_ffmpeg
def test_extract_frames_from_audio_is_empty(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(wav_bytes(0.3))
    assert media.extract_frames(str(wav)) == []
