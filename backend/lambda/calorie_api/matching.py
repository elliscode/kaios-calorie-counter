# Pure, dependency-free matching for /voice/log: turns one spoken item
# (from the Gemini step in voice.py) into a concrete food + serving +
# quantity, or a calorie guesstimate when nothing matches well enough.
# No AWS, no network — voice.py loads the candidate pools and hands them in,
# so everything here is unit-testable (backend/tests/test_matching.py).
#
# A spoken item looks like:
#   {"name": "jelly donut", "brand": None, "search_terms": "jelly donut",
#    "quantity": 1, "unit": "donut", "estimated_grams": 85,
#    "estimated_calories": 290}
#
# A food looks like the client's own food records:
#   {"id": ..., "name": ..., "type"?: "recipe",
#    "servings": [{"name": "cup", "quantity": 1, "calories": ...}, ...]}
# where each serving's nutrients describe `quantity` of `name` units.

from .text_match import tokenize, tokens_match

# Filler words a spoken description carries that never help find a food.
STOP_WORDS = {"a", "an", "the", "of", "with", "and", "on", "in", "some", "my", "plus", "w"}

# A match needs at least this share of the query's words present in the
# food's name, and an overall score at least this high (see relaxed_score).
MIN_COVERAGE = 0.66
MIN_SCORE = 0.45

# Results from the user's own foods/recipes win ties against the catalog —
# "my chili" should beat a catalog chili that scores about the same.
USER_POOL_BONUS = 0.1

# How far a matched food's calories may be from the model's estimate (either
# way) before the match is judged to be the wrong food — see match_item.
PLAUSIBLE_FACTOR = 2.0

# Absolute slack for the plausibility check below, so tiny numbers (black
# coffee at 2 cal vs an estimate of 5) don't count as "3x off".
CALORIE_SLACK = 50

# If a serving's resulting calories are off from the model's own estimate
# by more than this factor either way, and a gram-based alternative
# exists, trust the grams instead (catches e.g. "1 cup" chosen for a food
# whose "cup" serving is a wildly different size than what was eaten).
CALORIE_SANITY_FACTOR = 3.0

GRAMS_PER_OZ = 28.3495

# Spoken unit spellings -> the canonical form used to compare against a
# serving's name. Anything not listed just gets lowercased and singularized.
_UNIT_ALIASES = {
    "g": "g", "gram": "g", "grams": "g", "gr": "g",
    "oz": "oz", "ounce": "oz", "ounces": "oz",
    "fl oz": "fl oz", "fluid ounce": "fl oz", "fluid ounces": "fl oz", "floz": "fl oz",
    "cup": "cup", "cups": "cup", "c": "cup",
    "tbsp": "tbsp", "tablespoon": "tbsp", "tablespoons": "tbsp", "tbs": "tbsp",
    "tsp": "tsp", "teaspoon": "tsp", "teaspoons": "tsp",
    "serving": "serving", "servings": "serving",
    "donut": "doughnut", "donuts": "doughnut",
}


def query_tokens(text):
    return [t for t in tokenize(text or "") if t not in STOP_WORDS]


# Like text_match.tokens_match/match_score but tolerant of a word or two
# not being found — spoken descriptions are wordier than typed searches.
#   coverage  = share of query words found in the name (substring match,
#               same rule as the app's search)
#   tightness = share of the name's words that were matched — penalizes a
#               long, unrelated name that merely contains the words
# Returns (coverage, score).
def relaxed_score(q_tokens, name_tokens):
    if not q_tokens or not name_tokens:
        return 0.0, 0.0
    unique_name = set(name_tokens)
    matched = sum(1 for qt in q_tokens if any(qt in nt for nt in unique_name))
    coverage = matched / len(q_tokens)
    tightness = min(1.0, matched / len(unique_name))
    return coverage, coverage * (0.6 + 0.4 * tightness)


# Every food in `foods` good enough for `q_tokens`, as [(score, food)],
# best first. Ties keep pool order.
def ranked_in_pool(q_tokens, foods, bonus=0.0):
    ranked = []
    for food in foods:
        if food.get("deleted") or not food.get("servings"):
            continue
        coverage, score = relaxed_score(q_tokens, tokenize(food.get("name") or ""))
        if coverage >= MIN_COVERAGE and score + bonus >= MIN_SCORE:
            ranked.append((score + bonus, food))
    ranked.sort(key=lambda r: -r[0])
    return ranked


