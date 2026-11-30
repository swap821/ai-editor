"""Resolve only live, consumed capabilities named by a paused turn."""

from aios.application.capabilities.authority import CapabilityAuthority
from aios.core.autonomy import UNGOVERNED_FIXTURE
from tests.test_exact_capabilities import _binding


def test_continuation_revalidates_exact_grants_without_importing_other_turns(tmp_path):
    now = [1000.0]
    authority = CapabilityAuthority(
        db_path=tmp_path / "capabilities.db",
        clock=lambda: now[0],
        ttl_seconds=50,
        emergency_stop=UNGOVERNED_FIXTURE,
    )
    approved = _binding(route="/api/generate/local")
    expired = authority.consume(authority.issue(approved), approved)
    now[0] += 40
    own_grant = authority.consume(authority.issue(approved), approved)
    authority.consume(
        authority.issue(approved), approved
    )  # Unrelated same-session turn.
    pending = authority.inspect(authority.issue(approved))
    revoked = authority.inspect(authority.issue(approved))
    authority.revoke(revoked.capability_id)
    unrelated_session = _binding(route=approved.route, session_id="session:another")
    wrong_session = authority.consume(
        authority.issue(unrelated_session), unrelated_session
    )
    unrelated_route = _binding(route="/api/generate")
    wrong_route = authority.consume(authority.issue(unrelated_route), unrelated_route)
    now[0] += 11

    grants = authority.continuation_grants(
        (
            expired.capability_id,
            pending.capability_id,
            revoked.capability_id,
            wrong_session.capability_id,
            own_grant.capability_id,
            wrong_route.capability_id,
        ),
        session_id=approved.session_id,
        route=approved.route,
    )

    assert [grant.capability_id for grant in grants] == [own_grant.capability_id]
