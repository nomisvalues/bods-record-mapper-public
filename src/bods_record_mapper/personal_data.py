"""Personal-data guard and person-name policy.

The guard is a set of heuristics, not a guarantee. It refuses an input record when it finds:

* a forbidden key (names of fields that hold birth dates, national ID numbers, contact details or home addresses);
* an e-mail address or an international phone number in any string;
* in free-text fields (names, details, document type, system, locator, scheme name, extractor id):
  a national-format phone number, a date of birth (a full date next to a birth marker, any full date in a person's
  name, or a birth marker next to a year), a street or postal-box address, an 11-digit number, a care-of marker;
* in ``source.url``: credentials in the URL, e-mail addresses, query or fragment keys that name a birth date or a
  contact detail, and full dates in the query or fragment.

Registered identifiers, hashes, dates and codes are not scanned for the free-text patterns, because they legitimately
contain long digit strings. Error messages name JSON paths only and never echo values.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

from .errors import PrivacyError

NAME_POLICIES = ("mask", "omit", "full")

FORBIDDEN_KEYS = frozenset(
    {
        "birth_date", "birthdate", "date_of_birth", "dob", "place_of_birth", "birth_place", "residence",
        "national_id", "personal_id", "personal_number", "ssn", "tax_id", "id_number", "passport", "passport_number",
        "home_address", "private_address", "address", "street", "postcode", "postal_code",
        "email", "e_mail", "phone", "mobile", "telephone",
    }
)

# Leaf keys whose values are identifiers, codes, hashes or dates: scanned for e-mail and international phone only.
_STRUCTURED_KEYS = frozenset(
    {"scheme", "value", "id", "document_sha256", "statement_date", "retrieved_at", "start_date", "end_date",
     "bods_version", "party_type", "type", "direct_or_indirect", "unspecified_reason", "currency", "amount",
     "jurisdiction", "version", "record_id", "page"}
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
INTL_PHONE_RE = re.compile(r"(?<![\w+])\+\d{1,3}[ \-]?\d(?:[ \-]?\d){6,13}(?!\d)")
ELEVEN_DIGITS_RE = re.compile(r"(?<!\d)\d{11}(?!\d)")
CARE_OF_RE = re.compile(
    r"(?:^|(?<=,\ )|(?<=;\ ))(?:c/o(?:\.|(?![\w/]))|attn?[:.]|z\.\ ?hd\.|n/r(?=\s))",
    re.IGNORECASE | re.MULTILINE,
)

_MONTHS = (r"jan(?:uary|uar)?|feb(?:ruary|ruar)?|mar(?:ch)?|m[aä]rz|apr(?:il)?|may|mai|jun[ei]?|jul[iy]?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
           r"o[ck]t(?:ober)?|nov(?:ember)?|de[cz](?:ember)?")
_DATE_RES = [
    re.compile(r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])[./](?:0?[1-9]|1[0-2])[./](?:19|20)\d{2}(?!\d)"),   # 12.03.1970, 12/03/1970
    re.compile(r"(?<!\d)(?:19|20)\d{2}[-./](?:0?[1-9]|1[0-2])[-./](?:0?[1-9]|[12]\d|3[01])(?!\d)"),  # 1970-03-12
    re.compile(r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])\.?\s+(?:%s)\.?,?\s+(?:19|20)\d{2}(?!\d)" % _MONTHS, re.I),  # 12 March 1970
    re.compile(r"\b(?:%s)\.?\s+(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?,?\s+(?:19|20)\d{2}(?!\d)" % _MONTHS, re.I),  # March 12, 1970
    re.compile(r"(?<!\d)(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)"),             # 19700312
]
_BIRTH_MARKER_RE = re.compile(
    r"(?<![\w])(?:geb(?:oren(?:e[rn]?)?)?\.?|born|b\.|dob|d\.o\.b\.?|date\s+of\s+birth|birth\s*date|birthday|"
    r"n[ée]e?|nata|nato|nacid[oa]|\*)(?![a-z])", re.I)
_BIRTH_YEAR_RE = re.compile(r"(?<![\w])(?:geb(?:oren)?\.?|born|dob|d\.o\.b\.?|birth(?:\s*year)?|n[ée]e?)\s*:?\s*(?:19|20)\d{2}(?!\d)", re.I)

_STREET_RES = [
    re.compile(r"(?i)\b[\w\-]*(?:stra(?:ß|ss)e|str\.|platz|weg|allee|gasse|ufer|damm|chaussee)\s*\d{1,4}\s?[a-z]?\b"),
    re.compile(r"\b\d{1,4}[a-z]?\s+(?:[A-Z][\w'\-]*\s+){1,3}(?:Street|St\.?|Road|Rd\.?|Avenue|Ave\.?|Lane|Ln\.?|Drive|Dr\.?|Boulevard|Blvd\.?|Way|Court|Ct\.?|Place|Terrace)\b"),
    re.compile(r"(?i)\b\d{1,4},?\s+(?:rue|avenue|boulevard|chemin|via|calle|piazza|corso|strada)\b"),
    re.compile(r"(?i)\b(?:rue|avenue|boulevard|chemin|via|calle|piazza|corso|strada)\s+[\w' \-]{1,40}?,?\s*\d{1,4}\b"),
    re.compile(r"(?i)\b(?:p\.?\s?o\.?\s*box|postfach|case\s+postale|apartado)\s*\d+"),
]
_NATIONAL_PHONE_CANDIDATE = re.compile(r"(?<![\w])[+(]?\d[\d ()./\-]{6,}\d(?!\w)")

DEFAULT_TITLES = frozenset({"dr", "prof", "mr", "mrs", "ms", "mx", "sir", "dame", "lord", "lady", "md", "phd"})


def _walk(value: Any, path: str = "$") -> Iterable[tuple[str, str, Any]]:
    """Yield (path, key, leaf) for every leaf and (path, key, _KEY) for every dict key."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield f"{path}.{k}", str(k), _KEY
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")
    else:
        key = path.rsplit(".", 1)[-1]
        yield path, key.split("[")[0], value