def canonical_unit(text):
    s = " ".join(tokenize(text or ""))
    if s in _UNIT_ALIASES:
        return _UNIT_ALIASES[s]
    # crude singular: "slices" -> "slice", "donuts" -> "donut" (but not "oz"/"glass")
    if len(s) > 3 and s.endswith("s") and not s.endswith("ss"):
        s = s[:-1]
    return _UNIT_ALIASES.get(s, s)


def _find_serving(food, name):
    for s in food["servings"]:
        if s.get("name") == name:
            return s
    return None


# The serving whose name means the same unit that was spoken, or None.
# Exact canonical match first, then the part before a comma ("cup, cooked"
# counts as "cup"), then a serving name made of several words that contains
# the unit as one of them ("1 medium" / "medium single serving bag").
def serving_for_unit(food, unit):
    want = canonical_unit(unit)
    if not want or want == "serving":
        return None
    servings = food["servings"]
    for s in servings:
        if canonical_unit(s.get("name")) == want:
            return s
    for s in servings:
        if canonical_unit((s.get("name") or "").split(",")[0]) == want:
            return s
    for s in servings:
        if want in [canonical_unit(t) for t in tokenize(s.get("name") or "")]:
            return s
    return None


# Recipes always lead with their per-serving entry (see submitRecipe() in
# frontend-v3/app.js — a "g" entry, if any, means the whole batch), so
# servings[0] is right for them and a reasonable first choice for anything.
def default_serving(food):
    return food["servings"][0]


def serving_calories(serving, qty):
    base_qty = serving.get("quantity") or 0
    if not base_qty:
        return 0.0
    return float(serving.get("calories") or 0) * qty / base_qty


