import os
import pickle
import time

import boto3

from .text_match import tokenize, tokens_match, match_score
from .utils import format_response, authenticate_user

SEARCH_BUCKET = os.environ.get("SEARCH_BUCKET")
# Names the pickle blob in S3 (backend/data-prep/output_search_index.pkl),
# not the .tsv it's built from — see build_search_index() in
# convert_for_kaios_barcode_dynamodb.py.
SEARCH_FILE = os.environ.get("SEARCH_FILE")
SEARCH_LIMIT = int(os.environ.get("SEARCH_LIMIT", "100"))

s3 = boto3.client("s3")

# Populated lazily on first use, then reused for the life of the warm
# Lambda container — the backing file is ~455K rows (~30MB), too big to
# re-fetch/re-parse from S3 on every invocation.
_search_rows = None  # [(name_tokens, name, upc), ...] — comes pre-deduped
# and pre-tokenized straight out of the pickle blob (see
# backend/data-prep/convert_for_kaios_barcode_dynamodb.py's
# build_search_index), so cold start does one deserialize instead of
# parsing/deduping 455K lines of text every time.

# Tokenizing/matching/scoring live in text_match.py, shared with
# matching.py (/voice/log), and mirror frontend-v3/app.js's own search.


def _load_search_index():
    global _search_rows

    start = time.perf_counter()

    obj = s3.get_object(Bucket=SEARCH_BUCKET, Key=SEARCH_FILE)
    print(f"S3 get_object: {time.perf_counter() - start:.3f}s")

    raw = obj["Body"].read()
    print(f"Download/read: {time.perf_counter() - start:.3f}s")

    _search_rows = pickle.loads(raw)
    print(f"Unpickle rows: {time.perf_counter() - start:.3f}s")


def get_search_rows():
    if _search_rows is None:
        _load_search_index()
    return _search_rows


# Mirrors the client's own match predicate exactly (renderSearchResults in
# frontend-v3/app.js) — case-insensitive, punctuation-insensitive,
# word-order-independent token matching, no minimum length — scanning the
# full 455K-row list the device never downloads and ranking every match by
# match_score before slicing to SEARCH_LIMIT. No early-exit: which 100
# results are the *best* can't be known without scoring every match first
# (benchmarked at 0.2-0.4s worst case against the real data file, including
# single-character queries that match a large fraction of the catalog).
@authenticate_user
def search_route(event, user_id, body):
    if body.get("action") == "warm":
        get_search_rows()
        return format_response(event=event, http_code=200, body={"warmed": True})

    query_tokens = tokenize(str(body.get("query") or "").strip())
    if not query_tokens:
        return format_response(event=event, http_code=200, body=[])

    rows = get_search_rows()
    matches = []
    for name_tokens, name, upc in rows:
        if tokens_match(query_tokens, name_tokens):
            matches.append((match_score(query_tokens, name_tokens), name, upc))
    matches.sort(key=lambda m: -m[0])  # stable: ties keep original file-scan order
    results = [{"name": name, "upc": upc} for _, name, upc in matches[:SEARCH_LIMIT]]
    return format_response(event=event, http_code=200, body=results)
