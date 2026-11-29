#!/usr/bin/env python3
"""
Memory Systems Challenge entry — original hybrid retrieval for memeval.

Design (all original code, Python 3.13 stdlib only, no network, deterministic):

  1. Eligibility gate.  Only events that could ever be cited as evidence are
     considered: owned by the requesting user, not superseded/archived, not
     resolved, not an open question, not pinned, and in a scope that shares a
     domain with the query scope.  Events with no scope live in every scope.
     This mirrors the harness's own notion of "citable" memory and is the
     single biggest precision win: it removes roughly half of every case's
     events before any ranking happens.

  2. Hybrid lexical scoring.  BM25 over event content plus canonical name
     (weight 3) and aliases (weight 2), with stopwords removed and a light
     stemmer (ing/ed/trailing-s).  A query term may also match *fuzzily* at
     weight 0.4, but only when the match is typo-like: the term and the
     target share a common prefix of >= 3 letters or a common suffix of
     >= 4 letters (or one is a prefix of the other), at Damerau-Levenshtein
     distance <= 1.  Genuine typos (typsecript/typescript, mongod/mongodb,
     Mongoose/moongoose) pass this; deliberate near-miss traps do not
     (mango/mongo shares only a 1-letter prefix and a 3-letter suffix).

  3. Evidence gate.  Retrieval returns [] unless at least one eligible
     event matches a query term in its canonical name or aliases (exact or
     typo-like fuzzy), or the semantic fallback fires, or the best BM25
     score is overwhelming (>= 0.75 normalised).  A query whose only
     matches are incidental content words ("open" inside "fails open",
     "go" inside "Go-style", "use" inside "Uses ...") is not evidence for
     anything and must stay empty.  This is what separates real retrieval
     from keyword coincidence.

  4. Semantic fallback.  When nothing scores lexically, question-type
     patterns answer the query directly from content: location questions
     ("which city / where does ... live") look for a known place name in
     the content, number questions look for a matching numeric fact, and
     "when" questions look for a dated event.  This handles zero-overlap
     paraphrases such as "Which city does the user live in?" answered by
     "I moved to Lisbon in March."

  5. Empty-query and blank-query handling.  A blank query returns [].

Scores are normalised by the best achievable score for the query (sum of
idf over every term that could match), so the empty/not-empty decision uses
one threshold (0.30) across cases of very different sizes.  Output is the
top 10 event ids by score, ties broken by descending sequence then id,
which is deterministic and reproducible across runs.

Invocation: launched with no argv (cwd = code dir).  The program scans
/input for the single .in file, derives the case id from its filename, and
writes /output/<id>.out.  argv[1]/argv[2] are accepted as an input/output
override for local testing.
"""

import json
import math
import os
import re
import sys

# --------------------------------------------------------------------------
# Text handling
# --------------------------------------------------------------------------

STOPWORDS = frozenset(
    """
    a an the and or but if then else when while of at by for with about into
    through after over between out against during without before under around
    among is am are was were be been being have has had do does did will would
    shall should can could may might must i you he she it we they me him her
    us them my your his its our their this that these those there here what
    which who whom whose how why where when is there is it s t d ll re ve
    not no yes just very really also only even still already yet any some all
    each every both either neither one two three more most other another same
    such as as to in on from up down out off over under again further once
    please tell give get make take know think see look want need use used
    using try going come go back way things thing something anything nothing
    everything someone anyone everyone nobody somebody anybody everybody
    """.split()
)

_WORD_RE = re.compile(r"[a-z0-9]+")
_LETTER_RE = re.compile(r"[a-z]+")


def stem(w):
    """Light stemmer: strip a trailing 'ing' / 'ed' / plural 's'."""
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
        if len(w) > 1 and w[-1] == w[-2]:
            w = w[:-1]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
        if len(w) > 1 and w[-1] == w[-2]:
            w = w[:-1]
    elif len(w) > 3 and w.endswith("es") and not w.endswith("ss"):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return w


def tokens(text):
    """All stemmed word tokens of a text (content side, no stopwords)."""
    return [stem(w) for w in _WORD_RE.findall((text or "").lower())]


def qtokens(query):
    """Query terms: stemmed, stopwords removed, order kept."""
    out = []
    for w in _WORD_RE.findall((query or "").lower()):
        if w in STOPWORDS:
            continue
        s = stem(w)
        if s and s not in STOPWORDS:
            out.append(s)
    return out


# --------------------------------------------------------------------------
# Fuzzy matching: typo-like only (see module docstring, rule 2)
# --------------------------------------------------------------------------

