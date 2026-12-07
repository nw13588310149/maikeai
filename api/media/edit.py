"""视频剪辑合成：把素材片段拼成一条竖屏 mp4（H.264 + AAC）。

做法求稳：先把每个片段单独处理成同规格的中间文件（同分辨率、同帧率、同像素格式、都有音轨），
再用 concat 拼接，最后一遍烧字幕、混背景音乐。中间文件放在临时目录里，结束后清理（失败时也清理）。
所有命令都以临时目录为工作目录、用相对文件名，字幕文本写成 ASS 文件，不把文件名和文字拼进滤镜表达式。
"""

from __future__ import annotations

import os
import secrets
import shutil
import tempfile
from dataclasses import dataclass

from PIL import Image, ImageOps

from . import ffmpeg, fonts, imaging, text
from .probing import probe
from .types import ComposeSpec, MediaFailed, MediaInfo, MediaUnavailable

AUDIO_RATE = 48000
# 中间文件用很高的画质、最快的速度编码，成片的画质由最后一遍决定
INTERMEDIATE_CRF = "12"
FINAL_CRF = "23"
FINAL_PRESET = "veryfast"
AUDIO_BITRATE = "160k"
# 配音比画面长时，画面延长到配音结束，再留这么长的尾巴
VOICE_TAIL_SECONDS = 0.2
# 没有配音的视频片段保留原声，音量压到这个比例，给背景音乐留出余地
ORIGINAL_VOLUME = 0.8
IMAGE_DEFAULT_SECONDS = 3.0
# 图片片段的缓慢推近：每秒放大 2.5%，最多放大到 1.3 倍
ZOOM_PER_SECOND = 0.025
ZOOM_MAX = 1.3
# 推近之前先把图片放大到成片的两倍，画面才不会一跳一跳
ZOOM_OVERSAMPLE = 2
STILL_QUALITY = 95
MAX_CLIP_SECONDS = 600.0
MAX_TOTAL_SECONDS = 1800.0
MIN_SIDE = 16
MAX_SIDE = 4096
DEFAULT_FPS = 30
DEFAULT_BGM_VOLUME = 0.15
BGM_FADE_SECONDS = 1.5

# 字幕：每行最多约 14 个汉字，一次最多显示两行，更长的在这一段的时间里分几屏显示
CAPTION_LINE_UNITS = 14.0
CAPTION_PAGE_LINES = 2
CAPTION_FONT_RATIO = 0.06
CAPTION_MARGIN_BOTTOM_RATIO = 0.14
CAPTION_MARGIN_SIDE_RATIO = 0.06
CAPTION_OUTLINE_RATIO = 0.0045

MSG_NO_FFMPEG = "服务器没有安装 ffmpeg，暂时合成不了视频"
MSG_NO_SEGMENTS = "没有可以合成的片段"
MSG_BAD_SIZE = "成片的尺寸不正确"
MSG_TOO_LONG = "片子太长了，减少几个片段再试"
MSG_NO_SUBTITLE_FILTER = "服务器的 ffmpeg 不支持烧录字幕（缺少 libass），暂时合成不了带字幕的视频"
MSG_COMPOSE_FAILED = "视频合成失败"

_LOG_ARGS = ["-hide_banner", "-loglevel", "error", "-nostdin", "-y"]


@dataclass(frozen=True)
class _Clip:
    """整理好的一个片段：素材的绝对路径、实际种类、从哪里取、成片里占多少帧。"""

    path: str
    kind: str
    start: float
    source_seconds: float
    frames: int
    caption: str
    voice: str
    has_audio: bool


@dataclass(frozen=True)
class _Plan:
    clips: tuple[_Clip, ...]
    width: int
    height: int
    fps: int
    bgm: str
    bgm_volume: float

    @property
    def total_seconds(self) -> float:
        return sum(clip.frames for clip in self.clips) / self.fps


