import asyncio
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, MagicMock

import pytest

from app.config.settings import settings
from app.domain.ai import AiFeature, AiUsageContext
from app.domain.food_catalog import EntryMeasure, MeasurementUnit
from app.domain.food_intake import FoodIntakeOriginType
from app.domain.unit_conversion import ConversionFactors
from app.domain.user import UserActor, UserRole
from app.exceptions.domain_exceptions import (
    EstablishmentAccessDeniedError,
    EstablishmentNotFoundError,
    FoodNotFoundError,
    ImageContentMismatchError,
    ImageTooLargeError,
    LlmClientError,
    LlmQuotaExhaustedError,
    LlmUnavailableError,
    ObjectStorageError,
    ReceiptPhotoStorageError,
    UnconvertibleQuantityError,
    UnsupportedImageTypeError,
)
from app.schemas.food_intakes.food_intake_schema import (
    FoodIntakeRequest,
    FoodLineRequest,
)
from app.services.food_intakes.receipt_intake_service import ReceiptIntakeService
from tests.unit.food.helpers import factors_for_every_food

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def _intake_request(**overrides) -> FoodIntakeRequest:
    fields = {
        "id": None,
        "establishment_id": uuid.uuid4(),
        "occurred_at": datetime.now(timezone.utc),
        "origin_type": FoodIntakeOriginType.OTHER,
        "is_recurring": False,
        "items": [FoodLineRequest(food_id=uuid.uuid4(), quantity=Decimal("1"))],
        **overrides,
    }
    return FoodIntakeRequest(**fields)


def _kilogram_foods(food_ids) -> list[SimpleNamespace]:
    """Catalog foods stocked in kilograms, one for every id asked."""
    return [
        SimpleNamespace(id=food_id, base_unit=MeasurementUnit.KILOGRAMOS)
        for food_id in food_ids
    ]


@pytest.fixture
def admin_actor() -> UserActor:
    return UserActor(user_id=uuid.uuid4(), role=UserRole.ADMIN)


@pytest.fixture
def field_worker_actor() -> UserActor:
    return UserActor(user_id=uuid.uuid4(), role=UserRole.FIELD_WORKER)


@pytest.fixture
def uow(stub_establishment_lookup, stub_ai_switches):
    """A mocked UoW whose establishment exists, with AI on, and whose relations
    are approved unless a test overrides them."""
    _uow = AsyncMock()
    stub_establishment_lookup(_uow, establishment=object())
    stub_ai_switches(_uow)
    _uow.user_establishment_repo.get_relation = AsyncMock(return_value=None)
    _uow.food_repo.find_best_match = AsyncMock(return_value=None)
    _uow.food_repo.get_by_ids = AsyncMock(side_effect=_kilogram_foods)
    _uow.food_equivalence_repo.get_factors_by_food_ids = factors_for_every_food(
        ConversionFactors()
    )
    return _uow


@pytest.fixture
def storage():
    """A mocked IObjectStorage."""
    return AsyncMock()


@pytest.fixture
def food_intake_service():
    """A mocked FoodIntakeService, exercised only by confirm_from_photo."""
    return AsyncMock()


@pytest.fixture
def llm_client():
    """A mocked ILlmClient defaulting to an empty extraction result."""
    client = AsyncMock()
    client.complete = AsyncMock(return_value={"lines": []})
    return client


@pytest.mark.parametrize(
    "result",
    [
        {},
        {"lines": None},
        {"lines": [None]},
        {"lines": ["item"]},
        {"lines": [{"description": 5}]},
    ],
)
async def test_invalid_extraction_safely_falls_back_without_catalog_access(
    result,
    uow,
    storage,
    food_intake_service,
    llm_client,
    admin_actor,
):
    llm_client.complete.return_value = result
    service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
    response = await service.propose_from_photo(
        establishment_id=uuid.uuid4(),
        content_type="image/png",
        image=PNG_BYTES,
        actor=admin_actor,
    )
    assert response.lines == []
    assert response.message
    uow.food_repo.find_best_match.assert_not_awaited()
    uow.commit.assert_not_awaited()
    storage.save.assert_not_awaited()


async def test_extra_ai_fields_do_not_discard_receipt_lines(
    uow,
    storage,
    food_intake_service,
    llm_client,
    admin_actor,
):
    llm_client.complete.return_value = {
        "confidence": 0.9,
        "lines": [
            {
                "description": "Arroz",
                "raw_quantity": "1,5",
                "raw_unit_text": "kg",
                "confidence": 0.8,
            }
        ],
    }
    service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
    response = await service.propose_from_photo(
        establishment_id=uuid.uuid4(),
        content_type="image/png",
        image=PNG_BYTES,
        actor=admin_actor,
    )
    assert response.message is None
    assert len(response.lines) == 1
    assert response.lines[0].description == "Arroz"
    assert response.lines[0].raw_quantity == Decimal("1.5")
    assert "confidence" not in response.model_dump()
    assert "confidence" not in response.lines[0].model_dump()


