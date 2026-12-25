"""yt-dlp self-update, with PyPI mocked out."""

import hashlib
import io
import json
import zipfile

import pytest

from app import paths, updater


def _wheel() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("yt_dlp/__init__.py", "")
        archive.writestr("../escape.py", "")
    return buffer.getvalue()


@pytest.fixture
def pypi(monkeypatch, tmp_path):
    """Serve a fake PyPI index and wheel; returns the dict to tamper with."""
    wheel = _wheel()
    state = {"wheel": wheel, "sha256": hashlib.sha256(wheel).hexdigest()}

    def urlopen(url, timeout):
        if url == updater.PYPI:
            index = {
                "info": {"version": "2099.1.1"},
                "releases": {
                    "2099.1.1": [
                        {
                            "packagetype": "bdist_wheel",
                            "filename": "yt_dlp-2099.1.1-py3-none-any.whl",
                            "url": "https://files.example/yt_dlp.whl",
                            "digests": {"sha256": state["sha256"]},
                        }
                    ]
                },
            }
            return io.BytesIO(json.dumps(index).encode())
        return io.BytesIO(state["wheel"])

    monkeypatch.setattr(updater.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(paths, "deps_dir", lambda: tmp_path / "deps")
    return state


def test_installs_a_verified_wheel(pypi, tmp_path):
    assert updater.update()["updated"] is True
    assert (tmp_path / "deps" / "yt_dlp" / "__init__.py").is_file()
    assert not (tmp_path / "escape.py").exists()


def test_refuses_a_wheel_that_does_not_match_its_checksum(pypi, tmp_path):
    pypi["wheel"] = pypi["wheel"] + b"tampered"
    with pytest.raises(RuntimeError, match="checksum"):
        updater.update()
    assert not (tmp_path / "deps").exists()


class TestUpdatedCopyLoading:
    """paths.use_updated_ytdlp: a fetched copy wins only if it imports."""

    @pytest.fixture
    def deps(self, monkeypatch, tmp_path):
        folder = tmp_path / "deps"
        folder.mkdir()
        monkeypatch.setattr(paths, "deps_dir", lambda: folder)
        yield folder
        import sys
        if str(folder) in sys.path:
            sys.path.remove(str(folder))

    def test_a_broken_copy_is_skipped(self, deps):
        """A bad update used to kill every launch of the windowed app."""
        import sys
        (deps / "fake_ytdlp_broken").mkdir()
        (deps / "fake_ytdlp_broken" / "__init__.py").write_text("raise ImportError('needs newer Python')")

        assert paths.use_updated_ytdlp("fake_ytdlp_broken") is False
        assert str(deps) not in sys.path
        assert "fake_ytdlp_broken" not in sys.modules

    def test_a_working_copy_takes_over(self, deps):
        import sys
        (deps / "fake_ytdlp_ok").mkdir()
        (deps / "fake_ytdlp_ok" / "__init__.py").write_text("")

        assert paths.use_updated_ytdlp("fake_ytdlp_ok") is True
        assert sys.path[0] == str(deps)
        sys.modules.pop("fake_ytdlp_ok", None)

    def test_no_update_fetched_changes_nothing(self, monkeypatch, tmp_path):
        monkeypatch.setattr(paths, "deps_dir", lambda: tmp_path / "missing")
        assert paths.use_updated_ytdlp() is False
