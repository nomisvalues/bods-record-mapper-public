"""Built-in validation of input records (standard library only).

Mirrors ``schema/ownership-record.v1.json`` and adds checks a JSON Schema cannot express: calendar-valid dates,
lower bound not above upper bound, end date not before start date. Problems are reported as JSON paths with a short
reason and never include the offending value.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Any, Mapping

from .errors import MappingError

SCHEME_RE = re.compile(r"^[A-Z]{2}-[A-Z0-9]+$")
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
RETRIEVED_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:T([01]\d|2[0-3]):([0-5]\d):([0-5]\d)Z)?$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
URL_RE = re.compile(r"^https://[^\s/?#@]+(?:[/?#]\S*)?$")
PCT_STR_RE = re.compile(r"^(100(\.0+)?|[0-9]{1,2}(\.[0-9]+)?)$")
AMOUNT_STR_RE = re.compile(r"^(0\.[0-9]*[1-9][0-9]*|[1-9][0-9]*(\.[0-9]+)?)$")
CCY_RE = re.compile(r"^[A-Z]{3}$")
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")

PARTY_TYPES = ("entity", "person", "unspecified")
REASONS = ("noBeneficialOwners", "subjectUnableToConfirmOrIdentifyBeneficialOwner", "interestedPartyHasNotProvidedInformation",
           "subjectExemptFromDisclosure", "interestedPartyExemptFromDisclosure", "unknown", "informationUnknownToPublisher")
INTEREST_TYPES = ("shareholding", "votingRights", "appointmentOfBoard", "otherInfluenceOrControl", "seniorManagingOfficial", "settlor",
                  "trustee", "protector", "beneficiaryOfLegalArrangement", "rightsToSurplusAssetsOnDissolution", "rightsToProfitOrIncome",
                  "rightsGrantedByContract", "conditionalRightsGrantedByContract", "controlViaCompanyRulesOrArticles",
                  "controlByLegalFramework", "boardMember", "boardChair", "unknownInterest", "unpublishedInterest",
                  "enjoymentAndUseOfAssets", "rightToProfitOrIncomeFromAssets", "nominee", "nominator")
DIRECTNESS = ("direct", "indirect", "unknown")
SOURCE_TYPES = ("officialRegister", "selfDeclaration", "thirdParty", "primaryResearch", "verified")
SHARE_KEYS = ("exact", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum")
_SHARE_CLASH = (("exact", "minimum"), ("exact", "maximum"), ("exact", "exclusiveMinimum"), ("exact", "exclusiveMaximum"),
                ("minimum", "exclusiveMinimum"), ("maximum", "exclusiveMaximum"))


def valid_date(year: int, month: int, day: int) -> bool:
    if not (1 <= year <= 9999 and 1 <= month <= 12):
        return False
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    days = (31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[month - 1]
    return 1 <= day <= days


def source_types(src: Mapping) -> tuple[str, ...]:
    """The source types of a validated record as a tuple: a single string or a list is accepted on input."""
    t = src["type"]
    return (t,) if isinstance(t, str) else tuple(t)


def is_date(text: Any) -> bool:
    m = DATE_RE.match(text) if isinstance(text, str) else None
    return bool(m) and valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def is_retrieved_at(text: Any) -> bool:
    m = RETRIEVED_RE.match(text) if isinstance(text, str) else None
    return bool(m) and valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _str(v: Any, lo: int, hi: int) -> bool:
    return isinstance(v, str) and lo <= len(v) <= hi


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _pct(v: Any) -> Decimal | None:
    if _int(v):
        return Decimal(v) if 0 <= v <= 100 else None
    if isinstance(v, str) and PCT_STR_RE.match(v):
        return Decimal(v)
    return None


def _keys(obj: Mapping, allowed: set[str], required: set[str], path: str, out: list[str]) -> None:
    for k in sorted(set(obj) - allowed, key=str):
        out.append(f"{path}.{k}: unknown field")
    for k in sorted(required - set(obj)):
        out.append(f"{path}.{k}: missing field")


def _ident(obj: Any, path: str, out: list[str]) -> None:
    if not isinstance(obj, Mapping):
        out.append(f"{path}: must be an object")
        return
    _keys(obj, {"scheme", "value"}, {"scheme", "value"}, path, out)
    if "scheme" in obj and not (isinstance(obj["scheme"], str) and SCHEME_RE.match(obj["scheme"])):
        out.append(f"{path}.scheme: invalid")
    if "value" in obj and not _str(obj["value"], 1, 200):
        out.append(f"{path}.value: invalid")


def _party(p: Any, out: list[str]) -> None:
    path = "$.interested_party"
    if not isinstance(p, Mapping):
        out.append(f"{path}: must be an object")
        return
    _keys(p, {"party_type", "entity", "display_name", "jurisdiction", "identifiers", "unspecified_reason"}, {"party_type"}, path, out)
    pt = p.get("party_type")
    if "party_type" in p and pt not in PARTY_TYPES:
        out.append(f"{path}.party_type: invalid")
        return
    if "entity" in p:
        _ident(p["entity"], path + ".entity", out)
    if "display_name" in p and not _str(p["display_name"], 1, 500):
        out.append(f"{path}.display_name: invalid")
    if "jurisdiction" in p and not (isinstance(p["jurisdiction"], str) and COUNTRY_RE.match(p["jurisdiction"])):
        out.append(f"{path}.jurisdiction: invalid")
    if "unspecified_reason" in p and p["unspecified_reason"] not in REASONS:
        out.append(f"{path}.unspecified_reason: invalid")
    if "identifiers" in p:
        ids = p["identifiers"]
        if not (isinstance(ids, list) and 1 <= len(ids) <= 20):
            out.append(f"{path}.identifiers: must be a list of 1 to 20 items")
        else:
            for i, it in enumerate(ids):
                ip = f"{path}.identifiers[{i}]"
                if not isinstance(it, Mapping):
                    out.append(f"{ip}: must be an object")
                    continue
                _keys(it, {"id", "scheme", "scheme_name"}, {"id"}, ip, out)
                if "id" in it and not _str(it["id"], 1, 200):
                    out.append(f"{ip}.id: invalid")
                if "scheme" in it and not (isinstance(it["scheme"], str) and SCHEME_RE.match(it["scheme"])):
                    out.append(f"{ip}.scheme: invalid")
                if "scheme_name" in it and not _str(it["scheme_name"], 1, 200):
                    out.append(f"{ip}.scheme_name: invalid")
                if "scheme" not in it and "scheme_name" not in it:
                    out.append(f"{ip}: needs scheme or scheme_name")
    if pt == "unspecified":
        if "unspecified_reason" not in p:
            out.append(f"{path}.unspecified_reason: required for an unspecified party")
        for k in ("display_name", "entity", "identifiers", "jurisdiction"):
            if k in p:
                out.append(f"{path}.{k}: not allowed for an unspecified party")
    elif pt in ("entity", "person"):
        if "unspecified_reason" in p:
            out.append(f"{path}.unspecified_reason: only for an unspecified party")
        if "display_name" not in p and "entity" not in p:
            out.append(f"{path}: needs display_name or entity")
        if pt == "person":
            if "display_name" not in p:
                out.append(f"{path}.display_name: required for a person")
            for k in ("entity", "jurisdiction", "identifiers"):
                if k in p:
                    out.append(f"{path}.{k}: not allowed for a person")


def _interest(it: Any, i: int, party_type: Any, out: list[str]) -> None:
    path = f"$.interests[{i}]"
    if not isinstance(it, Mapping):
        out.append(f"{path}: must be an object")
        return
    _keys(it, {"type", "direct_or_indirect", "beneficial_ownership_or_control", "share", "nominal", "start_date", "end_date", "details"},
          {"type", "direct_or_indirect"}, path, out)
    if "type" in it and it["type"] not in INTEREST_TYPES:
        out.append(f"{path}.type: invalid")
    if "direct_or_indirect" in it and it["direct_or_indirect"] not in DIRECTNESS:
        out.append(f"{path}.direct_or_indirect: invalid")
    if "beneficial_ownership_or_control" in it:
        b = it["beneficial_ownership_or_control"]
        if not isinstance(b, bool):
            out.append(f"{path}.beneficial_ownership_or_control: must be true or false")
        elif b and party_type in ("entity", "unspecified"):
            out.append(f"{path}.beneficial_ownership_or_control: true needs a person as interested party")
    if "details" in it and not (isinstance(it["details"], str) and len(it["details"]) <= 500):
        out.append(f"{path}.details: invalid")
    for k in ("start_date", "end_date"):
        if k in it and not is_date(it[k]):
            out.append(f"{path}.{k}: not a valid YYYY-MM-DD date")
    if is_date(it.get("start_date")) and is_date(it.get("end_date")) and it["end_date"] < it["start_date"]:
        out.append(f"{path}.end_date: before start_date")
    if "nominal" in it:
        n = it["nominal"]
        if not isinstance(n, Mapping):
            out.append(f"{path}.nominal: must be an object")
        else:
            _keys(n, {"amount", "currency"}, {"amount", "currency"}, path + ".nominal", out)
            a = n.get("amount")
            if "amount" in n and not ((_int(a) and a > 0) or (isinstance(a, str) and AMOUNT_STR_RE.match(a))):
                out.append(f"{path}.nominal.amount: must be a positive integer or decimal string")
            if "currency" in n and not (isinstance(n["currency"], str) and CCY_RE.match(n["currency"])):
                out.append(f"{path}.nominal.currency: invalid")
    if "share" in it:
        _share(it["share"], path + ".share", out)


def _share(sh: Any, path: str, out: list[str]) -> None:
    if not isinstance(sh, Mapping) or not sh:
        out.append(f"{path}: must be a non-empty object")
        return
    vals: dict[str, Decimal] = {}
    for k in sorted(sh, key=str):
        if k not in SHARE_KEYS:
            out.append(f"{path}.{k}: unknown field")
            continue
        d = _pct(sh[k])
        if d is None:
            out.append(f"{path}.{k}: must be an integer or decimal string from 0 to 100, not a float")
        else:
            vals[k] = d
    for a, b in _SHARE_CLASH:
        if a in sh and b in sh:
            out.append(f"{path}: {a} and {b} cannot be combined")
    lows = [(k, vals[k]) for k in ("minimum", "exclusiveMinimum") if k in vals]
    highs = [(k, vals[k]) for k in ("maximum", "exclusiveMaximum") if k in vals]
    for lk, lv in lows:
        for hk, hv in highs:
            exclusive = lk == "exclusiveMinimum" or hk == "exclusiveMaximum"
            if lv > hv or (exclusive and lv >= hv):
                out.append(f"{path}: {lk} is not below {hk}")


def _source(s: Any, out: list[str]) -> None:
    path = "$.source"
    if not isinstance(s, Mapping):
        out.append(f"{path}: must be an object")
        return
    req = {"type", "system", "document_sha256", "url", "retrieved_at", "extractor"}
    _keys(s, req | {"document_type", "location", "description"}, req, path, out)
    if "type" in s:
        t = s["type"]
        ok = (isinstance(t, str) and t in SOURCE_TYPES) or (
            isinstance(t, list) and 1 <= len(t) <= len(SOURCE_TYPES) and len(set(t)) == len(t)
            and all(isinstance(x, str) and x in SOURCE_TYPES for x in t))
        if not ok:
            out.append(f"{path}.type: must be a source type or a list of distinct source types")
    if "description" in s and not _str(s["description"], 1, 300):
        out.append(f"{path}.description: invalid")
    if "system" in s and not _str(s["system"], 1, 200):
        out.append(f"{path}.system: invalid")
    if "document_sha256" in s and not (isinstance(s["document_sha256"], str) and SHA_RE.match(s["document_sha256"])):
        out.append(f"{path}.document_sha256: must be 64 lower-case hex characters")
    if "url" in s and not (isinstance(s["url"], str) and URL_RE.match(s["url"])):
        out.append(f"{path}.url: must be an https URL without credentials")
    if "document_type" in s and not (isinstance(s["document_type"], str) and len(s["document_type"]) <= 100):
        out.append(f"{path}.document_type: invalid")
    if "retrieved_at" in s and not is_retrieved_at(s["retrieved_at"]):
        out.append(f"{path}.retrieved_at: must be YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ")
    if "extractor" in s:
        e = s["extractor"]
        if not isinstance(e, Mapping):
            out.append(f"{path}.extractor: must be an object")
        else:
            _keys(e, {"id", "version"}, {"id", "version"}, path + ".extractor", out)
            if "id" in e and not _str(e["id"], 1, 200):
                out.append(f"{path}.extractor.id: invalid")
            if "version" in e and not _str(e["version"], 1, 100):
                out.append(f"{path}.extractor.version: invalid")
    if "location" in s:
        loc = s["location"]
        if not isinstance(loc, Mapping) or not loc:
            out.append(f"{path}.location: must be a non-empty object")
        else:
            _keys(loc, {"page", "locator"}, set(), path + ".location", out)
            if "page" in loc and not (_int(loc["page"]) and loc["page"] >= 1):
                out.append(f"{path}.location.page: must be an integer of at least 1")
            if "locator" in loc and not _str(loc["locator"], 1, 200):
                out.append(f"{path}.location.locator: invalid")


def check_record(rec: Any) -> list[str]:
    """Return a sorted list of problems; empty means the record is valid."""
    out: list[str] = []
    if not isinstance(rec, Mapping):
        return ["$: record must be an object"]
    top = {"bods_version", "record_id", "entity", "interested_party", "interests", "statement_date", "source"}
    _keys(rec, top, top - {"record_id"}, "$", out)
    if "bods_version" in rec and rec["bods_version"] != "0.4":
        out.append("$.bods_version: must be 0.4")
    if "record_id" in rec and not _str(rec["record_id"], 1, 200):
        out.append("$.record_id: invalid")
    if "entity" in rec:
        e = rec["entity"]
        if not isinstance(e, Mapping):
            out.append("$.entity: must be an object")
        else:
            _keys(e, {"scheme", "value", "name"}, {"scheme", "value"}, "$.entity", out)
            if "scheme" in e and not (isinstance(e["scheme"], str) and SCHEME_RE.match(e["scheme"])):
                out.append("$.entity.scheme: invalid")
            if "value" in e and not _str(e["value"], 1, 200):
                out.append("$.entity.value: invalid")
            if "name" in e and not _str(e["name"], 1, 500):
                out.append("$.entity.name: invalid")
    party_type = None
    if "interested_party" in rec:
        _party(rec["interested_party"], out)
        if isinstance(rec["interested_party"], Mapping):
            party_type = rec["interested_party"].get("party_type")
    if "interests" in rec:
        ints = rec["interests"]
        if not (isinstance(ints, list) and ints):
            out.append("$.interests: must be a non-empty list")
        else:
            for i, it in enumerate(ints):
                _interest(it, i, party_type, out)
    if "statement_date" in rec and not is_date(rec["statement_date"]):
        out.append("$.statement_date: not a valid YYYY-MM-DD date")
    if "source" in rec:
        _source(rec["source"], out)
    return sorted(set(out))


def require_valid_record(rec: Any, index: int | None = None) -> None:
    problems = check_record(rec)
    if problems:
        where = "record %d" % index if index is not None else "record"
        raise MappingError("%s is invalid: %s" % (where, "; ".join(problems)))
