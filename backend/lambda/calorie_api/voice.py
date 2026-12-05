# POST /voice/log — "Speak" on the app's Search screen. The phone uploads a
# short WAV clip; this route
#   1. enforces a per-user daily cap (it costs money per call),
#   2. sends the audio to Gemini, which returns a structured list of foods
#      (one call does both transcription and structuring),
#   3. matches each food against the user's own foods/recipes, the shared
#      catalog and the branded database (matching.py — plain code, no LLM),
#   4. returns what to log; the phone writes the diary entries itself.
#
# Env vars: GEMINI_API_KEY (required), GEMINI_MODEL, VOICE_DAILY_LIMIT,
# CATALOG_BUCKET (S3 bucket holding the static catalog's manifest.json).
# Stdlib only (urllib) — prod-release.sh zips lambda/ with no dependencies.

import array
import base64
import json
import math
import os
import struct
import sys
import time
import urllib.error
import urllib.request

import boto3

from .matching import match_spoken_item, transcribed_note, query_tokens, relaxed_score, MIN_COVERAGE
from .search import get_search_rows
from .sync import _migrate_legacy_foods_blob
from .text_match import tokens_match, match_score
from .upc import get_upc_food
from .utils import (
    format_response,
    authenticate_user,
    require_paid,
    dynamo,
    TABLE_NAME,
    python_obj_to_dynamo_obj,
    dynamo_obj_to_python_obj,
    query_encrypted_partition,
)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_TIMEOUT_SECONDS = 20
VOICE_DAILY_LIMIT = int(os.environ.get("VOICE_DAILY_LIMIT", "50"))
CATALOG_BUCKET = os.environ.get("CATALOG_BUCKET")
CATALOG_CACHE_SECONDS = 60 * 60

# ~5 MB of base64 ≈ 3.75 MB of audio ≈ 2 min of the 16 kHz mono WAV the app
# records (it stops itself at 90 s, ~3.8 MB), under Lambda's 6 MB payload cap.
MAX_AUDIO_BASE64_CHARS = 5_000_000
ALLOWED_MIME_TYPES = {"audio/wav", "audio/x-wav", "audio/ogg", "audio/mpeg", "audio/mp3", "audio/aac", "audio/flac"}
MAX_ITEMS = 20

s3 = boto3.client("s3")

PROMPT = """You turn a short voice note into a food log. The speaker is describing what they ate or drank, or describing a recipe.

Only list foods and drinks the speaker actually said in this recording. Never invent items, and never take items from these instructions. If the audio is silent, too unclear to understand, or not about food, return an empty items list (and whatever transcript you could make out, or an empty string).

Return one item per distinct food or drink. Fold modifiers into the item they modify rather than listing them separately: a drink "with milk and sugar" is ONE item, and a sandwich with its fillings is ONE item.

For each item:
- name: a short human-readable description of what was said, keeping its size and modifiers.
- spoken_text: the exact words from the transcript that describe this item, copied verbatim.
- brand: the restaurant or brand if one was said or clearly implied, otherwise null.
- search_terms: 2-4 plain lowercase words someone would type to find this food in a nutrition database, most important first, no brand, no sizes, no filler words.
- quantity: how many units were eaten, as a number (default 1). "a couple" = 2, "half" = 0.5.
- unit: the unit as spoken or implied: a size word ("small", "medium", "large"), a measure ("cup", "tbsp", "tsp", "oz", "g", "slice", "piece", "can", "bottle") or the item itself. Use "serving" if nothing fits.
- estimated_grams: your best estimate of the total weight eaten in grams (for drinks, the weight of the liquid), or null if you truly cannot estimate.
- stated_calories: ONLY if the speaker said a calorie number for this item, the total calories for the whole quantity of this item (e.g. "two bars, 200 calories each" = 400). Otherwise null. Never fill this in from your own estimate.
- estimated_calories: your best estimate of the total calories for this item as described, including modifiers. If stated_calories is set, use the same number.

Recipes: only when the speaker says they are describing a recipe (e.g. "this is a recipe for...", "here's how I make...", "recipe:"), return a recipe object instead of putting its ingredients in items:
- recipe.name: the dish's name, e.g. "Scrambled Eggs".
- recipe.spoken_text: the exact words that introduced the recipe.
- recipe.servings_count: how many servings the whole recipe makes ("two servings per recipe", "makes 4", "serves 6"); default 1.
- recipe.servings_eaten: how many servings the speaker said they ate; default 1.
- recipe.total_weight_g: the finished dish's total weight in grams if the speaker said it, otherwise null.
- recipe.ingredients: one item per ingredient, in the same format as items, with quantity and estimates for the amount in the WHOLE recipe (not per serving).
A list of foods someone ate is never a recipe unless they say so. When there is no recipe, set recipe to null. Foods mentioned outside the recipe still go in items.

Ignore anything that is not food or drink. Also return the plain transcript of what was said."""

