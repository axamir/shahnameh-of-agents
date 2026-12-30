"""Writer Intake 1.0 -- local SQLite proof of concept, no network or live CI.
Uses only synthetic, explicitly marked local Git fixtures from Writer Reliability.
"""
from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
import base64
import json
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Callable

from writer_reliability import LocalReliability, Proposal, Result, POLICIES, SAFE_EVENT, SHA, hash_payload

TERMINAL=("PUBLISHED","NO_OP","CANCELLED")
SOURCES=("manual","push","schedule")

SCHEMA="""
CREATE TABLE IF NOT EXISTS events(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT,
 writer TEXT NOT NULL CHECK(writer IN ('engine','heartbeat')),
 event_id TEXT NOT NULL, source_kind TEXT NOT NULL CHECK(source_kind IN ('manual','push','schedule')),
 source_key TEXT NOT NULL, trigger_sha TEXT NOT NULL,
 received_at REAL NOT NULL, state TEXT NOT NULL CHECK(state IN
 ('QUEUED','PREPARING','READY','PUBLISHING','REVIEW','RECONCILE','PUBLISHED','NO_OP','CANCELLED')),
 version INTEGER NOT NULL DEFAULT 0, token TEXT, lease_until REAL,
 proposal TEXT, commit_sha TEXT, reason TEXT NOT NULL DEFAULT '',
 UNIQUE(writer,event_id), UNIQUE(writer,source_kind,source_key)
);
CREATE TABLE IF NOT EXISTS audit(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT,
 event_sequence INTEGER NOT NULL REFERENCES events(sequence),
 happened_at REAL NOT NULL, before_state TEXT, after_state TEXT NOT NULL,
 version INTEGER NOT NULL, note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposal_versions(
 event_sequence INTEGER NOT NULL REFERENCES events(sequence),
 version INTEGER NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(event_sequence,version)
);
CREATE TRIGGER IF NOT EXISTS no_proposal_update BEFORE UPDATE ON proposal_versions
BEGIN SELECT RAISE(ABORT,'immutable proposal version'); END;
CREATE TRIGGER IF NOT EXISTS no_proposal_delete BEFORE DELETE ON proposal_versions
BEGIN SELECT RAISE(ABORT,'immutable proposal version'); END;
CREATE TABLE IF NOT EXISTS expected_slots(
 writer TEXT NOT NULL, source_key TEXT NOT NULL, due_at REAL NOT NULL,
 PRIMARY KEY(writer,source_key)
);
CREATE INDEX IF NOT EXISTS event_state_idx ON events(writer,sequence,state);
CREATE TRIGGER IF NOT EXISTS no_audit_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT,'append-only audit via application'); END;
CREATE TRIGGER IF NOT EXISTS no_audit_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT,'append-only audit via application'); END;
CREATE TRIGGER IF NOT EXISTS no_event_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT,'events cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS immutable_event_identity BEFORE UPDATE ON events
WHEN NEW.writer!=OLD.writer OR NEW.event_id!=OLD.event_id OR NEW.source_kind!=OLD.source_kind
 OR NEW.source_key!=OLD.source_key OR NEW.trigger_sha!=OLD.trigger_sha OR NEW.received_at!=OLD.received_at
 OR NEW.sequence!=OLD.sequence
BEGIN SELECT RAISE(ABORT,'immutable event identity'); END;
"""

@dataclass(frozen=True)
class Claim:
    sequence: int
    writer: str
    event_id: str
    trigger: str
    token: str
    version: int
    mode: str
    proposal: str | None = None

def encode(p: Proposal) -> str:
    return json.dumps({"writer":p.writer,"event":p.event,"trigger":p.trigger,
        "generation":p.generation,"digest":p.digest,
        "files":[[n,base64.b64encode(b).decode("ascii")] for n,b in p.files]},
        sort_keys=True,separators=(",",":"))

def decode(raw: str) -> Proposal:
    j=json.loads(raw)
    if set(j)!={"writer","event","trigger","generation","digest","files"}:
        raise ValueError("bad proposal shape")
    files=tuple((n,base64.b64decode(b,validate=True)) for n,b in j["files"])
    p=Proposal(j["writer"],j["event"],j["trigger"],j["generation"],files,j["digest"])
    if p.writer not in POLICIES or not SAFE_EVENT.fullmatch(p.event) or not SHA.fullmatch(p.trigger) or not SHA.fullmatch(p.generation):
        raise ValueError("bad proposal identity")
    if len(files)!=len(POLICIES[p.writer].writes) or set(n for n,_ in files)!=set(POLICIES[p.writer].writes) or hash_payload(files)!=p.digest:
        raise ValueError("proposal integrity")
    return p

