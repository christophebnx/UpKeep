import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from upkeep.config import (
    DEFAULT_RETENTION_DAYS,
    DEFAULT_TIME_ZONE,
    SECRETS_FILE_NAME,
    ConfigError,
    load_settings,
)

VALID = """\
server:
  host: "0.0.0.0"
  port: 8765
  public_host: "upkeep.example.net"

storage:
  data_dir: "data"
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_file_with_defaults(tmp_path: Path) -> None:
    settings = load_settings(write(tmp_path, VALID))
    assert settings.server.host == "0.0.0.0"
    assert settings.server.port == 8765
    assert settings.server.public_host == "upkeep.example.net"
    assert settings.server.https is False
    assert settings.storage.data_dir == (tmp_path / "data").resolve()
    assert settings.database_path == settings.storage.data_dir / "upkeep.sqlite"
    assert settings.backups_dir == settings.storage.data_dir / "backups"
    assert settings.backup.retention_days == DEFAULT_RETENTION_DAYS
    assert dict(settings.secrets) == {}


def test_absolute_data_dir_and_optional_keys(tmp_path: Path) -> None:
    text = VALID.replace('"data"', f'"{(tmp_path / "abs").as_posix()}"')
    text = text.replace("\nstorage:", "  https: true\n\nstorage:") + "\nbackup:\n  retention_days: 7\n"
    settings = load_settings(write(tmp_path, text))
    assert settings.storage.data_dir == tmp_path / "abs"
    assert settings.backup.retention_days == 7
    assert settings.server.https is True


def test_secrets_file_beside_is_read_without_touching_the_environment(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("RACK_TEST_SECRET=value\n", encoding="utf-8")
    settings = load_settings(write(tmp_path, VALID))
    assert settings.secrets["RACK_TEST_SECRET"] == "value"
    assert "RACK_TEST_SECRET" not in os.environ


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        (("port: 8765", "port: 0"), "server.port must be between"),
        (("port: 8765", "port: 70000"), "server.port must be between"),
        (("port: 8765", 'port: "8765"'), "server.port must be of type int"),
        (("port: 8765", "port: true"), "server.port must be of type int"),
        (('public_host: "upkeep.example.net"', 'public_host: " "'), "server.public_host must not be empty"),
        (('  public_host: "upkeep.example.net"\n', ""), "missing key server.public_host"),
        (("storage:", "storage:\n  extra: 1"), "unknown key storage.extra"),
        (("storage:", "other: {}\nstorage:"), "unknown section 'other'"),
        (('storage:\n  data_dir: "data"\n', ""), "missing section 'storage'"),
        (("server:", "server: [\n"), "malformed YAML"),
        (("storage:", "backup:\n  retention_days: 0\nstorage:"), "retention_days must be at least 1"),
    ],
)
def test_invalid_files(tmp_path: Path, change: tuple[str, str], fragment: str) -> None:
    with pytest.raises(ConfigError) as error:
        load_settings(write(tmp_path, VALID.replace(*change)))
    assert fragment in str(error.value)


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="settings file not found"):
        load_settings(tmp_path / "absent.yaml")


def test_example_file_is_valid(tmp_path: Path) -> None:
    # copied: loading it in place would read the developer's secrets file beside it
    example = Path(__file__).resolve().parents[2] / "config.example.yaml"
    settings = load_settings(write(tmp_path, example.read_text(encoding="utf-8")))
    assert settings.storage.data_dir == tmp_path / ".local" / "dev-data"
    assert (settings.server.host, settings.server.port) == ("127.0.0.1", 8765)


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        (("\nstorage:", "  https: 1\n\nstorage:"), "server.https must be of type bool"),
        (('host: "0.0.0.0"', 'host: ""'), "server.host must not be empty"),
        (('data_dir: "data"', 'data_dir: "  "'), "storage.data_dir must not be empty"),
        (('data_dir: "data"', "data_dir: 1"), "storage.data_dir must be of type str"),
        (('data_dir: "data"', "data_dir: null"), "storage.data_dir must be of type str"),
        (("port: 8765", "port: 8765.0"), "server.port must be of type int"),
        (
            ("storage:", "backup:\n  retention_days: true\nstorage:"),
            "backup.retention_days must be of type int",
        ),
        (("storage:", "backup:\n  retention_days: -3\nstorage:"), "retention_days must be at least 1"),
        (("storage:", "backup:\n  keep: 3\nstorage:"), "unknown key backup.keep"),
        (("\nstorage:", "  extra: 1\n\nstorage:"), "unknown key server.extra"),
    ],
)
def test_more_invalid_files(tmp_path: Path, change: tuple[str, str], fragment: str) -> None:
    text = VALID.replace(*change)
    assert text != VALID
    with pytest.raises(ConfigError) as error:
        load_settings(write(tmp_path, text))
    assert fragment in str(error.value)


def test_section_that_is_not_a_mapping(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="storage must be a mapping"):
        load_settings(write(tmp_path, 'storage: "data"\n' + VALID.split("storage:", 1)[0]))


def test_missing_server_section(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="missing section 'server'"):
        load_settings(write(tmp_path, "storage:" + VALID.split("storage:", 1)[1]))


@pytest.mark.parametrize("text", ["", "# only a comment\n", "- server\n- storage\n", "42\n", "just text\n"])
def test_top_level_must_be_a_mapping(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError, match="the settings must be a mapping of sections"):
        load_settings(write(tmp_path, text))


def test_two_documents_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="malformed YAML"):
        load_settings(write(tmp_path, VALID + "---\n" + VALID))


@pytest.mark.parametrize(
    "text",
    [
        VALID + "server:\n  host: x\n",
        VALID.replace("  port: 8765\n", "  port: 8765\n  port: 9000\n"),
        VALID.replace('  host: "0.0.0.0"\n', '  host: "0.0.0.0"\n  host: "127.0.0.1"\n'),
    ],
)
def test_duplicate_keys_are_refused(tmp_path: Path, text: str) -> None:
    with pytest.raises(ConfigError, match=r"malformed YAML.*duplicate key"):
        load_settings(write(tmp_path, text))


def test_non_string_keys_are_reported_not_crashed_on(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="unknown section 1"):
        load_settings(write(tmp_path, VALID + "1: {}\n"))
    with pytest.raises(ConfigError, match=r"unknown key storage\.2"):
        load_settings(write(tmp_path, VALID + "  2: x\n"))


def test_unreadable_settings_path(tmp_path: Path) -> None:
    folder = tmp_path / "folder.yaml"
    folder.mkdir()
    with pytest.raises(ConfigError, match="cannot read settings file"):
        load_settings(folder)


def test_not_utf8_settings_file(tmp_path: Path) -> None:
    path = tmp_path / "settings.yaml"
    path.write_bytes(VALID.replace("upkeep.example.net", "upkeep\xe9").encode("latin-1"))
    with pytest.raises(ConfigError, match="not UTF-8 text"):
        load_settings(path)


def test_not_utf8_secrets_file(tmp_path: Path) -> None:
    (tmp_path / SECRETS_FILE_NAME).write_bytes("RACK_A=caf\xe9\n".encode("latin-1"))
    with pytest.raises(ConfigError, match="not UTF-8 text"):
        load_settings(write(tmp_path, VALID))


def test_port_bounds_are_inclusive(tmp_path: Path) -> None:
    for port in (1, 65535):
        settings = load_settings(write(tmp_path, VALID.replace("port: 8765", f"port: {port}")))
        assert settings.server.port == port


def test_home_relative_data_dir_uses_the_home(tmp_path: Path) -> None:
    settings = load_settings(write(tmp_path, VALID.replace('"data"', '"~/upkeep-data"')))
    assert settings.storage.data_dir == Path.home() / "upkeep-data"
    assert settings.storage.data_dir.is_absolute()


def test_relative_data_dir_is_relative_to_the_settings_file_not_the_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "conf").mkdir()
    path = tmp_path / "conf" / "settings.yaml"
    path.write_text(VALID.replace('"data"', '"../data"'), encoding="utf-8")
    monkeypatch.chdir(tmp_path / "conf")
    settings = load_settings(Path("settings.yaml"))
    assert settings.storage.data_dir == (tmp_path / "data").resolve()


def test_secrets_are_read_only_and_empty_values_are_strings(tmp_path: Path) -> None:
    (tmp_path / SECRETS_FILE_NAME).write_text("RACK_A=\nRACK_B\nRACK_C='quoted value'\n", encoding="utf-8")
    settings = load_settings(write(tmp_path, VALID))
    assert dict(settings.secrets) == {"RACK_A": "", "RACK_B": "", "RACK_C": "quoted value"}
    with pytest.raises(TypeError):
        settings.secrets["RACK_D"] = "x"  # type: ignore[index]
    assert not any(name in os.environ for name in ("RACK_A", "RACK_B", "RACK_C"))


def test_settings_are_immutable(tmp_path: Path) -> None:
    settings = load_settings(write(tmp_path, VALID))
    with pytest.raises(AttributeError):
        settings.server.port = 1  # type: ignore[misc]


def test_loading_creates_nothing(tmp_path: Path) -> None:
    load_settings(write(tmp_path, VALID))
    assert sorted(path.name for path in tmp_path.iterdir()) == ["settings.yaml"]


def test_calendar_defaults_to_brussels(tmp_path: Path) -> None:
    settings = load_settings(write(tmp_path, VALID))
    assert settings.calendar.time_zone == DEFAULT_TIME_ZONE == "Europe/Brussels"
    assert settings.calendar.tz.key == "Europe/Brussels"  # type: ignore[attr-defined]


def test_calendar_time_zone_is_read(tmp_path: Path) -> None:
    settings = load_settings(write(tmp_path, VALID + '\ncalendar:\n  time_zone: "America/Montreal"\n'))
    assert settings.calendar.time_zone == "America/Montreal"
    assert settings.calendar.tz.utcoffset(datetime(2026, 1, 15)) == timedelta(hours=-5)


def test_example_file_sets_the_calendar(tmp_path: Path) -> None:
    example = Path(__file__).resolve().parents[2] / "config.example.yaml"
    settings = load_settings(write(tmp_path, example.read_text(encoding="utf-8")))
    assert settings.calendar.time_zone == "Europe/Brussels"


@pytest.mark.parametrize(
    ("calendar", "fragment"),
    [
        ('time_zone: "Mars/Olympus"', "calendar.time_zone: unknown time zone 'Mars/Olympus'"),
        ('time_zone: ""', "calendar.time_zone: unknown time zone ''"),
        ('time_zone: "../etc/passwd"', "calendar.time_zone: unknown time zone"),
        ("time_zone: 1", "calendar.time_zone must be of type str"),
        ('zone: "Europe/Paris"', "unknown key calendar.zone"),
    ],
)
def test_invalid_calendar(tmp_path: Path, calendar: str, fragment: str) -> None:
    with pytest.raises(ConfigError) as error:
        load_settings(write(tmp_path, VALID + f"\ncalendar:\n  {calendar}\n"))
    assert fragment in str(error.value)


def test_unhashable_key_is_refused_not_crashed_on(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"malformed YAML.*unsupported key"):
        load_settings(write(tmp_path, VALID + "? [a, b]\n: 1\n"))


@pytest.mark.parametrize("section", ["backup", "calendar"])
def test_empty_optional_section_is_accepted(tmp_path: Path, section: str) -> None:
    settings = load_settings(write(tmp_path, VALID + f"{section}:\n  # every key commented out\n"))
    assert settings.backup.retention_days and settings.calendar.time_zone


def test_empty_required_section_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="storage must be a mapping"):
        load_settings(write(tmp_path, VALID.split("storage:", 1)[0] + "storage:\n  # data_dir: x\n"))


AIPORT = (
    VALID
    + """
