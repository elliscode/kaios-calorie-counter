# Food Chain — Food Data Model (planning draft)

**Status:** plan only, nothing implemented. Written 2026-12-03.
**Scope:** the catalog (what foods *are*), nutrition, and how logging turns a
food into a diary entry. Storage technology is still open (see §11). Product
direction (simple vs taxonomy mode, contributions, gamification) is in the
Food Chain product doc ([2026-12-03-food-chain-product.md](2026-12-03-food-chain-product.md)); this doc only covers the data underneath it.

The one rule everything below follows:

> **Food is food.** A USDA food, a scanned product, a homemade recipe, a
> user's custom food and a voice-log guess are all the same kind of record,
> resolved to nutrition the same way and logged the same way.

---

## 1. What exists today (KaiOS app, v3.0.50)

Worth writing down, because the new model has to migrate it, and several of
its choices are already right.

**Food** — one flat shape for catalog foods, user foods and recipes
(`s3/*.json`, IndexedDB `foods`, Dynamo `user_food#` / `user_recipe#`):

```json
{
  "id": "cadefcdc-e6dd-5a38-aaff-8d3973296264",
  "name": "Hummus, Commercial",
  "type": "recipe",
  "servings": [
    { "name": "Tablespoons", "quantity": 2,   "calories": 77.63, "fat": 5.8,  "carbohydrates": 5.05, "protein": 2.49 },
    { "name": "g",           "quantity": 100, "calories": 229,   "fat": 17.1, "carbohydrates": 14.9, "protein": 7.35 }
  ]
}
```

- Every serving carries its **own full nutrition**. There is no "core"
  nutrition that servings derive from, so the `g` serving and the
  `Tablespoons` serving can drift apart, and nothing knows that 2 tbsp of
  hummus weighs 34 g.
- Servings are identified **by name** within a food. There's no serving ID.
- USDA foods have deterministic UUIDv5 IDs, and user foods have random UUIDv4
  IDs. Both stay stable, which matters for migration (§10).
- Recipes are foods with `type: "recipe"`, `ingredients`, `servingsCount`, a
  baked `serving` entry (per serving) and an optional `g` entry (whole batch
  = "Total weight").

**Recipe ingredient** — `{ foodId, foodName, servingName, quantity }`. Catalog
picks and **nested recipes are snapshotted** (`foodId: null` plus
`referenceServing` baked in), not live-linked. That's what keeps recipes
cycle-safe today: nothing recomputes through a chain of recipes.

**UPC** — two layers already:
- the **raw** USDA branded table in Dynamo (`UPC_TABLE_NAME`, about 454K
  rows, PK `upc`) plus the search pickle in S3. These are already treated as
  immutable source data.
- **canonical mappings** in `s3/*-upc-mappings.json`:
  `{ upc, foodId, servingName, servingQuantity }`, which point a barcode at a
  catalog food and a default serving.

**Diary entry** — already a self-contained snapshot:

```json
{
  "guid": "…", "date": "2026-12-02", "createdAt": 1796251234, "updated": 1796251234,
  "foodId": "…", "foodName": "Coca-Cola Diet Coke", "upc": "…",
  "servingName": "g", "quantity": 710, "mealId": null,
  "calories": 0, "fat": 0, "carbohydrates": 0, "protein": 0, "caffeine": 87, "deleted": false
}
```

Nutrients are copied in at log time and never looked up again. **Keep this.**

### Gaps the new model has to close

| Gap | Consequence today |
|---|---|
| No core nutrition; every serving is independent | Inconsistent servings; no way to convert between units |
| Servings keyed by name, no IDs | Renaming a serving breaks UPC mappings and "last serving" memory |
| No serving weights | Can't convert "1 cup" to grams for recipes, voice matching or per-100 g display |
| No family / variant / category | "Oreo" appears once per package and per data source |
| A UPC maps straight to a food | Can't represent variety packs or kits |
| No provenance, ownership or approval fields on records | Can't tell where a number came from, or moderate parts of a food separately |
| Nutrients are loose top-level keys | No precision, no "as printed" values, no estimated flag |

---

## 2. Entity overview

```
Category ──classifies──▶ Family ──groups──▶ Food (variant) ◀──contains── Package ◀── UpcMapping ──▶ RawUpcRecord
                                              │   ▲                         │
                                              │   └──── RecipeIngredient ◀──┤ (a Recipe is a Food)
                                              ▼
                                         FoodServing ──uses──▶ ServingUnit
                                              │
                                              ▼
                                       DiaryEntry (snapshot, no live link needed)
```

