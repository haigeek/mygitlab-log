"""Interactive CLI orchestrator for mygitlab-log."""

from __future__ import annotations

import sys
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

import questionary
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table

from mygitlab_log import __version__


from mygitlab_log.commit_processor import CommitProcessor, EventProcessor
from mygitlab_log.config import (
    ConfigError,
    find_config,
    interactive_setup,
    load,
    save as save_config,
    update_interactive,
)
from mygitlab_log.gitlab_client import GitLabFetcher
from mygitlab_log.models import (
    ActivityEvent,
    DataSource,
    EventGroup,
    GitLabConfig,
    GroupingMethod,
    Report,
)
from mygitlab_log.report_generator import ReportGenerator, build_report_metadata
from mygitlab_log.utils import (
    build_output_path,
    compute_date_range,
    format_date_short,
    get_utc_now,
    safe_ask,
    validate_date_range,
)

console = Console()


# ---------------------------------------------------------------------------
# Welcome
# ---------------------------------------------------------------------------

def show_welcome() -> None:
    """Display the welcome banner."""
    console.print(
        Panel.fit(
            f"[bold blue]GitLab Work Summary Generator[/]\n"
            f"[dim]v{__version__} — Fetch commits and generate Markdown reports[/]",
            border_style="blue",
        )
    )


# ---------------------------------------------------------------------------
# Configuration phase
# ---------------------------------------------------------------------------

ConfigurationMode = tuple  # (config, config_path_or_None, skip_prompts: bool)


def handle_configuration() -> ConfigurationMode:
    """Resolve configuration.

    Returns (config, config_path_or_None, skip_prompts).
    *skip_prompts* is True when the user chose "Use as-is" — caller should
    skip all interactive prompts and use config defaults directly.
    """
    config_path = find_config()

    if config_path:
        console.print(f"[green]Found existing config:[/] {config_path}")
        try:
            config = load(config_path)
        except Exception as e:
            console.print(f"[red]Error loading config: {e}[/]")
            config = None

        if config:
            choice = safe_ask(questionary.select(
                "Configuration:",
                choices=[
                    "Use as-is (skip prompts)",
                    "Edit settings (keep existing values)",
                ],
                default="Use as-is (skip prompts)",
            ))
            if choice != "Edit settings (keep existing values)":
                return config, config_path, True
            # 已有配置：只修改选中的字段，不重走完整配置向导
            config = update_interactive(config)
            save_config(config, config_path)
            console.print(f"  ✓ Config updated: {config_path}")
            return config, config_path, False

        # 配置文件存在但解析失败：不静默重开向导，由用户选择
        choice = safe_ask(questionary.select(
            "Existing config cannot be used:",
            choices=[
                "Exit and fix the file manually",
                "Start fresh setup (overwrite config.yaml)",
            ],
            default="Exit and fix the file manually",
        ))
        if choice != "Start fresh setup (overwrite config.yaml)":
            raise ConfigError(f"Cannot load {config_path}. Please fix the file and retry.")

    # No config → fresh interactive setup
    save_path = Path.cwd() / "config.yaml"
    config = interactive_setup(save_path)
    return config, save_path if save_path.exists() else None, False


# ---------------------------------------------------------------------------
# Time range selection
# ---------------------------------------------------------------------------

_TIME_PRESETS = [
    "Today",
    "This week",
    "Last week",
    "This month",
    "Last month",
    "Custom range...",
]


