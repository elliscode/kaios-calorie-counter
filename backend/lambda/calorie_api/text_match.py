import re

# Shared by search.py (/search) and matching.py (/voice/log). Mirrors
# frontend-v3/app.js's SEARCH_PUNCTUATION_REGEX/normalizeForSearch/
# matchesSearchTokens/searchMatchScore exactly — kept in sync by hand (no
# shared source between JS and Python).
#
# Punctuation is stripped (not replaced with a space) from both the query
# and the candidate name before matching, so e.g. "moms" matches "Mom's".
# See app.js's comment for why this is a static character class rather
# than \p{L}-style Unicode regex classes.
_PUNCTUATION_RE = re.compile(r"[.,/#!$%^&*;:{}=\-_`~()'\"?\[\]\\|<>+@]")
_WHITESPACE_RE = re.compile(r"\s+")


# Punctuation is stripped outright, which can leave a run of two spaces
# behind (e.g. "Mac & Cheese" -> "mac  cheese") — collapsed back down to one
# so a naturally single-spaced query like "mac cheese" still matches.
def normalize_for_search(s):
    return _WHITESPACE_RE.sub(" ", _PUNCTUATION_RE.sub("", s.lower())).strip()


def tokenize(s):
    return [t for t in normalize_for_search(s).split(" ") if t]


# Every query token must appear as a substring of *some* token in the
# candidate name — not the same position, not the whole phrase as one
# contiguous substring. Makes word order irrelevant and handles cases like
# "hershey special dark" vs. "Hershey's Special Dark".
def tokens_match(query_tokens, name_tokens):
    return all(any(qt in nt for nt in name_tokens) for qt in query_tokens)


# Ratio of how many words were typed to how many unique words are in the
# candidate name — only decides ORDER among candidates that already passed
# tokens_match. Higher means a tighter, less-diluted match.
def match_score(query_tokens, name_tokens):
    unique_count = len(set(name_tokens))
    return len(query_tokens) / unique_count if unique_count else 0
