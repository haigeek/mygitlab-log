"""Configuration management for mygitlab-log.

Handles discovering, loading, saving, and interactively setting up
the YAML configuration file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import questionary
import yaml

from mygitlab_log.models import DataSource, GitLabConfig, GroupingMethod
from mygitlab_log.utils import safe_ask


# Lookup order for config files
CONFIG_PATHS: list[Path] = [
    Path.cwd() / "config.yaml",
    Path.home() / ".mygitlab-log" / "config.yaml",
]


class ConfigError(Exception):
    """Raised when configuration is invalid or missing."""


def _validate_url(url: str) -> bool | str:
    """Validate GitLab URL format.

    Returns True if valid, or an error message string if invalid.
    Must return True, not None — questionary treats None as invalid.
    """
    if not url.startswith(("http://", "https://")):
        return "URL must start with http:// or https://"
    if len(url) < 10:
        return "URL seems too short"
    return True


def _validate_token(token: str) -> bool | str:
    """Validate private token.

    Returns True if valid, or an error message string if invalid.
    """
    if not token.strip():
        return "Token cannot be empty"
    return True


def find_config() -> Optional[Path]:
    """Search for an existing config file in the lookup paths."""
    for path in CONFIG_PATHS:
        if path.exists():
            return path
    return None


def load(path: Path) -> GitLabConfig:
    """Load and parse a YAML config file into a GitLabConfig."""
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")

    raw = path.read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        raise ConfigError(f"Invalid YAML in {path}: {e}") from e

    if not isinstance(data, dict):
        raise ConfigError(f"Config file must contain a YAML mapping, got {type(data).__name__}")

    gitlab = data.get("gitlab", {})
    if not isinstance(gitlab, dict):
        raise ConfigError("'gitlab' section must be a mapping")

    url = gitlab.get("url", "")
    token = gitlab.get("private_token", "")
    if not url:
        raise ConfigError("Missing 'gitlab.url' in config")
    if not token:
        raise ConfigError("Missing 'gitlab.private_token' in config")

    projects = data.get("projects") or []
    groups = data.get("groups") or []
    if not isinstance(projects, list):
        raise ConfigError("'projects' must be a list")
    if not isinstance(groups, list):
        raise ConfigError("'groups' must be a list")

    output = data.get("output") or {}
    output_dir = output.get("directory", "./output") if isinstance(output, dict) else "./output"

    grouping_str = data.get("default_grouping", "author_then_project")
    try:
        default_grouping = GroupingMethod(grouping_str)
    except ValueError:
        default_grouping = GroupingMethod.AUTHOR_THEN_PROJECT

    default_days_back = int(data.get("default_days_back", 7))

    # Optional: data source and event scope
    ds_str = data.get("data_source", "commits")
    try:
        data_source = DataSource(ds_str)
    except ValueError:
        data_source = DataSource.COMMITS

    event_scope = str(data.get("event_scope", "own"))
    excluded_projects = data.get("excluded_projects") or []
    exclude_merge_commits = bool(data.get("exclude_merge_commits", True))
    only_my_commits = bool(data.get("only_my_commits", False))

    return GitLabConfig(
        url=url,
        private_token=token,
        projects=projects,
        groups=groups,
        output_dir=output_dir,
        default_grouping=default_grouping,
        default_days_back=default_days_back,
        data_source=data_source,
        event_scope=event_scope,
        excluded_projects=excluded_projects,
        exclude_merge_commits=exclude_merge_commits,
        only_my_commits=only_my_commits,
    )


def save(config: GitLabConfig, path: Path) -> None:
    """Serialize a GitLabConfig to a YAML file."""
    data = {
        "gitlab": {
            "url": config.url,
            "private_token": config.private_token,
        },
        "projects": config.projects,
        "groups": config.groups,
        "output": {
            "directory": config.output_dir,
        },
        "default_grouping": config.default_grouping.value,
        "default_days_back": config.default_days_back,
        "data_source": config.data_source.value,
        "event_scope": config.event_scope,
        "excluded_projects": config.excluded_projects,
        "exclude_merge_commits": config.exclude_merge_commits,
        "only_my_commits": config.only_my_commits,
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(data, default_flow_style=False, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def interactive_setup(save_path: Optional[Path] = None) -> GitLabConfig:
    """Run an interactive configuration wizard via questionary.

    Returns the created GitLabConfig and optionally saves it to *save_path*.
    """
    url = safe_ask(questionary.text(
        "GitLab URL:",
        validate=_validate_url,
    ))

    token = safe_ask(questionary.password(
        "Private Token (input hidden):",
        validate=_validate_token,
    ))

    mode = safe_ask(questionary.select(
        "How do you want to specify targets?",
        choices=[
            "Specific projects",
            "GitLab groups",
            "Both projects and groups",
        ],
    ))

    projects: list[str] = []
    groups: list[str] = []

    if mode in ("Specific projects", "Both projects and groups"):
        projects_str = safe_ask(questionary.text(
            "Enter project paths (comma-separated, e.g. group/project1, group/project2):",
        ))
        if projects_str:
            projects = [p.strip().rstrip(";,") for p in projects_str.split(",") if p.strip()]

    if mode in ("GitLab groups", "Both projects and groups"):
        groups_str = safe_ask(questionary.text(
            "Enter group paths (comma-separated, e.g. engineering, infrastructure/cloud):",
        ))
        if groups_str:
            groups = [g.strip().rstrip(";,") for g in groups_str.split(",") if g.strip()]

    output_dir = safe_ask(questionary.text(
        "Output directory for reports:",
        default="./output",
    ))

    only_my_commits = bool(safe_ask(questionary.confirm(
        "Only include your own commits in reports?",
        default=True,
    )))

    config = GitLabConfig(
        url=url,
        private_token=token,
        projects=projects,
        groups=groups,
        output_dir=output_dir,
        only_my_commits=only_my_commits,
    )

    if save_path:
        if safe_ask(questionary.confirm(f"Save configuration to {save_path}?", default=True)):
            save(config, save_path)
            print(f"  ✓ Config saved to {save_path}")

    return config


def update_interactive(config: GitLabConfig) -> GitLabConfig:
    """在已有配置基础上修改部分字段，未选中的字段原样保留。

    不会重新走完整的配置向导，也不会丢掉已有配置中的其他设置。
    """
    selected_fields = safe_ask(questionary.checkbox(
        "Which settings do you want to edit? (space to toggle, enter to confirm)",
        choices=[
            questionary.Choice("GitLab URL", value="url"),
            questionary.Choice("Private Token", value="token"),
            questionary.Choice("Projects", value="projects"),
            questionary.Choice("Groups", value="groups"),
            questionary.Choice("Output directory", value="output"),
            questionary.Choice("Default grouping", value="grouping"),
            questionary.Choice("Default days back", value="days"),
            questionary.Choice("Only my commits", value="only_mine"),
        ],
    ))
    selected = set(selected_fields or [])

    # 先拷贝现有配置的所有字段，保证未修改的项不丢失
    values: dict = {
        "url": config.url,
        "private_token": config.private_token,
        "projects": list(config.projects),
        "groups": list(config.groups),
        "output_dir": config.output_dir,
        "default_grouping": config.default_grouping,
        "default_days_back": config.default_days_back,
        "data_source": config.data_source,
        "event_scope": config.event_scope,
        "excluded_projects": list(config.excluded_projects),
        "exclude_merge_commits": config.exclude_merge_commits,
        "only_my_commits": config.only_my_commits,
    }

    if "url" in selected:
        url = safe_ask(questionary.text(
            "GitLab URL:",
            default=config.url,
            validate=_validate_url,
        ))
        if url:
            values["url"] = url

    if "token" in selected:
        token = safe_ask(questionary.password(
            "Private Token (leave empty to keep current):",
        ))
        if token:
            values["private_token"] = token

    if "projects" in selected:
        projects_str = safe_ask(questionary.text(
            "Project paths (comma-separated, empty = all accessible projects):",
            default=", ".join(config.projects),
        ))
        if projects_str is not None:
            values["projects"] = [
                p.strip().rstrip(";,") for p in projects_str.split(",") if p.strip()
            ]

    if "groups" in selected:
        groups_str = safe_ask(questionary.text(
            "Group paths (comma-separated, empty = none):",
            default=", ".join(config.groups),
        ))
        if groups_str is not None:
            values["groups"] = [
                g.strip().rstrip(";,") for g in groups_str.split(",") if g.strip()
            ]

    if "output" in selected:
        output_dir = safe_ask(questionary.text(
            "Output directory for reports:",
            default=config.output_dir,
        ))
        if output_dir:
            values["output_dir"] = output_dir

    if "grouping" in selected:
        methods = list(GroupingMethod)
        choice = safe_ask(questionary.select(
            "Default grouping:",
            choices=[m.display_name() for m in methods],
            default=config.default_grouping.display_name(),
        ))
        for m in methods:
            if m.display_name() == choice:
                values["default_grouping"] = m

    if "days" in selected:
        days = safe_ask(questionary.text(
            "Default days back:",
            default=str(config.default_days_back),
        ))
        try:
            values["default_days_back"] = max(1, int(str(days).strip()))
        except (TypeError, ValueError):
            pass

    if "only_mine" in selected:
        values["only_my_commits"] = bool(safe_ask(questionary.confirm(
            "Only include your own commits in reports?",
            default=config.only_my_commits,
        )))

    return GitLabConfig(**values)


def select_targets(config: GitLabConfig) -> tuple[list[str], list[str]]:
    """Let the user interactively choose which targets to include.

    Returns (selected_project_paths, selected_group_paths).
    """
    all_projects = list(config.projects)
    all_groups = list(config.groups)

    if not all_projects and not all_groups:
        return all_projects, all_groups

    choices = []
    for p in all_projects:
        choices.append(questionary.Choice(title=f"[project] {p}", value=("project", p), checked=True))
    for g in all_groups:
        choices.append(questionary.Choice(title=f"[group]  {g}", value=("group", g), checked=True))

    if len(choices) <= 1:
        selected = [c.value for c in choices]
    else:
        selected = safe_ask(questionary.checkbox(
            "Which targets to include? (space to toggle, enter to confirm)",
            choices=choices,
        ))

    if selected is None:
        return all_projects, all_groups

    result_projects: list[str] = []
    result_groups: list[str] = []

    for kind, path in selected:
        if kind == "project":
            result_projects.append(path)
        else:
            result_groups.append(path)

    return result_projects, result_groups
