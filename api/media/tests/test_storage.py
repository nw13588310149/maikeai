"""本地存储：路径安全、原子写、相对路径的生成。"""

from __future__ import annotations

import os
import re

import pytest

import api.media as media
import api.media.storage as storage


@pytest.fixture
def store(tmp_path):
    return media.LocalStorage(tmp_path / "media")


def test_save_and_read_back(store, tmp_path):
    store.save("ws1/202612/image/abc.jpg", b"picture-bytes")
    path = store.local_path("ws1/202612/image/abc.jpg")
    assert os.path.isabs(path)
    assert path == str((tmp_path / "media" / "ws1" / "202612" / "image" / "abc.jpg").resolve())
    assert open(path, "rb").read() == b"picture-bytes"
    assert store.exists("ws1/202612/image/abc.jpg") is True
    assert store.size("ws1/202612/image/abc.jpg") == 13


def test_save_replaces_existing_and_leaves_no_temp_files(store, tmp_path):
    rel = "ws1/202612/image/abc.jpg"
    store.save(rel, b"old content")
    store.save(rel, b"new")
    assert open(store.local_path(rel), "rb").read() == b"new"
    names = os.listdir(tmp_path / "media" / "ws1" / "202612" / "image")
    assert names == ["abc.jpg"]


def test_save_is_atomic_when_writing_fails(store, monkeypatch):
    rel = "ws1/202612/image/abc.jpg"
    store.save(rel, b"old content")

    def failing_replace(source, target):
        raise OSError("disk problem")

    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "replace", failing_replace)
        with pytest.raises(OSError):
            store.save(rel, b"half written new content")
    # 改名这一步没成功：原文件原封不动，临时文件也清掉了
    assert open(store.local_path(rel), "rb").read() == b"old content"
    assert os.listdir(os.path.dirname(store.local_path(rel))) == ["abc.jpg"]


def test_save_writes_temp_file_in_same_directory_then_renames(store, monkeypatch):
    seen = []
    original = os.replace

    def recording_replace(source, target):
        seen.append((str(source), str(target), os.path.exists(target)))
        original(source, target)

    monkeypatch.setattr(storage.os, "replace", recording_replace)
    store.save("ws1/a.bin", b"data")
    source, target, existed = seen[0]
    assert os.path.dirname(source) == os.path.dirname(target)
    assert os.path.basename(source).endswith(".tmp")
    assert target == store.local_path("ws1/a.bin")
    # 改名之前正式的文件名还不存在：读的一方看不到写了一半的文件
    assert existed is False


def test_save_file_copies_source(store, tmp_path):
    source = tmp_path / "upload.tmp"
    source.write_bytes(b"x" * 5000)
    store.save_file("ws2/202612/video/clip.mp4", str(source))
    assert store.size("ws2/202612/video/clip.mp4") == 5000
    # 源文件不动
    assert source.exists()
    assert os.listdir(os.path.dirname(store.local_path("ws2/202612/video/clip.mp4"))) == ["clip.mp4"]
    with pytest.raises(FileNotFoundError):
        store.save_file("ws2/x.mp4", str(tmp_path / "missing.bin"))


def test_exists_delete_size(store):
    rel = "ws1/a/b.txt"
    assert store.exists(rel) is False
    with pytest.raises(FileNotFoundError):
        store.size(rel)
    # 删除不存在的文件不报错
    store.delete(rel)
    store.save(rel, b"12345")
    assert store.exists(rel) is True
    store.delete(rel)
    assert store.exists(rel) is False
    # 目录不算文件
    assert store.exists("ws1/a") is False


@pytest.mark.parametrize(
    "rel",
    [
        "",
        "/etc/passwd",
        "/absolute/path.jpg",
        "../outside.jpg",
        "ws1/../../outside.jpg",
        "ws1/..",
        "..",
        ".",
        "ws1/./a.jpg",
        "ws1//a.jpg",
        "ws1/a.jpg/",
        "C:/Windows/win.ini",
        "C:\\Windows\\win.ini",
        "c:relative.txt",
        "\\\\server\\share\\a.jpg",
        "\\leading-backslash.jpg",
        "ws1\\..\\..\\outside.jpg",
        "ws1/a\\b.jpg",
        "ws1/file.txt:stream",
        "ws1/a\x00.jpg",
        "ws1/ a.jpg",
        "ws1/a.jpg ",
        "ws1/trailing-dot.",
        "ws1/.../a.jpg",
    ],
)
def test_unsafe_paths_are_rejected(store, rel, tmp_path):
    for call in (
        lambda: store.save(rel, b"x"),
        lambda: store.save_file(rel, __file__),
        lambda: store.local_path(rel),
        lambda: store.exists(rel),
        lambda: store.delete(rel),
        lambda: store.size(rel),
    ):
        with pytest.raises(ValueError):
            call()
    # 根目录外面什么都没写出来
    assert not (tmp_path / "outside.jpg").exists()
    assert sorted(os.listdir(tmp_path)) in ([], ["media"])


@pytest.mark.parametrize("rel", [None, 123, b"ws1/a.jpg"])
def test_non_string_paths_are_rejected(store, rel):
    with pytest.raises(ValueError):
        store.local_path(rel)


def test_symlink_escaping_root_is_rejected(store, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "media").mkdir(exist_ok=True)
    link = tmp_path / "media" / "link"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("当前用户没有创建符号链接的权限")
    with pytest.raises(ValueError):
        store.save("link/escaped.txt", b"x")
    assert not (outside / "escaped.txt").exists()


def test_get_storage_uses_media_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path / "custom-media"))
    store = media.get_storage()
    assert isinstance(store, media.LocalStorage)
    assert isinstance(store, media.Storage)
    store.save("ws9/x.bin", b"1")
    assert (tmp_path / "custom-media" / "ws9" / "x.bin").read_bytes() == b"1"


def test_get_storage_default_root(monkeypatch):
    monkeypatch.delenv("MEDIA_DIR", raising=False)
    store = media.get_storage()
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    assert str(store.root) == os.path.realpath(os.path.join(project_root, "var", "media"))
    assert os.path.isfile(os.path.join(project_root, "docs", "契约.md"))


def test_new_rel_path_format(store):
    rel = media.new_rel_path(42, "image", "jpg")
    assert re.fullmatch(r"ws42/\d{6}/image/[0-9a-f]{16}\.jpg", rel)
    assert media.new_rel_path(42, "image", "jpg") != rel
    assert re.fullmatch(r"ws7/\d{6}/render/[0-9a-f]{16}\.mp4", media.new_rel_path(7, "render", ".MP4"))
    # 生成的路径能直接用来存文件
    store.save(rel, b"ok")
    assert store.exists(rel)


def test_new_rel_path_month_is_beijing_time(monkeypatch):
    from datetime import datetime, timezone

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            # 世界时 2026-12-31 20:00，北京时间已经是 2027 年 1 月
            return datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(storage, "datetime", FixedClock)
    assert media.new_rel_path(1, "image", "png").split("/")[1] == "202701"


@pytest.mark.parametrize(
    "kind, ext",
    [("../x", "jpg"), ("image", "j/pg"), ("", "jpg"), ("image", ""), ("im age", "jpg"), ("image", "jpg.exe")],
)
def test_new_rel_path_rejects_odd_parts(kind, ext):
    with pytest.raises(ValueError):
        media.new_rel_path(1, kind, ext)
