from datetime import UTC, datetime

from app.db.unit_of_work import UnitOfWork
from app.domain.measurement import AlertSeverity, AlertType
from app.domain.user import UserRole
from app.models.measurements.measurement import Measurement
from app.models.measurements.measurement_alert import MeasurementAlert
from backfill_measurement_assessments import backfill
from tests.integration.helpers import bmi_for
from tests.integration.urls import MEASUREMENTS_URL


async def test_backfill_evaluates_pending_measurements_and_replaces_alerts(
    client, db_subject, db_establishment, make_user_with_role, capsys
):
    from app.db.database import AsyncSessionLocal

    headers, user_id = await make_user_with_role(UserRole.ADMIN)
    born = db_subject.birth_date
    async with AsyncSessionLocal() as session:
        measurement = Measurement(
            subject_id=db_subject.id,
            responsible_id=user_id,
            establishment_id=db_establishment.id,
            weight_kg=2,
            height_cm=49,
            bmi=bmi_for(2, 49),
            measured_at=datetime(born.year, born.month, born.day, 15, tzinfo=UTC),
            alerts=[
                MeasurementAlert(
                    alert_type=AlertType.SEVERELY_WASTED,
                    severity=AlertSeverity.CRITICAL,
                    detail="stale",
                )
            ],
        )
        session.add(measurement)
        await session.commit()
        measurement_id = measurement.id

    assert await backfill(apply=False) == 0
    assert "missing_before=1" in capsys.readouterr().out
    assert await backfill(apply=True) == 0
    assert "evaluated=1 missing_after=0" in capsys.readouterr().out

    listing = await client.get(MEASUREMENTS_URL, headers=headers)
    item = listing.json()["items"][0]
    assert item["id"] == str(measurement_id)
    assert item["weight_kg"] == 2
    assert [alert["alert_type"] for alert in item["alerts"]] == [
        "severely_low_weight_for_age"
    ]

    assert await backfill(apply=True) == 0
    assert "evaluated=0 missing_after=0" in capsys.readouterr().out
    async with UnitOfWork() as uow:
        assert (
            len(await uow.measurement_alert_repo.get_by_measurement_id(measurement_id))
            == 1
        )
