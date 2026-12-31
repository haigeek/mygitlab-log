"""Markdown report generation for mygitlab-log."""

from __future__ import annotations

from pathlib import Path

from mygitlab_log.models import (
    ActivityEvent,
    CommitGroup,
    CommitInfo,
    DataSource,
    EventGroup,
    GroupingMethod,
    Report,
    ReportMetadata,
)
from mygitlab_log.utils import format_datetime, build_output_path


class ReportGenerator:
    """Generates structured Markdown reports from commit data."""

    def generate_header(self, metadata: ReportMetadata) -> str:
        """Generate the report header and metadata section."""
        period_start = format_datetime(metadata.period_start, "%Y-%m-%d")
        period_end = format_datetime(metadata.period_end, "%Y-%m-%d")
        generated = format_datetime(metadata.generated_at)

        lines = [
            "# Work Summary Report",
            "",
            f"**Period**: {period_start} ~ {period_end}",
            f"**Generated**: {generated}",
            f"**Source**: [{metadata.gitlab_url}]({metadata.gitlab_url})",
        ]
        if metadata.project_list:
            targets = ", ".join(metadata.project_list)
            lines.append(f"**Targets**: {targets}")

        lines += ["", "---", ""]
        return "\n".join(lines)

    def generate_overview_table(self, metadata: ReportMetadata) -> str:
        """Generate the overview statistics table."""
        label = "Events" if metadata.data_source == DataSource.ACTIVITY else "Commits"
        lines = [
            "## Overview",
            "",
            "| Metric | Value |",
            "|--------|-------|",
            f"| Data Source | {metadata.data_source.display_name()} |",
            f"| Total {label} | {metadata.total_commits} |",
            f"| Unique Authors | {metadata.unique_authors} |",
            f"| Projects | {metadata.project_count} |",
            f"| Grouping | {metadata.grouping_method.display_name()} |",
            "",
        ]
        return "\n".join(lines)

    def render_commit_entry(self, commit: CommitInfo, indent: int = 0) -> str:
        """Render a single commit as a Markdown list item."""
        prefix = "  " * indent
        date = commit.committed_at.astimezone().strftime("%Y-%m-%d")
        short_link = f"[`{commit.short_id}`]({commit.web_url})"
        return f'{prefix}- {short_link} {commit.title} ({commit.author_name} · {date})'

    def render_group(
        self,
        group: CommitGroup,
        level: int = 3,
    ) -> list[str]:
        """Recursively render a CommitGroup to Markdown lines."""
        lines: list[str] = []
        heading = "#" * level
        commit_count = len(group.commits)
        lines.append(f"{heading} {group.name} ({commit_count} commits)")
        lines.append("")

        if group.children:
            for child in group.children:
                child_lines = self.render_group(child, level + 1)
                lines.extend(child_lines)
        else:
            for commit in group.commits:
                lines.append(self.render_commit_entry(commit))
            lines.append("")

        return lines

    def generate_groups(self, groups: list[CommitGroup]) -> str:
        """Generate the grouped commits section of the report."""
        if not groups:
            return "*No commits found.*\n"

        lines = ["## Grouped Commits", ""]
        for group in groups:
            group_lines = self.render_group(group, level=3)
            lines.extend(group_lines)

        return "\n".join(lines)

    def generate_project_breakdown(
        self,
        items: list,
        data_source: DataSource,
    ) -> str:
        """Generate a per-project statistics table."""
        from collections import Counter

        counter: Counter[str] = Counter()
        for item in items:
            name = getattr(item, "project_name", "") or "unknown"
            counter[name] += 1

        if not counter:
            return ""

        label = "Events" if data_source == DataSource.ACTIVITY else "Commits"
        total = sum(counter.values())
        rows = counter.most_common()

        lines = [
            "### Per-Project Breakdown",
            "",
            "| Project | Count | Percentage |",
            "|---------|-------|------------|",
        ]
        for proj, count in rows:
            pct = count / total * 100 if total > 0 else 0
            bar = "█" * max(1, round(pct / 5))
            lines.append(f"| {proj} | {count} | {pct:.0f}% {bar} |")

        lines.append("")
        return "\n".join(lines)

    def generate_commit_type_breakdown(self, type_counts: dict[str, int]) -> str:
        """Generate a commit type breakdown box."""
        if not type_counts:
            return ""

        total = sum(type_counts.values())
        lines = [
            "### Commit Type Breakdown",
            "",
            "| Type | Count | Percentage |",
            "|------|-------|------------|",
        ]
        for t, count in type_counts.items():
            pct = count / total * 100 if total > 0 else 0
            bar = "█" * max(1, round(pct / 5))
            lines.append(f"| {t} | {count} | {pct:.0f}% {bar} |")

        lines.append("")
        return "\n".join(lines)

    def generate_footer(self) -> str:
        """Generate the report footer."""
        return (
            "---\n"
            "\n"
            "*Report generated by [mygitlab-log](https://github.com/haigeek/mygitlab-log)*\n"
        )

    # ------------------------------------------------------------------
    # Event rendering
    # ------------------------------------------------------------------

    @staticmethod
    def _short_ref(ref: Optional[str]) -> str:
        """Extract a human-readable name from a Git ref string.

        ``refs/heads/feature-x`` → ``feature-x``
        ``refs/tags/v1.0``      → ``v1.0``
        ``refs/merge-requests/123/head`` → ``MR !123``
        """
        if not ref:
            return "unknown"
        parts = ref.split("/")
        if len(parts) >= 3 and parts[0] == "refs":
            if parts[1] == "heads":
                return "/".join(parts[2:])
            if parts[1] == "tags":
                return "/".join(parts[2:])
            if parts[1] == "merge-requests" and len(parts) >= 3:
                return f"MR !{parts[2]}"
        return ref

    def render_event_entry(self, event: ActivityEvent, indent: int = 0) -> str:
        """Render a single activity event as a Markdown list item."""
        prefix = "  " * indent
        date = event.created_at.astimezone().strftime("%Y-%m-%d")
        action = event.action_name

        # Target: for push events use the branch from ref; otherwise use target_title
        if event.push_commit_count is not None:
            # Push event — show branch from ref
            target = self._short_ref(event.ref)
        else:
            target = (event.target_title or event.ref or "").strip()

        # Detail: commit count and first commit title for pushes
        detail = ""
        if event.push_commit_count:
            detail = f" ({event.push_commit_count} commit{'s' if event.push_commit_count != 1 else ''})"
            if event.push_commit_title:
                detail += f" — _{event.push_commit_title}_"

        return f'{prefix}- {action} {target}{detail} ({event.author_name} · {date})'

    def render_event_group(self, group: EventGroup, level: int = 3) -> list[str]:
        """Recursively render an EventGroup to Markdown lines."""
        lines: list[str] = []
        heading = "#" * level
        count = len(group.events)
        lines.append(f"{heading} {group.name} ({count} event{'s' if count != 1 else ''})")
        lines.append("")

        if group.children:
            for child in group.children:
                child_lines = self.render_event_group(child, level + 1)
                lines.extend(child_lines)
        else:
            for event in group.events:
                lines.append(self.render_event_entry(event))
            lines.append("")

        return lines

    def generate_event_groups(self, groups: list[EventGroup]) -> str:
        """Generate the grouped events section of the report."""
        if not groups:
            return "*No events found.*\n"

        lines = ["## Activity Events", ""]
        for group in groups:
            group_lines = self.render_event_group(group, level=3)
            lines.extend(group_lines)

        return "\n".join(lines)

    def generate_event_type_breakdown(self, type_counts: dict[str, int]) -> str:
        """Generate an event type breakdown table."""
        if not type_counts:
            return ""

        total = sum(type_counts.values())
        lines = [
            "### Activity Breakdown",
            "",
            "| Action | Count | Percentage |",
            "|--------|-------|------------|",
        ]
        for t, count in type_counts.items():
            pct = count / total * 100 if total > 0 else 0
            bar = "█" * max(1, round(pct / 5))
            lines.append(f"| {t} | {count} | {pct:.0f}% {bar} |")

        lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _collect_leaf_events(groups: list[EventGroup]) -> list[ActivityEvent]:
        """Collect events from leaf groups only to avoid double-counting."""
        events: list[ActivityEvent] = []
        stack = list(groups)
        while stack:
            g = stack.pop()
            if g.children:
                stack.extend(g.children)
            else:
                events.extend(g.events)
        return events

    @staticmethod
    def _collect_leaf_commits(groups: list[CommitGroup]) -> list[CommitInfo]:
        """Collect commits from leaf groups only to avoid double-counting
        in nested group structures."""
        commits: list[CommitInfo] = []
        stack = list(groups)
        while stack:
            g = stack.pop()
            if g.children:
                # Only traverse children, skip parent's aggregated commits
                stack.extend(g.children)
            else:
                commits.extend(g.commits)
        return commits

    def generate(self, report: Report) -> str:
        """Generate a complete Markdown report as a single string."""
        parts = [
            self.generate_header(report.metadata),
            self.generate_overview_table(report.metadata),
        ]

        if report.metadata.data_source == DataSource.COMMITS and report.groups:
            from mygitlab_log.commit_processor import CommitProcessor

            all_commits = self._collect_leaf_commits(report.groups)

            # Project breakdown
            proj_breakdown = self.generate_project_breakdown(all_commits, DataSource.COMMITS)
            if proj_breakdown:
                parts.append(proj_breakdown)

            type_counts = CommitProcessor.analyze_commit_types(all_commits)
            if type_counts:
                parts.append(self.generate_commit_type_breakdown(type_counts))
            parts.append(self.generate_groups(report.groups))

        elif report.metadata.data_source == DataSource.ACTIVITY and report.event_groups:
            from mygitlab_log.commit_processor import EventProcessor

            all_events = self._collect_leaf_events(report.event_groups)

            # Project breakdown
            proj_breakdown = self.generate_project_breakdown(all_events, DataSource.ACTIVITY)
            if proj_breakdown:
                parts.append(proj_breakdown)

            type_counts = EventProcessor.analyze_event_types(all_events)
            if type_counts:
                parts.append(self.generate_event_type_breakdown(type_counts))
            parts.append(self.generate_event_groups(report.event_groups))

        parts.append(self.generate_footer())
        return "\n".join(parts)

    @staticmethod
    def write_report(content: str, output_path: Path) -> Path:
        """Write the Markdown report to a file. Returns the path."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding="utf-8")
        return output_path


def build_report_metadata(
    items: list,
    since,
    until,
    grouping_method: GroupingMethod,
    gitlab_url: str,
    project_list: list[str],
    data_source: DataSource = DataSource.COMMITS,
) -> ReportMetadata:
    """Build ReportMetadata from fetched items (commits or events)."""
    from mygitlab_log.utils import get_utc_now

    if data_source == DataSource.COMMITS:
        authors = {c.author_name for c in items}  # type: ignore[union-attr]
        projects = {c.project_name for c in items}
    else:
        authors = {e.author_name for e in items}  # type: ignore[union-attr]
        projects = {e.project_name for e in items}

    return ReportMetadata(
        generated_at=get_utc_now(),
        period_start=since,
        period_end=until,
        total_commits=len(items),
        unique_authors=len(authors),
        project_count=len(projects),
        grouping_method=grouping_method,
        gitlab_url=gitlab_url,
        project_list=sorted(project_list) if project_list else sorted(projects),
        data_source=data_source,
    )