ITEM_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "name": {"type": "STRING"},
        "spoken_text": {"type": "STRING"},
        "brand": {"type": "STRING", "nullable": True},
        "search_terms": {"type": "STRING"},
        "quantity": {"type": "NUMBER"},
        "unit": {"type": "STRING"},
        "estimated_grams": {"type": "NUMBER", "nullable": True},
        "stated_calories": {"type": "NUMBER", "nullable": True},
        "estimated_calories": {"type": "NUMBER"},
    },
    "required": ["name", "spoken_text", "search_terms", "quantity", "unit", "estimated_calories"],
}

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "transcript": {"type": "STRING"},
        "items": {"type": "ARRAY", "items": ITEM_SCHEMA},
        "recipe": {
            "type": "OBJECT",
            "nullable": True,
            "properties": {
                "name": {"type": "STRING"},
                "spoken_text": {"type": "STRING"},
                "servings_count": {"type": "NUMBER"},
                "servings_eaten": {"type": "NUMBER"},
                "total_weight_g": {"type": "NUMBER", "nullable": True},
                "ingredients": {"type": "ARRAY", "items": ITEM_SCHEMA},
            },
            "required": ["name", "servings_count", "ingredients"],
        },
    },
    "required": ["transcript", "items"],
}


class GeminiError(Exception):
    pass


