"""Git-snapshot rollback engine (Blueprint Section 04 stage 11 / Q7).

Before a risky action, the engine captures a snapshot of the sandbox working
tree; if the action breaks something, the tree is restored to that snapshot and
the caller re-runs its baseline checks. The rollback is only "complete" once the
tree matches the snapshot.

**Isolation guarantee:** the engine snapshots a dedicated git *work-tree* at the
scope root (the ``training_ground`` playground by default) — never the project's
own repository. It refuses to run against the project root, so an agent rollback
can never reset your real source tree. Commits are authored with an explicit
in-repo identity, so no global git config is required.

**Out-of-tree git database:** by default the git *database* lives under the
gitignored :data:`aios.config.ROLLBACK_DIR` (inside ``data/``), not inside the
sandbox — so no rollback ``.git`` database lands in the main-repo-tracked
``training_ground/`` (only a tiny ``gitdir:`` pointer file does, which is itself
gitignored). Snapshots are therefore local scratch state, like the rest of
``data/``. An explicitly injected ``repo_dir`` (used by tests) keeps its database
in-tree, since a temp directory is already isolated.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from filelock import FileLock, Timeout
from git import Actor, GitCommandError, Repo  # GitPython

from aios import config

#: Identity stamped on snapshot commits (avoids needing global git config).
_AUTHOR = Actor("GAGOS Rollback", "rollback@aios.local")

#: SQLite's transient side files, never snapshotted (2026-12-01). A live database
#: in WAL mode creates and removes ``<db>-wal``/``-shm`` as connections come and
#: go, so ``git add -A`` could list one and find it gone a moment later: "unable
#: to index file 'test.db-wal'". The snapshot then failed closed and an APPROVED
#: write was refused (CI, two concurrent approval replays). They are not
#: content, and restoring a stale one beside its database corrupts it, so they
#: are excluded through the repository's own ``info/exclude`` (in the git
#: database, never the work-tree). A rollback's ``git clean`` leaves them too.
_TRANSIENT_SIDECARS = ("*-wal", "*-shm", "*-journal")

#: Bounded retries of ``git add -A`` when another writer races the scan: a file
#: vanishes between listing and reading it, or (2026-12-01, CI on master
#: c0761c63, two concurrent approval replays) changes while git hashes it,
#: "fatal: confused by unstable object source data". Both are a moment in a
#: shared sandbox, not a broken tree; any other git failure still fails closed.
_ADD_ATTEMPTS = 3
_RACE_SIGNATURES = (
    "No such file or directory",
    "unable to index file",
    "unstable object source data",
)
#: Pause before a retry, growing per attempt, so a writer mid-file can finish.
_RETRY_PAUSE_S = 0.05


class RollbackError(RuntimeError):
    """Raised when a snapshot or restore cannot be completed."""


@dataclass(frozen=True)
class Snapshot:
    """A captured point-in-time state of the sandbox tree."""

    sha: str
    message: str


@dataclass(frozen=True)
class RollbackResult:
    """Outcome of a restore operation."""

    restored: bool
    head_sha: str
    reason: str


class RollbackEngine:
    """Snapshot/restore over an isolated git repo in the sandbox scope root."""

    def __init__(
        self,
        repo_dir: Optional[Path] = None,
        *,
        git_dir: Optional[Path] = None,
        lock_path: Optional[Path] = None,
    ) -> None:
        roots = config.SCOPE_ROOTS
        target = (
            Path(repo_dir).resolve()
            if repo_dir
            else (roots[0] if roots else Path.cwd())
        )

        # Hard refuse to ever operate on the project's own repository.
        if target == config.PROJECT_ROOT or config.PROJECT_ROOT == target:
            raise RollbackError(
                "Refusing to manage rollbacks on the project root; "
                "the rollback engine only operates inside a sandbox scope root."
            )

        self.repo_dir = target
        #: Where the git DATABASE lives. For the default sandbox we keep it OUT of
        #: the tracked work-tree, under the gitignored ``ROLLBACK_DIR`` — leaving
        #: only a small ``gitdir:`` pointer file in ``training_ground/``. When a
        #: ``repo_dir`` is injected (tests), the database stays inside it (a temp
        #: dir is already isolated) unless an explicit ``git_dir`` overrides.
        #:
        #: ``git_dir``/``lock_path`` are trusted, code-supplied override points —
        #: no caller anywhere in this codebase passes them from request/user input
        #: (verified: only ``repo_dir`` is ever injected, and only by tests). The
        #: containment invariant that actually matters — never operate on the
        #: project's own repository — is enforced on ``repo_dir`` above, before
        #: this point. ``os.path.realpath`` here resolves symlinks and normalises
        #: ``..`` so the paths we hand to ``FileLock``/``git`` are canonical.
        import os

        if git_dir is not None:
            self._git_dir = Path(os.path.realpath(str(git_dir)))
        elif repo_dir is None:
            self._git_dir = Path(os.path.realpath(str(config.ROLLBACK_DIR)))
        else:
            self._git_dir = Path(os.path.realpath(str(self.repo_dir / ".git")))

        if lock_path is not None:
            resolved_lock = Path(os.path.realpath(str(lock_path)))
        elif repo_dir is None:
            resolved_lock = Path(
                os.path.realpath(
                    str(Path(config.ROLLBACK_DIR).parent / "rollback.lock")
                )
            )
        else:
            resolved_lock = Path(
                os.path.realpath(
                    str(self.repo_dir.parent / f".{self.repo_dir.name}.rollback.lock")
                )
            )

        resolved_lock.parent.mkdir(parents=True, exist_ok=True)
        self._repo_lock = FileLock(str(resolved_lock), timeout=30)
        try:
            with self._repo_lock:
                self.repo = self._ensure_repo()
        except Timeout as exc:
            raise RollbackError(
                "Rollback repository is busy; initialization refused"
            ) from exc

    def _ensure_repo(self) -> Repo:
        """Open the sandbox repo, initialising it with a baseline commit if new.

        The git *work-tree* is always the sandbox scope root, but the git
        *database* may live elsewhere (:attr:`_git_dir`) so it stays out of the
        tracked tree. When the database is external the repo is created with a
        ``separate_git_dir``, leaving only a ``.git`` pointer file in the work-tree;
        re-opening via the work-tree transparently follows that pointer.
        """
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        # ``.git`` in the work-tree is a directory (in-tree DB) or a ``gitdir:``
        # pointer file (external DB); either way its presence means "already init".
        pointer = self.repo_dir / ".git"
        external = self._git_dir != pointer
        if pointer.exists():
            repo = Repo(self.repo_dir)
            self._exclude_transient_sidecars(repo)
            return repo

        if external:
            self._git_dir.parent.mkdir(parents=True, exist_ok=True)
            # GitPython 3.1.58 (the fix for GHSA-9rj7-rf2p-w77r and four sibling
            # advisories) added ``--separate-git-dir`` to its blocked-option list,
            # because a caller that derives the value from untrusted input lets an
            # attacker choose where the git database is written.
            #
            # That is not this call site, and the distinction is the whole reason
            # this is safe rather than a re-opening of the CVE the bump closes.
            # ``_git_dir`` has exactly three sources, all code-supplied: the
            # ``config.ROLLBACK_DIR`` constant, a path derived from the already
            # scope-validated ``repo_dir``, or the explicit ``git_dir`` argument.
            # The only caller in the codebase that passes ``git_dir``
            # (``runtime/snapshots.py``) builds it from its own ``runtime_root``
            # and then *refuses* unless the workspace's ``.git`` pointer already
            # resolves to that same path. No request or user input reaches here.
            repo = Repo.init(
                self.repo_dir,
                separate_git_dir=str(self._git_dir),
                allow_unsafe_options=True,
            )
        else:
            repo = Repo.init(self.repo_dir)
        self._exclude_transient_sidecars(repo)
        # Keep the work-tree byte-for-byte unchanged while establishing the
        # rollback baseline.  A marker file would change the enrolled-project
        # baseline before PromotionAuthority can apply the staged diff.
        with repo.git.custom_environment(
            GIT_AUTHOR_NAME=_AUTHOR.name,
            GIT_AUTHOR_EMAIL=_AUTHOR.email,
            GIT_COMMITTER_NAME=_AUTHOR.name,
            GIT_COMMITTER_EMAIL=_AUTHOR.email,
        ):
            repo.git.commit(
                "--allow-empty",
                "-m",
                "baseline: rollback engine initialised",
            )
        return repo

    @staticmethod
    def _exclude_transient_sidecars(repo: Repo) -> None:
        """Keep SQLite's side files out of every snapshot (see _TRANSIENT_SIDECARS).

        Written to ``<git-dir>/info/exclude``, never to the work-tree, and
        idempotent. Any side file an earlier snapshot already tracks is
        untracked, so a rollback can never restore a stale one.
        """
        exclude = Path(repo.git_dir) / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        present = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        missing = [p for p in _TRANSIENT_SIDECARS if p not in present.splitlines()]
        if missing:
            lead = "" if not present or present.endswith("\n") else "\n"
            exclude.write_text(
                present + lead + "\n".join(missing) + "\n", encoding="utf-8"
            )
        tracked = repo.git.ls_files("--", *_TRANSIENT_SIDECARS).splitlines()
        if tracked:
            repo.git.rm("--cached", "--quiet", "--", *tracked)

    def _stage_everything(self) -> None:
        """``git add -A``, retried when another writer races the scan (see _ADD_ATTEMPTS)."""
        for attempt in range(_ADD_ATTEMPTS):
            try:
                self.repo.git.add(A=True)
                return
            except GitCommandError as exc:
                raced = any(sig in str(exc) for sig in _RACE_SIGNATURES)
                if not raced or attempt == _ADD_ATTEMPTS - 1:
                    raise
                time.sleep(_RETRY_PAUSE_S * (attempt + 1))

    def create_snapshot(self, message: str = "pre-action snapshot") -> Snapshot:
        """Stage everything and commit a snapshot. Returns the snapshot.

        If the tree is already clean, the current HEAD is returned as the
        snapshot (no empty commit is created).
        """
        try:
            with self._repo_lock:
                self._stage_everything()
                if not self.repo.is_dirty(untracked_files=True):
                    head = self.repo.head.commit
                    return Snapshot(sha=head.hexsha, message=f"(clean) {message}")
                commit = self.repo.index.commit(
                    f"[SNAPSHOT] {message}", author=_AUTHOR, committer=_AUTHOR
                )
                return Snapshot(sha=commit.hexsha, message=message)
        except Exception as exc:  # noqa: BLE001
            raise RollbackError(f"Snapshot failed: {exc}") from exc

    def rollback(self, sha: Optional[str] = None) -> RollbackResult:
        """Restore the tree to *sha* (or the previous snapshot if omitted).

        Performs a hard reset plus a clean of untracked files, so the working
        tree exactly matches the target snapshot.
        """
        try:
            with self._repo_lock:
                if sha is None:
                    commits = list(self.repo.iter_commits(max_count=2))
                    if len(commits) < 2:
                        return RollbackResult(
                            restored=False,
                            head_sha=self.repo.head.commit.hexsha,
                            reason="No previous snapshot to roll back to.",
                        )
                    sha = commits[1].hexsha

                self.repo.git.reset("--hard", sha)
                self.repo.git.clean("-fd")
                head = self.repo.head.commit.hexsha
                return RollbackResult(
                    restored=(head == sha),
                    head_sha=head,
                    reason=f"Workspace restored to {sha[:10]}.",
                )
        except Exception as exc:  # noqa: BLE001
            raise RollbackError(f"Rollback failed: {exc}") from exc

    def list_snapshots(self, limit: int = 10) -> list[Snapshot]:
        """Return the most recent snapshot commits, newest first."""
        try:
            with self._repo_lock:
                out: list[Snapshot] = []
                for commit in self.repo.iter_commits(max_count=limit):
                    out.append(
                        Snapshot(sha=commit.hexsha, message=str(commit.message).strip())
                    )
                return out
        except Exception as exc:  # noqa: BLE001
            raise RollbackError(f"Snapshot listing failed: {exc}") from exc
