"""Smoke-test the Speak pipeline locally against the real Gemini API.

Sends a recording to Gemini (same prompt/schema as /voice/log), then matches
the items against the local copy of the static catalog in s3/ — no AWS
calls, so the user-foods and branded-database steps are skipped.

Usage (from backend/):
    GEMINI_API_KEY=... uv run python scripts/voice_smoke.py path/to/clip.wav [mime/type]

Record a test clip on a Mac with e.g.:
    say -o clip.wav --data-format=LEI16@16000 "I just got a Dunkin medium coffee with cream and liquid sugar, \
a bacon egg and cheese on a croissant. Oh and a jelly donut too."
"""

import base64
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lambda"))
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")  # boto3 clients are built at import time; never called here

from calorie_api.matching import match_spoken_item  # noqa: E402
from calorie_api.voice import extract_food_items  # noqa: E402

S3_DIR = os.path.join(HERE, "..", "..", "s3")


def load_local_catalog():
    with open(os.path.join(S3_DIR, "manifest.json")) as f:
        manifest = json.load(f)
    by_id = {}
    for entry in manifest["files"]:
        if entry.get("type") == "upc-mappings":
            continue
        with open(os.path.join(S3_DIR, entry["url"].lstrip("/"))) as f:
            for food in json.load(f):
                by_id[food["id"]] = food
    return list(by_id.values())


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    path = sys.argv[1]
    mime = sys.argv[2] if len(sys.argv) > 2 else "audio/wav"
    with open(path, "rb") as f:
        audio_b64 = base64.b64encode(f.read()).decode("ascii")

    extracted = extract_food_items(audio_b64, mime)
    print("Transcript:", extracted["transcript"])
    print("Items:", json.dumps(extracted["items"], indent=2))

    print("Recipe:", json.dumps(extracted["recipe"], indent=2))

    catalog = load_local_catalog()

    def show(items):
        for item in items:
            r = match_spoken_item(item, [], catalog)
            stated = " (stated)" if r.get("caloriesOverride") or item.get("stated_calories") else ""
            if r["kind"] == "guess":
                print(f"  {item['name']!r:50} -> GUESS {r['calories']} cal{stated}")
            else:
                print(f"  {item['name']!r:50} -> {r['name']} · {r['quantity']} {r['servingName']} · {r['calories']} cal{stated}")
            print(f"      note: {r['note']}")

    print(f"\nMatches ({len(catalog)} catalog foods):")
    show(extracted["items"])
    if extracted["recipe"]:
        recipe = extracted["recipe"]
        print(f"\nRecipe {recipe.get('name')!r}: makes {recipe.get('servings_count')}, ate {recipe.get('servings_eaten')}")
        show(recipe["ingredients"])


if __name__ == "__main__":
    main()
