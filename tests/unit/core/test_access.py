import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.domain.establishment import UserEstablishmentStatus
from app.domain.user import UserActor, UserRole, UserStatus
from app.exceptions.domain_exceptions import (
    AiDisabledError,
    EstablishmentAccessDeniedError,
)
from app.services.access import (
    check_ai_enabled,
    check_establishment_access,
    check_field_work_access,
    check_user_not_blocked,
)


def _make_uow(*, relation_status=None, approved_ids=()):
    uow = AsyncMock()
    relation = None
    if relation_status is not None:
        relation = MagicMock(status=relation_status)
    uow.user_establishment_repo.get_relation = AsyncMock(return_value=relation)
    uow.user_establishment_repo.get_approved_establishment_ids = AsyncMock(
        return_value=set(approved_ids)
    )
    return uow


def _actor(role):
    return UserActor(user_id=uuid.uuid4(), role=role)


class TestCheckFieldWorkAccess:
    @pytest.mark.parametrize(
        "role", [UserRole.FIELD_WORKER, UserRole.ADMIN, UserRole.SUPERADMIN]
    )
    @pytest.mark.parametrize("establishment_id", [None, uuid.uuid4()])
    async def test_other_roles_are_allowed_without_a_relation(
        self, role, establishment_id
    ):
        """Field work is theirs by role, so no relation is required."""
        await check_field_work_access(_make_uow(), _actor(role), establishment_id)

    async def test_analyst_approved_on_the_establishment_is_allowed(self):
        uow = _make_uow(relation_status=UserEstablishmentStatus.APPROVED)
        await check_field_work_access(uow, _actor(UserRole.ANALYST), uuid.uuid4())

    @pytest.mark.parametrize(
        "relation_status",
        [
            None,
            UserEstablishmentStatus.PENDING,
            UserEstablishmentStatus.REJECTED,
            UserEstablishmentStatus.REVOKED,
            UserEstablishmentStatus.WITHDRAWN,
        ],
    )
    async def test_analyst_not_approved_on_the_establishment_is_denied(
        self, relation_status
    ):
        """A pending, rejected or dropped link grants no field work."""
        # Approved elsewhere must not leak into this establishment.
        uow = _make_uow(relation_status=relation_status, approved_ids=[uuid.uuid4()])
        with pytest.raises(EstablishmentAccessDeniedError):
            await check_field_work_access(uow, _actor(UserRole.ANALYST), uuid.uuid4())

    @pytest.mark.parametrize(
        ("approved_ids", "allowed"), [([uuid.uuid4()], True), ([], False)]
    )
    async def test_analyst_without_establishment_needs_any_approved_link(
        self, approved_ids, allowed
    ):
        """Work that names no establishment requires approval somewhere."""
        uow = _make_uow(approved_ids=approved_ids)
        if allowed:
            await check_field_work_access(uow, _actor(UserRole.ANALYST), None)
        else:
            with pytest.raises(EstablishmentAccessDeniedError):
                await check_field_work_access(uow, _actor(UserRole.ANALYST), None)


class TestCheckUserNotBlocked:
    @pytest.mark.parametrize(
        "user_status",
        [None, UserStatus.PENDING_VALIDATION, UserStatus.INACTIVE],
    )
    async def test_users_that_are_not_blocked_are_allowed(self, user_status):
        uow = AsyncMock()
        uow.user_repo.get_status = AsyncMock(return_value=user_status)

        await check_user_not_blocked(uow, uuid.uuid4())


class TestCheckEstablishmentAccess:
    @pytest.mark.parametrize(
        "role", [UserRole.ADMIN, UserRole.SUPERADMIN, UserRole.ANALYST]
    )
    async def test_admins_and_analysts_are_allowed_without_a_relation(self, role):
        await check_establishment_access(_make_uow(), _actor(role), uuid.uuid4())

    async def test_field_worker_approved_on_the_establishment_is_allowed(self):
        uow = _make_uow(relation_status=UserEstablishmentStatus.APPROVED)
        await check_establishment_access(
            uow, _actor(UserRole.FIELD_WORKER), uuid.uuid4()
        )

    @pytest.mark.parametrize(
        "relation_status",
        [None, UserEstablishmentStatus.PENDING, UserEstablishmentStatus.REVOKED],
    )
    async def test_field_worker_without_approved_access_is_denied(
        self, relation_status
    ):
        uow = _make_uow(relation_status=relation_status)
        with pytest.raises(EstablishmentAccessDeniedError):
            await check_establishment_access(
                uow, _actor(UserRole.FIELD_WORKER), uuid.uuid4()
            )


class TestCheckAiEnabled:
    async def test_ai_on_for_platform_and_establishment_is_allowed(
        self, stub_ai_switches
    ):
        uow = AsyncMock()
        stub_ai_switches(uow)
        await check_ai_enabled(uow, uuid.uuid4())

    @pytest.mark.parametrize(
        ("platform", "establishment", "scope"),
        [
            (False, True, "global"),
            # The platform switch wins, so the client is told to ask a superadmin.
            (False, False, "global"),
            (True, False, "establishment"),
        ],
    )
    async def test_ai_off_at_either_level_is_denied_with_its_scope(
        self, stub_ai_switches, platform, establishment, scope
    ):
        uow = AsyncMock()
        stub_ai_switches(uow, platform=platform, establishment=establishment)
        with pytest.raises(AiDisabledError) as exc_info:
            await check_ai_enabled(uow, uuid.uuid4())
        assert exc_info.value.extensions["scope"] == scope
