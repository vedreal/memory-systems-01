# Memory Systems Challenge — hybrid retrieval for memeval

[![Memory Systems Challenge](https://make.fun/badge/u-keen-tapir-59-memory-systems-challenge-beat-the-3eae6ed7.svg)](https://make.fun/c/u-keen-tapir-59-memory-systems-challenge-beat-the-3eae6ed7)
[![Rank](https://make.fun/badge/u-keen-tapir-59-memory-systems-challenge-beat-the-3eae6ed7/vedreal/memory-systems-01/rank.svg)](https://make.fun/c/u-keen-tapir-59-memory-systems-challenge-beat-the-3eae6ed7)
[![Reward](https://make.fun/badge/u-keen-tapir-59-memory-systems-challenge-beat-the-3eae6ed7/vedreal/memory-systems-01/reward.svg)](https://make.fun/c/u-keen-tapir-59-memory-systems-challenge-beat-the-3eae6ed7)

Entry for the [Memory Systems Challenge: Beat the Baselines on memeval](https://make.fun/c/u-keen-tapir-59-memory-systems-challenge-beat-the-3eae6ed7) ($20).
An original, stdlib-only Python memory-retrieval system that reads one memeval
case from `/input`, ranks the memory events that support the query, and writes
up to 10 event ids to `/output/<id>.out`.

## Results (local, kit's own dev set + checker)

| Set | Pass | Total |
| --- | --- | --- |
| Evidence cases (gold non-empty) | 44 | 44 |
| Empty cases (gold `[]`) | 30 | 33 |
| **Total** | **74** | **77** |

Slowest single-case run: **0.093 s** (cap 0.9 s). Deterministic: identical
bytes across repeated runs. Baselines on the hidden set for reference:
`null` 27, `recent` 25, `bm25` 65, `fullcontext` 0 (invalid). See
[BENCHMARKS.md](BENCHMARKS.md) for the full breakdown, including the three
remaining misses and why they are designed near-miss traps.

## How it works

1. **Eligibility gate.** Only events that could ever be cited as evidence are
   ranked: owned by the requesting user, not superseded/archived, not
   resolved, not an open question, not pinned, and in a scope sharing a
   domain with the query scope. Events with no scope live in every scope.
   This removes roughly half of every case's events before ranking.
2. **Hybrid lexical scoring.** BM25 over event content plus canonical name
   (weight 3) and aliases (weight 2), stopwords removed, light stemming.
   A query term may also match *fuzzily* at weight 0.4, but only when the
   match is typo-like: the term and the target share a common prefix of
   >= 3 letters or a common suffix of >= 4 letters (or one is a prefix of
   the other, within 2 letters of length), at Damerau-Levenshtein distance
   <= 1. Genuine typos pass (`typsecript`/`typescript`, `mongod`/`mongodb`,
   `Mongoose`/`moongoose`); deliberate near-miss traps do not
   (`mango`/`mongo` shares only a 1-letter prefix and a 3-letter suffix).
3. **Evidence gate.** The answer is `[]` unless at least one eligible event
   matches a query term in its canonical name or aliases (exact or
   typo-like fuzzy), or the semantic fallback fires, or the best BM25 score
   is overwhelming (>= 0.75 normalised with at least two distinct terms
   matched). A query whose only matches are incidental content words
   (`open` inside "fails open", `go` inside "Go-style", `use" inside
   "Uses ...") is not evidence for anything and stays empty.
4. **Semantic fallback.** When nothing scores lexically, question-type
   patterns answer directly from content: location questions look for a
   known place name, number questions for a matching numeric fact, "when"
   questions for a dated event. This handles zero-overlap paraphrases such
   as "Which city does the user live in?" answered by "I moved to Lisbon
   in March."
5. **Thresholding.** Scores are normalised by the best achievable score for
   the query, so one threshold (0.30) decides empty vs non-empty across
   cases of very different sizes. Only events that individually clear the
   threshold are returned, up to 10, ties broken by descending sequence
   then id.

## Run it

```sh
python3 main.py            # harness mode: /input/<id>.in -> /output/<id>.out
python3 main.py in.json out.json   # local testing override
python3 run_dev.py         # run all 77 kit dev cases + kit checker, print score
```

Python 3.13, standard library only, no network, no randomness, no time
dependence. Repo is ~70 KB.

## Files

- `main.py` — the whole system (entrypoint).
- `run_dev.py` — dev harness: runs `main.py` fresh per case and scores each
  with the kit's own checker (`examples/reference/checker/pack/main.ts`).
- `BENCHMARKS.md` — measured results and failure analysis.
- `LICENSE` — MIT.

## Originality

All code here was written from the competition spec for this entry. It does
not copy memeval's baselines or any existing implementation.
