# ADR-0031: Entered measures on food lines

- **Status**: Accepted
- **Date**: 2026-12-05
- **Deciders**: Backend team, mobile team
- **Related**: ADR-0012, ADR-0013 (partly superseded), ADR-0017, ADR-0025 (partly superseded), ADR-0027 (criteria 5, 6, 7 and 10 superseded)

## Context

Every food line (intake, outflow, receipt confirm) takes its quantity in the food's base unit: `kilogramos`, `litros` or `unidades` (ADR-0012, ADR-0013). People in a community kitchen count food in other ways: "3 papas", "500 g de arroz", "2 tazas de leche", "1 cucharada de azúcar". Today the field worker converts in their head before typing, so typing is slower and the totals are less exact.

ADR-0025 built a pure conversion module that already turns a receipt's printed unit into the base unit, with per-food density and unit-weight factors (ADR-0027). It left stock out on purpose ("Stock converts nothing"). ADR-0027 left out what this feature needs: the UBA spoon columns, and the unit weights of produce stocked in `kilogramos`.

## Decision

### A line may be entered in another measure, and stores both values

- `FoodLineRequest` gains an optional `measure`. Without it, `quantity` is in the base unit, as before, so old clients and recipes are unchanged.
- With it, the server converts the quantity to the base unit.
- `food_intake_items` and `food_outflow_items` keep the converted value in `quantity`, which stays the single base-unit truth that stock, nutrition, recipes and exports read.
- They also keep what was typed in two new nullable columns, `entered_quantity` and `entered_measure`. A CHECK keeps the two both null or both set.
- Responses echo it as `entered: {quantity, measure} | null`.

This partly supersedes ADR-0013. The line still has no unit column for its quantity, whose unit is still the food's `base_unit`. It now holds a **snapshot of the entry**. That snapshot is a different fact, so a catalog correction cannot make it disagree with anything.

### The measure vocabulary

`EntryMeasure` is a domain enum and a Postgres enum, with these values:

- `gramos`, `kilogramos`, `mililitros`, `litros`, `unidades`;
- six household measures, whose capacities come from the UBA "Equivalencias de capacidades":
  - `taza` 250 ml;
  - `vaso` 200 ml;
  - `cucharon` 100 ml;
  - `cucharada` 15 ml;
  - `cuchara_postre` 10 ml;
  - `cucharadita` 5 ml.

The capacities are constants in the conversion module, not rows. `PrintedUnit`, the receipt vocabulary, stays separate.

### How a measure converts

Each measure is a dimension and a size, as in ADR-0025. A household measure is a volume of its capacity.

- **Same dimension:** a measure of the food's base-unit dimension converts by the ratio of sizes, with no factor. This includes a household measure for a food stocked in `litros`.
- **Otherwise, through grams.** A household measure weighs, in order:
  1. the food's own grams for it, from the new `food_measure_weights` table seeded from the UBA `g/15 ml`, `g/10 ml` and `g/5 ml` columns;
  2. else its capacity × `density_g_ml`;
  3. else it is not offered for that food.

  A food with at least one UBA spoon row offers **only the spoon sizes the UBA gives**. Its other spoons are not derived from its density, because several UBA spoons are heaped (manteca 30 g per cucharada) and a density-derived cucharadita next to them would be inconsistent. Cups (taza, vaso, cucharón) still use capacity × density.
- **Pieces** use `food_equivalences.unit_weight_g` (one per food, the medium piece).

The result is `quantity × base_per_measure`, rounded half-to-even to 0.001 for `kilogramos` and `litros`, or to a whole number for `unidades`. This is the same rounding as receipt prefill.

A result that rounds to 0 (10 g of egg) or exceeds the line maximum is refused. The whole request answers 422 `/errors/unconvertible-quantity` with `food_id`, `measure` and `reason`, and nothing is persisted. For a receipt confirm, the check runs before the photo is stored.

### Clients learn the measures from the server

The catalog list and detail, and the stock listing, carry `measures`, a list of `{measure, base_per_measure}`:

- the base unit first, with `"1"`;
- then every measure that converts for that food;
- each with its base amount, not rounded to the base unit's precision. It is exact whenever the ratio terminates (`taza` of a liquid: `0.25`) and kept to 28 significant digits when it does not (a unit weighing 3 g, entered in `gramos`).

A client renders its picker from this list and previews `quantity × base_per_measure` with the server's rounding. `base_per_measure` is the definition of the conversion: the server multiplies by exactly that value, with no intermediate rounding, and rounds once. A client doing the same exact multiplication therefore always previews what is stored, ties included. Shared test vectors (`tests/unit/food/measure_conversion_vectors.json`) run in both the backend and the mobile app. The list is also **capability detection**: a server without `measures` predates this feature, and a client must not send `measure` to it. An older server would silently ignore the field and store the number as if it were in the base unit.

