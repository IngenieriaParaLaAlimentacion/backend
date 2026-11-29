# ADR 0030. Versioned anthropometric assessments

## Context

Older clients consume BMI alerts generated from the WHO reference. The SAP
assessment adds length and weight for age before 24 completed months and BMI and
height for age from 24 months through the pediatric range. After that range,
the assessment uses the existing adult BMI thresholds. Each indicator needs to
expose its classification, alert, and reference version.

## Decision

One write workflow refreshes assessment results after registration, a
measurement correction, or a change to birth date or sex. It evaluates age on
the measurement's Argentine calendar date. An omitted posture uses the
reference posture for the applicable age. Explicit alternate postures use the
validated conversion in the reference manifest.

Once published, the versioned assessment supplies the clinical results for
assessment-aware clients. The legacy BMI alert fields continue to serve older
clients and the establishment map. An assessment-aware dashboard labels these
legacy map alerts and shows the indicator breakdown alongside them.

The reference manifest provides the pediatric tables, thresholds, alert
severity and optional Spanish classification labels. The database registers a
manifest fingerprint for each version when results are first persisted.
Changes to a registered manifest require a new version.

The write target and published version can differ. During a rollout, the
backend maintains both versions for new and corrected measurements. The
historical backfill evaluates existing raw measurements for the write target.
Publication follows completed coverage and review by Nutrition. Mobile uses a
portable reference bundle exported from the same validated source.

Corrections record the actor, timestamp, and before/after values in the
subject audit trail. Administrators can correct measurements across
establishments. A field worker can correct measurements they registered at
establishments where they have approved access.

## Consequences

Results can be reproduced for a specific reference version and clients switch
versions after the historical data is ready. A correction invalidates older
results outside the two maintained versions. Republishing an older version
requires checking its coverage first.