def compose(spec: ComposeSpec, out_path: str) -> MediaInfo:
    """按片段清单合成一条视频，写到 out_path，返回成片的探测结果。

    每个片段缩放到能盖住目标尺寸后居中裁切；图片片段做缓慢推近；配音从片段开头播，比画面长时画面延长到配音结束；
    字幕在所属片段的时间范围内显示；背景音乐循环铺满全片、压低音量、结尾淡出。
    片段为空、文件不存在或损坏、ffmpeg 报错抛 MediaFailed；没装 ffmpeg 抛 MediaUnavailable。
    """
    ffmpeg.require_ffmpeg(MSG_NO_FFMPEG)
    plan = _make_plan(spec)
    has_captions = any(clip.caption for clip in plan.clips)
    if has_captions and not ffmpeg.has_filter("subtitles"):
        raise MediaUnavailable(MSG_NO_SUBTITLE_FILTER)
    target = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    workdir = tempfile.mkdtemp(prefix="mkcompose-")
    partial = os.path.join(os.path.dirname(target), f".{os.path.basename(target)}.{secrets.token_hex(6)}.part")
    try:
        names = [_render_clip(clip, plan, index, workdir) for index, clip in enumerate(plan.clips)]
        with open(os.path.join(workdir, "list.txt"), "w", encoding="utf-8") as handle:
            handle.write("".join(f"file '{name}'\n" for name in names))
        if has_captions:
            _write_subtitles(plan, workdir)
        _render_final(plan, workdir, has_captions, partial)
        os.replace(partial, target)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        if os.path.exists(partial):
            os.remove(partial)
    return probe(target)


def _make_plan(spec: ComposeSpec) -> _Plan:
    """核对合成清单：尺寸、帧率、每个片段和配音文件都在且读得出来，算出每个片段在成片里的长度。"""
    segments = tuple(getattr(spec, "segments", None) or ())
    if not segments:
        raise MediaFailed(MSG_NO_SEGMENTS)
    width = _even(spec.width)
    height = _even(spec.height)
    if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
        raise MediaFailed(MSG_BAD_SIZE)
    fps = _fps(spec.fps)
    clips = tuple(_make_clip(segment, fps) for segment in segments)
    if sum(clip.frames for clip in clips) / fps > MAX_TOTAL_SECONDS:
        raise MediaFailed(MSG_TOO_LONG)
    bgm = str(spec.bgm or "")
    if bgm:
        info = _probe_named(bgm, "背景音乐")
        if not info.has_audio:
            raise MediaFailed(f"背景音乐文件里没有声音：{os.path.basename(bgm)}")
        bgm = os.path.abspath(bgm)
    return _Plan(clips=clips, width=width, height=height, fps=fps, bgm=bgm, bgm_volume=_volume(spec.bgm_volume))


def _make_clip(segment: object, fps: int) -> _Clip:
    path = str(getattr(segment, "path", "") or "")
    info = _probe_named(path, "片段")
    # 以探测到的实际种类为准：标成视频的图片照样按图片处理
    if info.kind not in ("video", "image"):
        raise MediaFailed(f"片段不是视频或图片：{os.path.basename(path)}")
    wanted = max(0.0, _number(getattr(segment, "duration_ms", 0)) / 1000)
    start = 0.0
    source_seconds = 0.0
    if info.kind == "video":
        clip_seconds = info.duration_ms / 1000
        start = max(0.0, _number(getattr(segment, "start_ms", 0)) / 1000)
        # 起点写到了片子外面（脚本里的时间比素材长）：从头取
        if start >= clip_seconds:
            start = 0.0
        available = max(1.0 / fps, clip_seconds - start)
        if wanted <= 0:
            wanted = available
        source_seconds = min(wanted, available)
    elif wanted <= 0:
        wanted = IMAGE_DEFAULT_SECONDS
    voice = str(getattr(segment, "audio", "") or "")
    seconds = wanted
    if voice:
        voice_info = _probe_named(voice, "配音")
        if not voice_info.has_audio:
            raise MediaFailed(f"配音文件里没有声音：{os.path.basename(voice)}")
        voice_seconds = voice_info.duration_ms / 1000
        # 配音比画面长：画面延长到配音结束，再留一小段尾巴
        if voice_seconds > wanted:
            seconds = voice_seconds + VOICE_TAIL_SECONDS
        voice = os.path.abspath(voice)
    if seconds > MAX_CLIP_SECONDS:
        raise MediaFailed(MSG_TOO_LONG)
    return _Clip(
        path=os.path.abspath(path),
        kind=info.kind,
        start=start,
        source_seconds=source_seconds,
        frames=max(1, round(seconds * fps)),
        caption=str(getattr(segment, "caption", "") or "").strip(),
        voice=voice,
        has_audio=info.has_audio,
    )