@pytest.mark.parametrize(
    "quantity,expected",
    [
        ("1,5", Decimal("1.5")),
        ("1.000,5", Decimal("1000.5")),
        ("1.000.000", Decimal("1000000")),
        ("1.2345", Decimal("1.235")),
        ("9999999.999", Decimal("9999999.999")),
        ("invalid", None),
        (float("nan"), None),
        (float("inf"), None),
        (7791234567890, None),
    ],
)
async def test_printed_quantity_parsing_preserves_proposal_lines(
    quantity,
    expected,
    uow,
    storage,
    food_intake_service,
    llm_client,
    admin_actor,
):
    llm_client.complete.return_value = {
        "lines": [{"description": "Arroz", "raw_quantity": quantity}],
    }
    service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
    response = await service.propose_from_photo(
        establishment_id=uuid.uuid4(),
        content_type="image/png",
        image=PNG_BYTES,
        actor=admin_actor,
    )
    assert len(response.lines) == 1
    assert response.lines[0].raw_quantity == expected
    schema = llm_client.complete.call_args.kwargs["response_schema"]
    assert schema["$defs"]["ExtractedReceiptLine"]["properties"]["raw_quantity"][
        "anyOf"
    ] == [
        {"type": "number"},
        {"type": "null"},
    ]


@pytest.mark.parametrize(
    "failure",
    [LlmQuotaExhaustedError(12), LlmUnavailableError("unavailable")],
)
async def test_provider_failures_preserve_manual_fallback(
    failure,
    uow,
    storage,
    food_intake_service,
    llm_client,
    admin_actor,
):
    llm_client.complete.side_effect = failure
    service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
    response = await service.propose_from_photo(
        establishment_id=uuid.uuid4(),
        content_type="image/png",
        image=PNG_BYTES,
        actor=admin_actor,
    )
    assert response.lines == []
    assert response.message == service._MANUAL_FALLBACK_MESSAGE
    uow.commit.assert_not_awaited()
    uow.food_repo.find_best_match.assert_not_awaited()
    storage.save.assert_not_awaited()


