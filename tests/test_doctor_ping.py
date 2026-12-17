"""Exercise doctor through the real Gemini adapter without sending requests."""

from unittest.mock import AsyncMock

import pytest

from skyfall import cli
from skyfall.config import Config
from skyfall.providers import gemini
from skyfall.providers.base import ProviderError


@pytest.fixture
def doctor(monkeypatch, capsys):
    cfg = Config(provider="gemini:selected", decider="local", key_envs={"gemini": ["TEST_GEMINI_KEY"]})
    monkeypatch.setenv("TEST_GEMINI_KEY", "fixture")
    monkeypatch.setattr(cli, "_config_from_args", lambda args: cfg)
    monkeypatch.setattr(cli, "_perm_checks", lambda: [])
    monkeypatch.setattr(cli, "_local_servers", AsyncMock(return_value=[]))
    monkeypatch.setattr(cli, "_port_open", lambda *args: True)
    monkeypatch.setattr(cli, "app_selection", lambda: (None, None))
    for check in ("pointer_check", "voice_check", "chatgpt_plan_check"):
        monkeypatch.setattr(cli, check, lambda cfg: ("ok", None))

    from skyfall.capture import displays

    monkeypatch.setattr(displays, "list_displays", lambda: [])
    monkeypatch.setattr(displays, "cursor_position", lambda: (0, 0))

    def run(*args, parts=None, provider="gemini:selected", fail=False):
        cfg.provider = provider
        calls = []

        async def stream(url, **kwargs):
            calls.append(url.split("/models/")[-1].split(":")[0])
            if fail:
                raise ProviderError("model unavailable")
            yield {"candidates": [{"content": {"parts": parts if parts is not None else [{"text": "ok"}]}}]}

        monkeypatch.setattr(gemini, "sse_json", stream)
        assert cli.main(["doctor", *args]) == 0
        return calls, capsys.readouterr().out

    return run


@pytest.mark.parametrize("provider", ["gemini:selected", "google:selected"])
def test_ping_uses_configured_model_even_with_alias(doctor, provider):
    calls, output = doctor("--ping", provider=provider)
    assert calls == ["selected"]
    assert "All good" in output


@pytest.mark.parametrize("parts", [[], [{"text": "  "}], [{"thought": True, "text": "internal"}]])
def test_empty_or_thought_only_reply_is_not_a_success(doctor, parts):
    _, output = doctor("--ping", parts=parts)
    # The adapter may raise its own empty-reply error instead (Gemini does when
    # nothing came back); either way the ping must fail and reach the summary.
    assert "  gemini:selected" in output and "FAIL" in output
    assert "To fix" in output and "All good" not in output


def test_explicit_pings_replace_defaults_and_failures_reach_summary(doctor):
    calls, output = doctor("--ping", "--ping-spec", "gemini:first", "--ping-spec", "google:second", fail=True)
    assert calls == ["first", "second"]
    assert "model unavailable" in output
    assert "To fix" in output and "All good" not in output


def test_plain_doctor_does_not_ping(doctor):
    assert doctor()[0] == []


def test_shared_key_does_not_turn_a_text_ping_into_a_live_session(monkeypatch):
    cfg = Config(provider="gemini-live:voice", key_envs={"gemini": ["TEST_GEMINI_KEY"]})
    monkeypatch.setenv("TEST_GEMINI_KEY", "fixture")
    assert cli._ping_specs(cfg) == [cli.DEFAULT_PING_MODELS["gemini"]]


def test_only_selected_adapter_replaces_its_default(monkeypatch):
    cfg = Config(provider="claude:chosen", key_envs={"anthropic": ["TEST_A"], "gemini": ["TEST_G"]})
    monkeypatch.setenv("TEST_A", "fixture")
    monkeypatch.setenv("TEST_G", "fixture")
    assert cli._ping_specs(cfg) == ["claude:chosen", cli.DEFAULT_PING_MODELS["gemini"]]
    monkeypatch.delenv("TEST_A")
    assert cli._ping_specs(cfg) == [cli.DEFAULT_PING_MODELS["gemini"]]


def test_specific_ping_without_ping_flag_and_redacted_reply(doctor, monkeypatch):
    token = "synthetic-test-key-that-is-longer-than-twenty"
    monkeypatch.setenv("TEST_API_KEY", token)
    calls, output = doctor("--ping-spec", "gemini:chosen", parts=[{"text": token}])
    assert calls == ["chosen"]
    assert "[redacted]" in output and token[:10] not in output


def test_strict_status_and_linux_setup(doctor, monkeypatch, capsys):
    from types import SimpleNamespace

    monkeypatch.setattr(cli, "sys", SimpleNamespace(platform="linux", stdout=cli.sys.stdout, stderr=cli.sys.stderr))
    monkeypatch.setattr(cli, "agent_accounts_check", lambda: [])
    monkeypatch.setattr(cli, "app_selection", lambda: pytest.fail("checked macOS keychain"))
    monkeypatch.setattr("skyfall.capture.displays.list_displays", lambda: pytest.fail("queried displays"))
    assert cli.main(["doctor", "--strict"]) == 0
    out = capsys.readouterr().out
    assert "skyfall-linux" in out and "skyfall serve" in out
    assert "Skyfall.app" not in out and "Mac" not in out and "Quartz" not in out
    monkeypatch.setattr(cli, "voice_check", lambda _: ("off", "fix voice"))
    assert cli.main(["doctor", "--strict"]) == 1
    assert "fix voice" in capsys.readouterr().out
    assert cli.main(["doctor"]) == 0


def test_strict_doctor_fails_for_broken_history(doctor, monkeypatch, tmp_path, capsys):
    cfg = cli._config_from_args(None)
    cfg.data_dir = str(tmp_path)
    (tmp_path / "tasks.sqlite").write_bytes(b"not sqlite" * 50)
    monkeypatch.setattr(cli, "agent_accounts_check", lambda: [])
    assert cli.main(["doctor", "--strict"]) == 1
    output = capsys.readouterr().out
    assert "All good" not in output and "Check tasks.sqlite" in output
