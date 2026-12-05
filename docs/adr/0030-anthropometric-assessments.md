# ADR 0030. Anthropometric assessments

Status: accepted.

## Context

Each measurement needs a clinical reading with the indicators the nutritionists
ask for: length for age and weight for age before 2 years, and BMI for age and
height for age from 2 years.

## Decision

### One source, one calculation

The World Health Organization is the only reference: the Child Growth Standards
(2006) up to 5 years and the Growth Reference (2007) from 5 to 19 years. One
calculation evaluates every measurement, and the subject record, listings,
filters, map, dashboard, exports and alerts all read its result.

### Indicators by age

Age is counted in completed months on the Argentine calendar date of the
measurement, and the reference row is selected by sex.

| Age | Indicators |
|---|---|
| Under 24 months | Length for age, weight for age |
| 24 to 228 months | BMI for age, height for age |
| Over 228 months | Adult BMI |

Length is measured lying down before 24 months and height standing from then
on. A measurement taken in the other posture is corrected by 0.7 cm. A
measurement without a recorded posture is taken to use the posture that
corresponds to the age.

### Reference data

The pediatric tables, formulas, categories and severities live in a JSON
manifest in the repository, generated from the WHO spreadsheets that each table
lists as its source (`scripts/data-pipeline/generate_growth_reference.py`). The
adult thresholds are part of the calculation. Every stored result records the
reference version it was computed with. Weight and BMI for age use the
restricted LMS method beyond 3 standard deviations, as WHO computes them.

### Categories and alerts

A value exactly on a Z-score line belongs to the less severe category.

| Indicator | Z-score | Category | Severity |
|---|---|---|---|
| Length or height for age | below -3 | Severely stunted | Critical |
| | below -2 | Stunted | High |
| Weight for age | below -3 | Severely underweight | Critical |
| | below -2 | Underweight | High |
| BMI for age, 24 to 60 months | below -3 | Severely wasted | Critical |
| | below -2 | Wasted | High |
| | above +1 | Possible risk of overweight | Medium |
| | above +2 | Overweight | Medium |
| | above +3 | Obese | High |
| BMI for age, 61 to 228 months | below -3 | Severe thinness | Critical |
| | below -2 | Thinness | High |
| | above +1 | Overweight | Medium |
| | above +2 | Obesity | High |

Values outside these categories are normal, including tall stature and high
weight for age. Adult BMI keeps the thresholds of 16, 18.5, 25 and 30.

The categories under 5 years follow the WHO "Training Course on Child Growth
Assessment", module C, and BMI from 5 to 19 years follows the WHO 2007
reference. Height for age from 5 to 19 years uses the under-5 category names.
Severities are a convention of this system, used to rank alerts; WHO defines
none.

Alerts are derived from the assessment in the same transaction, one for each
indicator with a severity. All of them are stored and shown. The summary
nutritional status takes the most severe one, preferring BMI or weight over
stature on a tie. The map takes the highest severity among the latest
measurements of an establishment. The dashboard reports each indicator's
distribution, with the severity of every classification, and counts a subject
once as at risk.

### Corrections and history

Registration, a measurement correction, and a change to birth date or sex run
the same calculation. Deployment evaluates the measurements that lack a result
for the current reference version, replaces their alerts and keeps the raw
values.

Corrections record the actor, timestamp, and before and after values in the
subject audit trail. Administrators can correct measurements across
establishments. A field worker can correct measurements they registered at
establishments where they have approved access.

Mobile uses a portable reference bundle exported from the same manifest.

## Consequences

Every screen shows the same reading of a measurement. Changing the reference
requires a deployment and a reevaluation of the history. Mobile and backoffice
must handle the new categories and alert types. Historical alerts change: BMI
stops raising alerts before 24 months, and from 5 to 19 years overweight and
obesity start at lower values.

## Alternatives considered

The Argentine Pediatric Society (SAP) growth guide (2013). It takes WHO data for
part of its tables, uses Argentine references for height and weight from 6
years, prints BMI as charts and requires written authorization to be
reproduced. WHO covers every requested indicator with one source and publishes
its parameters as spreadsheets.
