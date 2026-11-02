import pytest

from proyecto_agil.cli import EXIT_CONFIG_ERROR, main


def test_help_exits_successfully(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])

    assert exc_info.value.code == 0
    assert "--traza" in capsys.readouterr().out


def test_missing_config_exits_with_error(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main([])

    assert exit_code == EXIT_CONFIG_ERROR
    assert "GEMINI_API_KEY" in capsys.readouterr().err
