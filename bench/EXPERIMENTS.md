# Experiments

One entry per measured lever: the command, the host load, the medians and
the verdict (kept or reverted). Baselines are the first entry of each
version line; a lever is kept only when its median beats the baseline by at
least two MADs.

## 1.15.2+dc.12 baseline (stdlib corpus)

Measured 2026-12-11 with the editable `.venv`, two interleaved rounds against
the pre-merge dc.11 baseline in `~/flext/.venv`; host load average ~20, raw
runs in `~/rope-bench/runs-20261211/`. Median seconds:

| scenario | dc.12 | dc.11 |
|---|---|---|
| rescan | 0.018 | 0.020 |
| parse120 | 0.516 | 0.441 |
| analyze40 | 10.493 | 8.841 |
| occurrences40 | 3.573 | 3.328 |
| rename_email | 0.214 | 0.223 |
| rename_all | 14.125 | 14.068 |
| findit_all | 12.719 | 14.404 |
| assist25 | 0.183 | 0.199 |
| autoimport48 | 0.803 | 0.728 |

Every ratio is inside the per-run spread observed under the shared host load
(up to 3.5x on parse120), so this line carries no regression signal; it is
the noise floor every later lever is measured against.

## How to run

```sh
python bench/corpus.py <source-tree> bench/corpus/stdlib
python bench/bench_rope.py --corpus stdlib --repeats 2
ROUNDS=3 bench/autoresearch.sh   # FLEXT corpus, load-gated
```

## Lever L1: annotation-root walk cache (kept)

`SourceBindingIndex.quoted_annotation_references` used to walk the whole
module AST once per queried name to find annotation roots. It now walks once
per index, storing each root with its string constants; a name only checks
the cached strings. Same references, fewer walks.

- Function level (in-process, 10 names on `email/_header_value_parser.py`,
  5 interleaved rounds): old 0.131 s (MAD 0.002), new 0.013 s on the first
  query and 0.000 s afterwards, 65.8 MAD.
- End to end (`rename_all` A/B interleaved, 3 rounds): new 8.83 s vs old
  6.85 s medians, per-run spread 5.6-11.6 s - inconclusive under the shared
  host load. Kept because it strictly removes work (identical results) and
  the full suite passes.

## Negative: deferred-body materialization memo (L2)

Already the behavior: `_materialize_body` pops its key from
`_pending_bodies`, so each deferred body is walked at most once per index.
Nothing to change; no lever.

## Negative: sharing the parent SourceContext (L3)

Every recorded context owns its `source_node`; a parent context is never
identical to a child's. Sharing would change the recorded identity, so the
lever is rejected by semantics, not by cost.

## Negative: inference memo (L4, blocked)

One `analyze40` run makes 196,876 `AssignedName.get_object` calls with only
5,308 distinct `(pyname, branch_context, read_node, initial_binding)` keys:
97.3 % duplicates, the top key repeated 31,320 times. A memo needs an
invalidation model for conclusions set during the same pass (a cached
unknown would regress precision); upstream #959 only versions dynamic
return observations. Not landed; needs the invalidation design first.

## Negative: saveit wrapper key cache (L5)

Not a lever: `saveit._wrapper` builds no key. It caches one instance
attribute per decorated function (`_<funcname>`, first call wins) and each
call costs two attribute lookups. There is no key to cache; the profile time
under it belongs to the wrapped functions.

## Negative: _infer_assignment_path memo (L6, blocked)

One `analyze40` run makes 96,594 `_infer_assignment_path` calls with only
6,370 distinct `(pyname, index, context, strict, read_point)` keys: 93.4 %
duplicates, the top key repeated 1,760 times. Same blocker as L4: the result
depends on conclusions set during the same pass, so a memo needs an
invalidation model before it can be admitted.
