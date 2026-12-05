# Unit tests for calorie_api/matching.py — pure functions, no AWS/network.
# Run from backend/:  python3 -m unittest discover tests
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

from calorie_api.matching import (  # noqa: E402
    apply_stated_calories,
    match_spoken_item,
    transcribed_note,
    canonical_unit,
    choose_serving,
    match_item,
    relaxed_score,
    query_tokens,
)


def serving(name, quantity, calories):
    return {"name": name, "quantity": quantity, "calories": calories, "fat": 0, "carbohydrates": 0, "protein": 0}


APPLE = {"id": "apple", "name": "Apple, Raw", "servings": [serving("1 medium", 1, 95), serving("g", 100, 52)]}
DONUT = {"id": "donut", "name": "Donut, jelly-filled", "servings": [serving("donut", 1, 290), serving("g", 85, 290)]}
MILK = {"id": "milk", "name": "Milk, whole", "servings": [serving("cup", 1, 150), serving("fl oz", 1, 19), serving("g", 244, 150)]}
COFFEE = {"id": "coffee", "name": "Coffee, brewed", "servings": [serving("cup", 1, 2), serving("g", 237, 2)]}
NUGGETS = {"id": "nuggets", "name": "Wendy's Spicy Chicken Nuggets", "servings": [serving("nuggets", 4, 190)]}
RICE = {"id": "rice", "name": "Rice, white, cooked", "servings": [serving("cup, cooked", 1, 205), serving("g", 158, 205)]}
CHILI = {
    "id": "my-chili",
    "name": "Chili",
    "type": "recipe",
    "servings": [serving("serving", 1, 400), serving("g", 2000, 3200)],
}
CATALOG_CHILI = {"id": "cat-chili", "name": "Chili con carne", "servings": [serving("cup", 1, 260)]}
CATALOG = [APPLE, DONUT, MILK, COFFEE, NUGGETS, RICE, CATALOG_CHILI]


def item(**kw):
    base = {"name": kw.get("search_terms", ""), "brand": None, "quantity": 1, "unit": "serving",
            "estimated_grams": None, "estimated_calories": 0}
    base.update(kw)
    return base


class TokenAndUnitTests(unittest.TestCase):
    def test_stop_words_are_dropped(self):
        self.assertEqual(query_tokens("coffee with cream and sugar"), ["coffee", "cream", "sugar"])

    def test_canonical_unit_aliases_and_plurals(self):
        self.assertEqual(canonical_unit("Tablespoons"), "tbsp")
        self.assertEqual(canonical_unit("ounces"), "oz")
        self.assertEqual(canonical_unit("fluid ounces"), "fl oz")
        self.assertEqual(canonical_unit("slices"), "slice")
        self.assertEqual(canonical_unit("glass"), "glass")

    def test_relaxed_score_tolerates_a_missing_word(self):
        coverage, score = relaxed_score(query_tokens("donut jelly"), query_tokens("Donut, jelly-filled"))
        self.assertEqual(coverage, 1.0)
        coverage, _ = relaxed_score(query_tokens("bacon egg cheese croissant"), query_tokens("Egg and cheese croissant"))
        self.assertEqual(coverage, 0.75)


class ChooseServingTests(unittest.TestCase):
    def test_spoken_unit_matches_serving_name(self):
        s, qty = choose_serving(APPLE, item(unit="medium", quantity=2))
        self.assertEqual((s["name"], qty), ("1 medium", 2))

    def test_serving_name_before_comma_counts(self):
        s, qty = choose_serving(RICE, item(unit="cups", quantity=1.5))
        self.assertEqual((s["name"], qty), ("cup, cooked", 1.5))

    def test_count_unit_keeps_spoken_quantity_in_serving_units(self):
        s, qty = choose_serving(NUGGETS, item(unit="nuggets", quantity=6))
        self.assertEqual((s["name"], qty), ("nuggets", 6))

    def test_grams_and_ounces_go_to_the_gram_serving(self):
        s, qty = choose_serving(APPLE, item(unit="grams", quantity=150))
        self.assertEqual((s["name"], qty), ("g", 150))
        s, qty = choose_serving(APPLE, item(unit="oz", quantity=2))
        self.assertEqual((s["name"], qty), ("g", 56.7))

    def test_unknown_unit_uses_estimated_grams(self):
        s, qty = choose_serving(APPLE, item(unit="bowl", quantity=1, estimated_grams=200))
        self.assertEqual((s["name"], qty), ("g", 200))

    def test_unknown_unit_without_grams_uses_default_serving_times_quantity(self):
        s, qty = choose_serving(NUGGETS, item(unit="box", quantity=2))
        self.assertEqual((s["name"], qty), ("nuggets", 8))

    def test_recipe_prefers_its_per_serving_entry_not_the_batch_weight(self):
        s, qty = choose_serving(CHILI, item(unit="bowl", quantity=1, estimated_grams=350, estimated_calories=450))
        self.assertEqual((s["name"], qty), ("serving", 1))

    def test_calorie_sanity_keeps_a_plausible_serving(self):
        # 1 cup = 150 cal vs a 250 cal estimate: within 3x, keep the cup.
        s, qty = choose_serving(MILK, item(unit="cup", quantity=1, estimated_grams=400, estimated_calories=250))
        self.assertEqual((s["name"], qty), ("cup", 1))

    def test_calorie_sanity_swaps_to_grams_when_way_off(self):
        # 1 cup = 150 cal vs a 700 cal estimate: more than 3x off, use the grams.
        s, qty = choose_serving(MILK, item(unit="cup", quantity=1, estimated_grams=700, estimated_calories=700))
        self.assertEqual((s["name"], qty), ("g", 700))


