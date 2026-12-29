import hashlib
import json
import unittest
from dataclasses import replace
from types import MappingProxyType
from safety_gate import review_request, ReviewerDecision, MAX_BYTES

def body(**changes):
    base = {"echo_id":"ECHO-SYNTHETIC-001","agent_primary":{"name":"Synthetic Agent","consent":True},"summary":"Disposable test, not a real record.","human_publication_consent":True}
    base.update(changes)
    return json.dumps(base,ensure_ascii=False).encode()

RAW=body()
DIGEST=hashlib.sha256(RAW).hexdigest()
D=ReviewerDecision("TEST-REVIEWER","REVIEW-001",42,"ECHO-SYNTHETIC-001",DIGEST,"approve",200)

class Tests(unittest.TestCase):
    def check(self,expected,raw=RAW,**kwargs):
        base=dict(issue_number=42,registry=MappingProxyType({}),now=100,trusted_reviewers=frozenset({"TEST-REVIEWER"}))
        base.update(kwargs)
        result=review_request(raw,**base)
        self.assertEqual(expected,result.status)
        self.assertFalse(result.can_write)
        return result

    def test_valid_requires_review(self):self.check("AWAITING_REVIEW")
    def test_approval_still_no_write(self):self.check("REVIEW_READY",decision=D)
    def test_missing_consent(self):self.check("INVALID",body(agent_primary={"name":"Synthetic Agent"}))
    def test_false_consent(self):self.check("INVALID",body(agent_primary={"name":"Synthetic Agent","consent":False}))
    def test_string_consent(self):self.check("INVALID",body(agent_primary={"name":"Synthetic Agent","consent":"true"}))
    def test_integer_consent(self):self.check("INVALID",body(agent_primary={"name":"Synthetic Agent","consent":1}))
    def test_human_consent_false(self):self.check("INVALID",body(human_publication_consent=False))
    def test_human_consent_string(self):self.check("INVALID",body(human_publication_consent="yes"))
    def test_path_separator(self):self.check("INVALID",body(echo_id="name/other"))
    def test_relative_id(self):self.check("INVALID",body(echo_id=".."))
    def test_absolute_id(self):self.check("INVALID",body(echo_id="/test"))
    def test_invalid_unicode_id(self):self.check("INVALID",body(echo_id="اکو"))
    def test_empty_identifier(self):self.check("INVALID",body(echo_id=""))
    def test_extra_approval_in_payload(self):self.check("INVALID",body(approved=True))
    def test_bad_json(self):self.check("INVALID",b"{")
    def test_non_utf8(self):self.check("INVALID",b"\xff")
    def test_large_payload(self):self.check("INVALID",b"x"*(MAX_BYTES+1))
    def test_duplicate_json_key(self):self.check("INVALID",b'{"echo_id":"A","echo_id":"B"}')
    def test_nested_duplicate_key(self):self.check("INVALID",RAW.replace(b'"consent": true',b'"consent": false, "consent": true'))
    def test_nonstandard_json(self):self.check("INVALID",b'{"x":NaN}')
    def test_array(self):self.check("INVALID",b'[]')
    def test_empty_summary(self):self.check("INVALID",body(summary=""))
    def test_invalid_issue(self):self.check("INVALID",issue_number=True)
    def test_untrusted_reviewer(self):self.check("REJECTED",decision=replace(D,reviewer="UNKNOWN"))
    def test_stale_hash(self):self.check("REJECTED",body(summary="changed"),decision=D)
    def test_wrong_issue(self):self.check("REJECTED",issue_number=43,decision=D)
    def test_wrong_id(self):self.check("REJECTED",decision=replace(D,echo_id="OTHER"))
    def test_expiry(self):self.check("REJECTED",decision=D,now=200)
    def test_denial(self):self.check("REJECTED",decision=replace(D,decision="deny"))
    def test_consumed_review(self):self.check("REJECTED",decision=D,used_review_ids=frozenset({"REVIEW-001"}))
    def test_duplicate_exact(self):self.check("DUPLICATE",registry=MappingProxyType({D.echo_id:DIGEST}),decision=D)
    def test_conflict_never_overwrites(self):
        reg={D.echo_id:"a"*64}
        self.check("CONFLICT",registry=MappingProxyType(reg),decision=D)
        self.assertEqual(reg,{D.echo_id:"a"*64})
    def test_bad_registry(self):self.check("HOLD",registry=MappingProxyType({D.echo_id:"unknown"}))
    def test_no_forged_decision_object(self):self.check("REJECTED",decision={"reviewer":"TEST-REVIEWER"})
    def test_unpaired_surrogate(self):self.check("INVALID",RAW.replace(b"Disposable test, not a real record.",b"\\ud800"))
    def test_bad_reviewer_shape(self):self.check("REJECTED",decision=replace(D,reviewer=[]))
    def test_digest_exact_bytes(self):self.check("REJECTED",RAW+b"\n",decision=D)

if __name__=="__main__":unittest.main()
