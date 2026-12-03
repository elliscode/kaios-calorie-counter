# Food Chain — Product & Architecture Handoff

**Working product name:** Food Chain — Calorie Counter  
**Date:** December 3, 2026  
**Status:** Product direction and architecture planning; implementation details still evolving.  
**Companion doc:** [2026-12-03-food-data-model.md](2026-12-03-food-data-model.md) turns sections 4–8 into a field-level data model plan.

---

# 1. Product Overview

Food Chain is a cross-platform food and nutrition logging application being redesigned from an existing KaiOS calorie-tracking app.

The goal is to build a high-quality food logging experience with a sophisticated, structured food catalog, accurate nutritional information, and exceptionally convenient logging tools.

The intended audience is people who have already tried conventional calorie-tracking apps and want something better: easier logging, cleaner food data, better food identification, and less friction.

The application should eventually support Android and iOS, rather than being tied to KaiOS.

The developer intends to use the redesigned application privately with their wife for several months before considering a public release.

## Core product philosophy

**Food Chain doesn't tell you what to eat. It helps you understand what you ate.**

The application is about knowledge, not judgment.

It is not intended to be:
- A weight-loss coach.
- A dieting program.
- A fitness competition.
- A body-weight management system.
- A system that judges food choices.
- A motivational application that pressures people to meet arbitrary nutritional targets.

Users are responsible for determining their own nutritional goals.

For example, TDEE calculations are deliberately excluded. Users who want to calculate their energy requirements can do so independently.

The application focuses on accurately recording food consumption and presenting useful nutritional information.

---

# 2. Branding and Identity

## Working name: Food Chain

The current working name is:

**Food Chain — Calorie Counter**

The name has two useful meanings:
1. The biological food chain.
2. The relationships and lineage between foods in the application's taxonomy.

The name is tentative, but the developer likes it and has not identified another calorie-tracking product using the same name. Trademark and app-store availability have not been formally verified.

## Brand principles

- No judgment.
- No good foods or bad foods.
- No guilt messaging.
- No moralizing nutritional information.
- No pressure to lose weight.
- No punishment for exceeding a calorie target.
- Knowledge and accuracy over dietary outcomes.

The product should feel approachable, playful, and informative.

## Potential brand statement

> Food Chain doesn't tell you what to eat. It helps you understand what you ate.
>
> No good foods. No bad foods. No judgment. Just better information.

## Visual identity

The current mascot concept is a pixel-art pizza slice inspired by classic arcade characters, eating apples.

The intended visual direction is playful, retro, and game-inspired.

The developer particularly likes the idea of creating the pixel art personally using an iPad pixel-art editor.

The mascot should make the application memorable without making the product feel like a children's game.

---

# 3. User Experience and Application Philosophy

## Simple mode and taxonomy mode

A major UX concept is separating ordinary food logging from the underlying complexity of the food database.

### Simple mode (default)

The application should behave like a conventional calorie tracker.

Users should not need to understand the internal taxonomy.

For example, a diary entry should primarily display:

- Food variant name.
- Serving description.
- Quantity.
- Calories and nutritional information.

The user should not have to think about families, packages, provenance, ownership, or database relationships.

### Taxonomy mode (advanced setting)

Introduce an optional advanced setting:

**Show Food Taxonomy**

When enabled, expose the underlying structure and relationships.

Depending on the screen, this may include:
- Category.
- Family.
- Variant.
- Package.
- Serving.
- Recipe.
- Nutritional calculation source.
- Provenance.
- Ownership.
- Approval status.
- Relationships to other food entities.

This mode serves advanced users and community contributors.

It also creates an opportunity to use the same application as the food catalog contribution interface, rather than building a completely separate contributor application.

The setting should not change the underlying food data or logging behavior. It only changes how much information is exposed.

---

# 4. Food Taxonomy

