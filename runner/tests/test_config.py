"""数据目录：Mac 用「应用程序支持」，Linux 上的执行端仍用 ~/.maike。"""

from pathlib import Path

from mkrunner.config import default_home


def test_darwin_home_is_application_support(monkeypatch):
    monkeypatch.setattr("mkrunner.config.sys.platform", "darwin")
    monkeypatch.delenv("MK_RUNNER_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: Path("/Users/demo"))
    assert default_home() == Path("/Users/demo/Library/Application Support/Maike")


def test_other_unix_home_stays_dot_maike(monkeypatch):
    monkeypatch.setattr("mkrunner.config.sys.platform", "linux")
    monkeypatch.delenv("MK_RUNNER_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: Path("/home/demo"))
    assert default_home() == Path("/home/demo/.maike")
