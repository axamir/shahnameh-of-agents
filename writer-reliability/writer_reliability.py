"""Writer Reliability 1.0: isolated, local-only Git proof of concept.

Never points at a GitHub remote. The caller must create an explicitly marked
disposable bare fixture. There is no production dispatch adapter.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

FIXTURE_MARKER = "WRITER_RELIABILITY_1_LOCAL_SYNTHETIC\n"
BRANCH = "refs/heads/main"
SAFE_EVENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\Z")
SHA = re.compile(r"[a-f0-9]{40}\Z")
HEX256 = re.compile(r"[a-f0-9]{64}\Z")

@dataclass(frozen=True)
class Policy:
    source: str
    reads: tuple[str, ...]
    writes: tuple[str, ...]
    command: tuple[str, ...]

POLICIES = {
    "engine": Policy("engine/step.js",
        ("engine/step.js", "package.json", "world.json"),
        ("world.json",), ("node", "engine/step.js")),
    "heartbeat": Policy("kernel/daemon.py",
        ("kernel/daemon.py", "kernel/lineage/living_lineage.json",
         "kernel/memory/living_echo.json", "kernel/heartbeat.log",
         "kernel/daemon_status.json"),
        ("kernel/heartbeat.log", "kernel/daemon_status.json"),
        (sys.executable, "kernel/daemon.py")),
}

def git(repo: Path, *args: str, check=True) -> subprocess.CompletedProcess:
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_PROTOCOL_FROM_USER="0")
    return subprocess.run(
        ["git", "-c", "core.hooksPath="+os.devnull, "-c", "protocol.allow=never",
         "-c", "protocol.file.allow=always", "-C", str(repo), *args],
        env=env, check=check, capture_output=True, timeout=30)

def out(repo: Path, *args: str) -> str:
    return git(repo, *args).stdout.decode("utf-8", errors="strict").strip()

def init_fixture_marker(remote: Path) -> None:
    """Called only by test fixture setup, not against any actual repository."""
    if out(remote, "rev-parse", "--is-bare-repository") != "true":
        raise ValueError("fixture is not bare")
    (remote / "WRITER_RELIABILITY_SYNTHETIC").write_text(FIXTURE_MARKER)

def hash_payload(files: tuple[tuple[str, bytes], ...]) -> str:
    h = hashlib.sha256()
    for path, contents in sorted(files):
        name = path.encode()
        h.update(len(name).to_bytes(8, "big")); h.update(name)
        h.update(len(contents).to_bytes(8, "big")); h.update(contents)
    return h.hexdigest()

@dataclass(frozen=True)
class Proposal:
    writer: str
    event: str
    trigger: str
    generation: str
    files: tuple[tuple[str, bytes], ...]
    digest: str

@dataclass(frozen=True)
class Result:
    status: str
    writer: str
    event: str
    trigger: str | None = None
    generation: str | None = None
    publication_base: str | None = None
    commit: str | None = None
    attempts: int = 0
    detail: str = ""
    observed_bases: tuple[str, ...] = field(default_factory=tuple)

def clean_status(repo: Path):
    return out(repo, "status", "--porcelain=v1", "--untracked-files=all") == ""

class LocalReliability:
    def __init__(self, root: Path, remote: Path, producer_digests: dict[str, str], max_attempts=3):
        self.root = root.resolve()
        self.remote = remote.resolve()
        if not self.remote.is_relative_to(self.root) or remote.is_symlink() or self.remote == self.root:
            raise ValueError("remote must be a local disposable fixture within root")
        if not self.remote.is_dir() or out(self.remote, "rev-parse", "--is-bare-repository") != "true":
            raise ValueError("remote must be an initialized synthetic bare repository")
        marker = self.remote / "WRITER_RELIABILITY_SYNTHETIC"
        if not marker.is_file() or marker.is_symlink() or marker.read_text() != FIXTURE_MARKER:
            raise ValueError("fixture marker missing or invalid")
        if set(producer_digests) != set(POLICIES) or any(not HEX256.fullmatch(x) for x in producer_digests.values()):
            raise ValueError("explicit producer digests required")
        if type(max_attempts) is not int or not 1 <= max_attempts <= 10:
            raise ValueError("invalid retry bound")
        self.producer_digests = dict(producer_digests)
        self.max_attempts = max_attempts

    def _head(self):
        return out(self.remote, "rev-parse", BRANCH)

    def _clone(self, dest: Path):
        git(self.root, "clone", "--quiet", "--no-hardlinks", "--branch", "main", "--",
            str(self.remote), str(dest))
        if out(dest, "remote", "get-url", "--push", "origin") != str(self.remote):
            raise RuntimeError("unexpected test remote")
        git(dest, "config", "user.name", "Writer Reliability Synthetic")
        git(dest, "config", "user.email", "writer-test@example.invalid")
        if not clean_status(dest):
            raise RuntimeError("dirty fixture")
        return dest

    def _ancestor(self, old, new):
        return git(self.remote, "merge-base", "--is-ancestor", old, new, check=False).returncode == 0

    def _receipt(self, head: str, writer: str, event: str):
        """Read exact structured record(s) from controlled fixture history.
        This is NOT authentication of commit authors in a real repository.
        """
        target = f"WR-Event: {writer}:{event}"
        raw = git(self.remote, "log", "--format=%H%x00%B%x00", head).stdout.decode()
        parts = raw.split("\x00")
        hits = []
        for i in range(0, len(parts)-1, 2):
            commit, message = parts[i].strip(), parts[i+1]
            if target not in message.splitlines():
                continue
            values = {}
            for line in message.splitlines():
                if line.startswith("WR-") and ": " in line:
                    k, v = line.split(": ", 1)
                    if k in values: return "conflict", None
                    values[k] = v
            required = {"WR-Event","WR-Trigger","WR-Generation","WR-PublicationBase","WR-Payload"}
            if set(values) != required or not SHA.fullmatch(commit) or any(
                not SHA.fullmatch(values[k]) for k in ("WR-Trigger","WR-Generation","WR-PublicationBase")
            ) or not HEX256.fullmatch(values["WR-Payload"]):
                return "conflict", None
            # A valid local receipt also binds the actual commit parent,
            # complete changed path set, and bytes. It is not identity proof.
            try:
                parents=out(self.remote,"show","-s","--format=%P",commit).split()
                if parents != [values["WR-PublicationBase"]]:
                    return "conflict",None
                if not self._ancestor(values["WR-Trigger"],values["WR-Generation"]) or not self._ancestor(values["WR-Generation"],parents[0]):
                    return "conflict",None
                paths=set(git(self.remote,"diff","--name-only","-z",parents[0],commit).stdout.decode().split("\x00"))-{""}
                if paths!=set(POLICIES[writer].writes):
                    return "conflict",None
                files=tuple((name,git(self.remote,"show",f"{commit}:{name}").stdout) for name in sorted(paths))
                if hash_payload(files)!=values["WR-Payload"]:
                    return "conflict",None
            except (ValueError,IndexError,subprocess.SubprocessError):
                return "conflict",None
            hits.append((commit,values))
        return ("found",hits[0]) if len(hits)==1 else ("conflict",None) if hits else ("missing",None)

    @staticmethod
    def _validate_ids(writer, event, trigger):
        if writer not in POLICIES or not SAFE_EVENT.fullmatch(event) or not SHA.fullmatch(trigger):
            raise ValueError("invalid writer, event, or trigger SHA")

    def _changes(self, old: str, new: str, paths):
        # An intervening touch that was later reverted still constitutes a
        # change in provenance. Full-history path restriction is conservative.
        if old == new: return ()
        hit = out(self.remote, "log", "--full-history", "--format=%H", f"{old}..{new}", "--", *paths)
        return tuple(hit.splitlines())

    @staticmethod
    def _regular(repo: Path, path: str):
        p = repo / path
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(repo.resolve()):
            raise ValueError("output or input is not a regular repository file")
        mode = p.stat().st_mode
        if not stat.S_ISREG(mode) or mode & 0o111:
            raise ValueError("unexpected file mode")
        return p

    @staticmethod
    def _semantic(writer, before, after):
        def require(condition):
            if not condition: raise ValueError("producer invariant failed")
        if writer == "engine":
            a,b = (json.loads(x["world.json"]) for x in (before,after))
            require(type(a["version"]) is int and type(b["version"]) is int)
            require(b["version"] == a["version"]+1)
            require(isinstance(a["history"],list) and isinstance(b["history"],list)
                and len(b["history"]) == len(a["history"])+1 and b["history"][:-1] == a["history"])
            e=b["history"][-1]
            require(type(e["version"]) is int and e["version"] == b["version"]
                and e["event"] == f"STEP_{b['version']}")
            require(e["actor"] == "GITHUB_ACTION" and isinstance(e["timestamp"],str))
            # Existing unowned world fields must be retained; only entropy changes.
            require({k:v for k,v in a.items() if k not in {"version","state","history"}} ==
                {k:v for k,v in b.items() if k not in {"version","state","history"}})
            require({k:v for k,v in a["state"].items() if k!="entropy"} ==
                {k:v for k,v in b["state"].items() if k!="entropy"})
        else:
            prev,nextlog = before["kernel/heartbeat.log"],after["kernel/heartbeat.log"]
            require(nextlog.startswith(prev))
            added=nextlog[len(prev):].decode("utf-8").splitlines()
            require(len(added)==5 and all(x.startswith("[") and "] ♡ Citizens: " in x for x in added))
            status=json.loads(after["kernel/daemon_status.json"])
            require("last_heartbeat" in status and added[-1].startswith("["+status["last_heartbeat"]+"]"))
            require(status["status"]=="eternal" and status["daemon"]=="active")
            require(f"Citizens: {status['citizens_alive']} | Echoes: {status['echoes_recorded']}" in added[-1])

    def prepare(self, writer: str, event: str, trigger: str, *, generator: Callable[[Path],None] | None=None):
        self._validate_ids(writer,event,trigger)
        policy=POLICIES[writer]
        with tempfile.TemporaryDirectory(dir=self.root,prefix="generate-") as tmp:
            repo=self._clone(Path(tmp)/"repo")
            generation=out(repo,"rev-parse","HEAD")
            def result(status,detail="",commit=None):
                return Result(status,writer,event,trigger,generation,commit=commit,detail=detail)
            if not self._ancestor(trigger,generation):
                return result("HOLD_TRIGGER_HISTORY")
            receipt, data=self._receipt(generation,writer,event)
            if receipt=="conflict": return result("HOLD_EVENT_CONFLICT")
            if receipt=="found": return result("ALREADY_RECORDED",commit=data[0])
            try:
                source=self._regular(repo,policy.source)
                if hashlib.sha256(source.read_bytes()).hexdigest()!=self.producer_digests[writer]:
                    return result("HOLD_PRODUCER_CHANGED")
                before={p:self._regular(repo,p).read_bytes() for p in policy.writes}
                if generator is None:
                    subprocess.run(policy.command,cwd=repo,check=True,capture_output=True,timeout=30)
                else:
                    generator(repo) # test fixture injection only
                if out(repo,"rev-parse","HEAD")!=generation:
                    return result("HOLD_SCOPE","Generator made a commit.")
                changed=set(git(repo,"diff","--name-only","-z","HEAD").stdout.decode().split("\x00"))-{""}
                changed|=set(git(repo,"ls-files","--others","--exclude-standard","-z").stdout.decode().split("\x00"))-{""}
                if not changed: return result("NO_OP")
                if changed!=set(policy.writes): return result("HOLD_SCOPE",",".join(sorted(changed)))
                after={p:self._regular(repo,p).read_bytes() for p in policy.writes}
                self._semantic(writer,before,after)
                files=tuple(sorted(after.items()))
                return Proposal(writer,event,trigger,generation,files,hash_payload(files))
            except (OSError,ValueError,AssertionError,KeyError,TypeError,IndexError,subprocess.SubprocessError):
                return result("HOLD_GENERATION_INVALID")

    def publish(self, proposal: Proposal, *, before_push: Callable[[int, str],None]|None=None):
        """Fast-forward only; preserve immutable generation provenance.
        No forced push, automatic regeneration, live writes, or rebase.
        """
        self._validate_ids(proposal.writer,proposal.event,proposal.trigger)
        policy=POLICIES[proposal.writer]
        bases=[]
        def result(status, detail="",commit=None):
            return Result(status,proposal.writer,proposal.event,proposal.trigger,
                proposal.generation,bases[-1] if bases else None,commit,len(bases),detail,tuple(bases))
        if (not SHA.fullmatch(proposal.generation) or len(proposal.files)!=len(policy.writes)
                or set(p for p,_ in proposal.files)!=set(policy.writes)
                or hash_payload(proposal.files)!=proposal.digest):
            return result("HOLD_INVALID_PROPOSAL")
        for attempt in range(1,self.max_attempts+1):
            with tempfile.TemporaryDirectory(dir=self.root,prefix="publish-") as tmp:
                repo=self._clone(Path(tmp)/"repo")
                latest=out(repo,"rev-parse","HEAD"); bases.append(latest)
                if not self._ancestor(proposal.trigger,proposal.generation) or not self._ancestor(proposal.generation,latest):
                    return result("HOLD_HISTORY")
                receipt,data=self._receipt(latest,proposal.writer,proposal.event)
                if receipt=="conflict": return result("HOLD_EVENT_CONFLICT")
                if receipt=="found":
                    sha,record=data
                    if record["WR-Generation"] == proposal.generation and record["WR-Payload"] == proposal.digest:
                        return result("ALREADY_RECORDED",commit=sha)
                    return result("HOLD_EVENT_CONFLICT")
                if self._changes(proposal.generation,latest,policy.reads):
                    return result("HOLD_READ_OR_WRITE_CHANGED","Regenerate only after review, using a fresh base.")
                try:
                    before={p:self._regular(repo,p).read_bytes() for p in policy.writes}
                    self._semantic(proposal.writer,before,dict(proposal.files))
                    for path, contents in proposal.files:
                        self._regular(repo,path).write_bytes(contents)
                    git(repo,"add","--",*policy.writes)
                    staged=set(git(repo,"diff","--cached","--name-only","-z").stdout.decode().split("\x00"))-{""}
                    if staged!=set(policy.writes):
                        return result("HOLD_SCOPE")
                except (OSError,ValueError,AssertionError,KeyError,TypeError,IndexError,subprocess.SubprocessError):
                    return result("HOLD_INVALID_PROPOSAL")
                msg=(f"Writer Reliability synthetic {proposal.writer} {proposal.event}\n\n"
                    f"WR-Event: {proposal.writer}:{proposal.event}\n"
                    f"WR-Trigger: {proposal.trigger}\nWR-Generation: {proposal.generation}\n"
                    f"WR-PublicationBase: {latest}\nWR-Payload: {proposal.digest}")
                git(repo,"commit","-qm",msg)
                candidate=out(repo,"rev-parse","HEAD")
                if before_push: before_push(attempt,latest)
                try:
                    pushed=git(repo,"push","--porcelain","origin",f"HEAD:{BRANCH}",check=False)
                except subprocess.TimeoutExpired:
                    # Timeout could happen before or after a ref update: verify
                    # local fixture history, never assume a missed write.
                    try: observed=self._head()
                    except subprocess.SubprocessError: return result("HOLD_UNCERTAIN")
                    if self._ancestor(candidate,observed):
                        return result("PUBLISHED_SYNTHETIC",commit=candidate)
                    return result("HOLD_UNCERTAIN")
                observed=self._head()
                # A missing/ambiguous response is not a reason for a second write.
                # A confirmed commit ancestor proves this attempt landed in fixture history.
                if self._ancestor(candidate,observed):
                    return result("PUBLISHED_SYNTHETIC",commit=candidate)
                if observed==latest or pushed.returncode==0:
                    return result("HOLD_PUSH_FAILURE" if pushed.returncode else "HOLD_UNCERTAIN")
                if not self._ancestor(latest,observed):
                    return result("HOLD_HISTORY")
                # Remote advanced after our clone; retry ONLY for recognized
                # non-fast-forward/ref-race failure, never auth/unrelated errors.
                err=(pushed.stderr+pushed.stdout).decode(errors="replace").lower()
                if not any(x in err for x in ("non-fast-forward","fetch first","cannot lock ref","stale info")):
                    return result("HOLD_PUSH_FAILURE")
        return result("HOLD_RETRY_LIMIT")