> Field-level detail for this section and sections 5–8 is in
> [2026-12-03-food-data-model.md](2026-12-03-food-data-model.md).

The food catalog is one of the most important architectural components.

The developer specifically wants to avoid the messy, duplicated, inconsistent food databases found in conventional calorie-tracking applications.

The database should represent actual food identities and relationships rather than treating every barcode or package as a separate food.

## Core concepts

### Category

A broad classification of food.

Examples:
- Sandwich cookie.
- Potato chip.
- Breakfast cereal.
- Soft drink.
- Cheese.

Categories classify families.

### Family

A recognizable food or product identity.

Examples:
- Oreo.
- ShopRite Sandwich Cookies.
- Lay's Classic Potato Chips.

A family groups related variants.

### Variant

A specific formulation or meaningful identity within a family.

For example:

Oreo:
- Original.
- Double Stuf.
- Golden.
- Thins.
- Seasonal variants.

A formulation difference may justify a new variant.

A different package size generally does not.

### Package

A commercial product or package configuration.

Examples:
- Family-size Oreo box.
- Six-pack of individual snack bags.
- Variety pack.
- Gingerbread house kit.

Packages are important because barcodes identify purchasable products, not necessarily individual food identities.

A package may contain:
- One variant.
- Multiple variants.
- Products from multiple families.
- Multiple components that are not individually represented as finished foods.

Package support should be part of the architecture even if implementation is deferred.

### Serving

A measurement or quantity through which food can be logged.

Examples:
- 3 cookies.
- 34 grams.
- 1 cup.
- 1 package.
- 1 serving.

Servings are reusable references.

A serving ID may be referenced by multiple concepts, including:
- Foods.
- Variants.
- Families.
- Categories.
- Recipes.

Do not assume servings only belong to one food entity.

### Recipe

A composition of ingredients and/or other recipes.

Examples:
- Homemade pizza.
- Chocolate chip cookies.
- A prepared meal.
- A custom food preparation.

Recipes may reference unrelated foods and nested recipes.

Nested recipes are supported. In the current implementation a nested recipe is copied into the recipe that uses it rather than linked live, which is what keeps it safe from loops; the new model links ingredients live (with a copy for calculation), so it needs an explicit cycle check on save.

## Important architectural principle

These concepts do not form one rigid parent-child tree.

They are related entities with references.

For example:
- Category classifies families.
- Family groups variants.
- Variant has servings.
- Package contains variants from potentially unrelated families.
- Recipe contains ingredients and nested recipes.
- Serving IDs can be reused by multiple entities.

Avoid forcing all relationships into a single hierarchy.

---

# 5. Barcode and Package Resolution

A barcode identifies a commercial package.

It does not necessarily identify a single food variant.

Example:

A Drumstick variety pack UPC might resolve to a package containing multiple Drumstick variants.

A gingerbread house kit could contain:
- Gingerbread panels.
- Icing.
- Gumdrops.
- Decorative candy.

The package should represent its actual commercial contents.

The application might offer the user the option to log the entire kit as a meal or create a user-owned recipe from its contents.

Do not automatically convert every commercial package into a permanent recipe.

## UPC ingestion and deduplication

The existing UPC source contains approximately 450,000 raw entries, with substantial duplication.

The original raw dataset should remain immutable.

Create a separate canonical mapping layer rather than trying to clean and rewrite the original source.

### Proposed matching workflow

1. Scan a barcode.
2. Retrieve the raw UPC record.
3. Search existing core foods first.
4. Search the approved shared catalog.
5. Compare normalized product name, brand, flavor, variant, nutrition per 100g, and serving information.
6. If a package match exists, attach the UPC to that package.
7. If no package exists but a high-confidence variant match exists, create a package linked to the existing variant.
8. If the match is uncertain, send it to an administrative review queue.
9. If no suitable match exists, create a pending package or variant candidate.

Do not automatically publish uncertain records.

### Matching principles