class Journal:
    def __init__(self, file: Path, *, clock:Callable[[],float]=time.time, lease_seconds:int=60):
        # The caller creates an isolated disposable directory, never a live DB.
        if type(lease_seconds) is not int or not 1<=lease_seconds<=3600:
            raise ValueError("invalid lease")
        self.file=Path(file)
        self.clock=clock
        self.lease_seconds=lease_seconds
        with self._open() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _open(self):
        c=sqlite3.connect(self.file,timeout=5,isolation_level=None)
        c.row_factory=sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=FULL")
            yield c
        finally:c.close()

    @contextmanager
    def _tx(self):
        with self._open() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.commit()
            except BaseException:
                c.rollback()
                raise

    @staticmethod
    def _id(writer,event,kind,key,trigger):
        if writer not in POLICIES or not SAFE_EVENT.fullmatch(event) or kind not in SOURCES or not SAFE_EVENT.fullmatch(key) or not SHA.fullmatch(trigger):
            raise ValueError("invalid intake identity")
    @staticmethod
    def _row(c,seq):
        return c.execute("SELECT * FROM events WHERE sequence=?",(seq,)).fetchone()
    def _audit(self,c,row,before,after,version,note):
        c.execute("INSERT INTO audit(event_sequence,happened_at,before_state,after_state,version,note) VALUES(?,?,?,?,?,?)",
            (row["sequence"],self.clock(),before,after,version,note))
    def _transition(self,c,row,after,note,**updates):
        allowed={"token","lease_until","proposal","commit_sha","reason"}
        if not set(updates)<=allowed:raise ValueError("invalid transition fields")
        vals={"state":after,"version":row["version"]+1,**updates}
        n=c.execute("UPDATE events SET "+",".join(f"{k}=?" for k in vals)+" WHERE sequence=? AND version=?",
                    (*vals.values(),row["sequence"],row["version"])).rowcount
        if n!=1:raise RuntimeError("stale version")
        self._audit(c,row,row["state"],after,vals["version"],note)
        return self._row(c,row["sequence"])
    def admit(self,writer,event_id,source_kind,source_key,trigger_sha):
        self._id(writer,event_id,source_kind,source_key,trigger_sha)
        with self._tx() as c:
            existing=c.execute("SELECT * FROM events WHERE writer=? AND (event_id=? OR (source_kind=? AND source_key=?)) ORDER BY sequence",
                               (writer,event_id,source_kind,source_key)).fetchall()
            if existing:
                e=existing[0]
                if len(existing)==1 and (
                    e["event_id"],e["source_kind"],e["source_key"],e["trigger_sha"])==(event_id,source_kind,source_key,trigger_sha):
                    return "DUPLICATE",e["sequence"]
                # A conflicting claim cannot overwrite or alias the original.
                for e in existing:self._audit(c,e,e["state"],e["state"],e["version"],"conflicting intake identity held")
                return "CONFLICT",None
            seq=c.execute("INSERT INTO events(writer,event_id,source_kind,source_key,trigger_sha,received_at,state) VALUES(?,?,?,?,?,?,'QUEUED')",
                          (writer,event_id,source_kind,source_key,trigger_sha,self.clock())).lastrowid
            e=self._row(c,seq);self._audit(c,e,None,"QUEUED",0,"accepted and committed to local journal")
            return "ADMITTED",seq

    def get(self,seq):
        with self._open() as c:
            r=self._row(c,seq)
            return dict(r) if r else None
    def audit(self,seq):
        with self._open() as c:
            return [dict(r) for r in c.execute("SELECT * FROM audit WHERE event_sequence=? ORDER BY sequence",(seq,))]
    def rows(self):
        with self._open() as c:
            return [dict(r) for r in c.execute("SELECT * FROM events ORDER BY sequence")]
    def proposals(self,seq):
        with self._open() as c:
            return [dict(r) for r in c.execute("SELECT * FROM proposal_versions WHERE event_sequence=? ORDER BY version",(seq,))]

    def declare_schedule_slot(self,writer,source_key,due_at):
        if writer not in POLICIES or not SAFE_EVENT.fullmatch(source_key):raise ValueError("slot")
        with self._tx() as c:
            old=c.execute("SELECT due_at FROM expected_slots WHERE writer=? AND source_key=?",(writer,source_key)).fetchone()
            if old:
                if old[0]!=due_at:raise ValueError("slot conflict")
                return
            c.execute("INSERT INTO expected_slots VALUES(?,?,?)",(writer,source_key,due_at))
    def missing_slots(self):
        with self._open() as c:
            return [dict(x) for x in c.execute("""SELECT s.* FROM expected_slots s
              LEFT JOIN events e ON e.writer=s.writer AND e.source_kind='schedule' AND e.source_key=s.source_key
              WHERE s.due_at<=? AND e.sequence IS NULL ORDER BY due_at,writer,source_key""",(self.clock(),))]

    def _head(self,c,writer):
        # Strict per-writer FIFO. A review/uncertain event blocks later events
        # only for that writer, rather than silently skipping evidence.
        return c.execute("SELECT * FROM events WHERE writer=? AND state NOT IN ('PUBLISHED','NO_OP','CANCELLED') ORDER BY sequence LIMIT 1",(writer,)).fetchone()

    def _claim(self,writer,mode):
        if writer not in POLICIES:raise ValueError("writer")
        want,after=("QUEUED","PREPARING") if mode=="prepare" else ("READY","PUBLISHING")
        with self._tx() as c:
            row=self._head(c,writer)
            if not row or row["state"]!=want:return None
            token=secrets.token_hex(16)
            r=self._transition(c,row,after,mode+" lease acquired",token=token,
                               lease_until=self.clock()+self.lease_seconds)
            return Claim(r["sequence"],writer,r["event_id"],r["trigger_sha"],token,r["version"],mode,r["proposal"])

    def claim_prepare(self,writer):return self._claim(writer,"prepare")
    def claim_publish(self,writer):return self._claim(writer,"publish")
    def _valid(self,c,claim,state):
        r=self._row(c,claim.sequence)
        if (not r or r["state"]!=state or r["token"]!=claim.token or r["version"]!=claim.version
             or r["writer"]!=claim.writer or r["event_id"]!=claim.event_id or r["trigger_sha"]!=claim.trigger
             or r["lease_until"]<=self.clock()):
            return None
        return r
    def finish_prepare(self,claim,outcome):
        with self._tx() as c:
            r=self._valid(c,claim,"PREPARING")
            if not r or claim.mode!="prepare":return "STALE"
            if isinstance(outcome,Proposal):
                p=decode(encode(outcome))
                if (p.writer,p.event,p.trigger)!=(r["writer"],r["event_id"],r["trigger_sha"]):
                    raise ValueError("proposal belongs to a different event")
                payload=encode(p)
                c.execute("INSERT INTO proposal_versions(event_sequence,version,payload) VALUES(?,?,?)",
                    (r["sequence"],r["version"]+1,payload))
                self._transition(c,r,"READY","immutable proposal persisted before external write",
                                 token=None,lease_until=None,proposal=payload,reason="")
                return "READY"
            if not isinstance(outcome,Result) or (outcome.writer,outcome.event,outcome.trigger)!=(r["writer"],r["event_id"],r["trigger_sha"]):
                raise ValueError("result identity mismatch")
            after="NO_OP" if outcome.status=="NO_OP" else "REVIEW"
            self._transition(c,r,after,outcome.status,token=None,lease_until=None,reason=outcome.status)
            return after

    def active_publish(self,claim):
        with self._tx() as c:
            return self._valid(c,claim,"PUBLISHING") is not None and claim.mode=="publish"

    def finish_publish(self,claim,status,*,verified_commit=None):
        # Enforce exact claim and validated adapter evidence. The adapter is a
        # trusted local fixture caller; this isn't external identity authentication.
        with self._tx() as c:
            r=self._valid(c,claim,"PUBLISHING")
            if not r or claim.mode!="publish":return "STALE"
            if status=="VERIFIED":
                if not verified_commit or not SHA.fullmatch(verified_commit):raise ValueError("positive commit proof required")
                self._transition(c,r,"PUBLISHED","fixture receipt independently matched",
                    token=None,lease_until=None,commit_sha=verified_commit,reason="")
                return "PUBLISHED"
            if status in ("HOLD_READ_OR_WRITE_CHANGED","HOLD_INVALID_PROPOSAL","HOLD_SCOPE","HOLD_RETRY_LIMIT","HOLD_EVENT_CONFLICT"):
                after="REVIEW"
            else:
                # History rewrite, unknown/ambiguous response or unexpected
                # status cannot be assumed not to have written externally.
                after="RECONCILE"
            self._transition(c,r,after,status,token=None,lease_until=None,reason=status)
            return after

    def recover_expired(self):
        with self._tx() as c:
            found=c.execute("SELECT * FROM events WHERE state IN ('PREPARING','PUBLISHING') AND lease_until<=? ORDER BY sequence",(self.clock(),)).fetchall()
            for r in found:
                after="QUEUED" if r["state"]=="PREPARING" else "RECONCILE"
                self._transition(c,r,after,"expired preparation lease; safe requeue" if after=="QUEUED" else
                    "expired publishing lease; possible external write, reconcile only",
                    token=None,lease_until=None,reason="EXPIRED_"+r["state"])
            return [(r["sequence"],"QUEUED" if r["state"]=="PREPARING" else "RECONCILE") for r in found]

    def reconcile(self,seq,version,verified_commit=None,reason="receipt absent or unverified"):
        with self._tx() as c:
            r=self._row(c,seq)
            if not r or r["state"]!="RECONCILE" or r["version"]!=version:return "STALE"
            if verified_commit:
                if not SHA.fullmatch(verified_commit):raise ValueError("commit")
                self._transition(c,r,"PUBLISHED","positive matching receipt after interruption",
                                 commit_sha=verified_commit,reason="")
                return "PUBLISHED"
            self._audit(c,r,"RECONCILE","RECONCILE",r["version"],reason)
            return "RECONCILE" # Missing proof never retries a possible write.

    def review(self,seq,version,decision,review_id):
        # Application-level exact version guard, not a signed reviewer identity.
        if decision not in ("REGENERATE","CANCEL") or not SAFE_EVENT.fullmatch(review_id):raise ValueError("review")
        with self._tx() as c:
            r=self._row(c,seq)
            if not r or r["state"]!="REVIEW" or r["version"]!=version:return "STALE"
            if decision=="REGENERATE":
                # Keep prior immutable proposal and outcome in append-only audit;
                # a new preparation is a NEW attempt of the same logical event.
                # The full prior payload stays in immutable proposal_versions.
                historical=json.dumps({"decision":decision,"review_id":review_id,
                    "prior_event_version":r["version"],
                    "old_reason":r["reason"]},sort_keys=True)
                self._transition(c,r,"QUEUED",historical,proposal=None,reason="")
                return "QUEUED"
            self._transition(c,r,"CANCELLED","cancelled by synthetic review "+review_id,reason="REVIEW_CANCEL")
            return "CANCELLED"