# Audio in, {"transcript": str, "items": [...], "recipe": {...} | None} out. Raises GeminiError on
# any failure (network, non-200, blocked/empty answer, unparseable JSON).
def extract_food_items(audio_b64, mime_type, api_key=None, model=None):
    api_key = api_key or GEMINI_API_KEY
    if not api_key:
        raise GeminiError("GEMINI_API_KEY is not set")
    request_body = {
        "systemInstruction": {"parts": [{"text": PROMPT}]},
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": "Here is the voice note. Log only the foods and drinks said in it."},
                    {"inline_data": {"mime_type": mime_type, "data": audio_b64}},
                ],
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
            "temperature": 0,
        },
    }
    req = urllib.request.Request(
        GEMINI_URL.format(model=model or GEMINI_MODEL),
        data=json.dumps(request_body).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        method="POST",
    )
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=GEMINI_TIMEOUT_SECONDS) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        raise GeminiError(f"Gemini HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise GeminiError(f"Gemini request failed: {e}") from e
    print(f"Gemini {model or GEMINI_MODEL}: {time.perf_counter() - start:.2f}s, usage={payload.get('usageMetadata')}")

    try:
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
        print(f"Gemini answer: {text[:1000]}")
        parsed = json.loads(text)
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise GeminiError(f"Unexpected Gemini response: {json.dumps(payload)[:500]}") from e
    items = parsed.get("items") if isinstance(parsed, dict) else None
    if not isinstance(items, list):
        raise GeminiError("Gemini response had no items list")
    recipe = parsed.get("recipe")
    if isinstance(recipe, dict) and isinstance(recipe.get("ingredients"), list):
        recipe["ingredients"] = [i for i in recipe["ingredients"] if isinstance(i, dict)][:MAX_ITEMS]
        if not recipe["ingredients"]:
            recipe = None
    else:
        recipe = None
    return {
        "transcript": parsed.get("transcript") or "",
        "items": [i for i in items if isinstance(i, dict)][:MAX_ITEMS],
        "recipe": recipe,
    }


# Atomic per-user, per-UTC-day counter. Counted before the Gemini call, so
# failed attempts count too (they still cost). Returns the new count.
def _bump_daily_usage(user_id):
    day = time.strftime("%Y-%m-%d", time.gmtime())
    result = dynamo.update_item(
        TableName=TABLE_NAME,
        Key=python_obj_to_dynamo_obj({"key1": "voice_usage", "key2": f"{user_id}#{day}"}),
        UpdateExpression="ADD #count :one SET expiration = if_not_exists(expiration, :exp)",
        ExpressionAttributeNames={"#count": "count"},
        ExpressionAttributeValues=python_obj_to_dynamo_obj({":one": 1, ":exp": int(time.time()) + 2 * 24 * 60 * 60}),
        ReturnValues="UPDATED_NEW",
    )
    return int(dynamo_obj_to_python_obj(result["Attributes"])["count"])


def _load_user_foods(user_id):
    _migrate_legacy_foods_blob(user_id)
    foods = []
    for key1 in (f"user_food#{user_id}", f"user_recipe#{user_id}"):
        for food_id, item in query_encrypted_partition(key1).items():
            if isinstance(item, dict) and not item.get("deleted"):
                foods.append({**item, "id": food_id})
    return foods


# The same static catalog the phone downloads (manifest.json + its food
# files on the CDN bucket), cached for the life of the warm container and
# refreshed hourly. Later files win for a repeated food id, as on the phone.
_catalog_cache = {"loaded_at": 0, "foods": []}


def _load_catalog():
    if not CATALOG_BUCKET:
        return []
    if _catalog_cache["foods"] and time.time() - _catalog_cache["loaded_at"] < CATALOG_CACHE_SECONDS:
        return _catalog_cache["foods"]
    start = time.perf_counter()
    manifest = json.loads(s3.get_object(Bucket=CATALOG_BUCKET, Key="manifest.json")["Body"].read())
    by_id = {}
    for entry in manifest.get("files", []):
        if entry.get("type") == "upc-mappings" or not entry.get("url"):
            continue
        key = entry["url"].lstrip("/")
        for food in json.loads(s3.get_object(Bucket=CATALOG_BUCKET, Key=key)["Body"].read()):
            if isinstance(food, dict) and food.get("id"):
                by_id[food["id"]] = food
    _catalog_cache["foods"] = list(by_id.values())
    _catalog_cache["loaded_at"] = time.time()
    print(f"Catalog: {len(by_id)} foods in {time.perf_counter() - start:.2f}s")
    return _catalog_cache["foods"]


# Best branded (UPC database) food for an item, with servings, or None.
# With a brand: only names containing every brand word, ranked with the
# same relaxed scoring as local foods. Without one: the stricter /search
# rule (every word must match), ranked like /search.
def _make_branded_finder(item):
    brand_tokens = query_tokens(item.get("brand") or "")

    def find(q_tokens):
        best_score, best_upc = 0.0, None
        for name_tokens, _name, upc in get_search_rows():
            if brand_tokens:
                if not tokens_match(brand_tokens, name_tokens):
                    continue
                coverage, score = relaxed_score(q_tokens, name_tokens)
                if coverage < MIN_COVERAGE:
                    continue
            else:
                if not tokens_match(q_tokens, name_tokens):
                    continue
                score = match_score(q_tokens, name_tokens)
            if score > best_score:
                best_score, best_upc = score, upc
        if best_upc is None:
            return None
        food = get_upc_food(best_upc)
        if not food or not food.get("servings"):
            return None
        return {"id": None, "upc": food.get("upc"), "name": food.get("name"), "servings": food["servings"]}

    return find


# Loudest 100 ms window of a 16-bit PCM WAV, as RMS on a 0..1 scale, plus
# its length in seconds — or None when it isn't a WAV this can read. The
# app's own recordings are always 16 kHz mono 16-bit (encodeWavBase64 in
# frontend-v3/app.js). A near-silent clip (dead/wrong mic) is answered
# without calling Gemini, which otherwise tends to invent a meal.
SILENCE_RMS = 0.005


def wav_loudness(audio_b64):
    try:
        raw = base64.b64decode(audio_b64)
    except ValueError:
        return None
    if len(raw) < 44 or raw[0:4] != b"RIFF" or raw[8:12] != b"WAVE":
        return None
    fmt = data = None
    pos = 12
    while pos + 8 <= len(raw) and (fmt is None or data is None):
        chunk_id, size = raw[pos:pos + 4], struct.unpack_from("<I", raw, pos + 4)[0]
        if chunk_id == b"fmt " and size >= 16:
            fmt = struct.unpack_from("<HHIIHH", raw, pos + 8)
        elif chunk_id == b"data":
            data = raw[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)
    if fmt is None or data is None:
        return None
    audio_format, channels, rate, _byte_rate, _align, bits = fmt
    if audio_format != 1 or bits != 16 or not rate or not channels:
        return None
    samples = array.array("h")
    samples.frombytes(data[: len(data) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    window = max(1, rate * channels // 10)
    loudest = 0.0
    for start in range(0, len(samples), window):
        chunk = samples[start:start + window]
        rms = math.sqrt(sum(v * v for v in chunk) / len(chunk)) / 32768
        loudest = max(loudest, rms)
    return {"seconds": len(samples) / (rate * channels), "peak_rms": loudest}


@authenticate_user
@require_paid
def voice_log_route(event, user_id, body):
    audio = body.get("audio")
    mime_type = (body.get("mimeType") or "audio/wav").split(";")[0].strip().lower()
    if not isinstance(audio, str) or not audio:
        return format_response(event=event, http_code=400, body="audio is required")
    if len(audio) > MAX_AUDIO_BASE64_CHARS:
        return format_response(event=event, http_code=400, body="Recording is too long")
    if mime_type not in ALLOWED_MIME_TYPES:
        return format_response(event=event, http_code=400, body="Unsupported audio format")
    try:
        base64.b64decode(audio[:1024] + "=" * (-len(audio[:1024]) % 4), validate=True)
    except ValueError:
        return format_response(event=event, http_code=400, body="audio must be base64")

    loudness = wav_loudness(audio) if mime_type in ("audio/wav", "audio/x-wav") else None
    print(f"Voice clip: {mime_type}, {len(audio)} base64 chars, {loudness}")
    if loudness is not None and loudness["peak_rms"] < SILENCE_RMS:
        return format_response(
            event=event, http_code=200, body={"transcript": "", "items": [], "silent": True}, log_this=False
        )

    if _bump_daily_usage(user_id) > VOICE_DAILY_LIMIT:
        return format_response(event=event, http_code=429, body="Daily Speak limit reached, try again tomorrow")

    try:
        extracted = extract_food_items(audio, mime_type)
    except GeminiError as e:
        print(f"Gemini error: {e}")
        return format_response(event=event, http_code=502, body="Couldn't process that recording, please try again")
    print(f"Transcript: {extracted['transcript']!r}, {len(extracted['items'])} items")

    recipe = extracted["recipe"]
    if recipe:
        print(f"Recipe: {recipe.get('name')!r}, {len(recipe['ingredients'])} ingredients")
    if not extracted["items"] and not recipe:
        return format_response(
            event=event, http_code=200, body={"transcript": extracted["transcript"], "items": []}, log_this=False
        )

    user_foods = _load_user_foods(user_id)
    catalog = _load_catalog()

    def resolve(item):
        return match_spoken_item(item, user_foods, catalog, find_branded=_make_branded_finder(item))

    body = {"transcript": extracted["transcript"], "items": [resolve(item) for item in extracted["items"]]}
    if recipe:
        body["recipe"] = {
            "name": (recipe.get("name") or "").strip() or "Spoken recipe",
            "servingsCount": _positive_or(recipe.get("servings_count"), 1),
            "servingsEaten": _positive_or(recipe.get("servings_eaten"), 1),
            "totalWeightG": _positive_or(recipe.get("total_weight_g"), None),
            "note": transcribed_note(recipe.get("spoken_text") or extracted["transcript"] or recipe.get("name")),
            "ingredients": [resolve(item) for item in recipe["ingredients"]],
        }
    return format_response(event=event, http_code=200, body=body, log_this=False)


def _positive_or(value, default):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default
