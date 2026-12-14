from typing import Any, NamedTuple

from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult


class FakeSpan:
    """Recording span stand-in that keeps the attributes set on it."""

    def __init__(self, attributes: dict) -> None:
        self.attributes = dict(attributes)

    def is_recording(self) -> bool:
        return True

    def set_attribute(self, key: str, value: str) -> None:
        self.attributes[key] = value


class ExportedLog(NamedTuple):
    body: Any
    attributes: dict


class SnapshotLogExporter(LogRecordExporter):
    """Exporter that keeps a copy of each record's body and attributes."""

    # Copying at export time matters: a processor that runs after the exporter
    # could still edit the shared record, which would hide a wrong order.
    def __init__(self) -> None:
        self.records: list[ExportedLog] = []

    def export(self, batch) -> LogRecordExportResult:
        for item in batch:
            record = item.log_record
            self.records.append(ExportedLog(record.body, dict(record.attributes)))
        return LogRecordExportResult.SUCCESS

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True


# Columns that are neither identifiers nor timestamps and hold no personal data:
# catalog and nutrient data, survey structure, stock quantities, notification
# bookkeeping, establishment data and monthly nutrition reports. Adding a column
# to the schema fails `test_every_schema_column_is_masked_or_allowed` until it is
# masked in `rules.py` or listed here on purpose.
NON_SENSITIVE_COLUMNS = frozenset(
    {
        "aienabled",
        "alerttype",
        "amountper100g",
        "analysis",
        "attemptcount",
        "baseunit",
        "category",
        "childrencount",
        "city",
        "code",
        "cost",
        "deviceid",
        "enteredmeasure",
        "enteredquantity",
        "eventtype",
        "feature",
        "grams",
        "group",
        "hasdata",
        "instrumenttype",
        "isactive",
        "isrecurring",
        "isrequired",
        "isrural",
        "kind",
        "lastemailfailuretype",
        "latitude",
        "longitude",
        "matchtype",
        "measure",
        "mealtype",
        "model",
        "month",
        "nextthresholdhours",
        "origintype",
        "photokey",
        "placeid",
        "platform",
        "position",
        "province",
        "quantity",
        "referenceprofile",
        "referenceversion",
        "requiresresponsenumber",
        "responsecount",
        "responsenumber",
        "responsetarget",
        "responsetype",
        "revoked",
        "revokedforblock",
        "role",
        "severity",
        "source",
        "sourcepage",
        "sourceref",
        "status",
        "summary",
        "summarystatus",
        "text",
        "thresholdhours",
        "unit",
        "used",
        "value",
    }
)
