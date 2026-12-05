from app.core.interfaces.unit_of_work import IUnitOfWork
from app.domain.food_intake import FoodIntakeDomain
from app.domain.user import UserActor
from app.exceptions.domain_exceptions import UniqueConstraintError
from app.models.food_intakes.food_intake import FoodIntake
from app.models.food_intakes.food_intake_item import FoodIntakeItem
from app.schemas.food_intakes.food_intake_schema import FoodIntakeRequest
from app.services.access import check_establishment_access
from app.services.food_lines import ResolvedLine, aggregate_quantities, resolve_lines


class FoodIntakeService:
    """Business logic for registering food an establishment received."""

    def __init__(self, uow: IUnitOfWork) -> None:
        self.uow = uow

    async def register(
        self,
        data: FoodIntakeRequest,
        actor: UserActor,
        photo_key: str | None = None,
        *,
        lines: list[ResolvedLine] | None = None,
    ) -> tuple[FoodIntakeDomain, bool]:
        """Idempotently register an intake and add it to the establishment's stock.

        ``photo_key`` is not part of ``FoodIntakeRequest``: it is never
        client-supplied JSON, since that would let a plain manual submission
        claim a photo it never uploaded. It is only ever passed by
        ReceiptIntakeService, after it has actually saved the image to R2.

        Returns a ``(intake, created)`` tuple: ``created`` is True for a brand-new
        intake (201) and False for an idempotent replay of an existing id (200).
        A replay returns before touching the balance — applying a re-sent intake
        twice would inflate the stock with no trace of why.

        A line sent with a ``measure`` is stored with what was entered and with
        its quantity converted to the food's base unit; the stock moves by the
        converted quantities. ``lines`` are ``data.items`` already resolved by
        ``resolve_lines``; when given they are used as they are.

        Raises:
            EstablishmentNotFoundError: establishment_id does not exist.
            EstablishmentAccessDeniedError: field worker lacks approved access.
            FoodNotFoundError: a line references a food that does not exist.
            UnconvertibleQuantityError: a line's quantity cannot be converted
                to its food's base unit.
        """
        if data.id is not None:
            existing = await self.uow.food_intake_repo.get_by_id(data.id)
            if existing is not None:
                return FoodIntakeDomain.from_db(existing), False

        await self.uow.establishment_repo.get_by_id_or_raise(data.establishment_id)
        await check_establishment_access(self.uow, actor, data.establishment_id)
        if lines is None:
            lines = await resolve_lines(self.uow, data.items)

        intake = FoodIntake(
            id=data.id,
            establishment_id=data.establishment_id,
            responsible_id=actor.user_id,
            occurred_at=data.occurred_at,
            comments=data.comments,
            source=data.source,
            origin_type=data.origin_type,
            is_recurring=data.is_recurring,
            photo_key=photo_key,
        )
        intake.items = [
            FoodIntakeItem(
                food=line.food,
                quantity=line.quantity,
                entered_quantity=line.entered_quantity,
                entered_measure=line.entered_measure,
            )
            for line in lines
        ]

        try:
            await self.uow.food_intake_repo.create(intake)
        except UniqueConstraintError:
            # Concurrent insert of the same id (race) -> treat as replay.
            if data.id is not None:
                raced = await self.uow.food_intake_repo.get_by_id(data.id)
                if raced is not None:
                    return FoodIntakeDomain.from_db(raced), False
            raise

        await self.uow.food_stock_repo.increase_batch(
            establishment_id=data.establishment_id,
            quantities=aggregate_quantities(lines),
        )

        await self.uow.commit()
        return FoodIntakeDomain.from_db(intake), True
