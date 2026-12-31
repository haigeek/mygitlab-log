"""GitLab API client wrapper.

Wraps python-gitlab to provide project resolution, commit fetching,
and connection validation for an internal GitLab instance.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Optional

import gitlab
from rich.progress import Progress, TaskID

from mygitlab_log.models import ActivityEvent, CommitInfo, GitLabConfig
from mygitlab_log.utils import parse_gitlab_datetime


class GitLabFetcher:
    """Handles all GitLab API interactions."""

    def __init__(self, config: GitLabConfig) -> None:
        self.config = config
        self.gl = gitlab.Gitlab(
            config.url,
            config.private_token,
            ssl_verify=True,
            per_page=100,
        )

    def validate_connection(self) -> Optional[str]:
        """Verify that the GitLab URL and token are valid.

        Returns an error message on failure, or None on success.
        """
        try:
            self.gl.auth()
            return None
        except gitlab.exceptions.GitlabAuthenticationError:
            return "Authentication failed. Check your private_token."
        except gitlab.exceptions.GitlabConnectionError as e:
            return f"Cannot connect to {self.config.url}: {e}"
        except Exception as e:
            return f"Connection error: {e}"

    def _resolve_project(self, path: str) -> Optional[gitlab.v4.objects.Project]:
        """Resolve a project path like 'group/project' to a Project object."""
        try:
            return self.gl.projects.get(path)  # type: ignore[no-any-return]
        except gitlab.exceptions.GitlabGetError as e:
            if e.response_code == 404:
                print(f"  [yellow]Project '{path}' not found. Skipping.[/]")
            elif e.response_code == 403:
                print(f"  [yellow]Access denied to '{path}'. Skipping.[/]")
            else:
                print(f"  [yellow]Error fetching project '{path}': {e}. Skipping.[/]")
            return None
        except Exception as e:
            print(f"  [yellow]Unexpected error for '{path}': {e}. Skipping.[/]")
            return None

    def _resolve_group_projects(self, group_path: str) -> list[gitlab.v4.objects.Project]:
        """Resolve a group path to all its projects (including subgroups)."""
        parts = group_path.split("/")
        current: Optional[gitlab.v4.objects.Group] = None

        # Find top-level group
        try:
            groups = self.gl.groups.list(search=parts[0])
            for g in groups:
                if g.full_path == parts[0]:
                    current = g
                    break
            if current is None:
                print(f"  [yellow]Group '{parts[0]}' not found. Skipping.[/]")
                return []
        except Exception as e:
            print(f"  [yellow]Error finding group '{group_path}': {e}. Skipping.[/]")
            return []

        # Navigate nested subgroups
        for part in parts[1:]:
            try:
                subgroups = current.subgroups.list(all=True)  # type: ignore[no-any-return]
                found = None
                for sg in subgroups:
                    if sg.path == part:
                        found = sg
                        break
                if found is None:
                    print(f"  [yellow]Subgroup '{part}' not found in '{'/'.join(parts[:parts.index(part)])}'. Skipping.[/]")
                    return []
                current = self.gl.groups.get(found.id)  # type: ignore[no-any-return]
            except Exception as e:
                print(f"  [yellow]Error navigating to subgroup '{part}': {e}. Skipping.[/]")
                return []

        # List projects (including subgroups)
        try:
            raw_projects = current.projects.list(
                all=True, include_subgroups=True, as_list=False
            )
            # Fetch full Project objects (list() returns lightweight GroupProject
            # without e.g. the .commits attribute)
            full_projects: list[gitlab.v4.objects.Project] = []
            for p in raw_projects:
                try:
                    full = self.gl.projects.get(p.id)  # type: ignore[no-any-return]
                    full_projects.append(full)
                except Exception:
                    # Skip projects that can't be fetched individually
                    continue
            return full_projects
        except Exception as e:
            print(f"  [yellow]Error listing projects in group '{group_path}': {e}. Skipping.[/]")
            return []

    def resolve_projects(
        self,
        project_paths: list[str],
        group_paths: list[str],
    ) -> list[gitlab.v4.objects.Project]:
        """Resolve all target paths to a flat list of Project objects."""
        projects: list[gitlab.v4.objects.Project] = []

        for path in project_paths:
            proj = self._resolve_project(path)
            if proj is not None:
                projects.append(proj)

        for path in group_paths:
            group_projects = self._resolve_group_projects(path)
            projects.extend(group_projects)

        # Deduplicate by project id
        seen: set[int] = set()
        unique: list[gitlab.v4.objects.Project] = []
        for p in projects:
            if p.id not in seen:
                seen.add(p.id)
                unique.append(p)

        return unique

    def fetch_project_commits(
        self,
        project: gitlab.v4.objects.Project,
        since: datetime,
        until: datetime,
    ) -> list[CommitInfo]:
        """Fetch all commits for *project* in the time range [since, until]."""
        since_iso = since.isoformat()
        until_iso = until.isoformat()

        try:
            raw_commits = project.commits.list(
                since=since_iso,
                until=until_iso,
                all=True,
                per_page=100,
            )
        except gitlab.exceptions.GitlabError as e:
            print(f"  [yellow]Error fetching commits for {project.path_with_namespace}: {e}[/]")
            return []

        results: list[CommitInfo] = []
        for rc in raw_commits:
            committed_at = parse_gitlab_datetime(rc.committed_date)
            results.append(
                CommitInfo(
                    commit_id=rc.id,
                    short_id=rc.short_id,
                    title=rc.title,
                    message=getattr(rc, "message", rc.title),
                    author_name=rc.author_name,
                    author_email=rc.author_email,
                    committed_at=committed_at,
                    project_name=project.path_with_namespace,
                    project_id=project.id,
                    web_url=rc.web_url,
                )
            )

        return results

    def fetch_all_commits(
        self,
        projects: list[gitlab.v4.objects.Project],
        since: datetime,
        until: datetime,
        progress: Optional[Progress] = None,
        task: Optional[TaskID] = None,
    ) -> list[CommitInfo]:
        """Fetch commits across all projects with progress tracking.

        If a *progress* and *task* are provided, update them per project.
        Per-project results are printed via the progress console.
        """
        all_commits: list[CommitInfo] = []
        total = len(projects)

        for idx, proj in enumerate(projects):
            label = proj.path_with_namespace
            if progress and task is not None:
                progress.update(task, description=f"  Fetching {label}...")

            commits = self.fetch_project_commits(proj, since, until)

            if progress and task is not None:
                progress.update(task, advance=1)

            all_commits.extend(commits)

            # Print per-project result
            if progress and progress.console:
                if commits:
                    progress.console.print(
                        f"  [green]✓[/] {label}  [dim]({len(commits)} commit{'s' if len(commits) != 1 else ''})[/]"
                    )
                else:
                    progress.console.print(
                        f"  [dim]— {label}  (no commits in range)[/]"
                    )

            # Be polite to the API
            if idx < total - 1:
                time.sleep(0.3)

        return all_commits

    def fetch_events(
        self,
        since: datetime,
        until: datetime,
        scope: str = "own",
        project_paths: Optional[list[str]] = None,
        progress: Optional[Progress] = None,
        task: Optional[TaskID] = None,
    ) -> list[ActivityEvent]:
        """Fetch activity events.

        Parameters
        ----------
        scope:
            ``"own"`` — only the authenticated user's events (default).
            ``"all"`` — events from all projects the user can see.
        project_paths:
            If given, only events from these projects are returned (filtered client-side).
        """
        since_iso = since.isoformat()
        until_iso = until.isoformat()

        if progress and task is not None:
            desc = "Fetching my activity..." if scope == "own" else "Fetching all activity..."
            progress.update(task, description=desc)

        # Manual pagination — avoid ``all=True`` because some GitLab
        # instances return a ``Link`` header with an internal IP/hostname
        # that python-gitlab then tries to connect to on subsequent pages.
        raw_events: list = []
        page = 1
        max_pages = 20  # safety limit (~2000 events at 100/page)
        while page <= max_pages:
            try:
                batch: list = self.gl.events.list(  # type: ignore[assignment]
                    scope=scope,
                    after=since_iso,
                    before=until_iso,
                    sort="asc",
                    per_page=100,
                    page=page,
                )
            except gitlab.exceptions.GitlabError as e:
                print(f"  [yellow]Error fetching events page {page}: {e}[/]")
                break
            if not batch:
                break
            raw_events.extend(batch)
            page += 1

        if not raw_events:
            if progress and task is not None:
                progress.update(task, advance=1)
            return []

        # Resolve project IDs to full paths
        project_id_map: dict[int, str] = {}
        project_ids = sorted({
            getattr(re, "project_id", 0)
            for re in raw_events
            if getattr(re, "project_id", None) is not None
        })
        for pid in project_ids:
            try:
                proj = self.gl.projects.get(pid)  # type: ignore[no-any-return]
                project_id_map[pid] = proj.path_with_namespace
            except Exception:
                project_id_map[pid] = f"project-{pid}"

        # Build set of allowed project paths if filtering
        allowed: Optional[set[str]] = None
        if project_paths:
            allowed = set(project_paths)

        results: list[ActivityEvent] = []
        for re in raw_events:
            evt_project_id = getattr(re, "project_id", None) or 0
            evt_project_name = project_id_map.get(evt_project_id, f"project-{evt_project_id}")

            # If filtering by project path, skip non-matching
            if allowed is not None and evt_project_name not in allowed:
                continue

            attrs: dict = re.attributes  # type: ignore[assignment]

            push_data = attrs.get("push_data") or {}
            commit_count = push_data.get("commit_count") if isinstance(push_data, dict) else None
            commit_title = push_data.get("commit_title") if isinstance(push_data, dict) else None
            ref = push_data.get("ref") if isinstance(push_data, dict) else None

            created_at = parse_gitlab_datetime(attrs.get("created_at", ""))

            results.append(
                ActivityEvent(
                    event_id=attrs.get("id", 0),
                    action_name=attrs.get("action_name", ""),
                    target_type=attrs.get("target_type", ""),
                    target_title=attrs.get("target_title", ""),
                    author_name=attrs.get("author_name", ""),
                    author_username=attrs.get("author_username", ""),
                    created_at=created_at,
                    project_name=evt_project_name,
                    project_id=evt_project_id,
                    push_commit_count=commit_count,
                    push_commit_title=commit_title,
                    ref=ref,
                )
            )

        if progress and task is not None:
            progress.update(task, advance=1)

        return results