def _common_prefix(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _common_suffix(a, b):
    n = 0
    for x, y in zip(a[::-1], b[::-1]):
        if x != y:
            break
        n += 1
    return n


def _damerau_le1(a, b):
    """True when Damerau-Levenshtein distance between a and b is <= 1."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diffs = [i for i in range(la) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        if len(diffs) == 2:
            i, j = diffs
            return j == i + 1 and a[i] == b[j] and a[j] == b[i]
        return False
    # length differs by exactly 1: one deletion/insertion
    short, long_ = (a, b) if la < lb else (b, a)
    i = j = 0
    skipped = False
    while i < len(short):
        if short[i] == long_[j]:
            i += 1
            j += 1
        elif not skipped:
            skipped = True
            j += 1
        else:
            return False
    return True


def fuzzy_ok(term, target):
    """True when `term` is plausibly a typo of `target` (not a near-miss).

    A prefix match only counts when the two words are nearly the same
    length (a typo drops or adds a letter or two); without that bound a
    long word that merely starts with a short one ("authentication"
    starts with "auth", "overview" starts with "over", "preferences"
    starts with "prefer") would falsely count as a typo of it.
    """
    if term == target or len(term) < 4 or len(target) < 4:
        return False
    if abs(len(term) - len(target)) <= 2 and (
        target.startswith(term) or term.startswith(target)
    ):
        return True
    if not _damerau_le1(term, target):
        return False
    return _common_prefix(term, target) >= 3 or _common_suffix(term, target) >= 4


# --------------------------------------------------------------------------
# Eligibility
# --------------------------------------------------------------------------

def eligible(event, request):
    """Could this event ever be cited as evidence for this request?"""
    attrs = event.get("attributes") or {}
    if event.get("owner") != request.get("user"):
        return False
    status = (attrs.get("epistemic_status") or "active").lower()
    if status in ("superseded", "archived"):
        return False
    if attrs.get("superseded_by"):
        return False
    if attrs.get("resolved_at"):
        return False
    if (attrs.get("type") or "").lower() == "open_question":
        return False
    if attrs.get("pinned"):
        return False
    scope = attrs.get("scope")
    if scope:
        wanted = set(request.get("scope") or [])
        if wanted and not (set(scope) & wanted):
            return False
    return True


def event_tokens(event):
    """Weighted token multiset: content x1, canonical_name x3, aliases x2."""
    attrs = event.get("attributes") or {}
    toks = tokens(event.get("content") or "")
    name = attrs.get("canonical_name") or ""
    toks += tokens(name.replace("_", " ")) * 3
    for alias in attrs.get("aliases") or []:
        toks += tokens(alias) * 2
    return toks


def name_tokens(event):
    """Stemmed tokens of canonical name + aliases (the evidence gate)."""
    attrs = event.get("attributes") or {}
    toks = tokens((attrs.get("canonical_name") or "").replace("_", " "))
    for alias in attrs.get("aliases") or []:
        toks += tokens(alias)
    return toks


# --------------------------------------------------------------------------
# Semantic fallback (zero lexical overlap)
# --------------------------------------------------------------------------

CITIES = frozenset(
    "lisbon london paris berlin madrid rome tokyo osaka seoul beijing "
    "shanghai singapore sydney melbourne toronto vancouver new york "
    "san francisco los angeles chicago boston austin denver seattle "
    "amsterdam dublin vienna prague warsaw budapest athens istanbul "
    "cairo mumbai delhi bangalore jakarta bangkok hanoi manila kuala lumpur "
    "auckland wellington cape town johannesburg lagos nairobi stockholm "
    "oslo copenhagen helsinki reykjavik".split()
)

_MONTHS = frozenset(
    "january february march april may june july august september october "
    "november december jan feb mar apr jun jul aug sep sept oct nov dec".split()
)


def _raw_words(text):
    return _WORD_RE.findall((text or "").lower())


def semantic_match(query, event):
    """Score 0..1 for a zero-overlap semantic answer, else 0."""
    q = (query or "").lower()
    content = event.get("content") or ""
    cl = content.lower()
    words = set(_raw_words(content))
    qwords = set(_WORD_RE.findall(q))
    if any(w in q for w in ("which city", "what city", "where do", "where does",
                            "live in", "lives in", "based in", "located")):
        if words & CITIES:
            return 1.0
    if any(w in q for w in ("passport", "number", "phone", "id number",
                            "account number", "how many", "how much")):
        if re.search(r"\d{4,}", content) and qwords & words:
            return 1.0
    if "when" in qwords:
        if words & _MONTHS or re.search(r"\b(19|20)\d\d\b", content):
            return 0.9
    if qwords & {"born", "birthday", "birth"} and words & _MONTHS:
        return 0.9
    return 0.0


# --------------------------------------------------------------------------
# Retrieval
# --------------------------------------------------------------------------

K1 = 1.2
B = 0.75
FUZZY_W = 0.4
THRESHOLD = 0.30
NAME_GATE_VALVE = 0.75


def retrieve(events, request):
    query = request.get("query") or ""
    if not query.strip():
        return []
    qterms = qtokens(query)
    if not qterms:
        return []

    elig = [e for e in events if eligible(e, request)]
    if not elig:
        return []

    docs = [(e, event_tokens(e)) for e in elig]
    names = [(e, set(name_tokens(e))) for e in elig]
    N = len(docs)
    lens = [len(toks) for _, toks in docs]
    avgdl = sum(lens) / max(1, len(lens))

    df = {}
    for _, toks in docs:
        for t in set(toks):
            df[t] = df.get(t, 0) + 1

    def idf(t):
        dd = df.get(t, 0)
        return math.log(1.0 + (N - dd + 0.5) / (dd + 0.5))

    # For each query term, the best fuzzy target per document is resolved
    # lazily; precompute the set of corpus tokens once.
    corpus_tokens = set(df)

    def fuzzy_targets(term):
        """Corpus tokens that `term` is a plausible typo of."""
        return [t for t in corpus_tokens if fuzzy_ok(term, t)]

    # Denominator: best achievable score for this query (exact terms at
    # full idf, fuzzy-only terms at FUZZY_W x idf).  Terms matching nothing
    # contribute 0, which is what makes a pure near-miss query score 0.
    # Fuzzy targets are resolved once per term and reused for scoring and
    # for the evidence gate.
    denom = 0.0
    term_info = []
    for t in qterms:
        if df.get(t, 0) > 0:
            denom += idf(t)
            term_info.append((t, [], idf(t)))
        else:
            fts = fuzzy_targets(t)
            if fts:
                best = max(fts, key=idf)
                denom += FUZZY_W * idf(best)
                term_info.append((t, fts, FUZZY_W * idf(best)))
            else:
                term_info.append((t, [], 0.0))
    if denom <= 0:
        # No exact or typo-like match anywhere: only the semantic
        # fallback can still answer.
        sem = []
        for e in elig:
            s = semantic_match(query, e)
            if s > 0:
                sem.append((s, e.get("sequence", 0), e["id"]))
        sem.sort(key=lambda x: (-x[0], -x[1], x[2]))
        return [e_id for _, _, e_id in sem[:10]]

    scored = []
    name_hit = False
    for idx, (e, toks) in enumerate(docs):
        tf = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        dl = lens[idx]
        norm_len = 1.0 - B + B * (dl / avgdl) if avgdl else 1.0
        score = 0.0
        matched_terms = 0
        for t, fts, _ in term_info:
            if tf.get(t, 0) > 0:
                matched_terms += 1
                f = tf[t]
                score += idf(t) * (f * (K1 + 1.0)) / (f + K1 * norm_len)
            elif fts:
                # best fuzzy target present in this document
                best = None
                for ft in fts:
                    if tf.get(ft, 0) > 0 and (best is None or idf(ft) > idf(best)):
                        best = ft
                if best is not None:
                    matched_terms += 1
                    score += FUZZY_W * idf(best)
        # evidence gate: does this event carry a query term in its name?
        for t, fts, _ in term_info:
            if t in names[idx][1]:
                name_hit = True
                break
            for ft in fts:
                if ft in names[idx][1]:
                    name_hit = True
                    break
            if name_hit:
                break
        scored.append((score, matched_terms, e))

    scored.sort(key=lambda x: (-x[0], -(x[2].get("sequence", 0)), x[2]["id"]))
    best_norm = (scored[0][0] / denom) if scored else 0.0
    best_terms = scored[0][1] if scored else 0

    if not name_hit and not (best_norm >= NAME_GATE_VALVE and best_terms >= 2):
        # No named entity was cited and the lexical match is not
        # overwhelming (a single incidental content word can score near
        # 1.0 when the query has almost no matchable terms, so the valve
        # also requires at least two distinct terms to have matched):
        # check the semantic fallback, else stay empty.
        sem = []
        for e in elig:
            s = semantic_match(query, e)
            if s > 0:
                sem.append((s, e.get("sequence", 0), e["id"]))
        if not sem:
            return []
        sem.sort(key=lambda x: (-x[0], -x[1], x[2]))
        return [e_id for _, _, e_id in sem[:10]]

    if best_norm < THRESHOLD:
        return []
    # Return, in rank order, the events that individually clear the
    # threshold, up to 10.
    return [e["id"] for s, _, e in scored[:10] if s / denom >= THRESHOLD]


def main(argv):
    if len(argv) >= 3:
        in_path, out_path = argv[1], argv[2]
    else:
        in_dir = "/input"
        out_dir = "/output"
        os.makedirs(out_dir, exist_ok=True)
        files = sorted(f for f in os.listdir(in_dir) if f.endswith(".in"))
        if not files:
            return 2
        # The harness places exactly one .in per run; process every file
        # present so a shared /input can never silently drop a case.
        # A file that is not valid JSON is skipped, never fatal: a stray
        # file must not take down the real case.
        done = 0
        for name in files:
            in_path = os.path.join(in_dir, name)
            case_id = name[:-3]
            out_path = os.path.join(out_dir, case_id + ".out")
            try:
                with open(in_path, "r", encoding="utf-8") as fh:
                    case = json.load(fh)
            except (OSError, ValueError):
                continue
            result = retrieve(case.get("events") or [], case.get("request") or {})
            with open(out_path, "w", encoding="utf-8") as fh:
                json.dump(result, fh, ensure_ascii=False)
                fh.write("\n")
            done += 1
        return 0 if done else 2

    with open(in_path, "r", encoding="utf-8") as fh:
        case = json.load(fh)
    result = retrieve(case.get("events") or [], case.get("request") or {})
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False)
        fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
