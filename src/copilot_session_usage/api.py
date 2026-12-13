"""Public Python API for copilot-session-usage.

All functions accept an optional ``agent`` parameter for provider routing.
Supported values are ``"all"`` (default — combines VS Code and Copilot
CLI/Copilot App sessions without duplicates), ``"vscode"`` (VS Code debug
logs only), and ``"cli"`` (Copilot CLI / Copilot App local sessions only).
When ``workspace_roots`` is passed without an explicit ``agent``, routing
narrows to ``"vscode"`` automatically so single-root overrides stay
unambiguous.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

from copilot_session_usage._internal import copilot_cli, core, vscode

PricingRefreshResult = core.PricingRefreshResult

_AGENTS = ("vscode", "cli", "all")


def _check_agent(agent: str, *, allow_all: bool = True) -> None:
    """Validate an ``agent`` value, raising ``ValueError`` for unknown providers."""
    allowed = _AGENTS if allow_all else ("vscode", "cli")
    if agent not in allowed:
        msg = f"unknown agent {agent!r}; expected one of {allowed!r}"
        raise ValueError(msg)


def _resolve_agent(agent: str | None, *, has_roots: bool = False) -> str:
    """Resolve an optional ``agent`` argument to a concrete provider choice.

    Defaults to ``"all"`` when no root override is supplied, and narrows to
    ``"vscode"`` when ``workspace_roots`` is passed without an explicit
    ``agent``. Explicit ``agent="all"`` is preserved so invalid combinations
    still raise ``ValueError``.
    """
    if agent is None:
        return "vscode" if has_roots else "all"
    _check_agent(agent)
    return agent


def _default_roots(agent: str) -> list[Path]:
    """Return default discovery roots for a single provider (``vscode`` or ``cli``)."""
    if agent == "cli":
        return copilot_cli.default_session_state_roots()
    return vscode.default_workspace_storage_roots()


def _resolve_auto_refresh(agent: str, auto_refresh: bool | None) -> bool:  # noqa: ARG001
    """Resolve the effective ``auto_refresh`` value.

    Analysis is offline by default for every provider: pricing comes from the
    bundled table (plus any runtime cache already on disk). Only an explicit
    ``auto_refresh=True`` attempts the daily network refresh.
    """
    return bool(auto_refresh)


def _list_recent(
    agent: str,
    roots: list[Path] | None,
    limit: int,
    since_ms: int | None,
    workspace_filter: str | None,
    require_logs: bool = False,
    active_since_ms: int | None = None,
) -> list[dict]:
    """Dispatch ``list_recent_sessions`` to one or both providers and merge results."""
    if agent == "all":
        if roots is not None:
            msg = (
                "workspace_roots override is not supported with agent='all'; "
                "call list_sessions separately per provider, or omit workspace_roots."
            )
            raise ValueError(msg)
        vscode_sessions = vscode.list_recent_sessions(
            vscode.default_workspace_storage_roots(),
            limit=limit,
            since_ms=since_ms,
            workspace_filter=workspace_filter,
            require_logs=require_logs,
            active_since_ms=active_since_ms,
        )
        for s in vscode_sessions:
            s.setdefault("provider", "vscode")
        cli_sessions = copilot_cli.list_recent_sessions(
            copilot_cli.default_session_state_roots(),
            limit=limit,
            since_ms=since_ms,
            workspace_filter=workspace_filter,
            require_logs=require_logs,
            active_since_ms=active_since_ms,
        )
        merged = core.merge_provider_sessions([vscode_sessions, cli_sessions])
        return merged[:limit]

    resolved_roots = roots if roots is not None else _default_roots(agent)
    if agent == "cli":
        sessions = copilot_cli.list_recent_sessions(
            resolved_roots,
            limit=limit,
            since_ms=since_ms,
            workspace_filter=workspace_filter,
            require_logs=require_logs,
            active_since_ms=active_since_ms,
        )
        for s in sessions:
            s.setdefault("provider", "cli")
        return sessions

    sessions = vscode.list_recent_sessions(
        resolved_roots,
        limit=limit,
        since_ms=since_ms,
        workspace_filter=workspace_filter,
        require_logs=require_logs,
        active_since_ms=active_since_ms,
    )
    for s in sessions:
        s.setdefault("provider", "vscode")
    return sessions


def analyze_session(
    path: Path,
    detail: str = "compact",
    agent: str | None = None,
    *,
    auto_refresh: bool | None = None,
    since: str | None = None,
    until: str | None = None,
) -> dict:
    """Analyze one session by its session path.

    Args:
        path: Path to the session's log directory (VS Code debug-log
            directory, or a Copilot CLI/App session directory or exported
            ``events.jsonl``).
        detail: ``minimal``, ``compact`` (default), or ``full``.
        agent: Provider to use: ``all`` (default when None, auto-detects
            ``cli`` vs ``vscode`` from ``path``), ``vscode``, or ``cli``.
        auto_refresh: Attempt the daily runtime pricing refresh before loading
            pricing. Off by default: analysis never touches the network.
        since: Only count calls at or after this instant (ISO 8601, DD/MM/YYYY or e.g. ``1month``).
        until: Only count calls at or before this instant (ISO 8601, DD/MM/YYYY or e.g. ``1month``).

    Returns:
        Session analysis dict shaped to the requested detail level.

    Raises:
        ValueError: If ``agent`` is unrecognized or a date bound is invalid.
    """
    resolved_agent = _resolve_agent(agent)
    target = Path(path)
    resolved = core.detect_path_provider(target) if resolved_agent == "all" else resolved_agent
    pricing = core.load_pricing(auto_refresh=_resolve_auto_refresh(resolved, auto_refresh))
    since_ms = core.parse_date_bound(since) if since else None
    until_ms = core.parse_date_bound(until) if until else None
    if resolved == "cli":
        result = copilot_cli.analyze_cli_session(
            target, pricing, since_ms=since_ms, until_ms=until_ms
        )
    else:
        result = core.analyze_session(target, pricing, since_ms=since_ms, until_ms=until_ms)
    return core.shape_session(result, detail)


def list_calls(
    path: Path | None = None,
    agent: str | None = None,
    *,
    workspace_roots: list[Path] | None = None,
    since: str | None = None,
    until: str | None = None,
    name_pattern: str | None = None,
    workspace_filter: str | None = None,
    limit: int = 10_000,
    auto_refresh: bool | None = None,
) -> list[dict]:
    """Return every priced LLM call as a flat list of dicts (the ``calls`` command).

    Each dict has ``session_id``, ``provider``, ``ts``/``ts_ms``, ``model``,
    ``input_tokens`` (includes cache), ``cached_tokens``, ``cache_write_tokens``,
    ``uncached_input_tokens``, ``output_tokens``, ``llm_calls``, ``nano_aiu``,
    ``estimated_usd``, ``cost_source`` (``billed``/``estimated``), ``agent``,
    ``agent_id``, ``initiator``, ``kind`` (``request``/``compaction``) and
    ``skill``. Every aggregate this tool reports is a sum of these records.

    Args:
        path: One session path to export; when omitted, sessions are discovered.
        agent: ``all`` (default), ``vscode``, or ``cli``. Auto-detects the
            provider from ``path`` when ``agent="all"``; narrows to
            ``"vscode"`` when ``workspace_roots`` is passed without ``agent``.
        workspace_roots: Override discovery roots (not with ``agent="all"``).
        since: Only calls at or after this instant (ISO 8601, DD/MM/YYYY or e.g. ``1month``).
        until: Only calls at or before this instant (ISO 8601, DD/MM/YYYY or e.g. ``1month``).
        name_pattern: Only sessions whose title or ID matches this regex.
        workspace_filter: Only sessions from this workspace folder.
        limit: Maximum sessions to read when discovering.
        auto_refresh: Opt in to the daily pricing refresh.

    Returns:
        Calls sorted by ``(ts_ms, session_id)``.
    """
    resolved_agent = _resolve_agent(agent, has_roots=workspace_roots is not None)
    pricing = core.load_pricing(auto_refresh=_resolve_auto_refresh(resolved_agent, auto_refresh))
    since_ms = core.parse_date_bound(since) if since else None
    until_ms = core.parse_date_bound(until) if until else None

    if path is not None:
        target = Path(path)
        path_agent = (
            core.detect_path_provider(target) if resolved_agent == "all" else resolved_agent
        )
        sessions = [
            {
                "debug_log_dir": str(target),
                "provider": path_agent,
                "session_id": target.name,
            }
        ]
    else:
        needs_full_scan = since_ms is not None or until_ms is not None or bool(name_pattern)
        sessions = _list_recent(
            resolved_agent,
            workspace_roots,
            sys.maxsize if needs_full_scan else limit,
            None,
            workspace_filter,
            require_logs=True,
            active_since_ms=since_ms,
        )
        if until_ms is not None:
            sessions = [s for s in sessions if int(s.get("created_ms") or 0) <= until_ms]
        if name_pattern:
            sessions = core.filter_sessions_by_name(sessions, name_pattern)

    return core.collect_many_calls(
        sessions, pricing, since_ms, until_ms, limit=None if path is not None else limit
    )


def iter_calls(*args: object, **kwargs: object) -> Iterator[dict]:
    """Iterate over :func:`list_calls` results (same arguments)."""
    yield from list_calls(*args, **kwargs)  # type: ignore[arg-type]


def list_sessions(
    workspace_roots: list[Path] | None = None,
    limit: int = 20,
    since: str | None = None,
    until: str | None = None,
    name_pattern: str | None = None,
    workspace_filter: str | None = None,
    agent: str | None = None,
) -> list[dict]:
    """List recent sessions (metadata only, no event-log reads).

    Args:
        workspace_roots: Override discovery roots (workspaceStorage
            directories for ``vscode``, session-state directories for
            ``cli``). Auto-detected if None. Not supported with
            ``agent="all"`` — omit it or call per provider instead.
        limit: Maximum sessions to return.
        since: Sessions with a call at or after this instant (ISO 8601, DD/MM/YYYY, ``1month``).
        until: Sessions with a call at or before this instant (ISO 8601, DD/MM/YYYY, ``1month``).
        name_pattern: Only sessions whose title or ID matches this regex.
        workspace_filter: Only sessions from this workspace folder.
        agent: Provider to use: ``all`` (default when ``workspace_roots`` is
            None), ``vscode``, or ``cli``.

    Returns:
        List of session metadata dicts, most-recent first.
    """
    resolved_agent = _resolve_agent(agent, has_roots=workspace_roots is not None)
    since_ms = core.parse_date_bound(since) if since else None
    until_ms = core.parse_date_bound(until) if until else None
    windowed = since_ms is not None or until_ms is not None
    sessions = _list_recent(
        resolved_agent,
        workspace_roots,
        sys.maxsize if (windowed or name_pattern) else limit,
        None,
        workspace_filter,
        active_since_ms=since_ms,
    )
    if until_ms is not None:
        sessions = [s for s in sessions if int(s.get("created_ms") or 0) <= until_ms]
    if name_pattern:
        sessions = core.filter_sessions_by_name(sessions, name_pattern)
    if windowed:
        matched: list[dict] = []
        for session in sessions:
            if len(matched) >= limit:
                break
            if core.session_has_calls_in_window(session, since_ms, until_ms):
                matched.append(session)
        sessions = matched
    return sessions[:limit]


def find_sessions_by_title(
    title: str,
    workspace_roots: list[Path] | None = None,
    agent: str | None = None,
) -> list[dict]:
    """Fuzzy-match sessions by title substring.

    Args:
        title: Substring to search for (case-insensitive).
        workspace_roots: Override discovery roots. Not supported with
            ``agent="all"``.
        agent: Provider to use: ``all`` (default when ``workspace_roots`` is
            None), ``vscode``, or ``cli``.

    Returns:
        Matching session metadata dicts, most-recent first.
    """
    resolved_agent = _resolve_agent(agent, has_roots=workspace_roots is not None)
    if resolved_agent == "all":
        if workspace_roots is not None:
            msg = "workspace_roots override is not supported with agent='all'."
            raise ValueError(msg)
        vscode_matches = vscode.find_sessions_by_title(
            title, vscode.default_workspace_storage_roots()
        )
        for s in vscode_matches:
            s.setdefault("provider", "vscode")
        cli_matches = copilot_cli.find_sessions_by_title(
            title, copilot_cli.default_session_state_roots()
        )
        return core.merge_provider_sessions([vscode_matches, cli_matches])

    roots = workspace_roots if workspace_roots is not None else _default_roots(resolved_agent)
    if resolved_agent == "cli":
        matches = copilot_cli.find_sessions_by_title(title, roots)
        for s in matches:
            s.setdefault("provider", "cli")
        return matches
    matches = vscode.find_sessions_by_title(title, roots)
    for s in matches:
        s.setdefault("provider", "vscode")
    return matches


def find_session_by_id(
    session_id: str,
    workspace_roots: list[Path] | None = None,
    agent: str | None = None,
    *,
    auto_refresh: bool | None = None,
) -> dict | None:
    """Analyze a session by its exact UUID.

    Args:
        session_id: The session UUID.
        workspace_roots: Override discovery roots. Not supported with
            ``agent="all"``.
        agent: Provider to use: ``all`` (default when ``workspace_roots`` is
            None; searches ``vscode`` first, then ``cli``), ``vscode``, or
            ``cli``.
        auto_refresh: Attempt the daily runtime pricing refresh before loading
            pricing. Off by default: analysis never touches the network.

    Returns:
        Session analysis dict, or None if not found.
    """
    resolved_agent = _resolve_agent(agent, has_roots=workspace_roots is not None)
    pricing = core.load_pricing(auto_refresh=_resolve_auto_refresh(resolved_agent, auto_refresh))

    if resolved_agent == "all":
        if workspace_roots is not None:
            msg = "workspace_roots override is not supported with agent='all'."
            raise ValueError(msg)
        vscode_roots = vscode.default_workspace_storage_roots()
        session_dir = vscode.find_session_dir_by_id(session_id, vscode_roots)
        if session_dir is not None:
            result = core.analyze_session(session_dir, pricing)
            meta = vscode.find_session_metadata_by_id(session_id, vscode_roots)
            result["title"] = meta.get("title") if meta else result.get("title")
            return result
        cli_dir = copilot_cli.find_session_dir_by_id(
            session_id, copilot_cli.default_session_state_roots()
        )
        if cli_dir is None:
            return None
        return copilot_cli.analyze_cli_session(cli_dir, pricing)

    roots = workspace_roots if workspace_roots is not None else _default_roots(resolved_agent)
    if resolved_agent == "cli":
        session_dir = copilot_cli.find_session_dir_by_id(session_id, roots)
        if session_dir is None:
            return None
        return copilot_cli.analyze_cli_session(session_dir, pricing)

    session_dir = vscode.find_session_dir_by_id(session_id, roots)
    if session_dir is None:
        return None
    result = core.analyze_session(session_dir, pricing)
    meta = vscode.find_session_metadata_by_id(session_id, roots)
    result["title"] = meta.get("title") if meta else result.get("title")
    return result


def analyze_latest(
    workspace_roots: list[Path] | None = None,
    detail: str = "compact",
    workspace_filter: str | None = None,
    agent: str | None = None,
    *,
    auto_refresh: bool | None = None,
) -> dict:
    """Analyze the most recently modified session.

    Args:
        workspace_roots: Override discovery roots. Not supported with
            ``agent="all"``.
        detail: ``minimal``, ``compact`` (default), or ``full``.
        workspace_filter: Only sessions from this workspace folder.
        agent: Provider to use: ``all`` (default when ``workspace_roots`` is
            None; picks whichever provider's latest session is most recent),
            ``vscode``, or ``cli``.
        auto_refresh: Attempt the daily runtime pricing refresh before loading
            pricing. Off by default: analysis never touches the network.

    Returns:
        Session analysis dict shaped to the requested detail level.

    Raises:
        ValueError: If no sessions are found, or an unsupported combination
            of ``agent``/``workspace_roots`` is requested.
    """
    resolved_agent = _resolve_agent(agent, has_roots=workspace_roots is not None)
    pricing = core.load_pricing(auto_refresh=_resolve_auto_refresh(resolved_agent, auto_refresh))

    if resolved_agent == "all":
        if workspace_roots is not None:
            msg = "workspace_roots override is not supported with agent='all'."
            raise ValueError(msg)
        vscode_roots = vscode.default_workspace_storage_roots()
        cli_roots = copilot_cli.default_session_state_roots()
        vscode_dir = vscode.find_latest_session_dir(vscode_roots, workspace_filter=workspace_filter)
        cli_dir = copilot_cli.find_latest_session_dir(cli_roots, workspace_filter=workspace_filter)
        vscode_mtime = vscode_dir.stat().st_mtime if vscode_dir else -1.0
        cli_mtime = (cli_dir / copilot_cli.EVENTS_FILENAME).stat().st_mtime if cli_dir else -1.0
        if vscode_dir is None and cli_dir is None:
            raise ValueError("No session logs found for either provider.")
        if cli_mtime > vscode_mtime:
            result = copilot_cli.analyze_cli_session(cli_dir, pricing)  # type: ignore[arg-type]
        else:
            result = core.analyze_session(vscode_dir, pricing)  # type: ignore[arg-type]
            meta = vscode.find_session_metadata_by_id(vscode_dir.name, vscode_roots)  # type: ignore[union-attr]
            result["title"] = meta.get("title") if meta else result.get("title")
        return core.shape_session(result, detail)

    roots = workspace_roots if workspace_roots is not None else _default_roots(resolved_agent)
    if resolved_agent == "cli":
        session_dir = copilot_cli.find_latest_session_dir(roots, workspace_filter=workspace_filter)
        if session_dir is None:
            raise ValueError("No Copilot CLI/App sessions found in session-state root(s).")
        result = copilot_cli.analyze_cli_session(session_dir, pricing)
        return core.shape_session(result, detail)

    session_dir = vscode.find_latest_session_dir(roots, workspace_filter=workspace_filter)
    if session_dir is None:
        raise ValueError("No session debug logs found in workspace storage.")
    result = core.analyze_session(session_dir, pricing)
    session_id = session_dir.name
    meta = vscode.find_session_metadata_by_id(session_id, roots)
    result["title"] = meta.get("title") if meta else result.get("title")
    return core.shape_session(result, detail)


def batch_analyze(
    n: int | None = None,
    workspace_roots: list[Path] | None = None,
    detail: str = "compact",
    since: str | None = None,
    workspace_filter: str | None = None,
    agent: str | None = None,
    *,
    auto_refresh: bool | None = None,
    until: str | None = None,
) -> dict:
    """Analyze the N most recent sessions (or every matching session when ``n`` is None).

    Args:
        n: Maximum number of sessions to analyze, or ``None`` for all matching.
        workspace_roots: Override discovery roots. Not supported with
            ``agent="all"``.
        detail: ``minimal``, ``compact`` (default), or ``full``.
        since: Only calls at or after (ISO 8601, DD/MM/YYYY, ``1month``). Sessions
            with no call in the window are omitted.
        workspace_filter: Only sessions from this workspace folder.
        agent: Provider to use: ``all`` (default when ``workspace_roots`` is
            None), ``vscode``, or ``cli``.
        auto_refresh: Attempt the daily runtime pricing refresh before loading
            pricing. Off by default: analysis never touches the network.
        until: Only count calls at or before this instant (ISO 8601, DD/MM/YYYY or e.g. ``1month``).

    Returns:
        Dict with ``schema_version``, ``summary`` (aggregate) and ``sessions``
        (per-session list).
    """
    if n is not None and n < 1:
        msg = "n must be >= 1"
        raise ValueError(msg)
    resolved_agent = _resolve_agent(agent, has_roots=workspace_roots is not None)
    since_ms = core.parse_date_bound(since) if since else None
    until_ms = core.parse_date_bound(until) if until else None
    discover_limit = (
        sys.maxsize if (n is None or since_ms is not None or until_ms is not None) else n
    )
    sessions = _list_recent(
        resolved_agent,
        workspace_roots,
        discover_limit,
        None,
        workspace_filter,
        require_logs=True,
        active_since_ms=since_ms,
    )
    if until_ms is not None:
        sessions = [s for s in sessions if (s.get("created_ms") or 0) <= until_ms]
    pricing = core.load_pricing(auto_refresh=_resolve_auto_refresh(resolved_agent, auto_refresh))
    results = core.analyze_many_sessions(sessions, pricing, since_ms, until_ms, limit=n)
    return core.shape_batch(results, detail)


def aggregate_sessions(results: list[dict]) -> dict:
    """Aggregate multiple session analyses into a single flat summary.

    Args:
        results: Full session analysis dicts (e.g. from ``analyze_session``).
            Providers may be mixed here since aggregation is purely numeric
            and the caller has already made an explicit choice to combine
            them (e.g. via ``agent="all"``).

    Returns:
        Dict with ``session_count``; token fields (``input_tokens`` includes
        cache reads and writes, ``cached_tokens``, ``cache_write_tokens``,
        ``uncached_input_tokens``, ``output_tokens``); ``llm_calls``;
        ``estimated_usd`` and ``cost_source``; a weighted ``cache_ratio``;
        ``compaction``; ``reconciliation``; and ``model_split`` whose USD
        always sums to ``estimated_usd``.
    """
    return core.aggregate_sessions(results)


def load_pricing(ref_dir: Path | None = None, *, auto_refresh: bool = False) -> dict:
    """Load pricing data.

    Args:
        ref_dir: Directory containing pricing YAML files. If None, uses
            the newest valid user snapshot or the bundled data directory
            shipped with the package.
        auto_refresh: Attempt the daily runtime pricing refresh when ``ref_dir``
            is None. Set to false for offline or tightly controlled callers.

    Returns:
        Pricing dict with model rates.
    """
    return core.load_pricing(ref_dir, auto_refresh=auto_refresh)


def refresh_pricing(force: bool = False) -> PricingRefreshResult:
    """Refresh the user pricing snapshot from GitHub.

    Args:
        force: Bypass the normal rolling 24-hour refresh limit.

    Returns:
        A typed result describing whether pricing was updated, unchanged,
        skipped, or unavailable.
    """
    return core.refresh_pricing(force=force)


def pricing_status() -> dict:
    """Return the runtime pricing cache location and refresh metadata."""
    return core.pricing_status()