def _prompt_custom_range() -> tuple[datetime, datetime]:
    """Prompt for a custom date range."""
    while True:
        since_str = safe_ask(questionary.text("Start date (YYYY-MM-DD):"))
        until_str = safe_ask(questionary.text("End date (YYYY-MM-DD):"))

        if not since_str or not until_str:
            console.print("[yellow]Date range cannot be empty. Please try again.[/]")
            continue

        try:
            since = datetime.strptime(since_str.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            until = datetime.strptime(until_str.strip(), "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, tzinfo=timezone.utc
            )
        except ValueError:
            console.print("[red]Invalid date format. Use YYYY-MM-DD (e.g. 2024-01-15).[/]")
            continue

        err = validate_date_range(since, until)
        if err:
            console.print(f"[red]{err}[/]")
            continue

        return since, until


def select_time_range(default_days_back: int = 7) -> tuple[datetime, datetime]:
    """Interactively select a time range.

    Returns (since, until) as timezone-aware datetimes.
    """
    # Set default to N days ago
    default_choice = f"Last {default_days_back} days"
    choices = _TIME_PRESETS[:]
    choices.insert(2, default_choice)

    choice = safe_ask(questionary.select(
        "Select time range:",
        choices=choices,
        default=default_choice,
    ))

    if choice == "Custom range...":
        return _prompt_custom_range()

    # Map display names to preset keys
    preset_map = {
        "Today": "today",
        "This week": "this_week",
        default_choice: "this_week",  # treat "Last N days" as this_week-ish
        "Last week": "last_week",
        "This month": "this_month",
        "Last month": "last_month",
    }

    # For "Last N days", compute dynamically
    if choice == default_choice:
        now = get_utc_now()
        since = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=default_days_back)
        return (since, now)

    key = preset_map.get(choice, "this_week")
    return compute_date_range(key)


# ---------------------------------------------------------------------------
# Grouping method selection
# ---------------------------------------------------------------------------

def select_grouping_method(config: GitLabConfig) -> GroupingMethod:
    """Interactively select the grouping method."""
    methods = list(GroupingMethod)
    choice = safe_ask(questionary.select(
        "How to group commits?",
        choices=[m.display_name() for m in methods],
        default=config.default_grouping.display_name(),
    ))

    for m in methods:
        if m.display_name() == choice:
            return m
    return config.default_grouping


# ---------------------------------------------------------------------------
# Data source selection
# ---------------------------------------------------------------------------

def select_data_source(config: GitLabConfig) -> DataSource:
    """Interactively select the data source (commits or activity)."""
    default_name = config.data_source.display_name()
    choice = safe_ask(questionary.select(
        "Data source:",
        choices=[ds.display_name() for ds in DataSource],
        default=default_name,
    ))
    for ds in DataSource:
        if ds.display_name() == choice:
            return ds
    return config.data_source


# ---------------------------------------------------------------------------
# Fetch with progress
# ---------------------------------------------------------------------------

def fetch_commits(
    fetcher: GitLabFetcher,
    project_paths: list[str],
    group_paths: list[str],
    since: datetime,
    until: datetime,
) -> list:
    """Resolve targets, fetch commits with a progress bar, return commits."""
    # Resolve projects
    console.print("\n[bold]Resolving targets...[/]")
    projects = fetcher.resolve_projects(project_paths, group_paths)

    if not projects:
        console.print("[red]No accessible projects found. Check your targets and permissions.[/]")
        return []

    console.print(f"  Found [green]{len(projects)}[/] project(s) to scan.\n")

    # Progress bar
    progress = Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TimeElapsedColumn(),
        console=console,
    )

    with progress:
        task = progress.add_task("Fetching commits...", total=len(projects))
        all_commits = fetcher.fetch_all_commits(projects, since, until, progress=progress, task=task)

    return all_commits


def select_event_scope(config: GitLabConfig) -> str:
    """Interactively choose event scope: own activity or all activity."""
    default_label = "My activity only" if config.event_scope == "own" else "All activity (everyone in accessible projects)"
    choice = safe_ask(questionary.select(
        "Activity scope:",
        choices=[
            "My activity only",
            "All activity (everyone in accessible projects)",
        ],
        default=default_label,
    ))
    return "own" if choice == "My activity only" else "all"