These are **references, not a tree**. A package can hold foods from
unrelated families; a recipe can hold any food or another recipe; a serving
unit is shared by thousands of foods.

| Entity | One-liner | Loggable? |
|---|---|---|
| **Category** | Broad class: "Sandwich cookie", "Soft drink" | No |
| **Family** | Recognizable identity: "Oreo", "Lay's Classic" | Only through its default variant |
| **Food** | The loggable thing: a variant, a generic food, a recipe or an estimate | **Yes** |
| **FoodServing** | One way to measure one food: "3 cookies = 34 g" | It's what gets logged |
| **ServingUnit** | Reusable measure vocabulary: cookie, cup, g, ml, can | No |
| **Package** | Purchasable product configuration, what a UPC points to | Optional, as "log whole package" |
| **UpcMapping** | Canonical barcode → package link with provenance | No |
| **NutritionProfile** | A set of nutrient values on a stated basis | No (it's attached to the above) |

"Variant" isn't a separate table. **A variant is a Food that has a
`family_id`.** A generic USDA food ("Apple, raw") is a Food without one. This
keeps the handoff's taxonomy without inventing a second loggable type.

---

## 3. Common fields (every catalog record)

Every Category, Family, Food, FoodServing, Package, UpcMapping and
NutritionProfile carries the same envelope, so ownership, moderation and
provenance work the same way on each part independently.

| Field | Type | Notes |
|---|---|---|
| `id` | UUID | v4 for new records. Keep existing v5 USDA IDs and v4 user IDs unchanged (§10) |
| `scope` | `SYSTEM` \| `PUBLIC` \| `USER` | Who it belongs to. SYSTEM = seeded source data (USDA); PUBLIC = community catalog |
| `owner_user_id` | UUID? | Required when `scope = USER`; creator for PUBLIC |
| `status` | `PENDING` \| `APPROVED` \| `REJECTED` \| `SUPERSEDED` | Independent of scope. USER records are usable by their owner regardless |
| `superseded_by` | UUID? | Set with `SUPERSEDED`; search and logging follow it |
| `based_on_id` | UUID? | A user's private copy or variation of a public record (§7) |
| `provenance` | object | See below |
| `created_at`, `updated_at` | timestamp | `updated_at` also drives sync merge, as today |
| `deleted` | bool | Tombstone, as today (120-day purge) |

`provenance`:

```json
{
  "source": "USDA_FDC | LABEL | USER | VOICE | UPC_IMPORT | MERGE",
  "source_ids": { "fdc_id": "123456", "upc": "012345678905" },
  "method": "MANUAL | DETERMINISTIC_MATCH | LABEL_PHOTO | AI_EXTRACTED",
  "confidence": 0.93,
  "submitted_by": "user uuid",
  "approved_by": "user uuid",
  "approved_at": "…",
  "evidence": ["s3://…/label-photo.jpg"]
}
```

**Visibility rule:** a user sees `SYSTEM` + `PUBLIC/APPROVED` + their own
`USER` records (any status) + their own `PUBLIC/PENDING` submissions.

---

## 4. Entities

### 4.1 Category

| Field | Notes |
|---|---|
| `name` | "Sandwich cookie" |
| `parent_category_id` | Optional. Categories may nest ("Cookie" > "Sandwich cookie"); this is the only place a tree is allowed |
| `default_serving_units` | Suggested units for new foods in this category, e.g. `["cookie", "g"]`. A hint for contributors, not nutrition |

### 4.2 Family

| Field | Notes |
|---|---|
| `name`, `brand` | "Oreo", brand "Nabisco". Store-brand families are their own family ("ShopRite Sandwich Cookies") |
| `category_ids` | Many-to-many. A family can sit in more than one category |
| `default_food_id` | The variant used when someone logs "Oreo" without saying which |
| `aliases` | Search synonyms: "oreos", "oreo cookies" |

### 4.3 Food (the loggable unit)

| Field | Notes |
|---|---|
| `name` | Display name of this food on its own: "Oreo Double Stuf". Simple mode shows only this |
| `kind` | `GENERIC` (USDA-style), `VARIANT` (has a family), `RECIPE`, `ESTIMATE` (voice or guesstimate) |
| `family_id` | Required for `VARIANT`, otherwise null |
| `variant_label` | "Double Stuf", "Golden", "Thins". Combined with the family name for display |
| `category_ids` | Direct categories for `GENERIC` foods; variants inherit their family's |
| `brand` | Denormalized from the family for search; may also be set on its own |
| `core_nutrition_id` | Optional `NutritionProfile`, normally per 100 g or per 100 ml (§5) |
| `density_g_per_ml` | Optional. Lets ml servings and g servings convert both ways |
| `default_food_serving_id` | What one tap logs |
| `recipe` | Present only for `kind = RECIPE` (§4.6) |
| `aliases` | Search synonyms |

**Rule for a new variant vs a new package:** a different formulation (a
different nutrition profile per 100 g) is a new Food. A different size,
count or box is a new Package of the same Food.

### 4.4 ServingUnit (reusable vocabulary) and FoodServing (the atomic loggable entry)

The handoff says serving IDs are reused across entities. That needs two
layers, because "1 cookie" is reusable as a *word* but its *weight* belongs to
one food:

**ServingUnit**, a shared vocabulary of a few hundred rows:

| Field | Notes |
|---|---|
| `id`, `name`, `plural` | "cookie" / "cookies", "cup", "g", "fl oz", "can" |
| `dimension` | `MASS`, `VOLUME`, `COUNT` |
| `base_factor` | For MASS/VOLUME: grams or ml per unit (oz = 28.3495 g, cup = 236.6 ml). Null for COUNT |
| `aliases` | Spoken and typed spellings ("tbsp", "tablespoon"), replacing `_UNIT_ALIASES` in `matching.py` |

**FoodServing** — one way to measure one food. **This is the ID a diary
entry and a UPC mapping point at** (the handoff's "serving plus its
multiplier"):

| Field | Notes |
|---|---|
| `id` | UUID, stable, referenced by diary entries, UPC mappings, recipe ingredients and last-serving memory |
| `food_id` | Owner |
| `unit_id` | → ServingUnit |
| `amount` | How many units this serving is: 3 (cookies), 1 (can), 100 (g) |
| `label` | Optional display override: "1 sandwich (2 slices)", "medium" |
| `gram_weight` / `ml_volume` | What `amount × unit` weighs or holds. **This is the link to core nutrition.** Null if unknown |
| `nutrition_override_id` | Optional `NutritionProfile` for exactly this serving, e.g. label values as printed |
| `is_default` | At most one per food |

Category- or family-level servings ("all Oreo variants: 1 cookie") are
**suggestions copied into a new variant's FoodServings at creation**, not
live inherited rows. Inheritance chains would make resolution non-local and
the per-variant weight differs anyway (a Double Stuf cookie weighs more).

### 4.5 NutritionProfile

```json
{
  "id": "…",
  "basis": { "kind": "PER_100G | PER_100ML | PER_SERVING | PER_BATCH", "amount": 100 },
  "values": {
    "energy_kcal":   { "value": 229,  "as_printed": "230",  "precision": 10,   "estimated": false },
    "fat_g":         { "value": 17.1, "as_printed": "17g",  "precision": 1,    "estimated": false },
    "carbohydrate_g":{ "value": 14.9 },
    "protein_g":     { "value": 7.35 },
    "caffeine_mg":   { "value": 0 }
  },
  "source": "LABEL | USDA_FDC | CALCULATED | ESTIMATED | USER"
}
```

- **Nutrient keys** come from a fixed registry with explicit units
  (`energy_kcal`, `fat_g`, `sat_fat_g`, `sodium_mg`, `caffeine_mg`,
  `alcohol_g`, …). Units go in the key, so `sodium` can never be ambiguous
  between mg and g again.
- **Missing ≠ zero.** A key that isn't present means unknown, not 0. Totals
  show "≥" or "partial" when any entry in the day is missing that nutrient.
- `as_printed` and `precision` keep label rounding honest. In the jerky
  example (80 cal/oz, 3 servings, 2.85 oz) the profile stores 80 kcal per
  28 g with precision 10 (US labels round calories to 5 or 10), and the UI
  never shows more digits than the source supports.
- `estimated: true` per value, plus `source: ESTIMATED` for a whole profile,
  so a voice guess and a label reading are never confused.

### 4.6 Recipe (a Food with `kind = RECIPE`)

```json
"recipe": {
  "ingredients": [
    { "id": "…", "food_id": "…", "food_serving_id": "…", "quantity": 2,
      "snapshot": { "name": "Butter, salted", "nutrition": { … }, "gram_weight": 28.4 } }
  ],
  "servings_count": 8,
  "raw_weight_g": 1200,
  "cooked_yield_g": 950,
  "override_nutrition_id": null,
  "calculated_nutrition_id": "…"
}
```

- `raw_weight_g` is **derived** (the sum of ingredient gram weights, when
  every ingredient's weight is known). `cooked_yield_g` is **entered** (it's
  today's "Total weight (g)" field).
- `calculated_nutrition_id` is recomputed on save and stored as a `PER_BATCH`
  profile. The FoodServings are generated: "1 serving" (batch ÷
  `servings_count`) and "g" (batch ÷ `cooked_yield_g`, when it's set).
- **Ingredients link live and also carry a snapshot.** The link drives
  "update from source" and taxonomy mode. The snapshot is what the
  calculation uses, so editing an ingredient food never silently changes an
  existing recipe, and a deleted or private ingredient can't break it. Same
  philosophy as diary entries.
- **Nested recipes:** allowed. On save, walk the live `food_id` links and
  reject a cycle (A contains B contains A). Since calculation reads
  snapshots, a cycle could never loop at runtime. The check exists to stop a
  confusing definition.

### 4.7 Package

| Field | Notes |
|---|---|
| `name`, `brand` | "Oreo Family Size", "Drumstick Variety Pack 12ct" |
| `net_weight_g` / `net_volume_ml` | As printed; informational |
| `contents` | `[{ "food_id", "food_serving_id", "count" }]`, e.g. `[{Oreo Original, "1 cookie", 36}]` |
| `component_notes` | For kit parts with no finished-food identity ("gumdrops, 40 g"), so a gingerbread kit isn't forced into fake foods |
| `default_food_id` | Single-food packages: what a scan logs by default |

A scan of a single-food package goes straight to that food's serving picker,
same as today. A multi-food package opens a "which one?" list, plus **log the
whole package** (one diary entry per content line) or **make a recipe from
this** (copies the contents into a new USER recipe; never automatic).

### 4.8 UpcMapping (canonical layer)

| Field | Notes |
|---|---|
| `upc` | Normalized GTIN-14 string. Store zero-padded so UPC-A, EAN-13 and GTIN-14 of the same item compare equal |
| `package_id` | → Package (not a Food) |
| `default_food_serving_id` | Optional pre-selected serving (today's `servingName` / `servingQuantity`) |
| `raw_source_ref` | Pointer into the immutable raw table (`fdc_id`, publication date) |
| `match` | `{ method, confidence, matched_on: ["name", "brand", "per100g", "serving"] }` |
| envelope | `status` + `provenance.approved_by`. Uncertain matches stay `PENDING` |

The raw UPC table and search pickle **stay exactly as they are**: read-only
source data. Matching writes only UpcMapping, Package and (if new) Food
candidates.

### 4.9 DiaryEntry (snapshot)

Extends today's entry; old entries stay valid as-is.

| Field | Notes |
|---|---|
| `guid`, `date`, `created_at`, `updated_at`, `meal_id`, `deleted` | As today |
| `food_id`, `food_serving_id` | **Soft references.** Used only to reopen the current definition when editing; never needed to display |
| `upc`, `package_id` | When logged from a scan |
| `food_name`, `serving_label` | Display text, copied at log time |
| `quantity` | In serving units, as today (`2` × "1 can") |
| `multiplier` | `quantity / serving.amount`, stored so the math is auditable |
| `grams` | Resolved weight, when known; enables per-100 g views of the day |
| `nutrients` | `{ energy_kcal: 0, caffeine_mg: 87, … }`, flattened values in registry keys |
| `nutrition_source` | `CORE` \| `SERVING_OVERRIDE` \| `RECIPE_CALCULATED` \| `RECIPE_OVERRIDE` \| `ESTIMATED` (§5) |
| `log_method` | `SEARCH`, `BARCODE`, `VOICE`, `LABEL_PHOTO`, `QUICK_ADD`. Feeds logging-quality later |
| `note` | Free text, user-editable. Shipped in v3.0.52: Speak fills it with `Transcribed from: <the words that produced this entry>`, the raw material for a future "learn from mistakes" mode |
| `schema` | `2`. Old flat entries are read as schema 1 (nutrients as top-level keys) |

**Editing:** open via `food_id` / `food_serving_id` when they still resolve.
Otherwise fall back to today's `buildDiaryEntryFromBaseline` path (edit
against the snapshot). Saving rewrites the snapshot, and nothing else ever
does.

---

## 5. Nutrition resolution

`resolve(food, food_serving, quantity) → { nutrients, grams, source }`. It's
deterministic and runs the same on device and server.

```
1. If food_serving.nutrition_override exists
       → scale it by quantity / serving.amount                   source = SERVING_OVERRIDE
2. Else if food.kind == RECIPE:
       a. recipe.override_nutrition exists → scale by grams or servings   source = RECIPE_OVERRIDE
       b. else calculated batch nutrition  → scale by grams or servings   source = RECIPE_CALCULATED
3. Else if food.core_nutrition exists and the serving's weight is known in the
   core's basis (g for PER_100G, ml for PER_100ML, or converted via density)
       → core × (serving weight × multiplier ÷ basis.amount)              source = CORE
4. Else if the only nutrition available is a PER_SERVING profile on the food
       → treat it as that serving's override (legacy / label-only foods)   source = SERVING_OVERRIDE
5. Else if food.kind == ESTIMATE
       → its estimated profile                                             source = ESTIMATED
6. Else → not loggable (reject at save time, so this never happens at log time)
```

Rules that go with it:
- **An override never writes back.** A serving override doesn't modify core
  nutrition. A recipe override doesn't modify the calculated profile, which
  stays visible in taxonomy mode as "calculated: 1,812 kcal vs label 1,800".
- **A profile's `source` survives resolution.** An ESTIMATED core profile
  scaled through step 3 is still reported as estimated on the diary entry
  (`nutrition_source = CORE`, with every value `estimated: true`).
- **Unit conversion order:** same unit → direct. MASS↔MASS or
  VOLUME↔VOLUME → `base_factor`. MASS↔VOLUME → `density_g_per_ml`. COUNT →
  only through `gram_weight`. If no path exists, that serving can't use core
  nutrition and needs its own override, so validation forces it.
- **Loggable invariant, checked on every save:** every FoodServing of a food
  resolves through one of steps 1–5. That's the handoff's "every loggable
  item resolves to at least one usable definition", enforced per serving
  rather than per food.

### Cooked yield example

Ingredients sum to 1,200 g raw, 1,800 kcal; cooked yield 950 g.
`g` serving: 1,800 ÷ 950 × 100 = **189.5 kcal / 100 g cooked**. Logging 250 g
of it gives 473.7 kcal, `source = RECIPE_CALCULATED`, `grams = 250`.

---

## 6. Search and family-first logging

- The search index holds Families **and** Foods. A family hit shows "Oreo
  (3 kinds)"; picking it logs `default_food_id` with its default serving and
  offers a variant switch on the serving screen.
- Ranking may use per-user usage counts (as today) and global popularity, but
  **popularity never changes identity or nutrition**, only order.
- Voice matching (`matching.py`) moves to the same index. `ServingUnit.aliases`
  replace its hard-coded unit table, and `gram_weight` replaces the
  "estimated grams" guesswork when a spoken unit matches.

---

## 7. User variations

A private change to a public food or recipe is a **new USER-scoped Food with
`based_on_id`** pointing at the original:
- It copies the original at creation (servings, recipe ingredients), then
  diverges freely.
- Search shows the user's variation in place of the original for that user
  (same family slot), with "based on …" in taxonomy mode.
- When the original changes, offer "update from source?" via
  `based_on_id` + `updated_at`. Never auto-merge.
- **Submitting** a variation to the public catalog creates a PUBLIC/PENDING
  copy; the user's own record keeps `scope = USER`.

---

## 8. Moderation units

Each of these is approved or rejected **on its own**, using its own envelope:
Food, FoodServing, NutritionProfile (a correction is a new profile that
supersedes the old one once approved), Package, UpcMapping, Family /
Category membership, and recipe definitions.

A nutrition correction is a PENDING profile with `evidence`. Approving it
sets the old profile `SUPERSEDED` and repoints `core_nutrition_id`. Existing
diary entries are untouched (§4.9).

The contribution points ledger hangs off these approvals (one immutable
`points_transaction` per approved unit: `{user, unit_type, unit_id, points,
reason, approved_by, reversed_by?}`). The ledger is specced with the
contribution system, not here.

---

## 9. UPC ingestion pipeline

```
scan UPC
  → UpcMapping (APPROVED)? ──yes──▶ Package → food / serving picker
  → no: raw UPC record (immutable table)
        → candidates = deterministic search over Foods (core first, then approved catalog)
        → score: normalized name + brand tokens, flavor/variant words,
                 per-100 g nutrition distance, serving size similarity
        → high confidence & existing Package  → attach UPC to it        (PENDING or auto by threshold, TBD)
        → high confidence & Food only        → new Package(contents=[that Food]) + mapping
        → uncertain                          → admin review queue
        → nothing                            → PENDING Food + Package candidates from the raw record
```

- Never merge two existing Foods or Families automatically. Only attach new
  Packages or UPCs to existing ones.
- Per-100 g distance (for example, normalized L1 distance across kcal, fat,
  carbs and protein) is the strongest identity signal. Package weight is the
  weakest.
- No AI in this path. If AI is ever used, it gets one raw record plus a few
  candidates, never the catalog.

---

## 10. Migrating today's data

| Today | Becomes |
|---|---|
| Catalog / user food `{id, name, servings[]}` | Food, same `id`; `kind = GENERIC`; scope SYSTEM (USDA), PUBLIC (approved files) or USER |
| Its `g` serving (quantity 100 or otherwise) | `core_nutrition` PER_100G, normalized to 100 g, plus a `g` FoodServing (`amount 1`, `gram_weight 1`) |
| Each other serving `{name, quantity, …nutrients}` | FoodServing (unit matched or created from `name`, `amount = quantity`). If a `g` serving exists, back-solve `gram_weight` from calories (flagged `estimated`) and keep the original values as `nutrition_override` until reviewed |
| Food with no `g` serving | Each serving keeps its values as `nutrition_override`; no core (resolution step 1/4) |
| Recipe `{type: recipe, ingredients, servingsCount, servings}` | Food `kind = RECIPE`; ingredients' `foodId` + `servingName` resolved to `food_serving_id` where possible; existing snapshots kept as `snapshot`; Total weight → `cooked_yield_g` |
| `s3/*-upc-mappings.json` | Package (single food) + UpcMapping, status APPROVED, provenance `MANUAL` |
| Diary entries | Unchanged, read as `schema 1`. Optionally backfill `food_serving_id` by matching `foodId` + `servingName` |
| `lastServings` / `usageCounts` (keyed by food ID + serving name) | Re-keyed to `food_serving_id` |
| Families / categories | Don't exist yet. Created gradually by contributors; nothing requires them to log |

The migration has to be **idempotent and lossless**: original values stay as
overrides until a person approves a derived core.

---

## 11. Storage options (open)

The model is relational (many-to-many categories, package contents, recipe
graphs, moderation queries), which points to **PostgreSQL for the catalog**.
Two layouts to decide between:

- **Postgres catalog + Dynamo user data.** The catalog (Category, Family,
  Food, FoodServing, NutritionProfile, Package, UpcMapping, moderation) lives
  in Postgres. User-scoped records (USER foods and recipes, diary,
  preferences) stay in today's encrypted Dynamo partitions, which already
  sync well. Devices keep downloading a **compiled catalog snapshot**
  (today's manifest + JSON files, generated from Postgres), so logging stays
  offline-first.
- **All Dynamo.** Possible with adjacency-list items (`FOOD#id` /
  `SERVING#id`, `FAMILY#id` / `FOOD#id`, GSIs for UPC and status), but
  moderation queues, "all variants in category X" and recipe graph checks get
  awkward.

Either way, the device-side shape is a **flattened, resolved catalog**: Foods
with their FoodServings and pre-resolved per-serving nutrition, so the phone
doesn't need the resolution engine to log. Taxonomy mode fetches the full
graph on demand.

---

## 12. Open questions

1. Postgres + Dynamo split vs all Dynamo (§11).
2. Can a Package contain Packages (a case of 6 variety packs)? The proposal
   is to allow it in the schema (`contents[].package_id`) but not in the
   first UI.
3. Auto-approve threshold for high-confidence UPC → existing Package
   attachments, or always review?
4. Does a family-level search hit log the default variant immediately, or
   always ask?
5. Which nutrients are in the registry at launch (just the macros plus
   caffeine and alcohol as today, or the full label panel)?
6. Does display rounding follow the source precision everywhere, or only in
   taxonomy mode?
7. Liquids: is `PER_100ML` a first-class core basis, or is everything
   normalized to grams via density?
8. How a user's variation displaces the original in search when the original
   later gets a better approved version.
9. Keep `ESTIMATE` as a Food kind, or make voice and guesstimate entries
   catalog-less diary entries (`food_id: null`, as today)?
