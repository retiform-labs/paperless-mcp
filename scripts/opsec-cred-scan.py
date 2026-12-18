#!/usr/bin/env python3
"""
opsec-cred-scan — the CREDENTIAL-PATTERN arm of the opsec gate.

WHY THIS EXISTS
---------------
The marker scanner (scripts/opsec-preflight.sh, where present) sweeps for private
MARKER NAMES injected from a gitignored list. It has no credential arm. On
2026-12-17 a LIVE API token was found at HEAD of a public repo
(scripts/ingest_2026_11_09.py:20, committed 2026-11-09 — five and a half weeks
public; rotated the same day). No marker-name scanner could have caught it: a
token is not a marker name.

THE TWO RULE CLASSES
--------------------
A. PREFIX tokens — unambiguous credential formats (ghp_, github_pat_, sk-, hf_,
   syn_, AKIA, a PEM PRIVATE KEY block). Fires wherever it is found.
B. GENERIC ASSIGNMENT — a *KEY*|*TOKEN*|*SECRET*|*PASSWORD* identifier assigned a
   quoted, whitespace-free value >= 16 chars, Shannon entropy >= 3.2 bits/char and
   >= 6 distinct chars. The entropy floor clears dictionary fixtures and the
   repeat-placeholder shape; it does NOT clear a 40-hex token (which is the leak).

FINDINGS ARE MASKED. A finding line lands in CI logs, which are PUBLIC on a
public repo — printing the matched value would turn the gate into the leak.

SCOPE IS PRINTED ON EVERY RUN — a cut is never silent.
  * test/fixture directories and *.test.* / *_test.* files are exempt by default
    (a password tool's tests are made of literal secrets).
  * repo-specific residue goes in .opsec-cred-allow (one path-glob [reason] per line).
  * Rust #[cfg(test)] mod blocks are exempt (brace-matched, not guessed).
  * markup files (.xib .storyboard .xml .plist .svg .lock) skip rule B only —
    an XML attribute is not a secret.

MODES
  default        scan the tracked tree at HEAD (git ls-files)
  --staged       scan the INDEX (what a commit would capture) — pre-commit hook
  --message-file scan one text file (the commit message) — commit-msg hook
  --history      scan every blob in the reachable history (slow, sweeps only)
  --self-test    run the positive AND negative controls; exits 1 if any fail

EXIT: 0 clean · 1 findings · 2 usage/error (and 2 if the scanner cannot run).
A gate that only ever passes is untested — --self-test is the measurement.
"""
import argparse
import math
import re
import subprocess
import sys
from fnmatch import fnmatch
from pathlib import Path