def fetch_activity_events(
    fetcher: GitLabFetcher,
    scope: str,
    project_paths: list[str],
    since: datetime,
    until: datetime,
) -> list[ActivityEvent]:
    """Fetch activity events with a progress bar."""
    console.print(f"\n[bold]Fetching activity events ({scope})...[/]")

    progress = Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TimeElapsedColumn(),
        console=console,
    )

    with progress:
        task = progress.add_task("Fetching activity events...", total=1)
        all_events = fetcher.fetch_events(
            since=since,
            until=until,
            scope=scope,
            project_paths=project_paths if project_paths else None,
            progress=progress,
            task=task,
        )

    return all_events


# ---------------------------------------------------------------------------
# Summary display
# ---------------------------------------------------------------------------

def show_summary(
    items: list,
    output_path: Path,
    since: datetime,
    until: datetime,
    data_source: DataSource = DataSource.COMMITS,
) -> None:
    """Display a summary panel after successful generation."""
    if not items:
        console.print("[yellow]No data to summarize.[/]")
        return

    # Determine if items are commits or events
    authors = {getattr(item, "author_name", "") for item in items}
    projects = {getattr(item, "project_name", "") for item in items}
    label = "Events" if data_source == DataSource.ACTIVITY else "Commits"

    console.print("\n[bold green]✓ Report generated successfully![/]\n")

    table = Table.grid(padding=(0, 2))
    table.add_column(style="bold")
    table.add_column()
    table.add_row("Period:", f"{format_date_short(since)} ~ {format_date_short(until)}")
    table.add_row("Data Source:", data_source.display_name())
    table.add_row("Projects:", str(len(projects)))
    table.add_row(label + ":", str(len(items)))
    table.add_row("Authors:", str(len(authors)))
    table.add_row("Output:", f"[link=file://{output_path.absolute()}]{output_path}[/]")

    console.print(Panel(table, title="Summary", border_style="green"))

    # Type breakdown
    if data_source == DataSource.COMMITS:
        types = CommitProcessor.analyze_commit_types(items)  # type: ignore[arg-type]
        title = "Commit Type Breakdown"
    else:
        types = EventProcessor.analyze_event_types(items)  # type: ignore[arg-type]
        title = "Activity Breakdown"

    if types:
        type_table = Table(title=title, show_header=True)
        type_table.add_column("Type", style="bold")
        type_table.add_column("Count")
        type_table.add_column("Bar")
        total = sum(types.values())
        for t, count in types.items():
            bar = "█" * max(1, round(count / total * 20)) if total > 0 else ""
            type_table.add_row(t, str(count), bar)
        console.print(type_table)


def open_report(path: Path) -> None:
    """Open the report file in the default browser/viewer."""
    try:
        webbrowser.open(f"file://{path.absolute()}")
    except Exception:
        # Fallback to macOS `open` command
        import subprocess
        try:
            subprocess.run(["open", str(path)], check=True)
        except Exception:
            console.print(f"[dim]Report saved to {path}[/]")


# ---------------------------------------------------------------------------
# Exclude projects
# ---------------------------------------------------------------------------

def select_excluded_projects(items: list, data_source: DataSource) -> list[str]:
    """Let the user choose which projects to exclude from the results.

    Shows the unique project names found in *items* as a multi-select list.
    Returns the list of project names to exclude.
    """
    project_names = sorted({getattr(item, "project_name", "") for item in items if getattr(item, "project_name", "")})
    if not project_names:
        return []

    choices = [questionary.Choice(title=p, value=p, checked=False) for p in project_names]
    excluded = safe_ask(questionary.checkbox(
        "Select projects to EXCLUDE (space to toggle, enter to confirm):",
        choices=choices,
    ))
    return excluded if excluded else []


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """Main entry point for the mygitlab-log CLI."""
    try:
        _main()
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted by user. Exiting.[/]")
        sys.exit(1)
    except ConfigError as exc:
        console.print(f"\n[red]Configuration error:[/] {exc}")
        sys.exit(1)
    except Exception as exc:
        console.print(f"\n[red]Unexpected error:[/] {exc}")
        sys.exit(1)


