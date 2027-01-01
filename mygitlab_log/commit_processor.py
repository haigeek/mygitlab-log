"""Commit processing: grouping, filtering, and summarization."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from mygitlab_log.models import ActivityEvent, CommitInfo, CommitGroup, EventGroup, GroupingMethod


# Regex for conventional commit prefixes
CONVENTIONAL_PREFIX = re.compile(
    r"^(feat|fix|chore|docs|refactor|test|style|perf|ci|build|revert)(\(.+?\))?:"
)


class CommitProcessor:
    """Handles grouping, filtering, and analyzing commits."""

    @staticmethod
    def filter_merge_commits(commits: list[CommitInfo]) -> list[CommitInfo]:
        """Remove merge commits."""
        return [
            c
            for c in commits
            if not c.title.startswith(("Merge branch", "Merge remote", "Merge pull request"))
        ]

    @staticmethod
    def filter_by_author(
        commits: list[CommitInfo],
        emails: set[str],
        names: set[str],
    ) -> list[CommitInfo]:
        """只保留指定作者的提交。

        优先用 author_email 匹配，匹配不到再用 author_name 兜底。
        两者都为空时不会误匹配。
        """
        result: list[CommitInfo] = []
        for c in commits:
            email = (c.author_email or "").lower()
            name = (c.author_name or "").lower()
            if (email and email in emails) or (name and name in names):
                result.append(c)
        return result

    @staticmethod
    def classify_commit(title: str) -> str:
        """Detect conventional commit type prefix.

        Returns the type (e.g. 'feat', 'fix') or 'other'.
        """
        m = CONVENTIONAL_PREFIX.match(title)
        return m.group(1) if m else "other"

    @staticmethod
    def analyze_commit_types(commits: list[CommitInfo]) -> dict[str, int]:
        """Count commit types using conventional commit prefixes."""
        counter: Counter[str] = Counter()
        for c in commits:
            t = CommitProcessor.classify_commit(c.title)
            counter[t] += 1
        return dict(counter.most_common())

    @staticmethod
    def _sort_groups(groups: list[CommitGroup]) -> list[CommitGroup]:
        """Sort groups: most commits first, then alphabetically."""
        groups.sort(key=lambda g: (-len(g.commits), g.name))
        return groups

    @staticmethod
    def group_by_author(commits: list[CommitInfo]) -> list[CommitGroup]:
        """Group commits by author name."""
        groups: dict[str, list[CommitInfo]] = defaultdict(list)
        for c in commits:
            groups[c.author_name].append(c)

        result = [CommitGroup(name=name, commits=clist) for name, clist in groups.items()]
        return CommitProcessor._sort_groups(result)

    @staticmethod
    def group_by_project(commits: list[CommitInfo]) -> list[CommitGroup]:
        """Group commits by project name."""
        groups: dict[str, list[CommitInfo]] = defaultdict(list)
        for c in commits:
            groups[c.project_name].append(c)

        result = [CommitGroup(name=name, commits=clist) for name, clist in groups.items()]
        return CommitProcessor._sort_groups(result)

    @staticmethod
    def group_by_date(commits: list[CommitInfo]) -> list[CommitGroup]:
        """Group commits by calendar date (YYYY-MM-DD, local timezone)."""
        groups: dict[str, list[CommitInfo]] = defaultdict(list)
        for c in commits:
            date_key = c.committed_at.astimezone().strftime("%Y-%m-%d")
            groups[date_key].append(c)

        # Sort by date descending
        result = [
            CommitGroup(name=name, commits=clist)
            for name, clist in sorted(groups.items(), reverse=True)
        ]
        return result

    @staticmethod
    def group_by_author_then_project(commits: list[CommitInfo]) -> list[CommitGroup]:
        """Group by author, then by project within each author."""
        author_groups: dict[str, dict[str, list[CommitInfo]]] = defaultdict(lambda: defaultdict(list))
        for c in commits:
            author_groups[c.author_name][c.project_name].append(c)

        result: list[CommitGroup] = []
        for author, projects in author_groups.items():
            children = [
                CommitGroup(name=proj, commits=clist)
                for proj, clist in projects.items()
            ]
            children.sort(key=lambda g: (-len(g.commits), g.name))
            all_commits = [c for clist in projects.values() for c in clist]
            result.append(CommitGroup(name=author, commits=all_commits, children=children))

        return CommitProcessor._sort_groups(result)

    @staticmethod
    def group_by_project_then_author(commits: list[CommitInfo]) -> list[CommitGroup]:
        """Group by project, then by author within each project."""
        project_groups: dict[str, dict[str, list[CommitInfo]]] = defaultdict(lambda: defaultdict(list))
        for c in commits:
            project_groups[c.project_name][c.author_name].append(c)

        result: list[CommitGroup] = []
        for project, authors in project_groups.items():
            children = [
                CommitGroup(name=author, commits=clist)
                for author, clist in authors.items()
            ]
            children.sort(key=lambda g: (-len(g.commits), g.name))
            all_commits = [c for clist in authors.values() for c in clist]
            result.append(CommitGroup(name=project, commits=all_commits, children=children))

        return CommitProcessor._sort_groups(result)

    @staticmethod
    def group_commits(
        commits: list[CommitInfo],
        method: GroupingMethod,
    ) -> list[CommitGroup]:
        """Dispatch grouping to the appropriate method."""
        dispatch = {
            GroupingMethod.AUTHOR: CommitProcessor.group_by_author,
            GroupingMethod.PROJECT: CommitProcessor.group_by_project,
            GroupingMethod.DATE: CommitProcessor.group_by_date,
            GroupingMethod.AUTHOR_THEN_PROJECT: CommitProcessor.group_by_author_then_project,
            GroupingMethod.PROJECT_THEN_AUTHOR: CommitProcessor.group_by_project_then_author,
        }
        return dispatch[method](commits)


# ---------------------------------------------------------------------------
# Event processing
# ---------------------------------------------------------------------------

class EventProcessor:
    """Handles grouping activity events."""

    @staticmethod
    def _sort_groups(groups: list[EventGroup]) -> list[EventGroup]:
        """Sort groups: most events first, then alphabetically."""
        groups.sort(key=lambda g: (-len(g.events), g.name))
        return groups

    @staticmethod
    def group_by_author(events: list[ActivityEvent]) -> list[EventGroup]:
        """Group events by author name."""
        groups: dict[str, list[ActivityEvent]] = defaultdict(list)
        for e in events:
            groups[e.author_name].append(e)
        result = [EventGroup(name=name, events=elist) for name, elist in groups.items()]
        return EventProcessor._sort_groups(result)

    @staticmethod
    def group_by_project(events: list[ActivityEvent]) -> list[EventGroup]:
        """Group events by project name."""
        groups: dict[str, list[ActivityEvent]] = defaultdict(list)
        for e in events:
            groups[e.project_name].append(e)
        result = [EventGroup(name=name, events=elist) for name, elist in groups.items()]
        return EventProcessor._sort_groups(result)

    @staticmethod
    def group_by_date(events: list[ActivityEvent]) -> list[EventGroup]:
        """Group events by calendar date (YYYY-MM-DD, local timezone)."""
        groups: dict[str, list[ActivityEvent]] = defaultdict(list)
        for e in events:
            date_key = e.created_at.astimezone().strftime("%Y-%m-%d")
            groups[date_key].append(e)
        result = [
            EventGroup(name=name, events=elist)
            for name, elist in sorted(groups.items(), reverse=True)
        ]
        return result

    @staticmethod
    def group_by_author_then_project(events: list[ActivityEvent]) -> list[EventGroup]:
        """Group by author, then by project within each author."""
        author_groups: dict[str, dict[str, list[ActivityEvent]]] = defaultdict(lambda: defaultdict(list))
        for e in events:
            author_groups[e.author_name][e.project_name].append(e)

        result: list[EventGroup] = []
        for author, projects in author_groups.items():
            children = [
                EventGroup(name=proj, events=elist)
                for proj, elist in projects.items()
            ]
            children.sort(key=lambda g: (-len(g.events), g.name))
            all_events = [e for elist in projects.values() for e in elist]
            result.append(EventGroup(name=author, events=all_events, children=children))

        return EventProcessor._sort_groups(result)

    @staticmethod
    def group_by_project_then_author(events: list[ActivityEvent]) -> list[EventGroup]:
        """Group by project, then by author within each project."""
        project_groups: dict[str, dict[str, list[ActivityEvent]]] = defaultdict(lambda: defaultdict(list))
        for e in events:
            project_groups[e.project_name][e.author_name].append(e)

        result: list[EventGroup] = []
        for project, authors in project_groups.items():
            children = [
                EventGroup(name=author, events=elist)
                for author, elist in authors.items()
            ]
            children.sort(key=lambda g: (-len(g.events), g.name))
            all_events = [e for elist in authors.values() for e in elist]
            result.append(EventGroup(name=project, events=all_events, children=children))

        return EventProcessor._sort_groups(result)

    @staticmethod
    def group_events(events: list[ActivityEvent], method: GroupingMethod) -> list[EventGroup]:
        """Dispatch event grouping to the appropriate method."""
        dispatch = {
            GroupingMethod.AUTHOR: EventProcessor.group_by_author,
            GroupingMethod.PROJECT: EventProcessor.group_by_project,
            GroupingMethod.DATE: EventProcessor.group_by_date,
            GroupingMethod.AUTHOR_THEN_PROJECT: EventProcessor.group_by_author_then_project,
            GroupingMethod.PROJECT_THEN_AUTHOR: EventProcessor.group_by_project_then_author,
        }
        return dispatch[method](events)

    @staticmethod
    def analyze_event_types(events: list[ActivityEvent]) -> dict[str, int]:
        """Count events by action type (pushed, merged, commented, etc.)."""
        counter: Counter[str] = Counter()
        for e in events:
            counter[e.action_name] += 1
        return dict(counter.most_common())