- Normalized names are useful but insufficient alone.
- Brand and flavor matter.
- Nutrition per 100g is a useful comparison.
- Serving size is useful supporting evidence.
- Package weight is less important than nutritional identity.
- Never automatically merge existing canonical entities based on weak matching.

Attaching a new package or UPC to an existing variant is generally safer than merging two existing variants.

Preserve:
- Provenance.
- Match method.
- Confidence.
- Approver.
- Source identifiers.

AI should not receive the entire food database for matching. Prefer deterministic matching and similarity scoring.

---

# 6. Universal Food and Nutrition Model

The application should follow one important principle:

**Food is food, regardless of how it was created or where it came from.**

A packaged food, homemade food, recipe, USDA food, scanned food, estimated food, or user-created food should all be representable by the same general food model.

Avoid building separate incompatible nutrition systems for different food sources.

## Nutrition definitions

Nutrition may be defined at multiple levels.

### Core food nutrition

Optional baseline nutritional values for a defined quantity or standard basis.

Typically, the preferred canonical representation is per 100g, or an appropriate liquid basis where necessary.

### Serving nutrition

A serving may:
- Reference core nutrition through a multiplier.
- Provide an explicit nutritional override.
- Have its own nutritional definition.

A serving override must not silently modify the underlying food.

### Recipe nutrition

Recipe nutrition may be calculated from ingredients.

It may also have a manually supplied nutritional override.

If both calculated and manually supplied nutrition exist:
- The explicit override is authoritative.
- Calculated values remain available for comparison.

## Nutrition resolution

Nutrition resolution must be deterministic and explicit.

Candidate calculation sources:

| Source | Meaning |
|---|---|
| CORE | Uses core food nutrition |
| SERVING_OVERRIDE | Uses explicit serving nutrition |
| RECIPE_CALCULATED | Calculated from recipe ingredients |
| RECIPE_OVERRIDE | Explicit recipe nutrition |
| ESTIMATED | Estimated nutritional values |

The exact precedence and edge cases should be documented before implementation.

Minimum requirement:

Every loggable item must resolve to at least one usable nutritional definition.

Foods without usable nutrition cannot be logged.

## Cooked recipe yield

Recipe ingredients may have a different total weight before and after cooking.

Store final cooked yield separately from raw ingredient weight.

Example:

- Total ingredient weight: 1,200g.
- Final cooked weight: 950g.
- Total calculated calories: 1,800 kcal.

Result:

1,800 / 950 × 100 = approximately 189.5 kcal per 100g.

This lets users log an actual cooked portion rather than relying on raw ingredient weight.

## Nutrition precision and source accuracy

Do not confuse precision with accuracy.

Nutrition labels use rounding.

Example:

A 2.85oz beef jerky package may say:
- 80 calories per 1oz serving.
- 3 servings per package.

Multiplying the rounded serving value by actual package weight produces 228 calories, while multiplying the label's stated serving count produces 240 calories.

The actual unrounded nutritional value may be unknowable.

Preserve:
- Source values exactly as printed.
- Canonical nutritional values.
- Source precision.
- Whether the values are estimated or directly sourced.
- Serving-level overrides where necessary.

Do not pretend rounded label values are more accurate than they are.

The developer likes the European-style per-100g presentation, while recognizing that per-100g values can also be rounded.

---

# 7. Diary Entries and Historical Snapshots

The food catalog is mutable.

The developer deliberately does not want full catalog versioning or food history.

For example, an Oreo manufactured in 1985 may have a different nutritional formulation from an Oreo manufactured in 2025. The application is not intended to reconstruct every historical food formulation.

Instead, diary entries are independent snapshots.

## Diary snapshot requirements

When food is logged, the diary entry should store its own:
- Food name.
- Serving name.
- Serving quantity and unit.
- Serving UUID reference.
- Multiplier.
- Calories.
- Macros.
- Micros.
- Other relevant nutritional values.