_KEY = object()


def _has_date(text: str) -> bool:
    return any(rx.search(text) for rx in _DATE_RES)


def _blank_dates(text: str) -> str:
    for rx in _DATE_RES:
        text = rx.sub(" ", text)
    return text


def _findings_free_text(path: str, text: str, is_person_name: bool) -> list[str]:
    out: list[str] = []
    dated = _has_date(text)
    if (dated and _BIRTH_MARKER_RE.search(text)) or _BIRTH_YEAR_RE.search(text) or (dated and is_person_name):
        out.append(f"{path}: looks like a date of birth")
    if ELEVEN_DIGITS_RE.search(text):
        out.append(f"{path}: contains an 11-digit number")
    if CARE_OF_RE.search(text):
        out.append(f"{path}: contains a care-of marker")
    if any(rx.search(text) for rx in _STREET_RES):
        out.append(f"{path}: looks like a street or postal-box address")
    for m in _NATIONAL_PHONE_CANDIDATE.finditer(_blank_dates(text)):
        run = m.group(0)
        if re.fullmatch(r"\(?(?:19|20)\d{2}\s*[-/]\s*(?:19|20)\d{2}", run):  # a year range
            continue
        digits = sum(ch.isdigit() for ch in run)
        if 8 <= digits <= 15 and (run[0] in "+(" or run[0] == "0" or re.search(r"[ ()./\-]", run)):
            out.append(f"{path}: looks like a phone number")
            break
    return out


_URL_RISKY_KEY_RE = re.compile(r"(?i)(?:^|[^a-z])(dob|birth\w*|geb\w*|born|e-?mail|mail|phone|tel|mobile|ssn|nin|fnr|personal\w*)(?:$|[^a-z])")


def _findings_url(path: str, url: str) -> list[str]:
    out: list[str] = []
    rest = url.split("://", 1)[-1]
    authority = rest.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if "@" in authority:
        out.append(f"{path}: URL contains credentials or an e-mail address")
    tail = ""
    for sep in ("?", "#"):
        if sep in rest:
            tail += " " + rest.split(sep, 1)[1]
    if tail:
        for pair in re.split(r"[&;#?]", tail):
            key = pair.split("=", 1)[0]
            if _URL_RISKY_KEY_RE.search(key):
                out.append(f"{path}: URL query or fragment names a birth date or contact detail")
                break
        if _has_date(tail):
            out.append(f"{path}: URL query or fragment contains a full date")
    return out


def scan_record(record: Any) -> list[str]:
    """Return findings as 'path: reason' strings. Values are never included."""
    findings: list[str] = []
    for path, key, leaf in _walk(record):
        if leaf is _KEY:
            if key.lower() in FORBIDDEN_KEYS:
                findings.append(f"{path}: forbidden field")
            continue
        if not isinstance(leaf, str):
            continue
        if EMAIL_RE.search(leaf):
            findings.append(f"{path}: looks like an e-mail address")
        if INTL_PHONE_RE.search(leaf):
            findings.append(f"{path}: looks like a phone number")
        if key == "url" and path.endswith(".source.url"):
            findings.extend(_findings_url(path, leaf))
        elif key not in _STRUCTURED_KEYS or ".extractor." in path:
            findings.extend(_findings_free_text(path, leaf, is_person_name=(key == "display_name")))
    return findings


def check_record(record: Any) -> None:
    findings = scan_record(record)
    if findings:
        raise PrivacyError("; ".join(sorted(set(findings))))


def initials(display_name: str, titles: frozenset[str] = DEFAULT_TITLES) -> str:
    """'Zelda Quillfeather, Exampletown' -> 'Z. Q.'. Text after the first comma and listed titles are dropped."""
    head = unicodedata.normalize("NFC", display_name or "").split(",")[0]
    out = []
    for part in re.split(r"[\s\-]+", head):
        letters = "".join(ch for ch in part if ch.isalpha())
        if not letters or letters.casefold() in titles:
            continue
        out.append(letters[0].upper() + ".")
    return " ".join(out) if out else "[unnamed]"