def _positive(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


# Returns (serving, quantity) for a matched food — quantity is in that
# serving's own units, the same meaning a diary entry's quantity has.
def choose_serving(food, item):
    spoken_qty = _positive(item.get("quantity")) or 1.0
    unit = canonical_unit(item.get("unit"))
    grams_serving = _find_serving(food, "g")
    est_grams = _positive(item.get("estimated_grams"))

    # Explicit weights convert straight to the gram serving when there is one.
    if grams_serving and unit == "g":
        return grams_serving, spoken_qty
    if grams_serving and unit == "oz":
        return grams_serving, round(spoken_qty * GRAMS_PER_OZ, 1)

    by_unit = serving_for_unit(food, unit)
    if by_unit is not None:
        serving, qty = by_unit, spoken_qty
    elif grams_serving and est_grams and food.get("type") != "recipe":
        # The spoken unit ("sandwich", "donut") isn't a serving this food
        # has, but the model's weight estimate is something it can use.
        serving, qty = grams_serving, est_grams
    else:
        serving = default_serving(food)
        qty = spoken_qty * (serving.get("quantity") or 1)

    est_cal = _positive(item.get("estimated_calories"))
    if est_cal and grams_serving and est_grams and serving is not grams_serving:
        cal = serving_calories(serving, qty)
        if cal > est_cal * CALORIE_SANITY_FACTOR or cal * CALORIE_SANITY_FACTOR < est_cal:
            serving, qty = grams_serving, est_grams

    return serving, round(qty, 2)


# Whether `calories` is believable for an item the model estimated at
# `estimated_calories` — no estimate means no basis to reject.
def calories_plausible(calories, estimated_calories):
    est = _positive(estimated_calories)
    if not est:
        return True
    if abs(calories - est) <= CALORIE_SLACK:
        return True
    return est / PLAUSIBLE_FACTOR <= calories <= est * PLAUSIBLE_FACTOR


def _food_result(item, food, kind):
    serving, qty = choose_serving(food, item)
    result = {
        "spoken": item.get("name") or "",
        "kind": kind,
        "foodId": food.get("id"),
        "name": food.get("name"),
        "servingName": serving.get("name"),
        "quantity": qty,
        "calories": round(serving_calories(serving, qty)),
    }
    if kind == "branded":
        result["food"] = {"name": food.get("name"), "upc": food.get("upc"), "servings": food["servings"]}
    return result


def guess_result(item):
    return {
        "spoken": item.get("name") or "",
        "kind": "guess",
        "name": item.get("name") or "Unknown food",
        "calories": round(_positive(item.get("estimated_calories")) or 0),
    }


# Matches one spoken item against, in order:
#   1. the user's own foods + recipes and the shared catalog (both of which
#      the phone already has locally), user foods getting USER_POOL_BONUS
#   2. `find_branded(q_tokens)` — a callable returning a branded food
#      (with servings) or None, used when the item names a brand or when
#      nothing local was good enough
#   3. a calorie guesstimate
# Branded items try "brand + terms" against local foods first, so a user's
# own "Dunkin Medium Coffee" still wins over the branded database.
#
# Among name matches, the first whose resulting calories are plausible
# against the model's own estimate wins — a good-looking name with absurd
# calories ("coffee with cream" -> 414 g of Coffee Creamer, 1000+ cal) is
# almost always the wrong food, and a guesstimate is better than that.
def match_item(item, user_foods, catalog_foods, find_branded=None):
    terms = item.get("search_terms") or item.get("name") or ""
    brand = item.get("brand") or ""
    attempts = []
    if brand:
        attempts.append(query_tokens(f"{brand} {terms}"))
    attempts.append(query_tokens(terms))
    if (item.get("name") or "") and item.get("name") != terms:
        attempts.append(query_tokens(item["name"]))
    est_cal = item.get("estimated_calories")

    def first_plausible(ranked, kind):
        for _score, food in ranked:
            result = _food_result(item, food, kind)
            if calories_plausible(result["calories"], est_cal):
                return result
        return None

    for i, q in enumerate(attempts):
        if not q:
            continue
        ranked = ranked_in_pool(q, user_foods, USER_POOL_BONUS) + ranked_in_pool(q, catalog_foods)
        ranked.sort(key=lambda r: -r[0])  # stable: user foods win ties
        if i == 0 and brand:
            # Only a local food that matched *with* the brand words counts
            # here (the user's own "Dunkin coffee"); otherwise a spoken
            # brand goes to the branded database before generic foods.
            # Scored on the non-brand words only, among foods whose name
            # has the brand — the brand's own words ("Dunkin Donuts")
            # would otherwise count toward a "donut" search term.
            brand_q = query_tokens(brand)

            def has_brand(food):
                return tokens_match(brand_q, tokenize(food.get("name") or ""))

            terms_q = [t for t in query_tokens(terms) if t not in brand_q]
            ranked = ranked_in_pool(terms_q, [f for f in user_foods if has_brand(f)], USER_POOL_BONUS) + ranked_in_pool(
                terms_q, [f for f in catalog_foods if has_brand(f)]
            )
            ranked.sort(key=lambda r: -r[0])
            hit = first_plausible(ranked, "food")
            if hit:
                return hit
            branded = _try_branded(item, find_branded, query_tokens(f"{brand} {terms}"), est_cal)
            if branded:
                return branded
            continue
        hit = first_plausible(ranked, "food")
        if hit:
            return hit

    if not brand:
        branded = _try_branded(item, find_branded, query_tokens(terms), est_cal)
        if branded:
            return branded
    return guess_result(item)


# The text a Speak-logged diary entry's note starts with — the client shows
# and stores it verbatim, so the prefix is defined only here.
NOTE_PREFIX = "Transcribed from: "


def transcribed_note(text):
    text = " ".join(str(text or "").split())
    return NOTE_PREFIX + text if text else ""


# A calorie number the speaker said out loud is the truth for that item:
# the matched food and serving are kept (for the name and macros), but its
# calories become the stated number, and `caloriesOverride` tells the
# client to scale the entry's other nutrients by the same ratio.
def apply_stated_calories(result, stated):
    stated = _positive(stated)
    if stated is None:
        return result
    result = dict(result)
    result["calories"] = round(stated)
    if result["kind"] != "guess":
        result["caloriesOverride"] = round(stated)
    return result


# match_item plus the Speak-specific extras: the "Transcribed from" note,
# and a spoken calorie number winning over the matched food's own. When a
# number was said, plausibility is judged against it (not the model's
# estimate), so a food wildly off from what the speaker said becomes a
# guesstimate at their number instead.
def match_spoken_item(item, user_foods, catalog_foods, find_branded=None):
    stated = _positive(item.get("stated_calories"))
    if stated is not None:
        item = {**item, "estimated_calories": stated}
    result = apply_stated_calories(match_item(item, user_foods, catalog_foods, find_branded), stated)
    result["note"] = transcribed_note(item.get("spoken_text") or item.get("name"))
    return result


def _try_branded(item, find_branded, q_tokens, est_cal):
    if not find_branded or not q_tokens:
        return None
    food = find_branded(q_tokens)
    if not food or not food.get("servings"):
        return None
    result = _food_result(item, food, "branded")
    return result if calories_plausible(result["calories"], est_cal) else None