### Stock converts entered lines; everything else stays in the base unit

This supersedes ADR-0025's "Stock converts nothing" for the write paths. Intake, outflow and receipt confirm now convert entered lines, reading the factors of the measured foods in one query.

Everything that reads stock still sees only base units:

- stock balances;
- the outflow 409;
- the movement listing and detail;
- the activity feed;
- the CSV export;
- nutrition;
- recipes.

ADR-0025's consequence "Only receipt prefill results are whole for `unidades`" no longer holds. A line entered in any measure for a food stocked in `unidades` is rounded to whole units too. A line sent in the base unit, with no `measure`, still accepts fractional units.

### Data sources and the ADR-0027 criteria this supersedes

The source stays the UBA table "Peso-Volumen-Medidas de alimentos", already used by ADR-0027.

- **Criterion 5 is superseded.** "Unit weight is the edible portion", together with the list of produce left out because it is gross weight, no longer holds. The medium gross weight (`P. Bruto; unidad mediana`) is loaded for the `kilogramos` produce the UBA table covers: papa, cebolla, zanahoria, batata, remolacha, choclo, palmitos, banana, naranja, mandarina, pomelo, damasco and frutilla. So `unit_weight_g` is gross for those `kilogramos` foods and stays net for `unidades` foods. Nutrition never reads `unit_weight_g` of a `kilogramos` food, since it converts kilograms with no factor, so its totals are unchanged. Lechuga is still not loaded: a head of lettuce varies too much. Calabaza is not loaded either: the UBA table gives only the weight of a slice, and a user counting "3 calabazas" does not mean 3 slices.
- **Whole produce has no density.** Papa, batata, cebolla, choclo and mandioca crudos lose their FAO density. Those values are for cut pieces in a container, and with them the picker offered a cucharada of papa. A kitchen receives and hands out these foods by weight or by the piece, so they offer `kilogramos`, `gramos` and, where a piece weight is loaded, `unidades`. A food loaded with a gross piece weight (`P. Bruto`) carries no density.
- **Criterion 6 is superseded.** The spoon columns are now loaded, into `food_measure_weights`, and take precedence over capacity × density for that food and measure.
- **Criterion 7 is narrowed.** A unit weight is now loaded wherever counting pieces is how a person measures the food, not only where a receipt prints `unidad`. Packages and kits are still out of scope.
- **Criterion 10 is amended.** Only the medium size is loaded, and there is no size picker. The small and large sizes stay in `notes`.

Waste factors are out of scope.

## Consequences

- An intake or outflow line can be typed as the kitchen counts it. Stock, reports and recipes keep a single base-unit quantity, so nothing that reads stock changes.
- History shows both values, for example "3 unidades (0,6 kg)". Lines written before this ADR, and lines from older clients, have `entered: null`.
- A food without the right factor does not offer the measure. The catalog and stock `measures` list is the only place a client learns what converts, so seeding a factor is all it takes to offer a new measure.
- Pieces of produce use one medium gross weight. "3 papas" is an estimate: a kitchen weighing its potatoes should enter `kilogramos` or `gramos`.
- Rounding to the base quantum loses up to half a unit per line for `unidades` foods, so 125 g of egg at 50 g each stores 2. A result of zero is refused rather than stored.
- The conversion module now has three vocabularies (`MeasurementUnit`, `PrintedUnit`, `EntryMeasure`). Tests run every member of each through the conversions, so a new member without a dimension and size fails them.
- The seed only creates and updates. A `food_measure_weights` or `food_equivalences` row removed from the CSV stays in the database, so removing one needs a migration `DELETE`, as `2c154559a5fb` does for the produce densities.
- Receipt prefill also converts "N unidad" for the 13 newly weighted produce foods, so a receipt line "3 unidad" of papa now prefills `0.600` kg instead of staying empty.
- Per-food measures are curated only through the seed CSV. There is no admin endpoint or backoffice screen for them.
- The 422 is a domain error that shares its status with framework validation. Clients branch on `type`, as `docs/errors.md` requires.

## Alternatives considered

- **Convert on the client and keep sending base units.** This was rejected: the conversion data would ship in every app build, two implementations would drift, and history could not show what was typed.
- **Store only the entered value and convert on read.** This was rejected: stock is a materialized balance, and a later factor correction would silently change past movements.
- **Store only the converted value.** This was rejected: history could not show "3 unidades", and a wrong factor could not be traced back to the line it affected.
- **A size picker for pieces (small, medium, large).** This was rejected for now: it slows entry for little gain, and the medium size is what the UBA table gives first.
- **Household measures through grams for liquids too.** This was rejected: 30 foods stocked in `litros` have no density. A cup of any liquid is 0.25 L by definition, and weighing it would only add error.
- **SARA 2 portions as the source.** This was rejected: the UBA table is already the project's source, and it carries both piece weights and spoon weights.