The serving UUID maps to the atomic entry for a food: a serving plus its multiplier.

Preserve this model.

The diary snapshot must be self-contained. It must never depend on looking up the current food catalog to reconstruct historical nutrition.

### Editing an existing diary entry

When an old diary entry is edited:
1. Resolve the current food using its stable ID.
2. Display the current food definition.
3. Allow the user to modify the entry.
4. When saved, update the diary snapshot.

The old snapshot remains unchanged until the user explicitly edits and saves it.

### Why this design matters

- Catalog updates do not rewrite historical diary entries.
- No cascading updates are needed.
- Historical totals remain stable.
- No catalog version migrations are required.
- Food taxonomy can evolve independently.
- Diary reads do not require complex joins.

This denormalization originally arose from DynamoDB constraints but is now considered a desirable architectural decision.

Do not introduce catalog versioning unless the product requirements change.

---

# 8. Ownership, Approval, and User Variations

Ownership and approval should be separate dimensions.

## Ownership / scope

Potential values:

- SYSTEM
- PUBLIC
- USER

User-owned records should also preserve the relevant user ID.

## Approval status

Potential values:

- PENDING
- APPROVED
- REJECTED
- SUPERSEDED

These dimensions should be independent.

For example:
- A user-owned food can be immediately usable without approval.
- A public food can be pending approval.
- A system food can be approved.
- A user can submit a personal food to the shared catalog without changing its original ownership.

Moderation should be applied independently to components:
- Food.
- Serving.
- Recipe.
- Barcode mapping.
- Nutrition correction.
- Package.
- Variant.
- Other catalog relationships.

## User variations

Users should be able to customize public recipes privately.

Example:
- Public recipe uses butter.
- User replaces butter with olive oil.
- User changes cooking time.
- User supplies their own final cooked weight.

A possible implementation is a separate user-owned Food or Recipe with a `based_on_food_id` reference.

This is preferable to directly modifying the public source.

The exact variation model remains to be finalized.

---

# 9. Community Food Catalog and Contributions

A major potential differentiator is a community-maintained food catalog.

Users can contribute improvements and receive points redeemable for Pro membership.

The goal is to encourage high-quality structured contributions rather than generating a massive database of unverified submissions.

## Contribution principles

- Reward approved improvements, not raw submissions.
- Reward completeness and correctness.
- Structured taxonomy contributions should earn more than basic unstructured submissions.
- Do not reward enabling taxonomy mode.
- Do not reward filling fields merely for the sake of filling them.
- Incorrect complex submissions should not receive rewards.

Basic submissions outside taxonomy mode require more manual curation, so they should earn fewer points.

## Example contribution types

Illustrative point values discussed previously:

| Contribution | Example points |
|---|---:|
| Basic food submission | 10 |
| Verified variant | 20 |
| Complete family | 40 |
| Package/barcode relationships | 25 |
| Recipe with cooked yield | 40 |
| Verified nutrition correction | 25 |
| Taxonomy completeness bonus | 30 |

These are examples only. Final reward values are not established.

## Pro membership rewards

Illustrative redemption levels:

| Reward | Example points |
|---|---:|
| 1 month Pro | 1,000 |
| 3 months Pro | 2,700 |
| 6 months Pro | 5,000 |

These also require calibration.

## Contribution safeguards

- Award points only after approval.
- Do not reward repeated trivial edits.
- Require evidence for nutrition corrections.
- No self-approval.
- Preserve an audit trail.
- Allow fraudulent contributions to have their points revoked.
- Consider trusted curator privileges later.

Points should use an immutable transaction ledger rather than relying only on a mutable balance.

The contribution system should eventually have reputation levels such as:
- Contributor.
- Food Scout.
- Food Expert.
- Trusted Curator.

---

# 10. Gamification: Logging Mastery Only

The developer has explicitly decided that gamification should focus on two things:

