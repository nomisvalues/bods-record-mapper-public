"""Pure mapping from neutral ownership records to BODS 0.4 statements.

Given explicit inputs (records, ``as_of``, options and an explicit ``id_salt``) the mapper reads no clock, no environment
and no network, and its output is byte-identical whatever the input order. Without an ``id_salt`` it draws a random
per-run salt for person ids (see ``salt.py``), so person ids then differ from run to run.

Declaration scoping: every input record is one declaration about its ``entity`` (the subject). All statements built from
the record carry that subject's record id as ``declarationSubject``. The subject has one entity record per identifier.
Every interested party (entity or person) gets a record scoped to its subject, so the same holder named under two
subjects produces two records that carry the same identifiers. Linking them is entity resolution and out of scope here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable, Mapping

from . import provenance
from .canonical import content_hash, dumps
from .errors import MappingError
from .ids import fold_name, sid
from .personal_data import DEFAULT_TITLES, NAME_POLICIES, check_record, initials
from .record_check import source_types, is_date, require_valid_record
from .salt import MIN_SALT_LENGTH, new_salt

BODS_VERSION = "0.4"
_SHARE_KEYS = ("exact", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum")
_ORDER = {"entity": 0, "person": 1, "relationship": 2}


@dataclass(frozen=True)
class MappingResult:
    statements: list[dict[str, Any]]
    provenance: list[dict[str, Any]] = field(default_factory=list)
    id_salt: str = field(default="", repr=False)  # the salt used for person ids; do not log it; keep it only if you need reproducible ids


def _fail(msg: str) -> MappingError:
    return MappingError(msg)


@dataclass
class _Entity:
    record_id: str
    declaration_subject: str
    names: set = field(default_factory=set)
    identifiers: dict = field(default_factory=dict)
    jurisdictions: set = field(default_factory=set)
    contributions: dict = field(default_factory=dict)  # facts key -> (facts, source type, statement_date)


@dataclass
class _Person:
    record_id: str
    declaration_subject: str
    names: set = field(default_factory=set)
    contributions: dict = field(default_factory=dict)


def _add_identifier(ent: _Entity, scheme: str | None, scheme_name: str | None, value: str) -> None:
    ident = {"id": value}
    if scheme:
        ident["scheme"] = scheme
    if scheme_name:
        ident["schemeName"] = scheme_name
    ent.identifiers[(scheme or "", scheme_name or "", value)] = ident


def _holder_key(party: Mapping[str, Any]) -> tuple[str, ...]:
    if party.get("entity"):
        return ("id", party["entity"]["scheme"], party["entity"]["value"])
    if party.get("identifiers"):
        return ("ident",) + min((i.get("scheme") or "", i.get("scheme_name") or "", i["id"]) for i in party["identifiers"])
    return ("name", fold_name(party["display_name"]))


def _interest(it: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"type": it["type"], "directOrIndirect": it["direct_or_indirect"]}
    if "beneficial_ownership_or_control" in it:
        out["beneficialOwnershipOrControl"] = it["beneficial_ownership_or_control"]
    details = it.get("details")
    nominal = it.get("nominal")
    if nominal:
        extra = "nominal %s %s" % (nominal["amount"], nominal["currency"])
        details = "%s; %s" % (details, extra) if details else extra
    if details:
        out["details"] = details
    if "share" in it:
        out["share"] = {k: Decimal(str(v)) for k, v in it["share"].items() if k in _SHARE_KEYS}
    for src_key, dst_key in (("start_date", "startDate"), ("end_date", "endDate")):
        if it.get(src_key):
            out[dst_key] = it[src_key]
    return out


def _stamp(stmt: dict[str, Any]) -> dict[str, Any]:
    """Add the content-addressed statementId."""
    stmt["statementId"] = sid("stmt", stmt["recordType"], stmt["recordId"], content_hash(stmt))
    return stmt


def map_records(
    records: Iterable[Mapping[str, Any]],
    *,
    as_of: str,
    publisher: Mapping[str, str] | None = None,
    name_policy: str = "mask",
    id_salt: str | None = None,
    jurisdiction_names: Mapping[str, str] | None = None,
    titles: frozenset[str] = DEFAULT_TITLES,
) -> MappingResult:
    """Map records to BODS 0.4 statements plus provenance rows. Raises ``MappingError`` or ``PrivacyError``, never a bare KeyError.

    as_of: YYYY-MM-DD; the publicationDate when ``publisher`` is given.
    publisher: optional {"name": ..., "url": ...}; adds publicationDetails and source.assertedBy.
    name_policy: mask (initials, default), omit (anonymous person) or full (explicit opt-in).
    id_salt: salt mixed into person ids, so an id cannot be used to re-derive or confirm a name. If None (default), a random
        per-run salt is generated: person ids, and every id that depends on them, then differ from run to run. Pass an explicit
        salt of at least 16 characters for reproducible output. Treat it like a credential: supply it at run time, never store it
        in the repository, and use a high-entropy value. The salt used is returned in ``MappingResult.id_salt``; do not log it or store it with the output.
    Entity and person statements take statementDate from the latest contributing record and their BODS source from the
    contributing document with the latest retrieved_at.
    """
    if name_policy not in NAME_POLICIES:
        raise _fail("name_policy must be one of %s" % ", ".join(NAME_POLICIES))
    if not is_date(as_of):
        raise _fail("as_of must be a valid YYYY-MM-DD date")
    if publisher is not None and not (isinstance(publisher, Mapping) and (publisher.get("name") or publisher.get("url"))):
        raise _fail("publisher needs a name or a url")
    if id_salt is None:
        id_salt = new_salt()
    elif not isinstance(id_salt, str) or len(id_salt) < MIN_SALT_LENGTH:
        raise _fail("id_salt must be a string of at least %d characters; omit it to get a random per-run salt" % MIN_SALT_LENGTH)
    jnames = dict(jurisdiction_names or {})

    entities: dict[str, _Entity] = {}
    persons: dict[str, _Person] = {}
    relationships: dict[str, dict[str, Any]] = {}
    rel_facts: dict[str, dict[str, Any]] = {}
    rel_digest: dict[str, str] = {}

    for index, rec in enumerate(records):
        if not isinstance(rec, Mapping):
            raise _fail("record %d is invalid: record must be an object" % index)
        check_record(rec)                      # personal-data guard first, so a forbidden field is named as such
        require_valid_record(rec, index)
        facts = provenance.source_facts(rec)
        facts_key = dumps(facts)
        contribution = (facts, source_types(rec["source"]), rec["statement_date"], rec["source"].get("description"))
        party = rec["interested_party"]
        subj = rec["entity"]

        subject_rid = sid("record", "entity", subj["scheme"], subj["value"])
        ent = entities.setdefault(subject_rid, _Entity(subject_rid, subject_rid))
        _add_identifier(ent, subj["scheme"], None, subj["value"])
        if subj.get("name"):
            ent.names.add(subj["name"])
        ent.contributions[facts_key] = contribution

        interested: Any
        if party["party_type"] == "unspecified":
            interested = {"reason": party["unspecified_reason"]}
        elif party["party_type"] == "person":
            rid = sid("record", "person", id_salt, subject_rid, fold_name(party["display_name"]))
            interested = rid
            p = persons.setdefault(rid, _Person(rid, subject_rid))
            p.names.add(party["display_name"])
            p.contributions[facts_key] = contribution
        else:
            hkey = _holder_key(party)
            if hkey[0] == "name":     # a name-only holder has no public identifier: salt the fallback, like a person id
                hkey = ("salted-name", id_salt) + hkey[1:]
            rid = sid("record", "holder-entity", subject_rid, *hkey)
            interested = rid
            e = entities.setdefault(rid, _Entity(rid, subject_rid))
            if party.get("display_name"):
                e.names.add(party["display_name"])
            if party.get("entity"):
                _add_identifier(e, party["entity"]["scheme"], None, party["entity"]["value"])
            for ident in party.get("identifiers", ()):
                _add_identifier(e, ident.get("scheme"), ident.get("scheme_name"), ident["id"])
            if party.get("jurisdiction"):
                e.jurisdictions.add(party["jurisdiction"])
            e.contributions[facts_key] = contribution

        # Without a record_id the id comes from a hash of the whole record, which holds the person's name. The salt goes
        # into that hash, so a guessed name cannot be used to recompute or confirm the id.
        key = ("id", rec["record_id"]) if rec.get("record_id") else ("salted-hash", id_salt, content_hash(rec))
        rel_rid = sid("record", "relationship", *key)
        stmt: dict[str, Any] = {
            "recordId": rel_rid, "recordType": "relationship", "recordStatus": "new",
            "declarationSubject": subject_rid, "statementDate": rec["statement_date"],
            "recordDetails": {
                "isComponent": False, "subject": subject_rid, "interestedParty": interested,
                "interests": [_interest(it) for it in rec["interests"]],
            },
            "source": _bods_source(rec["source"], publisher),
            "annotations": [{"motivation": "commenting", "statementPointerTarget": "/source",
                             "description": provenance.annotation_text(facts)}],
        }
        if publisher:
            stmt["publicationDetails"] = _publication(as_of, publisher)
        digest = content_hash(stmt)
        if rel_rid in relationships:
            if rel_digest[rel_rid] != digest:
                raise _fail("two different records share the same record identity; give them distinct record_id values")
            continue
        relationships[rel_rid] = stmt
        rel_digest[rel_rid] = digest
        rel_facts[rel_rid] = facts

    statements: list[dict[str, Any]] = []
    sidecar: list[dict[str, Any]] = []

    for e in entities.values():
        idents = [e.identifiers[k] for k in sorted(e.identifiers)]
        coded = any("scheme" in i for i in idents)
        d: dict[str, Any] = {"isComponent": False, "entityType": {"type": "registeredEntity" if coded else "legalEntity"}}
        if e.names:
            d["name"] = min(e.names)
        if e.jurisdictions:
            code = min(e.jurisdictions)
            d["jurisdiction"] = {"code": code, "name": jnames.get(code, code)}
        if idents:
            d["identifiers"] = idents
        statements.append(_with_sources(
            {"recordId": e.record_id, "recordType": "entity", "recordStatus": "new", "declarationSubject": e.declaration_subject,
             "recordDetails": d}, e.contributions, publisher, as_of, sidecar))

    for p in persons.values():
        name = min(p.names)
        if name_policy == "full":
            d = {"isComponent": False, "personType": "knownPerson", "names": [{"fullName": name}]}
        elif name_policy == "mask":
            d = {"isComponent": False, "personType": "knownPerson", "names": [{"fullName": initials(name, titles)}]}
        else:
            d = {"isComponent": False, "personType": "anonymousPerson",
                 "unspecifiedPersonDetails": {"reason": "unknown",
                                              "description": "Name withheld by the publisher under its privacy policy"}}
        statements.append(_with_sources(
            {"recordId": p.record_id, "recordType": "person", "recordStatus": "new", "declarationSubject": p.declaration_subject,
             "recordDetails": d}, p.contributions, publisher, as_of, sidecar))

    for rid, stmt in relationships.items():
        _stamp(stmt)
        statements.append(stmt)
        sidecar.append(provenance.row(stmt["statementId"], rid, rel_facts[rid]))

    statements.sort(key=lambda s: (_ORDER[s["recordType"]], s["recordId"], s["statementId"]))
    sidecar.sort(key=lambda r: (r["statement_id"], dumps(r)))
    return MappingResult(statements, sidecar, id_salt)


def map_record(record: Mapping[str, Any], *, as_of: str, **options: Any) -> MappingResult:
    return map_records([record], as_of=as_of, **options)


def _publication(as_of: str, publisher: Mapping[str, str]) -> dict[str, Any]:
    pub = {k: publisher[k] for k in ("name", "url") if publisher.get(k)}
    return {"publicationDate": as_of, "bodsVersion": BODS_VERSION, "publisher": pub}


def _bods_source(src: Mapping[str, Any], publisher: Mapping[str, str] | None) -> dict[str, Any]:
    desc = "%s; document sha256 %s" % (src["system"], src["document_sha256"])
    if src.get("document_type"):
        desc = "%s; %s" % (desc, src["document_type"])
    if src.get("description"):
        desc = "%s; %s" % (src["description"], desc)
    out: dict[str, Any] = {"type": list(source_types(src)), "description": desc, "url": src["url"], "retrievedAt": src["retrieved_at"]}
    if publisher and publisher.get("name"):
        out["assertedBy"] = [{"name": publisher["name"]}]
    return out


def _with_sources(stmt, contributions, publisher, as_of, sidecar):
    """Entity and person statements: statementDate is the latest contributing statement_date; the BODS source is the
    contributing document with the latest retrieved_at (ties broken by the canonical form of its facts)."""
    items = [contributions[k] for k in sorted(contributions)]
    stmt["statementDate"] = max(c[2] for c in items)
    facts, src_type, _, src_description = max(items, key=lambda c: (c[0]["retrieved_at"], dumps(c[0])))
    stmt["source"] = _bods_source(
        {"type": list(src_type), "system": facts["source_system"], "document_sha256": facts["document_sha256"],
         "url": facts["source_url"], "retrieved_at": facts["retrieved_at"], "description": src_description}, publisher)
    if publisher:
        stmt["publicationDetails"] = _publication(as_of, publisher)
    _stamp(stmt)
    for c in items:
        sidecar.append(provenance.row(stmt["statementId"], stmt["recordId"], c[0]))
    return stmt
