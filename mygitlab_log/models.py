"""Data models for mygitlab-log."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class DataSource(str, Enum):
    """Data source for the report."""

    COMMITS = "commits"
    ACTIVITY = "activity"

    def display_name(self) -> str:
        return {"commits": "Commits (git log)", "activity": "Activity events"}[self.value]


class GroupingMethod(str, Enum):
    """How to group items in the report."""

    AUTHOR = "author"
    PROJECT = "project"
    DATE = "date"
    AUTHOR_THEN_PROJECT = "author_then_project"
    PROJECT_THEN_AUTHOR = "project_then_author"

    def display_name(self) -> str:
        labels = {
            "author": "By author",
            "project": "By project",
            "date": "By date",
            "author_then_project": "By author, then by project",
            "project_then_author": "By project, then by author",
        }
        return labels[self.value]


@dataclass
class GitLabConfig:
    """Configuration for connecting to GitLab."""

    url: str
    private_token: str
    projects: list[str] = field(default_factory=list)
    groups: list[str] = field(default_factory=list)
    output_dir: str = "./output"
    default_grouping: GroupingMethod = GroupingMethod.AUTHOR_THEN_PROJECT
    default_days_back: int = 7
    data_source: DataSource = DataSource.COMMITS
    event_scope: str = "own"
    excluded_projects: list[str] = field(default_factory=list)
    exclude_merge_commits: bool = True
    # 只保留当前 token 对应用户自己的提交
    only_my_commits: bool = False

    def __post_init__(self) -> None:
        """Sanitize paths on construction."""
        self.projects = [p.strip().rstrip(";,") for p in self.projects if isinstance(p, str)]
        self.groups = [g.strip().rstrip(";,") for g in self.groups if isinstance(g, str)]


@dataclass
class CommitInfo:
    """Information about a single commit."""

    commit_id: str
    short_id: str
    title: str
    message: str
    author_name: str
    author_email: str
    committed_at: datetime
    project_name: str
    project_id: int
    web_url: str


@dataclass
class ActivityEvent:
    """A single activity event from GitLab's events API.

    Represents a push, merge, comment, or other action.
    """

    event_id: int
    action_name: str        # e.g. "pushed to", "merged", "commented on"
    target_type: str        # e.g. "push", "merge_request", "issue"
    target_title: str       # branch name, MR title, etc.
    author_name: str
    author_username: str
    created_at: datetime
    project_name: str
    project_id: int
    push_commit_count: Optional[int] = None   # only for push events
    push_commit_title: Optional[str] = None   # first commit title in push
    ref: Optional[str] = None                 # branch/tag ref
    web_url: Optional[str] = None


@dataclass
class CommitGroup:
    """A group of commits, optionally with nested sub-groups."""

    name: str
    commits: list[CommitInfo] = field(default_factory=list)
    children: list[CommitGroup] = field(default_factory=list)


@dataclass
class EventGroup:
    """A group of activity events, optionally with nested sub-groups."""

    name: str
    events: list[ActivityEvent] = field(default_factory=list)
    children: list[EventGroup] = field(default_factory=list)


@dataclass
class ReportMetadata:
    """Metadata about a generated report."""

    generated_at: datetime
    period_start: datetime
    period_end: datetime
    total_commits: int
    unique_authors: int
    project_count: int
    grouping_method: GroupingMethod
    gitlab_url: str
    project_list: list[str] = field(default_factory=list)
    data_source: DataSource = DataSource.COMMITS


@dataclass
class Report:
    """A complete report with metadata and grouped items.

    *groups* is used for commits; *event_groups* for activity events.
    """

    metadata: ReportMetadata
    groups: list[CommitGroup] = field(default_factory=list)
    event_groups: list[EventGroup] = field(default_factory=list)
