"""Per-task scope: one forge turn confined to one directory.

The declared scope roots (``AIOS_SCOPE_ROOTS``: ``training_ground``, ``lab``,
``work``) are where the system may act at all, for every turn alike. A turn
about one project could still create files in, or run commands against,
another. ``aios/security/scope_lock.py`` has had narrow-only per-task binding
since 2026-10-18 (§VIII, "B"): a bound root is honoured only inside a declared
root, so a binding can narrow containment and never widen it. Nothing in
production used it. This wires it into ``/api/generate``.

Where a turn's scope comes from, in order:

1. the request's ``scopeRoot``, which the client declares;
2. ``AIOS_TASK_SCOPE``, set in the backend's launch environment;
3. neither: the turn is not bound, exactly as before.

Never from the model: a scope the model could pick would be a sandbox it
chose for itself. A declared scope that cannot be honoured (no such
directory, or not inside a declared root) is refused, never run unbound.

What a binding changes: every containment check on the turn's path
(``gateway.classify``, the file tools, the executor's working directory and
its writable mounts) reads the bound roots. So do the keys that approvals,
earned autonomy and reflexes are filed under (``autonomy.workspace_id``,
``reflex_contract.scope_identity``). Something earned in one scope does not
apply in another, which is the point of per-workspace earning. Reads are not
narrowed: the file tools read anywhere in the project, as before.

How it is bound: the scope is a context variable. The turn coordinator
advances the forge's synchronous stream with ``iterate_in_threadpool``, each
step on a thread-pool thread with a fresh copy of the request's context. A
binding opened in one step and closed in another would be lost in between and
could not be reset. So the turn is prepared inside the binding
(:func:`bound_preparer`), and its stream opens and closes the binding around
each step, inside that step (:func:`bound_stream_factory`,
:func:`scoped_steps`).
"""

from __future__ import annotations

import inspect
import os
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, Optional, TypeVar

from aios import config
from aios.security import scope_lock
from aios.security.scope_lock import ScopeContext

_T = TypeVar("_T")


class TaskScopeError(ValueError):
    """A declared task scope that cannot be honoured."""


def resolve_task_scope(requested: Optional[str]) -> Optional[ScopeContext]:
    """The scope this turn is confined to, or ``None`` for no binding.

    A turn may be bound to a declared scope root or a directory directly
    inside one: one project, such as ``work/ai-editor``. A relative name is
    taken from the project root. Raises :class:`TaskScopeError` for a scope
    that is declared but cannot be honoured.

    The client's string is never handed to the filesystem. The server lists
    what may be bound (:func:`bindable_directories`) and the string is only
    compared with those names; the path that is resolved and bound is the
    server's own.
    """
    raw = (requested or "").strip() or str(config.TASK_SCOPE or "").strip()
    if not raw:
        return None
    wanted = _name(os.path.join(str(config.PROJECT_ROOT), raw))
    for candidate in bindable_directories():
        if _name(str(candidate)) != wanted:
            continue
        # A link inside a root may point anywhere, so the frozen authority
        # judges the RESOLVED path. Its own rule decides, so this check and
        # every later containment decision cannot disagree: it keeps a bound
        # root only inside a declared root (or an admitted staged workspace).
        scope = ScopeContext.of([candidate.resolve()])
        if not scope_lock.get_scope_roots(scope):
            raise TaskScopeError(
                f"task scope {raw!r} resolves outside the declared scope roots"
            )
        return scope
    raise TaskScopeError(
        f"task scope {raw!r} is not a declared scope root or a directory "
        "directly inside one"
    )


def _name(path: str) -> str:
    """A path as text, for comparison only: normalised, case-folded where the
    filesystem folds case."""
    return os.path.normcase(os.path.normpath(path))


def bindable_directories() -> list[Path]:
    """What a turn may be bound to: each declared scope root, and each
    directory directly inside one. Listed by the server, from its own roots."""
    found: list[Path] = []
    for root in scope_lock.get_scope_roots():
        root = Path(root)
        found.append(root)
        if root.is_dir():
            found.extend(sorted(child for child in root.iterdir() if child.is_dir()))
    return found


def scoped_steps(events: Iterable[_T], scope: ScopeContext) -> Iterator[_T]:
    """Advance *events* with *scope* bound for each step, and only then.

    The binding opens and closes inside each step, so it holds whichever
    thread runs the step, and a consumer's own work between steps is never
    bound. When the stream ends early, the inner stream is closed inside the
    binding too, so its cleanup sees the scope it ran in.
    """
    iterator: Optional[Iterator[_T]] = None
    try:
        while True:
            with scope_lock.scope_context(scope.roots):
                if iterator is None:
                    iterator = iter(events)
                try:
                    item = next(iterator)
                except StopIteration:
                    return
            yield item
    finally:
        close = getattr(iterator, "close", None)
        if callable(close):
            with scope_lock.scope_context(scope.roots):
                close()


def bound_preparer(
    preparer: Callable[..., None], scope: ScopeContext
) -> Callable[..., None]:
    """*preparer*, run inside the binding (the reflex match reads the scope)."""

    def prepare(*args: Any, **kwargs: Any) -> None:
        with scope_lock.scope_context(scope.roots):
            preparer(*args, **kwargs)

    return prepare


def bound_stream_factory(
    factory: Callable[..., Iterable[_T]], scope: ScopeContext
) -> Callable[..., Iterator[_T]]:
    """*factory*'s stream, bound step by step.

    Only a synchronous stream can be bound this way. Anything else is refused
    rather than returned unbound: a turn that silently ran wider than its
    declared scope is the failure this module exists to prevent.
    """

    def stream(*args: Any, **kwargs: Any) -> Iterator[_T]:
        with scope_lock.scope_context(scope.roots):
            events = factory(*args, **kwargs)
        if (
            hasattr(events, "__aiter__")
            or inspect.isawaitable(events)
            or not (hasattr(events, "__iter__"))
        ):
            raise TypeError("a task scope can bind only a synchronous turn stream")
        return scoped_steps(events, scope)

    return stream


def task_scope_guidance() -> Optional[str]:
    """What the model is told when its turn is bound, or ``None`` when not.

    The tool descriptions name only ``training_ground/``, and a bound turn runs
    its commands from the parent of its root (``scope_lock.command_cwd``), so
    without this a model would name files from the wrong place and every
    command would fail its scope check. The file tools take a name from the
    project root, not from there. Until 2026-12-27 the model was told one name for
    both, and the file tools refused it: only tests had been run in a bound turn.
    """
    bound = scope_lock.current_scope()
    if bound is None:
        return None
    roots = scope_lock.get_scope_roots()
    if not roots:
        return None
    cwd = scope_lock.command_cwd()
    files = [_from(config.PROJECT_ROOT, root) for root in roots]
    return (
        "TASK SCOPE: this turn may create files, edit files and run commands "
        f"only inside {', '.join(files)}. Name a file for the file tools from the "
        f"project root, for example `{files[0]}/path/to/file.py`. Commands run from "
        f"{cwd.as_posix()}: in a command name it from there, for example "
        f"`pytest {_from(cwd, roots[0])}/tests/`. Anything outside is refused."
    )


def _from(start: Path, path: Path | str) -> str:
    """*path* as it is named from *start*; whole when it is not inside it."""
    try:
        return Path(path).relative_to(start).as_posix()
    except ValueError:
        return Path(path).as_posix()


__all__ = [
    "TaskScopeError",
    "bound_preparer",
    "bound_stream_factory",
    "resolve_task_scope",
    "scoped_steps",
    "task_scope_guidance",
]