async def test_proposal_deadline_cancels_work_and_rolls_back(
    monkeypatch,
    uow,
    storage,
    food_intake_service,
    llm_client,
    admin_actor,
):
    monkeypatch.setattr(settings, "receipt_generation_timeout_seconds", 0.02)
    cancelled = asyncio.Event()

    async def blocked(**kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    llm_client.complete.side_effect = blocked
    service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
    response = await asyncio.wait_for(
        service.propose_from_photo(
            establishment_id=uuid.uuid4(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        ),
        1,
    )
    assert response.lines == []
    assert response.message == service._MANUAL_FALLBACK_MESSAGE
    assert cancelled.is_set()
    uow.rollback.assert_awaited_once()
    uow.commit.assert_not_awaited()


@pytest.mark.parametrize("failure", [asyncio.CancelledError, TimeoutError])
async def test_proposal_preserves_cancellation_and_unrelated_timeout(
    failure,
    uow,
    storage,
    food_intake_service,
    llm_client,
    admin_actor,
):
    llm_client.complete.side_effect = failure
    service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
    with pytest.raises(failure):
        await service.propose_from_photo(
            establishment_id=uuid.uuid4(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )


class TestImageValidation:
    async def test_unsupported_type_is_rejected_before_any_db_access(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        with pytest.raises(UnsupportedImageTypeError):
            await service.propose_from_photo(
                establishment_id=uuid.uuid4(),
                content_type="application/pdf",
                image=PNG_BYTES,
                actor=admin_actor,
            )

        uow.establishment_repo.get_by_id_or_raise.assert_not_called()

    async def test_missing_content_type_is_rejected(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        with pytest.raises(UnsupportedImageTypeError):
            await service.propose_from_photo(
                establishment_id=uuid.uuid4(),
                content_type=None,
                image=PNG_BYTES,
                actor=admin_actor,
            )

    async def test_oversized_image_is_rejected(
        self, uow, storage, food_intake_service, llm_client, admin_actor, monkeypatch
    ):
        monkeypatch.setattr(settings, "receipt_image_max_bytes", 8)

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        with pytest.raises(ImageTooLargeError):
            await service.propose_from_photo(
                establishment_id=uuid.uuid4(),
                content_type="image/png",
                image=PNG_BYTES,
                actor=admin_actor,
            )

    async def test_content_not_matching_declared_type_is_rejected(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        """An allow-listed content type whose bytes don't back it up -- e.g. a
        mislabeled upload or a spoofed header -- is rejected before any DB
        access, same as an unsupported type."""
        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        with pytest.raises(ImageContentMismatchError):
            await service.propose_from_photo(
                establishment_id=uuid.uuid4(),
                content_type="image/png",
                image=b"not actually a png",
                actor=admin_actor,
            )

        uow.establishment_repo.get_by_id_or_raise.assert_not_called()


class TestEstablishmentChecks:
    async def test_unknown_establishment_raises(
        self, stub_establishment_lookup, admin_actor
    ):
        _uow = AsyncMock()
        stub_establishment_lookup(_uow, establishment=None)

        service = ReceiptIntakeService(_uow, AsyncMock(), AsyncMock(), AsyncMock())
        with pytest.raises(EstablishmentNotFoundError):
            await service.propose_from_photo(
                establishment_id=uuid.uuid4(),
                content_type="image/png",
                image=PNG_BYTES,
                actor=admin_actor,
            )

    async def test_field_worker_without_approved_access_raises(
        self, uow, storage, food_intake_service, llm_client, field_worker_actor
    ):
        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        with pytest.raises(EstablishmentAccessDeniedError):
            await service.propose_from_photo(
                establishment_id=uuid.uuid4(),
                content_type="image/png",
                image=PNG_BYTES,
                actor=field_worker_actor,
            )

    async def test_ai_turned_off_falls_back_to_manual_without_calling_the_llm(
        self,
        uow,
        storage,
        food_intake_service,
        llm_client,
        admin_actor,
        stub_ai_switches,
    ):
        stub_ai_switches(uow, establishment=False)
        establishment_id = uuid.uuid4()

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        result = await service.propose_from_photo(
            establishment_id=establishment_id,
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        assert (result.establishment_id, result.lines) == (establishment_id, [])
        assert result.message
        llm_client.complete.assert_not_awaited()


class TestExtraction:
    """propose_from_photo's LLM-backed extraction step."""

    async def test_extracted_lines_are_returned_needing_review(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        llm_client.complete = AsyncMock(
            return_value={
                "lines": [{"description": "Arroz 1kg"}, {"description": "Leche 1L"}]
            }
        )
        establishment_id = uuid.uuid4()

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        proposal = await service.propose_from_photo(
            establishment_id=establishment_id,
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        assert proposal.establishment_id == establishment_id
        assert [line.description for line in proposal.lines] == [
            "Arroz 1kg",
            "Leche 1L",
        ]
        assert all(line.food is None for line in proposal.lines)
        assert proposal.message is None
        storage.save.assert_not_called()  # nothing is stored until confirmation
        assert llm_client.complete.await_args.kwargs["usage_context"] == (
            AiUsageContext(AiFeature.RECEIPT, establishment_id)
        )

    async def test_extracted_quantity_and_unit_text_are_returned_when_present(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        llm_client.complete = AsyncMock(
            return_value={
                "lines": [
                    {
                        "description": "Arroz 1kg",
                        "raw_quantity": 1,
                        "raw_unit_text": "kg",
                    },
                    {
                        "description": "Yerba",
                        "raw_quantity": None,
                        "raw_unit_text": None,
                    },
                ]
            }
        )

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        proposal = await service.propose_from_photo(
            establishment_id=uuid.uuid4(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        rice, yerba = proposal.lines
        assert rice.raw_quantity == Decimal("1")
        assert rice.raw_unit_text == "kg"
        assert yerba.raw_quantity is None
        assert yerba.raw_unit_text is None

    async def test_unusable_quantity_is_dropped_without_losing_the_other_lines(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        llm_client.complete = AsyncMock(
            return_value={
                "lines": [
                    # a barcode read as the quantity does not fit a proposed line
                    {
                        "description": "Fideos",
                        "raw_quantity": 7791234567890,
                        "raw_unit_text": "un",
                    },
                    {
                        "description": "Arroz 1kg",
                        "raw_quantity": "1,5",
                        "raw_unit_text": "kg",
                    },
                ]
            }
        )

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        proposal = await service.propose_from_photo(
            establishment_id=uuid.uuid4(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        noodles, rice = proposal.lines
        assert noodles.raw_quantity is None
        assert rice.raw_quantity == Decimal("1.5")

    async def test_confident_catalog_match_populates_food(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        matched_food = SimpleNamespace(
            id=uuid.uuid4(), name="Arroz", base_unit=MeasurementUnit.KILOGRAMOS
        )
        uow.food_repo.find_best_match = AsyncMock(return_value=matched_food)
        llm_client.complete = AsyncMock(
            return_value={
                "lines": [
                    {
                        "description": "Arroz 1kg",
                        "raw_quantity": None,
                        "raw_unit_text": None,
                    }
                ]
            }
        )

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        proposal = await service.propose_from_photo(
            establishment_id=uuid.uuid4(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        (line,) = proposal.lines
        assert line.food is not None
        assert line.food.id == matched_food.id
        assert line.food.name == "Arroz"
        uow.food_repo.find_best_match.assert_awaited_once_with(
            "Arroz 1kg",
            settings.receipt_food_match_min_word_similarity,
            settings.receipt_food_match_min_similarity,
        )

    @pytest.mark.parametrize(
        ("base_unit", "factors", "raw_quantity", "raw_unit_text", "quantity", "unit"),
        [
            # printed in the food's own base unit
            (
                MeasurementUnit.KILOGRAMOS,
                ConversionFactors(),
                1,
                "kg",
                Decimal("1"),
                "kilogramos",
            ),
            # printed in another unit of the same dimension
            (
                MeasurementUnit.KILOGRAMOS,
                ConversionFactors(),
                500,
                "g",
                Decimal("0.5"),
                "kilogramos",
            ),
            # a different dimension, through the food's stored unit weight
            (
                MeasurementUnit.UNIDADES,
                ConversionFactors(unit_weight_g=Decimal("50")),
                600,
                "g",
                Decimal("12"),
                "unidades",
            ),
            # a different dimension, with no factor stored for the food
            (MeasurementUnit.UNIDADES, ConversionFactors(), 1, "kg", None, None),
        ],
    )
    async def test_matched_line_is_prefilled_in_base_unit_when_convertible(
        self,
        uow,
        storage,
        food_intake_service,
        llm_client,
        admin_actor,
        base_unit,
        factors,
        raw_quantity,
        raw_unit_text,
        quantity,
        unit,
    ):
        uow.food_repo.find_best_match = AsyncMock(
            return_value=SimpleNamespace(
                id=uuid.uuid4(), name="Arroz", base_unit=base_unit
            )
        )
        uow.food_equivalence_repo.get_factors_by_food_ids = factors_for_every_food(
            factors
        )
        llm_client.complete = AsyncMock(
            return_value={
                "lines": [
                    {
                        "description": "Arroz",
                        "raw_quantity": raw_quantity,
                        "raw_unit_text": raw_unit_text,
                    }
                ]
            }
        )

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        proposal = await service.propose_from_photo(
            establishment_id=uuid.uuid4(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        (line,) = proposal.lines
        assert line.quantity == quantity
        assert line.unit == unit
        # the printed values are passed through whether or not they were used
        assert line.raw_quantity == Decimal(raw_quantity)
        assert line.raw_unit_text == raw_unit_text

    async def test_unmatched_line_has_no_quantity_or_unit(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        llm_client.complete = AsyncMock(
            return_value={
                "lines": [
                    {
                        "description": "Cosa rara 1kg",
                        "raw_quantity": 1,
                        "raw_unit_text": "kg",
                    }
                ]
            }
        )

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        proposal = await service.propose_from_photo(
            establishment_id=uuid.uuid4(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        (line,) = proposal.lines
        assert line.food is None
        assert line.quantity is None
        assert line.unit is None

    async def test_no_lines_detected_returns_manual_fallback_message(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        proposal = await service.propose_from_photo(
            establishment_id=uuid.uuid4(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        assert proposal.lines == []
        assert proposal.message

    async def test_llm_failure_falls_back_to_manual_message(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        llm_client.complete = AsyncMock(side_effect=LlmClientError("gemini is down"))

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        proposal = await service.propose_from_photo(
            establishment_id=uuid.uuid4(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        assert proposal.lines == []
        assert proposal.message


class TestConfirmFromPhoto:
    """Every check that would make registration fail must run before the
    photo is uploaded, so a rejected confirm never leaves an orphan in R2."""

    async def test_photo_is_saved_and_registered_with_ai_turned_off(
        self,
        uow,
        storage,
        food_intake_service,
        llm_client,
        admin_actor,
        stub_ai_switches,
    ):
        """Confirming a photo intake needs no AI, so it works with AI off."""
        stub_ai_switches(uow, platform=False, establishment=False)
        uow.food_intake_repo.get_by_id = AsyncMock(return_value=None)
        registered = object()
        food_intake_service.register = AsyncMock(return_value=(registered, True))

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        result = await service.confirm_from_photo(
            data=_intake_request(),
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        assert result == (registered, True)
        storage.save.assert_awaited_once()

    async def test_happy_path_saves_photo_then_registers(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        uow.food_intake_repo.get_by_id = AsyncMock(return_value=None)
        registered = object()
        food_intake_service.register = AsyncMock(return_value=(registered, True))
        data = _intake_request()

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        result = await service.confirm_from_photo(
            data=data,
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        assert result == (registered, True)
        storage.save.assert_awaited_once()
        saved_key = storage.save.await_args.kwargs["key"]
        assert saved_key.startswith(f"food-intake-receipts/{data.establishment_id}/")
        food_intake_service.register.assert_awaited_once_with(
            data, admin_actor, photo_key=saved_key, lines=ANY
        )
        # The resolved lines are handed over, so register does not resolve again.
        (line,) = food_intake_service.register.await_args.kwargs["lines"]
        assert line.food.id == data.items[0].food_id

    @pytest.mark.parametrize(
        ("measure", "found", "error"),
        [
            # the line's food is not in the catalog
            (None, False, FoodNotFoundError),
            # pieces of a food with no unit weight
            (EntryMeasure.UNIDADES, True, UnconvertibleQuantityError),
        ],
    )
    async def test_a_line_that_cannot_be_registered_is_rejected_before_upload(
        self,
        uow,
        storage,
        food_intake_service,
        llm_client,
        admin_actor,
        measure,
        found,
        error,
    ):
        uow.food_intake_repo.get_by_id = AsyncMock(return_value=None)
        if not found:
            uow.food_repo.get_by_ids = AsyncMock(return_value=[])
        data = _intake_request(
            items=[
                FoodLineRequest(
                    food_id=uuid.uuid4(), quantity=Decimal("3"), measure=measure
                )
            ]
        )

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        with pytest.raises(error):
            await service.confirm_from_photo(
                data=data,
                content_type="image/png",
                image=PNG_BYTES,
                actor=admin_actor,
            )

        storage.save.assert_not_called()
        food_intake_service.register.assert_not_called()

    async def test_replay_of_an_existing_id_never_touches_storage(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        """A retried confirm (same client id) must not upload a second, now
        orphaned, copy of the photo."""
        existing = MagicMock()
        existing.items = []  # FoodIntakeDomain.from_db iterates this
        uow.food_intake_repo.get_by_id = AsyncMock(return_value=existing)
        data = _intake_request(id=uuid.uuid4())

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        result = await service.confirm_from_photo(
            data=data,
            content_type="image/png",
            image=PNG_BYTES,
            actor=admin_actor,
        )

        assert result[1] is False
        storage.save.assert_not_called()
        food_intake_service.register.assert_not_called()

    async def test_unknown_establishment_is_rejected_before_upload(
        self,
        stub_establishment_lookup,
        storage,
        food_intake_service,
        llm_client,
        admin_actor,
    ):
        _uow = AsyncMock()
        _uow.food_intake_repo.get_by_id = AsyncMock(return_value=None)
        stub_establishment_lookup(_uow, establishment=None)

        service = ReceiptIntakeService(_uow, storage, food_intake_service, llm_client)
        with pytest.raises(EstablishmentNotFoundError):
            await service.confirm_from_photo(
                data=_intake_request(),
                content_type="image/png",
                image=PNG_BYTES,
                actor=admin_actor,
            )

        storage.save.assert_not_called()
        food_intake_service.register.assert_not_called()

    async def test_access_denied_is_rejected_before_upload(
        self, uow, storage, food_intake_service, llm_client, field_worker_actor
    ):
        uow.food_intake_repo.get_by_id = AsyncMock(return_value=None)

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        with pytest.raises(EstablishmentAccessDeniedError):
            await service.confirm_from_photo(
                data=_intake_request(),
                content_type="image/png",
                image=PNG_BYTES,
                actor=field_worker_actor,
            )

        storage.save.assert_not_called()
        food_intake_service.register.assert_not_called()

    async def test_storage_failure_is_translated_and_skips_register(
        self, uow, storage, food_intake_service, llm_client, admin_actor
    ):
        uow.food_intake_repo.get_by_id = AsyncMock(return_value=None)
        storage.save.side_effect = ObjectStorageError("some-key", "connection reset")

        service = ReceiptIntakeService(uow, storage, food_intake_service, llm_client)
        with pytest.raises(ReceiptPhotoStorageError):
            await service.confirm_from_photo(
                data=_intake_request(),
                content_type="image/png",
                image=PNG_BYTES,
                actor=admin_actor,
            )

        food_intake_service.register.assert_not_called()
