# Agriculture

Food for domains. A Field room feature grows food that a character has to go and collect, a
Granary limits how much a domain can store, and a domain's people eat from the store each week.
Shortage raises unrest and lowers prosperity.

**Code:** `src/world/agriculture/`. Related: [houses.md](houses.md), [currency.md](currency.md).

## Growing and storing

- `field_production_tick` (daily cron) adds crop production times Field level times
  `FoodConfig.production_rate_multiplier` to each active Field's `uncollected_pool`. The pool
  has no cap. The tick reports what grew in that run, not what waits in the
  fields.
- A new Field takes the first `CropType`. With none seeded the feature is installed with no crop.
- A domain's balance is one `FoodStockpile`. Granaries store nothing themselves:
  `max_food_capacity` sums their levels across the domain's area subtree.
- A feature belongs to the domain whose area is an ancestor of its room's area
  (`resolve_domain_for_feature`).

## Collecting

`CollectFoodAction` (`collect_food`; telnet `harvest` in the field's room, web
`POST /api/agriculture/collect/`) calls `collect_field_food`. The Field is the one in the room
the collector stands in; naming another room's Field finds nothing.

1. `FOOD_PRE_COLLECT` fires. A reactive flow may change `difficulty_modifier` or cancel, which
   leaves the pool untouched.
2. The pool empties and a Food Collection check is rolled: Normal at the level of the
   collector's scene, plus a tenth of a level per point of pool bonus, plus the flow's modifier,
   held between Trivial and Harrowing (#5405). A big pool adds the bonus, per step above
   `FoodConfig.pool_difficulty_threshold`, up to a cap. With no check seeded the result is an
   ordinary partial.
3. The result's band (`COLLECTION_BAND_PCTS`, shared with currency) sets how much arrives. A
   catastrophe loses all of it.
4. Domain unrest skims the haul, then it lands in the stockpile. Anything over capacity is
   lost, and so is everything from a field in no domain.
5. `FOOD_COLLECTED` fires with the result, for later reactions.

The pre-collect and collected events fire only when the collector is in a room. A flow can read
the pool bonus with the `food_collection_difficulty` service function.

## Eating

`domain_consumption_tick` runs on the weekly rollover.

- A domain needs population times `consumption_per_capita`. With enough, it eats, unrest eases,
  and prosperity climbs back toward `prosperity_equilibrium` (never pulling a higher value
  down). Short or with no stockpile row, the store empties and the shortage penalties apply.
- Then each domain without an open crisis rolls `maybe_open_unrest_crisis`.
- The tick costs the same queries however many domains exist (#5575): stockpiles and open
  crises are each read once, and changed rows are written together, both tables or neither.
  Only a crisis that opens costs more.

`FOOD_SHORTAGE` is declared as an event but nothing emits it.

## Moving food

`transfer_food` moves stored food between two domains (action `transfer_food`). It refuses an
amount the source lacks, fires the cancellable `FOOD_PRE_TRANSFER` and then `FOOD_TRANSFERRED`,
loses anything over the target's capacity, and writes a `FoodTransfer` row with the amount
sent.

## Provisioning

- **Armies.** `provision_army` runs when a battle covenant is raised. Each engaged member needs
  `army_food_per_member`, taken proportionally from the org's domains. The fraction met is
  stored on `Covenant.provisioning_ratio`; a short army starts its units with less morale and
  strength, up to the config caps. Standing down clears it.
- **Ships.** `provision_ship_leg` feeds a voyage's crew, `crew_capacity` times
  `crew_food_per_leg`, from domains of orgs where the ship's owner can manage ranks (see
  [ships.md](ships.md)).

## Seeds

`ensure_field_granary_kinds` and `ensure_starter_crop_types` (wheat, barley and root
vegetables, with placeholder production values).