1. Accuracy and completeness of food logging.
2. Adoption of useful logging tools and features.

It must NOT reward:
- Weight loss.
- Weight gain.
- Eating less.
- Calorie restriction.
- Skipping meals.
- Hitting calorie targets.
- Specific food choices.
- Body weight or weight-loss speed.

This is a fundamental product requirement.

## Logging quality

The application may calculate a logging-quality indicator for each diary entry.

Potential progression:

- Basic food entry.
- Specific serving selected.
- Barcode-resolved product.
- Measured serving.
- Nutrition-label verified entry.

Precision and certainty must remain distinct.

For example, a voice entry can be accurate if the user provides sufficient detail. A nutrition label can contain rounded values even when photographed perfectly.

Do not equate the number of fields filled out with nutritional accuracy.

## Feature achievements

Possible achievements:

- Voice Commander — uses voice logging.
- Label Detective — photographs nutrition labels.
- Barcode Hunter — scans products.
- Precision Logger — consistently measures servings.
- Recipe Architect — creates recipes with meaningful nutritional composition.
- Food Cartographer — contributes structured catalog information.

These are ideas, not finalized achievement definitions.

## Meme-inspired progression ranks

The developer suggested internet-meme-inspired ranks.

A possible progression:

| Rank | Concept |
|---|---|
| Smooth Brain | Getting started |
| Wrinkle Brain | Building logging habits |
| Big Brain | Using advanced logging features |
| Galaxy Brain | Mastering the logging system |

Galaxy Brain as the top rank is particularly appealing.

The tone should be playful rather than judgmental.

Progression should be earned through logging mastery, not dietary outcomes.

---

# 11. Calorie Ranges Instead of Hard Targets

The developer is considering optional daily calorie ranges rather than conventional single-number targets.

The problem with traditional calorie targets is that they often create arbitrary pass/fail experiences.

For example, eating one extra potato chip should not cause an otherwise successful day to turn red.

A range provides more useful context.

Example:
- Lower boundary: 1,800 kcal.
- Upper boundary: 2,100 kcal.
- Logged consumption: 2,047 kcal.

The user is within their selected range.

Potential states:
- Below range.
- Within range.
- Above range.

These should be informational, not judgments.

Important:
- Calorie ranges are optional.
- Users can track food without setting any target.
- No red failure screens.
- No guilt messaging.
- No lost streaks for exceeding a target.
- No forced TDEE calculation.

The application should not dictate the user's range or imply that one range is appropriate for everyone.

---

# 12. Existing Application and Technical Context

The developer has an existing KaiOS calorie-tracking application.

Relevant existing work:

## Food data

- Uses USDA FoodData Central data.
- Existing dataset has been processed into a smaller JSON representation.
- Raw data was approximately 3.32GB with 459,797 rows.
- Processed representation was approximately 60MB, reduced to around 6MB with 5,431 entries in one iteration.
- A barcode lookup currently returns a product's name, servings, and nutrition from a UPC table in DynamoDB through Lambda; branded-product search uses a prebuilt index stored in S3.
- The developer has found the USDA dataset incomplete for practical food logging.

## Voice logging

A working voice logging flow has already been developed.

Current architecture:

1. Audio is recorded locally.
2. Audio is sent to the Gemini API with a prompt.
3. Gemini processes the audio and extracts food descriptions.
4. A separate API performs deterministic similarity matching against the food catalog.

A key design decision is to avoid sending the entire food database to an AI provider for every request.

AI handles speech interpretation and extraction. Conventional programming handles catalog matching.

This helps control token costs.

The developer is particularly cost-conscious about unnecessary AI usage.

## Development environment

The developer is an experienced software developer and is comfortable with:
- Backend APIs.
- Data modeling.
- AWS.
- Lambda.
- DynamoDB.
- PostgreSQL.
- Java and Python.
- Frontend development.

