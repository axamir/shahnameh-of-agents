"""Local, non-writing reference model for review of synthetic Echo requests.

This is not an authenticated production gate. Trust in ReviewerDecision is
a precondition of the model. Do not construct it from issue content.
No network, repository mutations, subprocesses, or record-writing entry point.
"""
from dataclasses import dataclass
import hashlib
import json
import re
from typing import Mapping, FrozenSet

MAX_BYTES = 16_384
ID = re.compile(r"[A-Z0-9][A-Z0-9_-]{0,79}", re.ASCII)
HEX = re.compile(r"[0-9a-f]{64}", re.ASCII)
REQUIRED = {"echo_id", "agent_primary", "summary", "human_publication_consent"}
AGENT_FIELDS = {"name", "consent"}

class Invalid(ValueError):
    pass

def _pairs(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise Invalid("duplicate_key")
        result[k] = v
    return result

def _constant(_):
    raise Invalid("nonstandard_json_constant")

@dataclass(frozen=True)
class ReviewerDecision:
    """Simulated trusted, out-of-band decision. Never parsed from request JSON."""
    reviewer: str
    review_id: str
    issue_number: int
    echo_id: str
    digest: str
    decision: str
    expires_at: int

@dataclass(frozen=True)
class Result:
    status: str
    reason: str
    echo_id: str | None = None
    sha256: str | None = None
    # All paths in this local model are non-writing.
    can_write: bool = False

def _valid_text(value, length):
    return isinstance(value, str) and 0 < len(value.strip()) <= length and all(
        (ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF) or c in "\n\t" for c in value
    )

def review_request(
    raw: bytes, *, issue_number: int, registry: Mapping[str, str],
    now: int, trusted_reviewers: FrozenSet[str] = frozenset(),
    decision: ReviewerDecision | None = None,
    used_review_ids: FrozenSet[str] = frozenset(),
) -> Result:
    if type(issue_number) is not int or issue_number <= 0:
        return Result("INVALID", "invalid_source_issue")
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES or not raw:
        return Result("INVALID", "invalid_size")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
        if not isinstance(data, dict) or set(data) != REQUIRED:
            raise Invalid("request_shape")
        eid = data["echo_id"]
        if not isinstance(eid, str) or not ID.fullmatch(eid):
            raise Invalid("invalid_record_id")
        agent = data["agent_primary"]
        if not isinstance(agent, dict) or set(agent) != AGENT_FIELDS or not _valid_text(agent["name"], 120):
            raise Invalid("agent_shape")
        if type(agent["consent"]) is not bool or agent["consent"] is not True:
            raise Invalid("agent_consent_not_explicit")
        if type(data["human_publication_consent"]) is not bool or data["human_publication_consent"] is not True:
            raise Invalid("human_publication_consent_not_explicit")
        if not _valid_text(data["summary"], 4000):
            raise Invalid("invalid_summary")
    except (UnicodeDecodeError, json.JSONDecodeError, Invalid, RecursionError) as e:
        return Result("INVALID", str(e) if isinstance(e, Invalid) else "invalid_json")
    digest = hashlib.sha256(raw).hexdigest()
    r = lambda status, reason: Result(status, reason, eid, digest)
    existing = registry.get(eid)
    if existing is not None:
        if not isinstance(existing, str) or not HEX.fullmatch(existing):
            return r("HOLD", "registry_integrity_unknown")
        return r("DUPLICATE", "same_bytes_no_op") if existing == digest else r("CONFLICT", "existing_record_not_overwritten")
    if decision is None:
        return r("AWAITING_REVIEW", "separate_authenticated_review_required")
    if not isinstance(decision, ReviewerDecision) or not isinstance(decision.reviewer, str) or decision.reviewer not in trusted_reviewers:
        return r("REJECTED", "untrusted_reviewer")
    if (not isinstance(decision.review_id, str) or not ID.fullmatch(decision.review_id)
        or decision.review_id in used_review_ids):
        return r("REJECTED", "invalid_or_used_review")
    if (type(decision.issue_number) is not int or decision.issue_number != issue_number
        or decision.echo_id != eid or decision.digest != digest):
        return r("REJECTED", "review_does_not_bind_exact_request")
    if type(now) is not int or type(decision.expires_at) is not int or decision.expires_at <= now:
        return r("REJECTED", "expired_or_invalid_review")
    if decision.decision != "approve":
        return r("REJECTED", "review_not_approved")
    return r("REVIEW_READY", "synthetic_review_only_no_write")