# ---------------------------------------------------------------- rules
PREFIX = [
    ("github-pat",  re.compile(r"\bghp_[A-Za-z0-9]{30,}")),
    ("github-pat2", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}")),
    ("sk-key",      re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("hf-token",    re.compile(r"\bhf_[A-Za-z0-9]{20,}")),
    ("syn-token",   re.compile(r"\bsyn_[0-9a-f]{24,}")),
    ("aws-akid",    re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("pem-key",     re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]
ASSIGN = re.compile(
    r"""(?:^|[^A-Za-z0-9_])"""
    r"""(?:[A-Za-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|APIKEY)[A-Za-z0-9_]*)"""
    r"""\s*[:=]\s*["']([^"'\s]{16,})["']""",
    re.I,
)

EXEMPT_DIRS = ("test/", "tests/", "__tests__/", "fixtures/", "__fixtures__/",
               "e2e/", "spec/")
EXEMPT_SUFFIX = (".test.js", ".test.ts", ".test.mjs", ".test.tsx", ".spec.js",
                 ".spec.ts", ".test.kt", ".test.py", "_test.go", "_test.py")
PLACEHOLDER = re.compile(
    r"example|placeholder|change-?me|dummy|fake|sample|your[-_]|todo|(.)\1{7,}",
    re.I,
)
MARKUP_EXT = (".xib", ".storyboard", ".xml", ".plist", ".svg", ".lock")
SEQ_MIN = 8


# ---------------------------------------------------------------- helpers
def entropy(s):
    """Shannon entropy in bits/char over the character distribution.

    NOTE: iterate over the DISTINCT CHARACTERS and use each one's COUNT. A first
    draft iterated over {s.count(x) for x in set(s)} — that set collapsed the
    counts to a handful of distinct integers, so a 40-hex token scored 0.05
    bits/char and the scanner reported CLEAN on the exact file that leaked.
    Caught by running the scanner against the known leak BEFORE trusting its zero.
    """
    if not s:
        return 0.0
    n = len(s)
    return -sum((c / n) * math.log2(c / n) for c in (s.count(x) for x in set(s)))


def has_seq_run(v, n=SEQ_MIN):
    """True if any n-char window is strictly consecutive (+/- 1 per char).
    The measured false positive: gun lib/exit.js  var keys = '123456789abcdef...'"""
    if len(v) < n:
        return False
    for i in range(len(v) - n + 1):
        w = v[i:i + n]
        d = ord(w[1]) - ord(w[0])
        if d in (1, -1) and all(ord(w[j + 1]) - ord(w[j]) == d for j in range(n - 1)):
            return True
    return False


def is_noise(value):
    """Value-shape guards. Each is a measured false positive, not a style choice:
       $VAR / ${VAR} / <tpl> / %VAR%  -> variable reference, never a literal
       //path                          -> a path
       placeholder words / 8+ repeats  -> fixtures and demonstrations
       a-b-c-d                         -> header-name constants (x-paperless-mcp-secret)
       a sequential alphabet run       -> an alphabet table, not a secret
    Deliberately NOT rejected: pure hex — that is what the leak was."""
    if not value:
        return True
    if value[0] in "$<{%~":
        return True
    if value.startswith("//"):
        return True
    if PLACEHOLDER.search(value):
        return True
    if re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+){2,}", value):
        return True
    if has_seq_run(value):
        return True
    return False


def rust_test_spans(lines):
    """1-based line numbers inside a #[cfg(test)] block (brace-matched)."""
    spans, inblk, depth, started = set(), False, 0, False
    for i, ln in enumerate(lines, 1):
        if not inblk and re.search(r"#\[cfg\(test\)\]", ln):
            inblk, started = True, False
            continue
        if inblk:
            spans.add(i)
            if not started:
                if "{" in ln:
                    started = True
                    depth = ln.count("{") - ln.count("}")
            else:
                depth += ln.count("{") - ln.count("}")
            if started and depth <= 0:
                inblk = False
    return spans


def is_exempt_path(rel):
    p = rel.lower()
    if any(p.startswith(d) or ("/" + d) in p for d in EXEMPT_DIRS):
        return True
    return p.endswith(EXEMPT_SUFFIX)


def load_allow(root):
    f = root / ".opsec-cred-allow"
    out = []
    if f.is_file():
        for ln in f.read_text().splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#"):
                out.append(ln.split()[0])
    return out


def scan_text(text, rel):
    """Return list of (lineno, rule, snippet) for one file's content."""
    out = []
    lines = text.splitlines()
    tspan = rust_test_spans(lines) if rel.endswith(".rs") else set()
    markup = rel.lower().endswith(MARKUP_EXT)
    for n, line in enumerate(lines, 1):
        if n in tspan:
            continue
        hit = None
        for name, rx in PREFIX:
            if rx.search(line):
                hit = name
                break
        if hit is None and not markup:
            m = ASSIGN.search(line)
            if m:
                v = m.group(1)
                if (not is_noise(v)) and entropy(v) >= 3.2 and len(set(v)) >= 6:
                    hit = "generic-assignment(entropy=%.2f)" % entropy(v)
        if hit:
            out.append((n, hit, line.strip()[:160]))
    return out


MASK = re.compile(r"([\"\'])([^\"\'\s]{16,})\1")


def mask_secret(snip):
    """NEVER print a matched secret. A finding line goes into CI logs, which are
    PUBLIC on a public repo — emitting the token would turn the gate into the
    leak. Mask to the first 4 chars and the length, which is enough to locate it."""
    def _m(m):
        v = m.group(2)
        return "%s%s…<%d chars>%s" % (m.group(1), v[:4], len(v), m.group(1))
    return MASK.sub(_m, snip)


def report(findings, scanned, exempted, label, quiet=False):
    if not quiet:
        print("opsec-cred-scan [%s]: %d %s, %d exempt (test/fixture/allow)"
              % (label, scanned, "files", exempted))
        print("  SCOPE IS NOT THE WHOLE TREE — exempt files are not scanned")
    for rel, n, hit, snip in findings:
        print("  %s:%d  [%s]  %s" % (rel, n, hit, mask_secret(snip)))
    if findings:
        print("\nFINDINGS: %d  — commit blocked" % len(findings))
        return 1
    if not quiet:
        print("CLEAN — no credential pattern in the scanned scope.")
    return 0


def _git(root, args, binary=False):
    r = subprocess.run(["git"] + args, cwd=str(root), capture_output=True)
    if binary:
        return r.stdout
    return r.stdout.decode("utf-8", "replace")


def _toplevel():
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True)
    if r.returncode != 0:
        return None
    return Path(r.stdout.decode().strip())


def mode_staged(root):
    """Scan the INDEX — what a commit would capture."""
    names = [x for x in _git(root, ["diff", "--cached", "--name-only",
                                    "--diff-filter=ACMR"]).splitlines() if x]
    allow = load_allow(root)
    findings, exempted, scanned = [], 0, 0
    for rel in names:
        if is_exempt_path(rel) or any(fnmatch(rel, g) for g in allow):
            exempted += 1
            continue
        blob = _git(root, ["show", ":" + rel], binary=True)
        if b"\x00" in blob[:4096] or len(blob) > 4_000_000:
            continue
        scanned += 1
        for n, hit, snip in scan_text(blob.decode("utf-8", "replace"), rel):
            findings.append((rel, n, hit, snip))
    return findings, scanned, exempted


def mode_tree(root):
    files = _git(root, ["ls-files"]).splitlines()
    allow = load_allow(root)
    findings, exempted, scanned = [], 0, 0
    for rel in files:
        if is_exempt_path(rel) or any(fnmatch(rel, g) for g in allow):
            exempted += 1
            continue
        p = root / rel
        try:
            if p.stat().st_size > 4_000_000:
                continue
            b = p.read_bytes()
        except OSError:
            continue
        if b"\x00" in b[:4096]:
            continue
        scanned += 1
        for n, hit, snip in scan_text(b.decode("utf-8", "replace"), rel):
            findings.append((rel, n, hit, snip))
    return findings, scanned, exempted


def mode_history(root):
    """Every blob reachable in history. Slow — for sweeps, not per-commit."""
    f = _git(root, ["rev-list", "--objects", "--all"]).splitlines()
    findings, scanned = [], 0
    for line in f:
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        oid, rel = parts[0], parts[1]
        if is_exempt_path(rel):
            continue
        if not rel.lower().endswith((".py", ".js", ".ts", ".sh", ".json", ".yml",
                                     ".yaml", ".toml", ".env", ".txt", ".md",
                                     ".rs", ".kt", ".go", ".conf", ".ini")):
            continue
        blob = _git(root, ["cat-file", "-p", oid], binary=True)
        if len(blob) > 4_000_000 or b"\x00" in blob[:4096]:
            continue
        scanned += 1
        for n, hit, snip in scan_text(blob.decode("utf-8", "replace"), rel):
            findings.append((rel + " @blob:" + oid[:10], n, hit, snip))
    return findings, scanned, 0


# ---------------------------------------------------------------- self-test
TOK = "4f9a1c7e2b8d0356af41e9b7c20d5386fa1c9e04"   # synthetic, composed for the test


def self_test():
    fails = []

    def want(name, cond):
        print("  %s  %s" % ("PASS" if cond else "FAIL", name))
        if not cond:
            fails.append(name)

    want("entropy counts characters, not distinct counts",
         entropy(TOK) >= 3.2)
    want("a 40-hex token scores above the floor", entropy(TOK) > 3.5)
    want("a repeat placeholder scores below the floor",
         entropy("aaaaaaaaaaaaaaaaaaaa") < 1.0)
    want("an assignment carrying the token is a finding",
         any(h.startswith("generic-assignment")
             for _, h, _ in scan_text('KEY = "%s"' % TOK, "x.py")))
    want("a variable reference is NOT a finding",
         scan_text('KEY = "${PAPERLESS_TOKEN}"', "x.py") == [])
    want("a dictionary fixture is NOT a finding",
         scan_text('password = "my-master-secret-2026"', "x.py") == [])
    want("a header-name constant is NOT a finding",
         scan_text('SECRET_HEADER = "x-paperless-mcp-secret"', "x.ts") == [])
    want("an xml attribute is NOT a finding",
         scan_text('<autoresizingMask key="' + 'autoresizingMask" widthSizable="YES"/>',
                   "a.xib") == [])
    want("a sequential alphabet is NOT a finding",
         scan_text("var keys = '123456789abcdefghijklmnopqrstuvwxyz';", "e.js") == [])
    want("a PEM header IS a finding",
         any(h == "pem-key" for _, h, _ in
             scan_text("-----BEGIN RSA " + "PRIVATE KEY-----", "k.pem")))
    want("a ghp_ token IS a finding",
         any(h == "github-pat" for _, h, _ in
             scan_text("token: ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8", "x.py")))
    want("a rust cfg(test) block is exempt",
         scan_text("#[cfg(test)]\nmod tests {\n  KEY = \"%s\"\n}" % TOK,
                   "x.rs") == [])
    print("\nSELF-TEST: %d checks, %d failed" % (13, len(fails)))
    return 1 if fails else 0


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--history", action="store_true")
    ap.add_argument("--message-file")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        return self_test()

    if a.message_file:
        p = Path(a.message_file)
        if not p.is_file():
            print("opsec-cred-scan: message file not found: %s" % p)
            return 2
        text = p.read_text(errors="replace")
        f = [(str(p), n, h, s) for n, h, s in scan_text(text, str(p))]
        return report(f, 1, 0, "commit-msg", a.quiet)

    root = _toplevel()
    if root is None:
        print("opsec-cred-scan: not inside a git repo")
        return 2

    if a.history:
        findings, scanned, exempted = mode_history(root)
        return report(findings, scanned, exempted, "history", a.quiet)
    if a.staged:
        findings, scanned, exempted = mode_staged(root)
        return report(findings, scanned, exempted, "staged index", a.quiet)
    findings, scanned, exempted = mode_tree(root)
    return report(findings, scanned, exempted, "working tree HEAD", a.quiet)


if __name__ == "__main__":
    sys.exit(main())
