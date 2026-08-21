"""Configuration management for ccenv."""
import json
import sys
from pathlib import Path
from dataclasses import dataclass, asdict


@dataclass
class Config:
    cc_switch_db: str
    claude_dir: str

    @classmethod
    def default(cls) -> "Config":
        return cls(
            cc_switch_db=str(Path.home() / ".cc-switch" / "cc-switch.db"),
            claude_dir=str(Path.home() / ".claude"),
        )

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        defaults = cls.default()
        return cls(
            cc_switch_db=data.get("cc_switch_db", defaults.cc_switch_db),
            claude_dir=data.get("claude_dir", defaults.claude_dir),
        )


CONFIG_DIR = Path.home() / ".config" / "ccenv"
CONFIG_FILE = CONFIG_DIR / "config.json"


def load_config() -> Config:
    """Load ccenv configuration from ~/.config/ccenv/config.json."""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return Config.from_dict(data)
        except Exception as e:
            print(f"Warning: could not load config from {CONFIG_FILE}: {e}", file=sys.stderr)
    return Config.default()


def save_config(config: Config) -> None:
    """Save ccenv configuration to ~/.config/ccenv/config.json."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config.to_dict(), f, indent=2, ensure_ascii=False)


def get_config_path() -> Path:
    """Return the path to the config file."""
    return CONFIG_FILE