def _main() -> None:
    show_welcome()

    # 1. Configuration
    console.print("\n[bold]Step 1: Configuration[/]")
    config, config_path, skip_prompts = handle_configuration()

    # 2. Validate connection
    console.print("\n[bold]Step 2: Validate Connection[/]")
    fetcher = GitLabFetcher(config)
    err = fetcher.validate_connection()
    if err:
        console.print(f"[red]Connection error:[/] {err}")
        if safe_ask(questionary.confirm("Would you like to update the configuration?", default=True)):
            config = update_interactive(config)
            if config_path:
                save_config(config, config_path)
                console.print(f"  ✓ Config saved to {config_path}")
            fetcher = GitLabFetcher(config)
            err = fetcher.validate_connection()
            if err:
                console.print(f"[red]Still cannot connect:[/] {err}")
                sys.exit(1)
        else:
            sys.exit(1)
    console.print("[green]  ✓ Connected to GitLab[/]")

    # 3. Time range
    if skip_prompts:
        since = get_utc_now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=config.default_days_back)
        until = get_utc_now()
        console.print(f"\n[bold]Time Range:[/] {format_date_short(since)} ~ {format_date_short(until)} (config default)")
    else:
        console.print("\n[bold]Step 3: Select Time Range[/]")
        since, until = select_time_range(config.default_days_back)
        console.print(f"  Range: {format_date_short(since)} ~ {format_date_short(until)}")

    # 4. Data source
    data_source = config.data_source
    if not skip_prompts:
        console.print("\n[bold]Step 4: Data Source[/]")
        data_source = select_data_source(config)
        console.print(f"  Source: [cyan]{data_source.display_name()}[/]")
    else:
        console.print(f"\n[bold]Data Source:[/] {data_source.display_name()} (config default)")

    # 5. Grouping method
    grouping_method = config.default_grouping
    if not skip_prompts:
        console.print("\n[bold]Step 5: Grouping Method[/]")
        grouping_method = select_grouping_method(config)
        console.print(f"  Grouping: [cyan]{grouping_method.display_name()}[/]")
    else:
        console.print(f"\n[bold]Grouping:[/] {grouping_method.display_name()} (config default)")

    # 6. Fetch data
    if data_source == DataSource.ACTIVITY:
        # 6a. Event scope
        event_scope = config.event_scope
        if skip_prompts:
            console.print(f"\n[bold]Activity Scope:[/] {'My activity' if event_scope == 'own' else 'All activity'} (config default)")
        else:
            console.print("\n[bold]Step 6a: Activity Scope[/]")
            event_scope = select_event_scope(config)
            console.print(f"  Scope: [cyan]{'My activity' if event_scope == 'own' else 'All activity'}[/]")

        # 7. Fetch
        console.print(f"\n[bold]Step 7: Fetching Activity Events[/]")
        all_items: list = fetch_activity_events(fetcher, event_scope, [], since, until)

        if not all_items:
            console.print("[yellow]No events found in the specified time range.[/]")
            if safe_ask(questionary.confirm("Try a wider time range?", default=True)):
                since, until = select_time_range(30)
                all_items = fetch_activity_events(fetcher, event_scope, [], since, until)
            if not all_items:
                console.print("[red]Still no events. Exiting.[/]")
                sys.exit(0)

        console.print(f"\n  Fetched [green]{len(all_items)}[/] event(s) total.")

    else:
        # 6b. Resolve repositories
        console.print("\n[bold]Step 6: Resolve Repositories[/]")
        # 未配置 projects/groups 时默认使用当前 token 可见的全部项目
        project_paths, group_paths = config.projects, config.groups
        if not project_paths and not group_paths:
            console.print("[dim]  No projects configured — scanning all accessible projects.[/]")

        # 7. Fetch
        console.print("\n[bold]Step 7: Fetching Commits[/]")
        all_items = fetch_commits(fetcher, project_paths, group_paths, since, until)

        if not all_items:
            console.print("[yellow]No commits found in the specified time range.[/]")
            if safe_ask(questionary.confirm("Try a wider time range?", default=True)):
                since, until = select_time_range(30)
                all_items = fetch_commits(fetcher, project_paths, group_paths, since, until)
            if not all_items:
                console.print("[red]Still no commits. Exiting.[/]")
                sys.exit(0)

        console.print(f"\n  Fetched [green]{len(all_items)}[/] commit(s) total.")

        # 仅保留本人的提交（config.yaml: only_my_commits: true）
        if config.only_my_commits:
            emails, names = fetcher.get_current_user_identity()
            if not emails and not names:
                console.print("[yellow]  Cannot identify current user — skipping own-commit filter.[/]")
            else:
                before = len(all_items)
                all_items = CommitProcessor.filter_by_author(all_items, emails, names)
                console.print(
                    f"  Kept [green]{len(all_items)}[/] of {before} commit(s) authored by you."
                )
                if not all_items:
                    console.print("[yellow]No commits authored by you in this time range. Exiting.[/]")
                    sys.exit(0)

        # Optional: filter merge commits
        if safe_ask(questionary.confirm("Exclude merge commits?", default=True)):
            before = len(all_items)
            all_items = CommitProcessor.filter_merge_commits(all_items)
            filtered = before - len(all_items)
            if filtered:
                console.print(f"  Removed [yellow]{filtered}[/] merge commit(s).")

        if not all_items:
            console.print("[yellow]All commits filtered out. Exiting.[/]")
            sys.exit(0)

    # 7. Exclude projects (optional)
    excluded_projects: list[str] = config.excluded_projects
    if safe_ask(questionary.confirm(
        "Exclude specific projects from the report?", default=bool(excluded_projects)
    )):
        excluded_projects = select_excluded_projects(all_items, data_source)
    if excluded_projects:
        before = len(all_items)
        all_items = [
            item for item in all_items
            if getattr(item, "project_name", "") not in excluded_projects
        ]
        console.print(f"  Removed [yellow]{before - len(all_items)}[/] item(s) from [yellow]{len(excluded_projects)}[/] excluded project(s).")

    if not all_items:
        console.print("[yellow]All items excluded. Exiting.[/]")
        sys.exit(0)

    # 8. Process and generate report
    console.print("\n[bold]Step 8: Generating Report[/]")
    if data_source == DataSource.ACTIVITY:
        groups = EventProcessor.group_events(all_items, grouping_method)
        all_targets = sorted({getattr(e, "project_name", "") for e in all_items})
        metadata = build_report_metadata(
            all_items, since, until, grouping_method, config.url, all_targets,
            data_source=DataSource.ACTIVITY,
        )
        report = Report(metadata=metadata, event_groups=groups)
    else:
        commit_groups = CommitProcessor.group_commits(all_items, grouping_method)
        all_targets = sorted({getattr(c, "project_name", "") for c in all_items})
        metadata = build_report_metadata(
            all_items, since, until, grouping_method, config.url, all_targets,
        )
        report = Report(metadata=metadata, groups=commit_groups)

    # 9. Generate report output
    generator = ReportGenerator()
    markdown = generator.generate(report)

    output_path = build_output_path(config.output_dir, since, until)
    generator.write_report(markdown, output_path)

    # 10. Summary and open
    show_summary(all_items, output_path, since, until, data_source)

    if safe_ask(questionary.confirm("Open the report?", default=True)):
        open_report(output_path)

    # 11. Save settings to config
    if config_path and safe_ask(
        questionary.confirm("Save these settings to config.yaml?", default=False)
    ):
        config.data_source = data_source
        config.default_grouping = grouping_method
        if data_source == DataSource.ACTIVITY:
            config.event_scope = event_scope
        config.excluded_projects = excluded_projects
        save_config(config, config_path)
        console.print(f"[green]  ✓ Settings saved to {config_path}[/]")


if __name__ == "__main__":
    main()
