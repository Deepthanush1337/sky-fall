"""The quick start should work from a headless machine with any user configuration."""

import httpx

import pytest

from skyfall import cli
from skyfall.telemetry import read_run


@pytest.mark.parametrize("command", [["demo"], ["run", "--provider", "fake:demo", "--text", "hi"]])
def test_sample_never_touches_desktop_or_network(command, monkeypatch, tmp_path, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected network, desktop or audio access")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(httpx.AsyncClient, "send", forbidden)
    monkeypatch.setattr(httpx.Client, "send", forbidden)
    for function in (
        "capture.displays.pick_display",
        "capture.displays.cursor_position",
        "capture.backends.make_backend",
        "act.backend.live_backend",
        "act.interrupt.UserInputMonitor.start",
        "act.ax.element_chain",
        "audio.sources.mic_chunks",
    ):
        monkeypatch.setattr("skyfall." + function, forbidden)
    monkeypatch.setenv("SKYFALL_FAKE_SCRIPT_FILE", str(tmp_path / "absent"))
    monkeypatch.setenv("SKYFALL_FAKE_CHUNK_MS", "invalid")
    monkeypatch.setenv("SKYFALL_DATA_DIR", str(tmp_path / "private"))
    monkeypatch.setenv("SKYFALL_REVIEW_CLICKS", "true")
    monkeypatch.setenv("SKYFALL_REVIEW_PROVIDER", "invalid:review")
    if command == ["demo"]:
        monkeypatch.setattr(cli, "load_config", forbidden)
    assert cli.main(command) == 0
    out = capsys.readouterr().out
    assert "capture: sample" in out and "would post:" in out
    assert 'type "hello from Skyfall"' in out and "result: done" in out
    assert not (tmp_path / "private").exists()
    if command == ["demo"]:
        assert not list(tmp_path.iterdir())
        assert "log:" not in out


def test_demo_replays_only_when_requested(tmp_path, capsys):
    assert cli.main(["demo", "--quiet", "--runs-dir", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert "would post:" not in output and "log:" in output
    (log,) = tmp_path.iterdir()
    events = read_run(log)
    assert events[0]["live"] is False and events[0]["decider"] == "local"
    assert cli.main(["replay", str(tmp_path)]) == 0
    replay = capsys.readouterr().out
    assert "click 640 360" in replay and "done: dry run finished" in replay


@pytest.mark.parametrize("args", [["--live"], ["--voice"], ["--provider", "ollama:example"]])
def test_demo_cannot_be_switched_to_real_services(args):
    with pytest.raises(SystemExit) as error:
        cli.main(["demo", *args])
    assert error.value.code == 2


def test_bad_log_destination_stops_cleanly(tmp_path, capsys):
    file = tmp_path / "file"
    file.touch()
    assert cli.main(["demo", "--runs-dir", str(file)]) == 2
    assert "cannot open run log" in capsys.readouterr().out


def test_live_requires_stop_monitor_on_every_platform(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_config_from_args", lambda _: cli.Config(provider="ollama:example"))
    assert cli.main(["run", "--live", "--no-tap", "--text", "hi"]) == 2
    assert "requires the Esc" in capsys.readouterr().out
