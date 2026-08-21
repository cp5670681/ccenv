"""Command-line interface for ccenv."""
from pathlib import Path

import click
from rich.console import Console

from ccenv.config import get_config_path, load_config, save_config
from ccenv.core import CCEnvError, launch_claude_with_provider, list_providers

console = Console()


def _print_providers() -> int:
    config = load_config()
    try:
        providers = list_providers(Path(config.cc_switch_db))
    except CCEnvError as e:
        console.print(f"[red]Error:[/red] {e}")
        return 1
    console.print("[bold]Available Claude Code Providers:[/bold]")
    for provider in providers:
        marker = " (current)" if provider["is_current"] else ""
        console.print(f"  - {provider['name']}{marker}")
    return 0


def _make_launch_command(provider_name: str) -> click.Command:
    """Build a click command that launches claude with the given provider."""

    @click.command(
        name=provider_name,
        context_settings=dict(ignore_unknown_options=True, allow_extra_args=True),
    )
    @click.option(
        "--dry-run",
        is_flag=True,
        help="Prepare the isolated environment but do not launch Claude Code.",
    )
    @click.pass_context
    def launch(ctx: click.Context, dry_run: bool) -> None:
        config = load_config()
        exit_code = launch_claude_with_provider(
            provider_name, ctx.args, config, dry_run=dry_run
        )
        ctx.exit(exit_code)

    return launch


class CcenvGroup(click.Group):
    """Group that falls back to launching a provider when the name is unknown."""

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        command = super().get_command(ctx, cmd_name)
        if command is not None:
            return command
        return _make_launch_command(cmd_name)


@click.group(
    cls=CcenvGroup,
    invoke_without_command=True,
    help="""ccenv - Claude Code Environment Switcher.

    Launch Claude Code with a specific configuration profile from cc-switch.db,
    isolated per window. Run `ccenv <provider>` to launch directly.

    Examples:

    \b
      ccenv                # list available providers
      ccenv rcc            # launch claude with the "rcc" profile
      ccenv rcc --continue # pass extra args through to claude
      ccenv rcc --dry-run  # show what would be set, without launching
    """,
)
@click.version_option()
@click.pass_context
def cli(ctx: click.Context) -> None:
    if ctx.invoked_subcommand is None:
        ctx.exit(_print_providers())


@cli.command(name="list", help="List all available providers from cc-switch.db.")
@click.pass_context
def list_cmd(ctx: click.Context) -> None:
    ctx.exit(_print_providers())


@cli.group(help="Manage ccenv's own configuration.")
def config() -> None:
    pass


@config.command(name="set-db", help="Set the path to the cc-switch.db file.")
@click.argument("db_path", type=click.Path(exists=True, dir_okay=False, readable=True))
def config_set_db(db_path: str) -> None:
    current_config = load_config()
    current_config.cc_switch_db = db_path
    save_config(current_config)
    console.print(f"[green]cc-switch.db path set to:[/green] {db_path}")


@config.command(
    name="set-claude-dir", help="Set the path to the global .claude directory."
)
@click.argument("claude_dir", type=click.Path(exists=True, file_okay=False, readable=True))
def config_set_claude_dir(claude_dir: str) -> None:
    current_config = load_config()
    current_config.claude_dir = claude_dir
    save_config(current_config)
    console.print(f"[green]Global .claude directory path set to:[/green] {claude_dir}")


@config.command(name="show", help="Show current ccenv configuration.")
def config_show() -> None:
    current_config = load_config()
    console.print("[bold]ccenv Configuration:[/bold]")
    console.print(f"  cc_switch_db: {current_config.cc_switch_db}")
    console.print(f"  claude_dir: {current_config.claude_dir}")
    console.print(f"  Config file: {get_config_path()}")


def main() -> None:
    cli()


if __name__ == "__main__":
    main()
