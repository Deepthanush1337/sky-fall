from unittest.mock import AsyncMock

import pytest
from PIL import Image

from skyfall import cli
from skyfall.capture.backends import SampleScreen


@pytest.mark.parametrize("option", ["-n", "--provider-n", "--runs"])
def test_bench_requires_positive_counts(option, capsys):
    assert cli.main(["bench", option, "0"]) == 2
    assert "must be positive" in capsys.readouterr().err


@pytest.fixture
def capture(monkeypatch):
    monkeypatch.setattr(cli, "_config_from_args", lambda _: cli.Config())
    monkeypatch.setattr("skyfall.capture.displays.pick_display", lambda _: SampleScreen.display)
    monkeypatch.setattr("skyfall.capture.backends.make_backend", lambda *_: SampleScreen())


def test_bench_counts_failed_ping_and_averages_middle_samples(capture, monkeypatch, capsys):
    monkeypatch.setattr(SampleScreen, "grab", lambda *_: Image.new("RGB", (32, 32)))
    sizes = iter([1024, 3072])
    monkeypatch.setattr("skyfall.capture.gate.encode_jpeg", lambda *_: bytes(next(sizes)))
    monkeypatch.setattr(cli, "_ping", AsyncMock(side_effect=[(False, "FAIL"), (True, "ok")]))
    assert cli.main(["bench", "-n", "2", "--provider", "fake", "--provider-n", "2"]) == 1
    assert "2 KB" in capsys.readouterr().out


def test_bench_reports_capture_loss(capture, monkeypatch, capsys):
    def fail(*_):
        raise OSError("display disconnected")

    monkeypatch.setattr(SampleScreen, "grab", fail)
    assert cli.main(["bench"]) == 2
    assert "display disconnected" in capsys.readouterr().err