aiport:
  base_url: "http://nas.local:8080/"
  model: "fast"
"""
)


def with_secret(tmp_path: Path, text: str, secrets: str = "AIPORT_API_KEY=aip_k\n") -> Path:
    (tmp_path / SECRETS_FILE_NAME).write_text(secrets, encoding="utf-8")
    return write(tmp_path, text)


def test_the_aiport_section_is_optional_and_may_be_empty(tmp_path: Path) -> None:
    assert load_settings(write(tmp_path, VALID)).aiport is None
    assert load_settings(write(tmp_path, VALID + "\naiport:\n  # base_url: x\n")).aiport is None


def test_the_aiport_section_reads_its_key_from_the_secrets_file(tmp_path: Path) -> None:
    found = load_settings(with_secret(tmp_path, AIPORT)).aiport
    assert found is not None
    assert (found.base_url, found.model, found.timeout_seconds, found.api_key) == (
        "http://nas.local:8080",
        "fast",
        60,
        "aip_k",
    )
    assert "aip_k" not in repr(found)


def test_the_key_name_is_configurable(tmp_path: Path) -> None:
    text = AIPORT + '  api_key_secret: "MY_KEY"\n  timeout_seconds: 5\n'
    found = load_settings(with_secret(tmp_path, text, "MY_KEY=other\n")).aiport
    assert found is not None and found.api_key == "other" and found.timeout_seconds == 5


def aiport(**values: object) -> str:
    base = {"base_url": '"http://nas.local:8080"', "model": '"fast"', **values}
    lines = [f"  {key}: {value}" for key, value in base.items() if value is not None]
    return VALID + "\naiport:\n" + "\n".join(lines) + "\n"


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"model": None}, "missing key aiport.model"),
        ({"model": '"Fast Model"'}, "aiport.model must be an aiport model alias"),
        ({"base_url": None}, "missing key aiport.base_url"),
        ({"base_url": '"ftp://nas.local"'}, "aiport.base_url must be an http or https URL"),
        ({"base_url": '"http://user:pw@nas.local"'}, "aiport.base_url must be an http or https URL"),
        ({"base_url": '"http://nas.local/?q=1"'}, "aiport.base_url must be an http or https URL"),
        ({"model": "4"}, "aiport.model must be of type str"),
        ({"timeout_seconds": "4"}, "aiport.timeout_seconds must be between 5 and 300"),
        ({"timeout_seconds": "301"}, "aiport.timeout_seconds must be between 5 and 300"),
        ({"extra": "1"}, "unknown key aiport.extra"),
    ],
)
def test_a_bad_aiport_section_is_refused(tmp_path: Path, values: dict[str, str | None], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_settings(with_secret(tmp_path, aiport(**values)))


def test_a_missing_key_names_the_secret_and_never_a_value(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="'AIPORT_API_KEY'") as caught:
        load_settings(with_secret(tmp_path, AIPORT, "OTHER=aip_hidden\n"))
    assert "aip_hidden" not in str(caught.value)
    with pytest.raises(ConfigError, match="'AIPORT_API_KEY'"):
        load_settings(with_secret(tmp_path, AIPORT, "AIPORT_API_KEY=\n"))


# --- speech-to-text keys of the aiport section (V2, D-254)


def test_the_stt_keys_default_to_no_profile_french_and_300_seconds(tmp_path: Path) -> None:
    found = load_settings(with_secret(tmp_path, aiport())).aiport
    assert found is not None
    assert (found.stt_profile, found.stt_language, found.stt_timeout_seconds) == (None, "fr", 300)


def test_the_stt_keys_are_read(tmp_path: Path) -> None:
    text = aiport(stt_profile='"whisper-fr"', stt_language='"en"', stt_timeout_seconds="10")
    found = load_settings(with_secret(tmp_path, text)).aiport
    assert found is not None
    assert (found.stt_profile, found.stt_language, found.stt_timeout_seconds) == ("whisper-fr", "en", 10)


def test_an_empty_stt_language_sends_none_and_a_profile_alone_keeps_the_defaults(tmp_path: Path) -> None:
    found = load_settings(with_secret(tmp_path, aiport(stt_profile='"w"', stt_language='""'))).aiport
    assert found is not None and found.stt_language is None
    found = load_settings(with_secret(tmp_path, aiport(stt_profile='"w"', stt_timeout_seconds="1800"))).aiport
    assert found is not None and found.stt_language == "fr" and found.stt_timeout_seconds == 1800


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"stt_language": '"en"'}, "aiport.stt_language needs aiport.stt_profile"),
        ({"stt_timeout_seconds": "60"}, "aiport.stt_timeout_seconds needs aiport.stt_profile"),
        ({"stt_language": '""'}, "aiport.stt_language needs aiport.stt_profile"),
        ({"stt_profile": '"Bad Name"'}, "aiport.stt_profile must be an aiport STT profile name"),
        ({"stt_profile": "4"}, "aiport.stt_profile must be of type str"),
        ({"stt_profile": '"w"', "stt_language": '"FR"'}, "aiport.stt_language must be a language code"),
        ({"stt_profile": '"w"', "stt_language": '"french"'}, "aiport.stt_language must be a language code"),
        ({"stt_profile": '"w"', "stt_language": '"f"'}, "aiport.stt_language must be a language code"),
        ({"stt_profile": '"w"', "stt_timeout_seconds": "9"}, "aiport.stt_timeout_seconds must be between"),
        ({"stt_profile": '"w"', "stt_timeout_seconds": "1801"}, "aiport.stt_timeout_seconds must be between"),
        ({"stt_profile": '"w"', "stt_timeout_seconds": '"60"'}, "aiport.stt_timeout_seconds must be of type"),
    ],
)
def test_a_bad_stt_setting_is_refused(tmp_path: Path, values: dict[str, str | None], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load_settings(with_secret(tmp_path, aiport(**values)))
