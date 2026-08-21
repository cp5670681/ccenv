"""Core logic for ccenv: database interaction, environment isolation, and Claude Code launch."""
import atexit
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from rich.console import Console

from ccenv.config import Config

console = Console()

# Directories/files under the global .claude dir that are symlinked into the
# isolated config dir so history, plugins, tasks, etc. are shared across windows.
_SHARED_ITEMS = [
    "backups",
    "file-history",
    "history.jsonl",
    "hud",
    "ide",
    "paste-cache",
    "plugins",
    "projects",
    "session-env",
    "sessions",
    "skills",
    "tasks",
    "telemetry",
]


class CCEnvError(Exception):
    """Custom exception for ccenv related errors."""


def _open_db(db_path: Path) -> sqlite3.Connection:
    """Open the cc-switch database read-only."""
    uri = db_path.expanduser().resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def get_provider_config(db_path: Path, provider_name: str) -> Dict[str, Any]:
    """Retrieve settings_config for a given provider from the cc-switch database."""
    if not db_path.exists():
        raise CCEnvError(f"cc-switch.db not found at {db_path}")

    conn = _open_db(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT settings_config FROM providers WHERE name = ? AND app_type = 'claude'",
            (provider_name,),
        )
        row = cursor.fetchone()
        if not row:
            raise CCEnvError(f'Provider "{provider_name}" not found.')
        return json.loads(row[0])
    except sqlite3.Error as e:
        raise CCEnvError(f"failed to query cc-switch.db: {e}") from e
    except json.JSONDecodeError as e:
        raise CCEnvError(f"failed to parse settings_config JSON: {e}") from e
    finally:
        conn.close()


def list_providers(db_path: Path) -> List[Dict[str, Any]]:
    """List all providers available in the cc-switch database."""
    if not db_path.exists():
        raise CCEnvError(f"cc-switch.db not found at {db_path}")

    conn = _open_db(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT name, is_current FROM providers WHERE app_type = 'claude' ORDER BY sort_index ASC"
        )
        return [
            {"name": name, "is_current": bool(is_current)}
            for name, is_current in cursor.fetchall()
        ]
    except sqlite3.Error as e:
        raise CCEnvError(f"failed to query cc-switch.db: {e}") from e
    finally:
        conn.close()


def _merge_settings(
    global_settings: Dict[str, Any], provider_settings: Dict[str, Any]
) -> Dict[str, Any]:
    """Deep-merge provider settings over global settings, returning a new dict.

    The global ``env`` block belongs to whichever provider wrote it (e.g. the
    default rcc profile) and must not leak into another provider's settings.json;
    env vars are injected into the subprocess separately.
    """
    merged = {k: v for k, v in global_settings.items() if k != "env"}
    for key, value in provider_settings.items():
        if key == "env":  # env vars are injected into the subprocess instead
            continue
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_settings(merged[key], value)
        else:
            merged[key] = value
    return merged


def prepare_environment(
    provider_name: str, config: Config
) -> Tuple[Dict[str, str], Path]:
    """Build an isolated environment for a provider.

    Returns (env_dict, tmp_config_dir). The env_dict contains the provider's
    env vars plus CLAUDE_CONFIG_DIR pointing at the freshly-created tmp dir
    holding a merged settings.json and symlinks to shared global state.
    """
    provider_config = get_provider_config(Path(config.cc_switch_db), provider_name)

    new_env = os.environ.copy()
    # Drop Anthropic env vars inherited from the parent process (e.g. a nested
    # ccenv/claude shell). Otherwise ambient vars like ANTHROPIC_CUSTOM_HEADERS
    # leak in and override the selected provider's config.
    for key in [k for k in new_env if k.startswith("ANTHROPIC_")]:
        del new_env[key]
    for key, value in provider_config.get("env", {}).items():
        if value is None:
            continue
        new_env[key] = str(value)

    tmp_config_dir = Path(tempfile.mkdtemp(prefix="ccenv-claude-config-"))

    global_claude_dir = Path(config.claude_dir)
    current_settings: Dict[str, Any] = {}
    if global_claude_dir.exists():
        for item_name in _SHARED_ITEMS:
            src = global_claude_dir / item_name
            if not src.exists():
                continue
            try:
                os.symlink(src, tmp_config_dir / item_name, target_is_directory=src.is_dir())
            except OSError as e:
                console.print(f"[yellow]Warning:[/yellow] Failed to symlink {src}: {e}")

        # Claude Code keeps its state file (theme, onboarding, MCP servers,
        # per-project state) at <CLAUDE_CONFIG_DIR>/.claude.json. Symlink the
        # global one so these persist across launches instead of resetting and
        # re-prompting (e.g. theme selection) on every window.
        global_state = global_claude_dir.parent / ".claude.json"
        if global_state.exists():
            try:
                os.symlink(global_state, tmp_config_dir / ".claude.json")
            except OSError as e:
                console.print(f"[yellow]Warning:[/yellow] Failed to symlink {global_state}: {e}")

        global_settings_path = global_claude_dir / "settings.json"
        if global_settings_path.exists():
            try:
                with open(global_settings_path, "r", encoding="utf-8") as f:
                    current_settings = json.load(f)
            except (OSError, json.JSONDecodeError) as e:
                console.print(f"[yellow]Warning:[/yellow] Could not load settings.json: {e}")
    else:
        console.print(
            f"[yellow]Warning:[/yellow] Global Claude config dir not found at "
            f"{global_claude_dir}. Some features (history, plugins) won't be shared."
        )

    merged_settings = _merge_settings(current_settings, provider_config)
    with open(tmp_config_dir / "settings.json", "w", encoding="utf-8") as f:
        json.dump(merged_settings, f, indent=2, ensure_ascii=False)

    new_env["CLAUDE_CONFIG_DIR"] = str(tmp_config_dir)
    return new_env, tmp_config_dir


def launch_claude_with_provider(
    provider_name: str, claude_args: List[str], config: Config, dry_run: bool = False
) -> int:
    """Launch Claude Code with the specified provider's configuration.

    Returns the exit code of the claude process (0 on success, 1 on error).
    When dry_run is True, prepare the environment but do not spawn claude.
    """
    try:
        new_env, tmp_config_dir = prepare_environment(provider_name, config)
    except CCEnvError as e:
        console.print(f"[red]Error:[/red] {e}")
        return 1

    def cleanup() -> None:
        if tmp_config_dir.exists():
            shutil.rmtree(tmp_config_dir, ignore_errors=True)
            console.print(f"[dim]Cleaned up temporary config dir:[/dim] {tmp_config_dir}")

    atexit.register(cleanup)

    console.print(f"[dim]Isolated config dir:[/dim] {tmp_config_dir}")

    if dry_run:
        console.print(f"[green]Dry run for provider[/green] [bold]{provider_name}[/bold].")
        console.print("[bold]Environment variables that would be set:[/bold]")
        for key, value in new_env.items():
            if key.startswith("ANTHROPIC_") or key == "CLAUDE_CONFIG_DIR":
                console.print(f"  {key}={value}")
        cleanup()
        atexit.unregister(cleanup)
        return 0

    console.print(
        f"[green]Launching Claude Code with provider[/green] [bold]{provider_name}[/bold]..."
    )
    try:
        process = subprocess.Popen(["claude", *claude_args], env=new_env)
        return process.wait()
    except FileNotFoundError:
        console.print(
            "[red]Error:[/red] 'claude' command not found. Make sure Claude Code CLI "
            "is installed and in your PATH."
        )
        return 1
    except Exception as e:
        console.print(f"[red]Error launching Claude Code:[/red] {e}")
        return 1
