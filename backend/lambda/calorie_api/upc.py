import os
import re

from .utils import (
    format_response,
    authenticate_user,
    dynamo,
    python_obj_to_dynamo_obj,
    dynamo_obj_to_python_obj,
    decimal_to_number,
)

UPC_TABLE_NAME = os.environ.get("UPC_TABLE_NAME")


# Mirrors upc_cleaner in backend/data-prep/convert_for_kaios_barcode_dynamodb.py
# — the table's items were keyed using that exact normalization, so a lookup
# has to match it or a real UPC just won't be found.
def _normalize_upc(raw):
    digits = re.sub(r"\D", "", raw or "")
    while len(digits) < 12:
        digits = f"0{digits}"
    return digits


# The branded-food record for a UPC ({name, upc, date, servings}), or None.
# Also used by voice.py to fetch servings for a branded match.
def get_upc_food(raw_upc):
    upc = _normalize_upc(raw_upc)
    if not upc:
        return None
    result = dynamo.get_item(TableName=UPC_TABLE_NAME, Key=python_obj_to_dynamo_obj({"upc": upc}))
    if "Item" not in result:
        return None
    return {k: decimal_to_number(v) for k, v in dynamo_obj_to_python_obj(result["Item"]).items()}


@authenticate_user
def lookup_upc_route(event, user_id, body):
    if not _normalize_upc(body.get("upc")):
        return format_response(event=event, http_code=400, body="A upc is required")
    item = get_upc_food(body.get("upc"))
    if item is None:
        return format_response(event=event, http_code=404, body="No food found for this UPC")
    return format_response(event=event, http_code=200, body=item)
