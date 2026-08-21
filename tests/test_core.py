import json
import sqlite3
from pathlib import Path
import pytest

from ccenv.config import Config, load_config, save_config
from ccenv.core import (
    CCEnvError,
    _merge_settings,
    get_provider_config,
    list_providers,
    prepare_environment,
)


def test_merge_settings():
    # Test flat merge
    global_set = {"model": "old-model", "permissions": "default"}
    provider_set = {"model": "new-model"}
    merged = _merge_settings(global_set, provider_set)
    assert merged == {"model": "new-model", "permissions": "default"}

    # Test nested dict merge
    global_set_nested = {
        "statusLine": {"enabled": True, "type": "original"},
        "permissions": "default",
    }
    provider_set_nested = {"statusLine": {"type": "new-type"}}
    merged_nested = _merge_settings(global_set_nested, provider_set_nested)
    assert merged_nested == {
        "statusLine": {"enabled": True, "type": "new-type"},
        "permissions": "default",
    }

    # Test nested deep dict merge
    global_deep = {"a": {"b": {"c": 1}}}
    provider_deep = {"a": {"b": {"d": 2}}}
    merged_deep = _merge_settings(global_deep, provider_deep)
    assert merged_deep == {"a": {"b": {"c": 1, "d": 2}}}

    # Global env must not leak into the merged settings.json: env vars belong
    # to the provider that set them and are injected into the subprocess instead.
    global_with_env = {"env": {"ANTHROPIC_MODEL": "old-model"}, "model": "old-model"}
    provider_with_env = {"env": {"ANTHROPIC_MODEL": "new-model"}, "model": "new-model"}
    merged_env = _merge_settings(global_with_env, provider_with_env)
    assert "env" not in merged_env
    assert merged_env["model"] == "new-model"


def test_config_serialization(tmp_path):
    config = Config(cc_switch_db=str(tmp_path / "db.db"), claude_dir=str(tmp_path / ".claude"))
    data = config.to_dict()
    assert data["cc_switch_db"] == str(tmp_path / "db.db")
    assert data["claude_dir"] == str(tmp_path / ".claude")
    assert Config.from_dict(data) == config


def test_config_from_dict_tolerates_unknown_and_missing_keys(tmp_path):
    # Unknown keys are ignored; missing keys fall back to defaults.
    config = Config.from_dict({"cc_switch_db": str(tmp_path / "db.db"), "extra": "ignored"})
    assert config.cc_switch_db == str(tmp_path / "db.db")
    assert config.claude_dir == Config.default().claude_dir


def test_config_load_save(tmp_path, monkeypatch):
    from ccenv import config as config_module

    config_dir = tmp_path / "config"
    config_file = config_dir / "config.json"
    monkeypatch.setattr(config_module, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(config_module, "CONFIG_FILE", config_file)

    config = Config(cc_switch_db=str(tmp_path / "db.db"), claude_dir=str(tmp_path / ".claude"))
    save_config(config)
    assert config_file.exists()
    assert load_config() == config


def test_get_provider_config(mock_db):
    config = get_provider_config(mock_db, "OpenRouter")
    assert config["permissions"] == "allow"
    assert config["env"]["ANTHROPIC_MODEL"] == "deepseek-v4"

    with pytest.raises(CCEnvError, match='Provider "non-existent" not found.'):
        get_provider_config(mock_db, "non-existent")


def test_list_providers(mock_db):
    providers = list_providers(mock_db)
    assert len(providers) == 2
    assert providers[0]["name"] == "OpenRouter"
    assert providers[0]["is_current"] is False
    assert providers[1]["name"] == "rcc"
    assert providers[1]["is_current"] is True


def test_prepare_environment(mock_db, tmp_path, monkeypatch):
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir()
    (claude_dir / "settings.json").write_text(
        json.dumps({"model": "global-model", "permissions": {"defaultMode": "default"}})
    )
    (claude_dir / "history.jsonl").write_text("{}")
    (claude_dir / "plugins").mkdir()

    # Claude Code's state file (theme/onboarding) lives next to the config dir
    global_state = tmp_path / ".claude.json"
    global_state.write_text(json.dumps({"theme": "dark"}))

    config = Config(cc_switch_db=str(mock_db), claude_dir=str(claude_dir))

    # Point mkdtemp at a real dir under tmp_path so symlinks resolve and pytest cleans up
    isolated = tmp_path / "isolated"
    isolated.mkdir()
    monkeypatch.setattr("ccenv.core.tempfile.mkdtemp", lambda prefix: str(isolated))

    # Ambient Anthropic env from the parent process must not leak through
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "modelName:ambient")

    env, config_dir = prepare_environment("rcc", config)

    assert env["ANTHROPIC_MODEL"] == "glm-5.3"
    assert "ANTHROPIC_CUSTOM_HEADERS" not in env
    assert env["CLAUDE_CONFIG_DIR"] == str(isolated)

    # settings.json was merged (provider env is stripped, but provider has no
    # non-env keys in this fixture, so global settings are preserved)
    merged = json.loads((config_dir / "settings.json").read_text())
    assert merged["model"] == "global-model"
    assert merged["permissions"] == {"defaultMode": "default"}

    # shared items are symlinked
    assert (config_dir / "history.jsonl").is_symlink()
    assert (config_dir / "plugins").is_symlink()

    # the global state file is symlinked so theme/onboarding persist
    assert (config_dir / ".claude.json").is_symlink()
    assert json.loads((config_dir / ".claude.json").read_text())["theme"] == "dark"


@pytest.fixture
def mock_db(tmp_path):
    db_file = tmp_path / "cc-switch.db"
    conn = sqlite3.connect(db_file)
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE providers (
            name TEXT NOT NULL,
            app_type TEXT NOT NULL,
            is_current BOOLEAN,
            settings_config TEXT,
            sort_index INTEGER
        )
        """
    )
    cursor.execute(
        "INSERT INTO providers (name, app_type, is_current, settings_config, sort_index) "
        "VALUES (?, ?, ?, ?, ?)",
        ("OpenRouter", "claude", 0, '{"env": {"ANTHROPIC_MODEL": "deepseek-v4"}, "permissions": "allow"}', 1),
    )
    cursor.execute(
        "INSERT INTO providers (name, app_type, is_current, settings_config, sort_index) "
        "VALUES (?, ?, ?, ?, ?)",
        ("rcc", "claude", 1, '{"env": {"ANTHROPIC_MODEL": "glm-5.3"}}', 2),
    )
    # Same name under a different app_type must be excluded.
    cursor.execute(
        "INSERT INTO providers (name, app_type, is_current, settings_config, sort_index) "
        "VALUES (?, ?, ?, ?, ?)",
        ("rcc", "codex", 0, '{"config": "model_provider = \\"custom\\""}', 3),
    )
    conn.commit()
    conn.close()
    return db_file
