import subprocess
from io import BytesIO

import pytest
from PIL import Image

from unofficial_bambu_mcp import camera, printer, studio


def credentials(monkeypatch):
    monkeypatch.setenv("BAMBU_PRINTER_IP", "127.0.0.1")
    monkeypatch.setattr(printer, "credentials", lambda _: ("31Btest", "dummy"))


def test_h2c(monkeypatch):
    credentials(monkeypatch)
    monkeypatch.setattr(camera.importlib.util, "find_spec", lambda _: True)
    monkeypatch.setattr(camera, "_rtsps", lambda *args: args)
    assert camera.snapshot() == ("127.0.0.1", "dummy", 10., "31Btest")


def test_missing_extra(monkeypatch):
    credentials(monkeypatch)
    monkeypatch.setattr(camera.importlib.util, "find_spec", lambda _: None)
    with pytest.raises(printer.PrinterError, match="PyAV"):
        camera.snapshot()


def test_missing_ca(monkeypatch):
    monkeypatch.setattr(studio, "resources_dir", lambda: None)
    with pytest.raises(printer.PrinterError, match="printer.cer"):
        camera._rtsps("127.0.0.1", "dummy", 1, "31Btest")


@pytest.mark.parametrize("timeout", [True, False])
def test_hidden_url(monkeypatch, tmp_path, timeout):
    (tmp_path / "cert").mkdir()
    (tmp_path / "cert/printer.cer").touch()
    monkeypatch.setattr(studio, "resources_dir", lambda: str(tmp_path))

    def failed(command, **kwargs):
        assert "dummy" not in repr(command)
        assert kwargs["stderr"] == subprocess.DEVNULL
        if timeout:
            raise subprocess.TimeoutExpired(command, 1)
        return subprocess.CompletedProcess(command, 1, b"dummy")

    monkeypatch.setattr(subprocess, "run", failed)
    with pytest.raises(printer.PrinterError) as error:
        camera._rtsps("127.0.0.1", "dummy", 1, "31Btest")
    assert "dummy" not in str(error.value)


def test_stream_path(monkeypatch):
    from contextlib import nullcontext

    monkeypatch.setattr(camera, "_verified_camera", lambda *args: nullcontext())
    monkeypatch.setattr(camera, "_relay", lambda *args: None)
    monkeypatch.setattr(camera, "_frame", lambda url, options, timeout: url)
    url = camera._decode("127.0.0.1", "a@b/c", 3, "31Btest", "resources")
    assert url.startswith("rtsp://bblp:a%40b%2Fc@127.0.0.1:")
    assert url.endswith("/streaming/live/1")


def test_decoder(monkeypatch):
    av = pytest.importorskip("av")
    frame = av.VideoFrame.from_image(Image.new("RGB", (160, 90), "blue"))

    class Video:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def decode(self, video):
            assert video == 0
            yield frame

    monkeypatch.setattr(av, "open", lambda *args, **kwargs: Video())
    jpg = camera._frame("rtsp://example.invalid", {}, 3)
    assert Image.open(BytesIO(jpg)).size == (160, 90)