class MatchItemTests(unittest.TestCase):
    def test_catalog_match(self):
        r = match_item(item(name="jelly donut", search_terms="donut jelly", unit="donut", estimated_calories=290), [], CATALOG)
        self.assertEqual((r["kind"], r["foodId"], r["servingName"], r["quantity"], r["calories"]), ("food", "donut", "donut", 1, 290))

    def test_user_recipe_beats_similar_catalog_food(self):
        r = match_item(item(name="a bowl of my chili", search_terms="chili", unit="bowl", estimated_calories=400), [CHILI], CATALOG)
        self.assertEqual((r["kind"], r["foodId"], r["servingName"]), ("food", "my-chili", "serving"))

    def test_no_match_falls_back_to_a_guess(self):
        r = match_item(item(name="Pad thai", search_terms="pad thai noodles", estimated_calories=650.4), [], CATALOG)
        self.assertEqual(r, {"spoken": "Pad thai", "kind": "guess", "name": "Pad thai", "calories": 650})

    def test_spoken_brand_prefers_the_branded_database(self):
        dunkin = {"id": None, "upc": "000", "name": "DUNKIN MEDIUM HOT COFFEE CREAM SUGAR", "servings": [serving("cup", 1, 120)]}
        seen = []

        def find_branded(q):
            seen.append(q)
            return dunkin

        r = match_item(item(name="Dunkin medium coffee", brand="Dunkin", search_terms="coffee cream sugar", unit="medium", estimated_calories=120),
                       [], CATALOG, find_branded=find_branded)
        self.assertEqual(r["kind"], "branded")
        self.assertEqual(r["food"]["upc"], "000")
        self.assertEqual(seen, [["dunkin", "coffee", "cream", "sugar"]])

    def test_users_own_branded_food_beats_the_branded_database(self):
        mine = {"id": "mine", "name": "Dunkin coffee cream sugar", "servings": [serving("medium", 1, 140)]}
        r = match_item(item(name="Dunkin coffee", brand="Dunkin", search_terms="coffee cream sugar", unit="medium", estimated_calories=120),
                       [mine], CATALOG, find_branded=lambda q: self.fail("branded lookup should be skipped"))
        self.assertEqual((r["kind"], r["foodId"], r["servingName"]), ("food", "mine", "medium"))

    def test_branded_is_a_fallback_when_nothing_local_matches(self):
        bar = {"id": None, "upc": "111", "name": "Quest Bar Cookies & Cream", "servings": [serving("bar", 1, 180)]}
        r = match_item(item(name="quest bar", search_terms="quest bar cookies cream", unit="bar", estimated_calories=190),
                       [], CATALOG, find_branded=lambda q: bar)
        self.assertEqual((r["kind"], r["servingName"], r["calories"]), ("branded", "bar", 180))

    def test_implausible_calories_skip_to_the_next_candidate_or_a_guess(self):
        creamer = {"id": "creamer", "name": "Coffee Creamer", "servings": [serving("g", 100, 251)]}
        # Name-wise the creamer is the best hit, but 414 g of it is ~1040 cal
        # against a 210 cal estimate; brewed coffee is ~3 cal. Neither is
        # believable, so this becomes a guesstimate.
        r = match_item(item(name="Medium coffee with cream and sugar", search_terms="coffee cream sugar", unit="medium",
                            estimated_grams=414, estimated_calories=210), [], [creamer, COFFEE])
        self.assertEqual((r["kind"], r["calories"]), ("guess", 210))

    def test_low_calorie_foods_are_not_rejected_for_small_absolute_differences(self):
        r = match_item(item(name="black coffee", search_terms="coffee brewed", unit="cup", estimated_calories=5), [], CATALOG)
        self.assertEqual((r["kind"], r["foodId"]), ("food", "coffee"))

    def test_brand_attempt_ignores_generic_foods_without_the_brand(self):
        generic = {"id": "generic", "name": "Coffee with cream and sugar", "servings": [serving("cup", 1, 120)]}
        dunkin = {"id": None, "upc": "000", "name": "DUNKIN COFFEE", "servings": [serving("medium", 1, 120)]}
        r = match_item(item(name="Dunkin coffee", brand="Dunkin", search_terms="coffee cream sugar", unit="medium", estimated_calories=120),
                       [], [generic], find_branded=lambda q: dunkin)
        self.assertEqual(r["kind"], "branded")

    def test_brand_with_no_branded_hit_falls_back_to_generic_local(self):
        generic = {"id": "generic", "name": "Coffee with cream and sugar", "servings": [serving("cup", 1, 120)]}
        r = match_item(item(name="Dunkin coffee", brand="Dunkin", search_terms="coffee cream sugar", unit="cup", estimated_calories=120),
                       [], [generic], find_branded=lambda q: None)
        self.assertEqual((r["kind"], r["foodId"]), ("food", "generic"))

    def test_donut_unit_matches_doughnut_serving(self):
        d = {"id": "d", "name": "Jelly Doughnut Donut", "servings": [serving("doughnut", 1, 312), serving("g", 100, 390)]}
        r = match_item(item(name="jelly donut", search_terms="donut jelly", unit="donut", estimated_grams=85, estimated_calories=290), [], [d])
        self.assertEqual((r["servingName"], r["quantity"], r["calories"]), ("doughnut", 1, 312))

    def test_deleted_user_foods_are_ignored(self):
        gone = {**CHILI, "deleted": True}
        r = match_item(item(name="chili", search_terms="chili", unit="cup", estimated_calories=260), [gone], CATALOG)
        self.assertEqual(r["foodId"], "cat-chili")