def _probe_named(path: str, label: str) -> MediaInfo:
    """探测一个文件；不存在或损坏时报出是哪个文件（只说文件名，不带本机路径）。"""
    name = os.path.basename(path)
    if not path or not os.path.isfile(path):
        raise MediaFailed(f"{label}文件不存在：{name}" if name else f"{label}文件不存在")
    try:
        return probe(path)
    except MediaFailed as exc:
        raise MediaFailed(f"{label}文件损坏，读不出内容：{name}") from exc


def _even(value: object) -> int:
    number = int(_number(value))
    return number - number % 2


def _fps(value: object) -> int:
    number = int(_number(value))
    if not 1 <= number <= 60:
        return DEFAULT_FPS
    return number


def _volume(value: object) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return DEFAULT_BGM_VOLUME
    if number != number:
        return DEFAULT_BGM_VOLUME
    return min(max(number, 0.0), 1.0)


def _number(value: object) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number in (float("inf"), float("-inf")):
        return 0.0
    return number


def _timeout(seconds: float) -> float:
    """外部命令的超时：按片长估，至少 120 秒。"""
    return max(120.0, seconds * 30 + 60)


def _run(args: list[str], workdir: str, seconds: float) -> None:
    try:
        ffmpeg.run(args, timeout=_timeout(seconds), cwd=workdir, what="视频合成")
    except MediaFailed as exc:
        raise MediaFailed(MSG_COMPOSE_FAILED, detail=exc.detail or exc.message) from exc


def _output_args(plan: _Plan, clip: _Clip, name: str) -> list[str]:
    """中间文件的统一规格：H.264（yuv420p）加未压缩的 PCM 音轨，装在 mov 里，拼接时不会有编码延迟带来的错位。"""
    seconds = clip.frames / plan.fps
    return [
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-frames:v",
        str(clip.frames),
        "-t",
        f"{seconds:.6f}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        INTERMEDIATE_CRF,
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(plan.fps),
        "-c:a",
        "pcm_s16le",
        "-ar",
        str(AUDIO_RATE),
        "-ac",
        "2",
        name,
    ]


def _audio_chain(source: str, volume: float | None = None) -> str:
    """音轨统一成 48k 双声道，不够长的用静音补齐（输出再按片段长度截断）。"""
    chain = f"{source}aresample={AUDIO_RATE},aformat=sample_fmts=s16:channel_layouts=stereo"
    if volume is not None:
        chain += f",volume={volume:.3f}"
    return chain + ",apad[a]"


def _silence_input() -> list[str]:
    return ["-f", "lavfi", "-i", f"anullsrc=r={AUDIO_RATE}:cl=stereo"]


def _render_clip(clip: _Clip, plan: _Plan, index: int, workdir: str) -> str:
    """把一个片段处理成中间文件，返回文件名（相对临时目录）。"""
    name = f"seg{index:03d}.mov"
    if clip.kind == "image":
        args = _image_clip_args(clip, plan, index, workdir, name)
    else:
        args = _video_clip_args(clip, plan, name)
    _run(args, workdir, clip.frames / plan.fps)
    return name