The architecture should be designed carefully, but implementation should proceed incrementally.

---

# 13. Recommended Implementation Priorities

The following is a proposed order, not a finalized project schedule.

## Phase 1 — Establish the data foundation

- Define canonical Food model.
- Define Category, Family, Variant, Package, Serving, and Recipe entities.
- Define relationships and identifiers.
- Define nutrition representation.
- Define deterministic nutrition resolution.
- Define ownership and approval metadata.
- Define diary snapshot structure.

This phase is the highest priority.

The developer specifically wants to avoid retrofitting the food database after users have accumulated significant data.

## Phase 2 — Food catalog and search

- Implement family and variant relationships.
- Implement serving references.
- Implement package model.
- Implement canonical UPC mapping.
- Implement deterministic matching.
- Implement pending review workflow.
- Implement family-first search behavior.

Search should support:
- Family results.
- Direct variant results.
- Default variant selection when logging a family.
- Ranking based on relevant usage and selection history.

Popularity may influence search ordering, but must never alter food identity or nutritional values.

## Phase 3 — Logging and diary

- Implement universal food logging.
- Implement nutrition resolution.
- Implement diary snapshots.
- Implement editing behavior.
- Ensure historical diary entries remain stable.
- Integrate barcode and voice logging.

## Phase 4 — Advanced taxonomy experience

- Add Show Food Taxonomy setting.
- Expose advanced relationships.
- Build contributor-facing workflows.
- Add provenance and approval details.
- Add moderation tools.

## Phase 5 — Community contributions

- Implement contribution submissions.
- Implement approval and rejection.
- Implement immutable points ledger.
- Implement reward redemption.
- Add reputation levels and trusted curator functionality later.

## Phase 6 — Gamification and brand polish

- Implement logging-quality indicators.
- Add feature achievements.
- Add meme-inspired ranks.
- Integrate the pixel-art identity.
- Add optional calorie ranges.

---

# 14. Explicit Decisions and Open Questions

## Established product decisions

- Food Chain is the current working name.
- The application is a food-logging tool, not a weight-loss coach.
- No TDEE calculator is planned.
- No good-food/bad-food classification.
- No gamification of weight or dietary outcomes.
- Logging accuracy and useful feature adoption are the gamification targets.
- Simple mode is the default.
- Advanced taxonomy mode is optional.
- Food identity is distinct from package identity.
- UPCs identify packages, not necessarily food variants.
- Recipes support nested composition.
- Nutrition can be calculated or explicitly overridden.
- Diary entries are self-contained snapshots.
- The food catalog is mutable without full version history.
- User-owned records can be used without public approval.
- Community contributions should be rewarded after approval.
- The raw UPC source should remain immutable.
- AI should not receive the entire food database for matching.

## Still open / requiring implementation decisions

1. Exact database schema and storage technology for the redesigned application.
2. Exact Food entity fields and identifier strategy.
3. Exact nutrition resolution precedence and fallback behavior.
4. Exact package composition representation.
5. Whether packages can contain nested packages.
6. Exact recipe variation implementation.
7. Exact taxonomy relationships and constraints.
8. Contribution scoring and Pro redemption economics.
9. Logging-quality scoring algorithm.
10. Final achievement and rank definitions.
11. Whether calorie ranges are included in the first release.
12. Final brand name and trademark/app-store verification.

Items 2–7 have a first proposal in [2026-12-03-food-data-model.md](2026-12-03-food-data-model.md).

---

# 15. Guiding Principle for Future Development

When evaluating a proposed feature, ask:

**Does this make food logging easier, more accurate, more informative, or more useful?**

If it does, it probably belongs in Food Chain.

If it primarily pressures users to lose weight, eat less, follow a particular diet, or feel guilty about food choices, it probably does not.

The product should make it easier for people to understand their nutrition without making assumptions about what they should do with that information.

**Food Chain: No judgment. Just knowledge.**
