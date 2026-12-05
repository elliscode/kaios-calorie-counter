# Food Chain — Food Data Model (planning draft)

**Status:** plan only, nothing implemented. Written 2026-12-03; storage
layout decided 2026-12-05 (§1a).
**Scope:** the catalog (what foods *are*), nutrition, and how logging turns a
food into a diary entry. Storage is decided in §1a. Product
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

## 1a. Decided: storage layout (stage 1)

Stage 1 is getting rid of the bundled JSON core-food catalog that phones
download today. The rule for where data goes:

> **Things go in the food table. Relationships between things go in files.**

**Two tables, split by who can see the data:**

| Table | Holds | Visible to |
|---|---|---|
| **App table** (today's calorie-counter table) | Everything personal: your own foods and recipes (Grandma's bathtub mayonnaise), diary, preferences, last-used servings, plus pending submissions | Only the owner (encrypted per user, synced as today) |
| **Food table** (new) | Only global foods everyone can see: USDA, branded, approved community foods and recipes, categories, families, packages | Everyone |

The organization files (lineage, `upc_map`, aliases, search index) describe
**only the food table**. Personal foods never appear in them or in global
search. A personal recipe can use global foods as ingredients (by ID), but
nothing global ever points at a personal food. A personal food only reaches
the food table if its owner submits it and it's approved; the approved copy
is a new global row, and the personal original stays in the app table.

### The food table (DynamoDB)

A new table, separate from the calorie-counter table and keyed by `id` only
(no sort key), like today's UPC table. It holds **one row per thing that has
an identity**, with a `kind` attribute; everything else is ordinary dynamic
Dynamo attributes, so fields can be added later without migrations.