def _video_clip_args(clip: _Clip, plan: _Plan, name: str) -> list[str]:
    """视频片段：从起点取一段，缩放到能盖住目标尺寸后居中裁切；不够长时定格最后一帧补足。"""
    seconds = clip.frames / plan.fps
    args = [ffmpeg.ffmpeg_bin(), *_LOG_ARGS, "-ss", f"{clip.start:.3f}", "-t", f"{clip.source_seconds:.3f}", "-i", clip.path]
    video = (
        f"[0:v]fps={plan.fps},"
        f"scale={plan.width}:{plan.height}:force_original_aspect_ratio=increase,"
        f"crop={plan.width}:{plan.height},setsar=1,format=yuv420p,"
        f"tpad=stop_mode=clone:stop_duration={seconds:.3f}[v]"
    )
    if clip.voice:
        # 有配音：原声丢弃，配音从片段开头播
        args += ["-i", clip.voice]
        audio = _audio_chain("[1:a]")
    elif clip.has_audio:
        # 没有配音：保留原声，压低一些
        audio = _audio_chain("[0:a]", ORIGINAL_VOLUME)
    else:
        args += _silence_input()
        audio = _audio_chain("[1:a]")
    return args + ["-filter_complex", f"{video};{audio}"] + _output_args(plan, clip, name)


def _image_clip_args(clip: _Clip, plan: _Plan, index: int, workdir: str, name: str) -> list[str]:
    """图片片段：先摆正方向、裁成目标比例，再做成一段缓慢推近的视频。"""
    still = f"still{index:03d}.jpg"
    try:
        picture = imaging.open_upright(clip.path)
    except imaging.IMAGE_ERRORS as exc:
        raise MediaFailed(f"片段文件损坏，读不出内容：{os.path.basename(clip.path)}") from exc
    large = (plan.width * ZOOM_OVERSAMPLE, plan.height * ZOOM_OVERSAMPLE)
    picture = ImageOps.fit(picture, large, Image.Resampling.LANCZOS, centering=(0.5, 0.5))
    picture.save(os.path.join(workdir, still), format="JPEG", quality=STILL_QUALITY)
    zoom = f"min(1+{ZOOM_PER_SECOND}*on/{plan.fps},{ZOOM_MAX})"
    video = (
        f"[0:v]zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        f":d={clip.frames}:s={plan.width}x{plan.height}:fps={plan.fps},"
        f"setsar=1,format=yuv420p[v]"
    )
    args = [ffmpeg.ffmpeg_bin(), *_LOG_ARGS, "-i", still]
    if clip.voice:
        args += ["-i", clip.voice]
    else:
        args += _silence_input()
    return args + ["-filter_complex", f"{video};{_audio_chain('[1:a]')}"] + _output_args(plan, clip, name)


def _render_final(plan: _Plan, workdir: str, has_captions: bool, partial: str) -> None:
    """最后一遍：拼接、烧字幕、混背景音乐，编码成 H.264 + AAC 的 mp4（faststart）。"""
    total = plan.total_seconds
    args = [ffmpeg.ffmpeg_bin(), *_LOG_ARGS, "-f", "concat", "-safe", "0", "-i", "list.txt"]
    filters: list[str] = []
    video_map = "0:v"
    audio_map = "0:a"
    if has_captions:
        filters.append("[0:v]subtitles=filename=captions.ass:fontsdir=fonts[v]")
        video_map = "[v]"
    if plan.bgm:
        # 背景音乐循环铺满全片，压低音量，结尾淡出
        args += ["-stream_loop", "-1", "-i", plan.bgm]
        fade = min(BGM_FADE_SECONDS, total / 4)
        filters.append(
            f"[1:a]aresample={AUDIO_RATE},aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume={plan.bgm_volume:.3f},atrim=end={total:.3f},"
            f"afade=t=out:st={max(0.0, total - fade):.3f}:d={fade:.3f}[bgm]"
        )
        # amix 会把两路各压一半，后面乘 2 还原；再过一道限幅，叠加后的峰值不会破音
        filters.append("[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=0,volume=2,alimiter=limit=0.95:level=false[a]")
        audio_map = "[a]"
    if filters:
        args += ["-filter_complex", ";".join(filters)]
    args += [
        "-map",
        video_map,
        "-map",
        audio_map,
        "-t",
        f"{total:.6f}",
        "-c:v",
        "libx264",
        "-preset",
        FINAL_PRESET,
        "-crf",
        FINAL_CRF,
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(plan.fps),
        "-c:a",
        "aac",
        "-b:a",
        AUDIO_BITRATE,
        "-ar",
        str(AUDIO_RATE),
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        partial,
    ]
    _run(args, workdir, total)