class SpokenItemTests(unittest.TestCase):
    def test_note_uses_the_spoken_words(self):
        r = match_spoken_item(item(name="Jelly donut", spoken_text="and  a jelly donut too", search_terms="donut jelly",
                                   unit="donut", estimated_calories=290), [], CATALOG)
        self.assertEqual(r["note"], "Transcribed from: and a jelly donut too")

    def test_note_falls_back_to_the_name(self):
        r = match_spoken_item(item(name="Pad thai", search_terms="pad thai", estimated_calories=650), [], CATALOG)
        self.assertEqual(r["note"], "Transcribed from: Pad thai")

    def test_stated_calories_override_a_matched_food(self):
        # 2 medium apples = 190 cal; the speaker said 250 (within 2x, so the apple still matches).
        r = match_spoken_item(item(name="two apples", search_terms="apple", unit="medium", quantity=2,
                                   estimated_calories=190, stated_calories=250), [], CATALOG)
        self.assertEqual((r["kind"], r["foodId"], r["quantity"], r["calories"], r["caloriesOverride"]),
                         ("food", "apple", 2, 250, 250))

    def test_stated_calories_far_from_the_match_become_a_guess_at_that_number(self):
        r = match_spoken_item(item(name="apple pie slice", search_terms="apple", unit="medium",
                                   estimated_calories=95, stated_calories=410), [], CATALOG)
        self.assertEqual((r["kind"], r["calories"]), ("guess", 410))
        self.assertNotIn("caloriesOverride", r)

    def test_no_stated_calories_leaves_the_match_alone(self):
        r = match_spoken_item(item(name="apple", search_terms="apple", unit="medium", estimated_calories=95,
                                   stated_calories=None), [], CATALOG)
        self.assertEqual(r["calories"], 95)
        self.assertNotIn("caloriesOverride", r)

    def test_apply_stated_calories_on_a_guess_and_branded(self):
        self.assertEqual(apply_stated_calories({"kind": "guess", "calories": 100}, 160),
                         {"kind": "guess", "calories": 160})
        self.assertEqual(apply_stated_calories({"kind": "branded", "calories": 100}, 160),
                         {"kind": "branded", "calories": 160, "caloriesOverride": 160})

    def test_transcribed_note_of_nothing_is_empty(self):
        self.assertEqual(transcribed_note("  "), "")


if __name__ == "__main__":
    unittest.main()
