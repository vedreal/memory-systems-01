# Benchmarks — Memory Systems Challenge entry

Measured locally with the kit's own dev data and the kit's own checker
(`examples/reference/checker/pack/main.ts`, run as `node main.ts <input>
<expected> <output>`), via `run_dev.py`, which launches `main.py` as a fresh
process per case exactly as the memeval driver does.

## Summary

| Set | Pass | Total |
| --- | --- | --- |
| Evidence cases (gold non-empty) | 44 | 44 |
| Empty cases (gold `[]`) | 30 | 33 |
| **Total** | **74** | **77** |

- Slowest single-case run: **0.093 s** (cap 0.9 s, checker cap 1.8 s).
- Deterministic: two runs of the same case produce byte-identical output
  (verified by md5).
- Hidden-set baselines from the competition spec, for reference:
  `null` 27, `recent` 25, `bm25` 65, `fullcontext` 0 (invalid, >10 ids).
  Hidden set: 30 cases, 22 with evidence (73 points), 8 without (27 points).

## How the score was built (ablations on the same 77 dev cases)

| Variant | Evidence | Empty | Total |
| --- | --- | --- | --- |
| BM25 + eligibility only | 41 | 26 | 67 |
| + typo-like fuzzy (affix rule) | 44 | 26 | 70 |
| + name-match evidence gate | 44 | 30 | **74** |

The fuzzy step recovers the typo cases (dev-032 `typscript`, dev-040 `eror`,
dev-041 `Reedis`, dev-044 `typsecript`, dev-045 `mongod`, dev-056
`Mongoose`). The evidence gate recovers the incidental-match empties
(dev-014 `open` inside "fails open", dev-019 `Mara` in a character note,
dev-023 `go` inside "Go-style", dev-029/030/047/053 prefix false
positives, dev-070 `use` inside "Uses ...").

## Remaining misses (3, all empty cases returned non-empty)

| Case | Query | Why it fails |
| --- | --- | --- |
| dev-007 | "How should I open the next chapter with Mara?" | `chapter` matches the alias of `pov_shift` ("chapter 7") and `Mara` matches a character note. Lexically identical in profile to gold cases; the distinction is semantic (a *next* chapter is not chapter 7). |
| dev-055 | "How should I handle errors in my repository layer?" | `error` matches the name of `error_handling_explicit`. The query scopes error handling to the repository layer, which has no belief; lexically identical to gold queries that name the same belief. |
| dev-069 | "MongoDB collection typing patterns" | `mongodb` + `collection` match the name/content of `mongodb_raw_driver`. Lexically identical to dev-016 ("what's the Mongo pattern we're using for collections?", gold for the same event); the distinction is intent ("typing patterns" as a topic vs the pattern itself). |

These three are designed near-miss traps: their matching profiles are
indistinguishable from gold cases by any lexical signal (matched terms,
idf mass, name overlap). A lexical system cannot separate them without
guessing; an embedding model might, but the entry is stdlib-only with no
network and no model files, so they are accepted losses. Each costs at
most one hidden case (~3.4 points).

## Environment

- Python 3.13, standard library only.
- Kit: `u-keen-tapir-59-memory-systems-challenge-beat-the-3eae6ed7-kit`,
  dev set `examples/input/dev-*.in` (77 cases) + `examples/reference/dev-*.out`.
- Run: `python3 run_dev.py` from the repo root.