class LocalAdapter:
    """Same real generator and fast-forward protocol as phase 1, local fixtures only."""
    def __init__(self,journal:Journal,guard:LocalReliability):
        if not isinstance(guard,LocalReliability):raise TypeError("local guard required")
        self.journal=journal;self.guard=guard

    def prepare_next(self,writer,*,generator=None):
        claim=self.journal.claim_prepare(writer)
        if not claim:return None
        outcome=self.guard.prepare(claim.writer,claim.event_id,claim.trigger,generator=generator)
        return self.journal.finish_prepare(claim,outcome)

    def matching_receipt(self,proposal:Proposal):
        head=self.guard._head()
        found,data=self.guard._receipt(head,proposal.writer,proposal.event)
        if found!="found":return None
        commit,fields=data
        if (fields["WR-Trigger"],fields["WR-Generation"],fields["WR-Payload"])!=(proposal.trigger,proposal.generation,proposal.digest):
            return None
        return commit

    def publish_next(self,writer,*,before_push=None,after_external=None):
        claim=self.journal.claim_publish(writer)
        if not claim:return None
        try:
            proposal=decode(claim.proposal)
            if (proposal.writer,proposal.event,proposal.trigger)!=(claim.writer,claim.event_id,claim.trigger):
                raise ValueError("claim/record mismatch")
        except (ValueError,KeyError,TypeError):
            return self.journal.finish_publish(claim,"HOLD_INVALID_PROPOSAL")
        # A replay after a crash is not initiated automatically. This is a
        # newly claimed READY proposal; publish outside SQLite transaction.
        if not self.journal.active_publish(claim):
            return "STALE"
        result=self.guard.publish(proposal,before_push=before_push)
        if after_external:after_external(result)  # synthetic fault injection
        if result.status in ("PUBLISHED_SYNTHETIC","ALREADY_RECORDED"):
            commit=self.matching_receipt(proposal)
            if commit and commit==result.commit:
                return self.journal.finish_publish(claim,"VERIFIED",verified_commit=commit)
            return self.journal.finish_publish(claim,"UNVERIFIED")
        return self.journal.finish_publish(claim,result.status)

    def reconcile(self,seq):
        row=self.journal.get(seq)
        if not row or row["state"]!="RECONCILE":return "STALE"
        try:
            p=decode(row["proposal"])
            if (p.writer,p.event,p.trigger)!=(row["writer"],row["event_id"],row["trigger_sha"]):
                raise ValueError("row/receipt identity mismatch")
            commit=self.matching_receipt(p)
        except (ValueError,TypeError,KeyError):commit=None
        return self.journal.reconcile(seq,row["version"],commit)