def _write_subtitles(plan: _Plan, workdir: str) -> None:
    """把各片段的字幕写成 ASS 文件（底部居中、白字、深色描边），并把字体放进临时目录供 ffmpeg 读取。"""
    font_path = fonts.find_font()
    _, family = fonts.font_face(font_path)
    fonts_dir = os.path.join(workdir, "fonts")
    os.makedirs(fonts_dir, exist_ok=True)
    _place_font(font_path, os.path.join(fonts_dir, os.path.basename(font_path)))
    size = max(12, round(plan.width * CAPTION_FONT_RATIO))
    outline = max(1.0, plan.width * CAPTION_OUTLINE_RATIO)
    margin_side = round(plan.width * CAPTION_MARGIN_SIDE_RATIO)
    margin_bottom = round(plan.height * CAPTION_MARGIN_BOTTOM_RATIO)
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {plan.width}",
        f"PlayResY: {plan.height}",
        # 2 表示不自动换行，只在我们自己排好的位置换行
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{family.replace(',', ' ')},{size},&H00FFFFFF,&H00FFFFFF,&H00141414,&H96000000,-1,0,0,0,100,100,0,0,1,"
        f"{outline:.1f},{outline * 0.4:.1f},2,{margin_side},{margin_side},{margin_bottom},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    elapsed = 0.0
    for clip in plan.clips:
        seconds = clip.frames / plan.fps
        for begin, end, page in caption_pages(clip.caption, elapsed, elapsed + seconds):
            lines.append(f"Dialogue: 0,{_ass_time(begin)},{_ass_time(end)},Default,,0,0,0,,{page}")
        elapsed += seconds
    with open(os.path.join(workdir, "captions.ass"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def _place_font(source: str, target: str) -> None:
    # 能建硬链接就不复制（字体文件有十几兆）；跨盘或没有权限时退回复制
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def caption_pages(caption: str, begin: float, end: float) -> list[tuple[float, float, str]]:
    """把一段字幕排成若干屏：（开始秒，结束秒，ASS 文本）。

    每行最多约 14 个汉字，一屏最多两行；一屏放不下的，在这一段的时间里按字数比例分几屏先后显示。
    """
    lines = text.wrap_natural(_plain_caption(caption), CAPTION_LINE_UNITS, text.display_units)
    lines = [line for line in lines if line.strip()]
    if not lines or end <= begin:
        return []
    pages = [lines[index : index + CAPTION_PAGE_LINES] for index in range(0, len(lines), CAPTION_PAGE_LINES)]
    weights = [max(1.0, sum(text.display_units(line) for line in page)) for page in pages]
    total = sum(weights)
    result: list[tuple[float, float, str]] = []
    cursor = begin
    for page, weight in zip(pages, weights):
        page_end = cursor + (end - begin) * weight / total
        result.append((cursor, min(page_end, end), "\\N".join(_ass_escape(line) for line in page)))
        cursor = page_end
    return result


def _plain_caption(caption: str) -> str:
    # 控制字符去掉（换行保留，当作手动断行）
    cleaned = str(caption or "").replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    return "".join(char for char in cleaned if char == "\n" or char.isprintable())


def _ass_escape(line: str) -> str:
    """ASS 里花括号是样式指令、反斜杠是转义符：换成全角的同形字符，文字原样显示出来，不会被当成指令。"""
    return line.replace("\\", "＼").replace("{", "｛").replace("}", "｝")


def _ass_time(seconds: float) -> str:
    centiseconds = max(0, round(seconds * 100))
    hours, rest = divmod(centiseconds, 360000)
    minutes, rest = divmod(rest, 6000)
    whole, fraction = divmod(rest, 100)
    return f"{hours}:{minutes:02d}:{whole:02d}.{fraction:02d}"