| `kind` | What it is | What's on the row |
|---|---|---|
| `food` | Anything loggable: USDA foods, branded products, approved community foods | Name, brand, core nutrition, **servings embedded as a list**, the §3 envelope |
| `recipe` | A food made of other foods | Same as `food`, plus its **ingredients and cooked yield embedded** (they define the recipe; change them and it's a different food) |
| `category` | "Sandwich cookie" | Name, description, suggested serving units. Small |
| `family` | "Oreo" | Name, brand, `default_food_id`. Small |
| `package` | "Oreo Family Size" | Name, net weight, contents |

- **Servings live inside their food row**, each with a short key that never
  changes within that food. The serving ID the diary, UPC map and recipe
  ingredients point at is `{foodId}:{servingKey}`. Servings are small and
  always read with their food, so separate rows would only add reads.
- **Nutrition profiles are embedded too** (core nutrition, serving overrides,
  a recipe's calculated and override profiles). An approved correction
  replaces the embedded profile; the previous one is kept in the row's
  provenance history rather than as a row of its own.
- **Categories and families are rows** even though they're small, so they
  have stable IDs that the organization files, contributions and points can
  point at.
- **IDs:** new rows get a random base62 string (`[a-zA-Z0-9]`, 22–32
  characters). **Existing IDs are kept exactly as they are**, hyphens
  included: diary entries, recipe ingredients, last-used servings and usage
  counts all reference today's UUIDs. The column only has to be a unique
  string.
- Every lookup is a `GetItem` (or `BatchGetItem`) by ID. Nothing in the
  table is queried by anything other than ID.

### Organization files

Every edge between rows (who belongs to what, what a barcode means, what
something is also called) lives in files, **not in Dynamo**. Each is its own
compressed file in S3, the same pattern as today's `output_search_index.pkl`
(56 MB, about 1.5 s to load). How they're loaded and changed is in "Lambda
lifecycle" below.

| File | Key → value |
|---|---|
| `categories` | category ID → { parent ID, family IDs, generic food IDs } |
| `families` | family ID → { category IDs, variant food IDs } |
| `packages` | package ID → { contents: [{ food ID, servingKey, count }] } |
| `upc_map` | normalized GTIN-14 → { package ID or food ID, servingKey, quantity } |
| `aliases` | food/family ID → extra search names |
| `serving_units` | the shared ServingUnit vocabulary (§4.4) |
| `search_index` | tokenized names → IDs, for foods and families (replaces today's pickle) |
| `popularity` | food ID → global usage score (ranking only, §6) |

Why files rather than Dynamo for these:
- "Every variant in this family", "every family in this category" and
  "what's in this package" each need a GSI or adjacency-list tricks in
  Dynamo. In memory they're dictionary lookups.
- Reorganizing (moving 200 foods into a new category) is rewriting a file,
  not hundreds of writes. With S3 versioning on, a bad change rolls back by
  restoring the file's previous version.

### Lambda lifecycle: load once, write through, eventually consistent

1. **Load at cold start.** When a Lambda execution environment starts (module
   import, before the first request), it loads every organization file
   (`upc_map`, `families`, `categories`, `packages`, `aliases`,
   `serving_units`, `search_index`, `popularity`) into memory, and keeps
   them for the life of that environment. Requests only ever read the
   in-memory copies.
2. **Permanent changes edit the files.** When something changes for good
   (an approval adds a food to a family, a UPC is mapped, a package is
   defined), the Lambda handling it writes the change to the affected
   file(s) in S3.
3. **No reload.** Neither the environment that made the change nor any other
   warm environment reloads. Each keeps serving the copy it loaded at its own
   cold start, and **picks up changes at its next cold start**. Changes
   propagate eventually: new environments see them immediately, old ones as
   Lambda recycles them.

This keeps requests fast and simple (no per-request S3 reads, no cache
invalidation) at the cost of a staleness window, which is fine for catalog
organization: nobody needs a new family grouping visible within seconds.
Consequences worth designing for:

- **Edits are read-modify-write against S3, never against memory.** An
  environment's in-memory copy may be hours old, so writing it back would
  undo every change made since it loaded. A change re-reads the current file
  from S3, applies just that change, and writes it back.
- **Concurrent edits use conditional writes.** Two approvals at the same
  moment must not overwrite each other: write with `If-Match` on the ETag
  just read, and on a conflict re-read and re-apply. (Volume is low, so
  conflicts are rare, but a lost UPC mapping would be silent.)
- **The editor doesn't see its own change** until a cold start. An admin who
  approves a food and immediately scans its barcode may get the old answer.
  Expected behaviour, not a bug.
- **Food rows are not eventually consistent.** Rows in the food table are
  read with `GetItem` per request, so a changed row (corrected nutrition) is
  visible at once. Only the relationships in files lag.
- **One file per concern,** so a change rewrites only what it touches. A new
  UPC mapping rewrites `upc_map`, not the search index.

### Where edits come from

1. **User-owned foods and recipes stay in the calorie-counter table**,
   encrypted per user and synced exactly as today, while they're private or
   waiting for approval. They are never in the food table in that state.
2. A submission or correction is a pending item in the calorie-counter
   table, like `submitted_food` today.
3. **On approval**, the food is copied into the food table as a shared row,
   and its lineage (category, family, package, UPCs, aliases, search
   entry) is written into the organization files, as described above.
4. The files in S3 are the source of truth. There's no separate build step;
   S3 versioning keeps the history.

### The UPC table goes away

- The roughly 450K branded USDA records become `food` rows, flagged
  `source: usda_branded, status: unreviewed`. Many are near-duplicates; the
  first import is one row per record anyway, and families and merges happen
  later in the organization files (never auto-merge, §9).
- Barcode → food mappings move to `upc_map`.
- The raw USDA jsonl stays in S3 as the immutable original, for
  re-deriving. It is not a lookup table.
- The UPC table is deleted after the cutover.

### The phone: no offline search

- Search and barcode lookup are **online only**, served by the Lambda from
  its in-memory organization files.
- The phone keeps a **cache of the last 250 distinct foods logged**, ordered
  by when each was last logged, plus all of the user's own foods and
  recipes. Most people eat the same things, so that covers re-logging, the
  Recent list and Speak matching against familiar foods.
- The cache is filled from diary logs: logging a food puts its full row in
  the cache and pushes out the oldest. It's refreshed by fetching full rows
  by ID (`BatchGetItem` through the API).
- Diary history never needs the catalog, because entries are snapshots
  (§4.9).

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

**Where each entity is stored (§1a):** Category, Family, Food (including
recipes) and Package are rows in the food table. FoodServing and
NutritionProfile are embedded inside their food's row. UpcMapping and
every arrow in the diagram above that isn't "contains its own
servings/ingredients" are entries in the organization files. ServingUnit is
a shared vocabulary file (`serving_units`). Field names in §4 are the logical
model; where a field below is an ID pointing at another thing (for example
`family_id`, `category_ids`), it lives in the files, not on the row.

---

## 3. Common fields (every catalog record)

Every Category, Family, Food, FoodServing, Package, UpcMapping and
NutritionProfile carries the same envelope, so ownership, moderation and
provenance work the same way on each part independently. (For embedded parts
like a FoodServing, the envelope is a field on the embedded object; for
UpcMapping it's on the entry in the `upc_map` file.)

| Field | Type | Notes |
|---|---|---|
| `id` | string | Random base62 for new records. Existing UUIDs (v5 USDA, v4 user) are kept unchanged (§1a, §10) |
| `scope` | `SYSTEM` \| `PUBLIC` \| `USER` | Who it belongs to. SYSTEM = seeded source data (USDA); PUBLIC = community catalog. **USER records live in the calorie-counter table**, encrypted per user, until approved; the food table only ever holds SYSTEM and PUBLIC rows (§1a) |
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
multiplier"). Stored **embedded in its food's row** as a list (§1a);
ServingUnit is the `serving_units` organization file.

| Field | Notes |
|---|---|
| `key` | Short key, unique and never reused within the food. The full serving ID is `{foodId}:{key}`, referenced by diary entries, `upc_map`, recipe ingredients and last-serving memory |
| `food_id` | Implicit: the row it's embedded in |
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

An entry in the `upc_map` organization file. **Not a table** (§1a).

| Field | Notes |
|---|---|
| `upc` | Normalized GTIN-14 string. Store zero-padded so UPC-A, EAN-13 and GTIN-14 of the same item compare equal |
| `package_id` | → Package, or a food ID directly for the common single-food case |
| `default_food_serving_id` | Optional pre-selected serving (`{foodId}:{key}`) and quantity (today's `servingName` / `servingQuantity`) |
| `raw_source_ref` | Pointer into the immutable raw USDA jsonl in S3 (`fdc_id`, publication date) |
| `match` | `{ method, confidence, matched_on: ["name", "brand", "per100g", "serving"] }` |
| envelope | `provenance.approved_by` etc., kept on the entry. Only approved mappings are in `upc_map`; uncertain matches wait as pending review items in the calorie-counter table |

The raw USDA jsonl stays read-only. Matching writes only to the
organization files (approved mappings, read-modify-write as in §1a) and to
pending review items in the calorie-counter table.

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

- **Search is server-side only**, from the `search_index` file the Lambda
  loaded at cold start (so a newly approved food shows up in search once
  environments recycle, §1a); there's no offline search. The phone's offline set is the
  last-250-foods cache plus the user's own foods and recipes (§1a), which
  can be searched locally as a quick first pass before the server answers.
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
  → upc_map (in memory since cold start)? ──yes──▶ GetItem package/food row → food / serving picker
  → no: raw USDA record (looked up in the immutable source while importing, not at scan time)
        → candidates = deterministic search over Foods (core first, then approved catalog)
        → score: normalized name + brand tokens, flavor/variant words,
                 per-100 g nutrition distance, serving size similarity
        → high confidence & existing Package  → attach UPC to it        (PENDING or auto by threshold, TBD)
        → high confidence & Food only        → new Package(contents=[that Food]) + mapping
        → uncertain                          → admin review queue
        → nothing                            → PENDING Food + Package candidates from the raw record
```

- After the stage 1 import, every raw branded record already has a food row
  and a `upc_map` entry, so the "no" branch mostly runs offline as a cleanup
  job (attaching duplicate rows to one family, building packages), not on
  scan. Its results are edits to the organization files, never writes
  to a UPC table.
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
| USDA foundation/survey foods and approved-food files (`s3/*.json`, listed in `manifest.json`) | Food rows in the food table, same `id`; `kind = GENERIC`; scope SYSTEM (USDA) or PUBLIC (approved files) |
| User foods and recipes (`user_food#` / `user_recipe#`) | **Stay in the calorie-counter table** (USER scope), converted to the new shape in place; they only move to the food table if submitted and approved |
| UPC table (about 454K branded records) | One food row each, `source: usda_branded, status: unreviewed`, plus a `upc_map` entry each. **Delete the table after the cutover** |
| `manifest.json` + the phone's catalog download | Retired. The phone keeps the last-250 cache instead (§1a) |
| Search pickle (`output_search_index.pkl`) | Rebuilt once as the `search_index` organization file, over all food and family rows; edited in place after that |
| Its `g` serving (quantity 100 or otherwise) | `core_nutrition` PER_100G, normalized to 100 g, plus a `g` FoodServing (`amount 1`, `gram_weight 1`) |
| Each other serving `{name, quantity, …nutrients}` | FoodServing (unit matched or created from `name`, `amount = quantity`). If a `g` serving exists, back-solve `gram_weight` from calories (flagged `estimated`) and keep the original values as `nutrition_override` until reviewed |
| Food with no `g` serving | Each serving keeps its values as `nutrition_override`; no core (resolution step 1/4) |
| Recipe `{type: recipe, ingredients, servingsCount, servings}` | Food `kind = RECIPE`; ingredients' `foodId` + `servingName` resolved to `food_serving_id` where possible; existing snapshots kept as `snapshot`; Total weight → `cooked_yield_g` |
| `s3/*-upc-mappings.json` | Folded into `upc_map` (approved entries, provenance `MANUAL`); these win over the USDA-derived entry for the same UPC |
| Diary entries | Unchanged, read as `schema 1`. Optionally backfill `food_serving_id` by matching `foodId` + `servingName` |
| `lastServings` / `usageCounts` (keyed by food ID + serving name) | Re-keyed to `food_serving_id` |
| Families / categories | Don't exist yet. Created gradually by contributors; nothing requires them to log |

The migration has to be **idempotent and lossless**: original values stay as
overrides until a person approves a derived core.

---

## 11. Storage (decided)

See §1a for the full layout. In short:

| Data | Where |
|---|---|
| Shared foods, recipes, categories, families, packages (SYSTEM / PUBLIC) | **Food table** (DynamoDB, PK `id` only), servings and nutrition embedded |
| Relationships: categories, families, packages, `upc_map`, aliases, serving units, search index, popularity | **Organization files** in S3 (one per concern, versioned), loaded into Lambda memory at cold start and edited in S3 without reloading (§1a) |
| User foods and recipes (USER, private or pending), diary, preferences, submissions, moderation queue | **Calorie-counter table**, as today (encrypted per user where it is today) |
| Raw USDA branded data | Immutable jsonl in S3, for re-deriving only |

Postgres was considered for the relational parts and dropped: keeping
relationships in in-memory files gives the same easy queries
without running a database.

The phone gets rows **pre-resolved** for logging: each food in its cache
carries its servings with nutrition already worked out, so the phone doesn't
need the resolution engine (§5) to log. Taxonomy mode fetches the full rows
and relationships on demand.

---

## 12. Open questions

1. Cold-start budget once every organization file loads at startup:
   `search_index` over all ~460K food rows (today's pickle is 56 MB and loads
   in about 1.5 s) plus `upc_map` (an estimated 10–20 MB compressed) and the
   rest. Load them in parallel? Load rarely-used files lazily on first use?
2. Does the last-250 cache sync across a user's devices (derived from the
   synced diary, so it could be rebuilt on each device), or is it per device?
3. Is "until the environment recycles" an acceptable staleness bound, or
   should an environment reload its files once they're older than some
   maximum age (say 24 h)? Warm environments can live for hours.
4. Rewriting `search_index` (tens of MB) on every approval is fine at today's
   volume. If approvals get frequent, batch them (approve many, write
   once)?
5. Can a Package contain Packages (a case of 6 variety packs)? The proposal
   is to allow it in the schema (`contents[].package_id`) but not in the
   first UI.
6. Auto-approve threshold for high-confidence UPC → existing Package
   attachments, or always review?
7. Does a family-level search hit log the default variant immediately, or
   always ask?
8. Which nutrients are in the registry at launch (just the macros plus
   caffeine and alcohol as today, or the full label panel)?
9. Does display rounding follow the source precision everywhere, or only in
   taxonomy mode?
10. Liquids: is `PER_100ML` a first-class core basis, or is everything
   normalized to grams via density?
11. How a user's variation displaces the original in search when the original
    later gets a better approved version.
12. Keep `ESTIMATE` as a Food kind, or make voice and guesstimate entries
   catalog-less diary entries (`food_id: null`, as today)?
