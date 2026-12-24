# Fork tracking

Open follow-ups for the `marlon-costa-dc/rope` fork. Update this file whenever an item changes.

## Working rule

- External PRs are followed until their cycle ends (merged or closed).
- Only remote branches are kept. A local worktree is removed as soon as its work is pushed, and recreated when the branch needs work again.
- Unique local work is first pushed to a `preserve/*` ref, judged, then adopted or retired.

## Fork state

- `dc-use` is the fork's default and integration branch. The upstream
  integration branch is `python-rope/rope:master`. The fork publishes no
  `main` or `master` head as of 2026-11-30.
- The current release is
  [1.15.2+dc.14](https://github.com/marlon-costa-dc/rope/releases/tag/1.15.2%2Bdc.14),
  prepared on 2026-12-24. It contains the pull requests merged into `dc-use`
  since the dc.13 tag, from #97 on, #100 and #110 included (#102 and #104
  landed through the merge of #103). Rename follows external declarations and
  modules and the names that another scope writes; restructuring gains wildcard
  constraints and enforces its deprecated `checks` again; search and rename
  skip the modules that cannot match; PEP 695 type parameters evaluate; and a
  closed project is released. `CHANGELOG.md` lists every change that a user can
  notice.
- [1.15.2+dc.13](https://github.com/marlon-costa-dc/rope/releases/tag/1.15.2%2Bdc.13)
  was published on 2026-12-11: it versions the benchmark
  harness in `bench/`, caches the annotation roots of quoted annotation
  references, and follows dc.12, which repaired the module resolution and test
  surface duplicated by the upstream-master merge. The dc11 candidate had
  reconciled the fork's open PRs with the producer and upstream master at
  `7821940d` (fork PR #88; Python 3.14 rename correction in #89).
- Upstream base: `40f4a841` (python-rope 1.16.0), merged into the fork on
  2026-12-01 (lane `sync/upstream-1.16.0-20261201`), then upstream master at
  `3ca750b8` on 2026-12-11 (merge commit `92917598` of the fork). The fork
  version is 1.15.2+dc.14.
- Rename gate, run on 2026-12-24 with 1.15.2+dc.14:
  `python -W error bench/bench_rope.py --corpus stdlib` over the 5,365 files of
  the Python 3.13.18 standard library returned 0, and `rename_email` and
  `rename_all` reported zero errors.

## Fork CI execution

<!-- Revision 2026-12-13.1 · Marlon Costa <marlon.costa@datacosmos.com.br> · Datacosmos -->

- PRs and pushes to `dc-use` run `native-contract`, including `make setup`,
  `make check`, `make docs`, `make build` and `make test`. Black runs through
  the declared pre-commit hook. The native test suite retains coverage.
- The cross-platform workflow runs Windows and macOS tests for PR changes
  to platform-sensitive paths declared in `compatibility.yml`. Packaging,
  benchmark, filesystem, process and autoimport owners are included.
  New platform-sensitive owners must be added to that path list.
- Run **Cross-platform compatibility** manually on the desired branch for
  the complete Linux, Windows and macOS matrix with signed Codecov upload.
  These extra jobs do not repeat on integration pushes.
- The standalone Black workflow is available manually. CodeQL and package
  publication keep their existing triggers and checks.
- PR checklist validation reads the event payload without checkout or token
  permissions. Its existing ignore-task-list markers remain supported.

## Upstream contributions

Merged: [#906](https://github.com/python-rope/rope/pull/906),
[#845](https://github.com/python-rope/rope/pull/845),
[#921](https://github.com/python-rope/rope/pull/921), and
[#922](https://github.com/python-rope/rope/pull/922).
[#882](https://github.com/python-rope/rope/pull/882),
[#920](https://github.com/python-rope/rope/pull/920), and
[#938](https://github.com/python-rope/rope/pull/938) were closed; any upstream
follow-up should be split by behavior for review.

Open with the maintainers:

- [ ] python-rope/rope#964 — Start autoimport cache workers without forking a threaded process
- [ ] python-rope/rope#963 — Take the TYPE_CHECKING branch when inferring names
- [ ] python-rope/rope#962 — Resolve inherited class attributes in C3 order
- [ ] python-rope/rope#960 — Preserve relative imports and aliases when moving globals (`fix/upstream-move-global-aliases`)
- [ ] python-rope/rope#919 — Type saveit so decorated members keep their return type (`pr/typed-saveit`)
- [ ] python-rope/rope#918 — Add match_filter and import_filter hooks to Restructure (`pr/restructure-hooks`)
- [ ] python-rope/rope#911 — Route filesystem queries through the fscommands owner (`pr/fscommands-routing`)
- [ ] python-rope/rope#910 — Honor namespace-package precedence when resolving imports (`pr/namespace-precedence`)
- [ ] python-rope/rope#909 — Compute scope regions from native AST positions (`pr/scope-regions`)
- [ ] python-rope/rope#908 — Guard type-hint providers and infer X | Y union annotations (`pr/type-hinting-guards`)
- [ ] python-rope/rope#907 — Walk positional-only, keyword-only and annotated parameters in patchedast (`pr/signature-tokens`)
- [ ] python-rope/rope#844 — Fix patchedast aborting on ''' inside a double-quoted f-string (`fix/joinedstr-triple-quote-in-body`)

Planned upstream PRs (behaviour-scoped, cut from `upstream/master`; FLEXT bead
`flext-2lout`):

- [ ] Nested-class `MoveClass` with `destination_offset`, then class-method
  transfer (`MoveMethod.get_class_changes`).
- [ ] `Project(config_files=False)`, `BuiltinModule.get_scope`, and the
  scope-region, offset and token-index memos, each on its own.
- [ ] External class data, stacked on the source-binding index.

Fork-only, not proposed upstream: `rope/base/externaldata.py` performance (#61),
which depends on the fork-only external class data.

## Binding-index delivery in progress

<!-- Revision 2026-11-30.2 · Marlon Costa <marlon.costa@datacosmos.com.br> · Datacosmos -->

- The binding-index change integrated in `9b7bba95` defers unrelated bodies while retaining eager bodies
  containing assignment expressions. Modules that also use future annotations
  retain eager body discovery and annotation scope order. The public index and
  construction failures keep their contracts; no classification shortcut is added.
- Infra CI `46356201714`, job `141640755907`, preview
  `61cfced56e4125f14e1784e91946dc0dc51ee582`, observed the unchanged 2 s
  timeout with producer `5cc941b033d49ad710115dd4b2faa352c50b2b7d`.
  Its native cProfile caller graph crosses unrelated threads; its cumulative
  timings do not qualify attribution to TypedDict queries or binding indexes.
- The subsequent inclusive monotonic spans in Infra CI `46359981621`, job
  `141652727620`, head `6f8c93dbb38003e4f4707e218943a5fb8442f7bf`,
  preview `0b358840374a038961b8dd823a2445dc2adba090`, measure the original
  facade call: planning 0.945 s, first model-contract classification 0.746 s,
  first TypedDict comparison 0.136 s, and normalization 0.029 s
  (job lines 7233-7274). All 2,655 tests passed in 121.46 s with the old
  producer; no productive repair was present. These intervals locate the next
  investigation boundary but do not isolate index construction or prove this
  candidate's benefit. The installed consumer must supply that evidence.
- [Producer CI at 9b7bba95](https://github.com/marlon-costa-dc/rope/actions/runs/46361578798)
  passed 53 installed-wheel contracts. On 2026-11-30 the flext-infra integration
  catalog still selected `5cc941b033d49ad710115dd4b2faa352c50b2b7d`.
  Confirm the dc11 producer SHA in the installed consumer and repeat the
  facade operation and generation measurements before claiming a speedup.

## Package named lookup delivery

<!-- Revision 2026-12-06.1 · Marlon Costa <marlon.costa@datacosmos.com.br> · Datacosmos -->

- [Fork PR #94](https://github.com/marlon-costa-dc/rope/pull/94) preserves
  package submodule precedence and delegates other named lookups to the
  initializer's existing single-name API. It returns the original binding and
  leaves full enumeration and project-local invalidation unchanged.
- Test-only head `b3f274b8aca19fbd48d5fefc7bd2f3b5fff50b40` reproduced the
  unintended expansion in the [native Make job](https://github.com/marlon-costa-dc/rope/actions/runs/47665803364/job/146133355030)
  and the Linux, Windows and macOS jobs of the same run. The initializer's
  explicit alias resolved before the package query failed on the unrelated
  `pkg/broken.py`. The other new precedence and namespace cases passed.
- This is a partial-source analysis contract. A lookup that depends on the
  invalid star source and complete enumeration must still raise its native
  syntax error. No timing threshold or suppressed error is used as an oracle.
- Pydantic 2.14.4 exports `BaseModel` through `from .main import *`.
  This direct-binding change alone does not establish a fix for the timeout
  observed in [Infra PR #3047](https://github.com/flext-sh/flext-infra/pull/3047).
  Consumer propagation and qualification remain pending.

## Assignment context delivery

<!-- Revision 2026-12-06.1 · Marlon Costa <marlon.costa@datacosmos.com.br> · Datacosmos -->

- [Fork PR #95](https://github.com/marlon-costa-dc/rope/pull/95) removes the
  seven-line eager context copy from assignment registration. The inference
  owner already queries the module's source binding index before consulting
  that optional field. Explicit constructor contexts remain intact.
- The native [Infra failure](https://github.com/flext-sh/flext-infra/actions/runs/47663622416/job/146126530435)
  reaches this eager call while enumerating star-imported names. Its
  1.331 s measurement covers the entire first orphan phase, not this call.
  Source inspection identifies redundant work; it does not measure a speedup.
- Visitor-created assignments leave the optional context field at its default
  during name enumeration. Value inference resolves the native context when
  needed. Semantic index errors can appear at that demand point; syntax parsing
  and the complete public source-index API are unchanged.
- Existing public regressions retain TYPE_CHECKING provenance, rebinding,
  annotated aliases, ambiguous branches, foreign AST and source invalidation.
  No tests, limits, warnings or generated outputs are changed.
- The preceding #94 merge `54b951c24c1c8afd36e99cdbc95ce6cbc1a015a3`
  passed all four jobs in [post-merge run 47666742397](https://github.com/marlon-costa-dc/rope/actions/runs/47666742397),
  including 3,533 native suite tests and 53 installed-wheel contracts.
  This separate producer change and the installed Infra consumer still require
  their own qualification before the timeout can be closed.

## Consumer propagation

Update the Rope pin in FLEXT Infra's codegen configuration and propagate it
through the native generation and upgrade flow. Verify the installed producer
commit and run the consumer refactorings from the new environment. A lockfile
alone does not prove what a consumer imports.

The historical `datacosmos` branch remains published. Reconcile its consumer
pins before retiring it.

## Cross-root declaration rename delivery

- [Fork PR #100](https://github.com/marlon-costa-dc/rope/pull/100): a rename
  that starts at a declaration in a module outside the project (a sibling
  root on `python_path`) now renames every `from <module> import <name>` in
  the project. The external-import preservation of `a82cd38` applies only to
  renames that start at a local usage. Diagnosis path for the next time a
  multi-root rename leaves consumers unchanged: the finder returns the
  import occurrence and `same_pyname` is true, but
  `Rename._get_preserved_imports` keeps the original name.
- Consumer: FLEXT Infra
  `test_native_rename_plan_captures_three_roots_before_any_effect[class]`
  fails on `0.12.0-dev` with dc.13 until the pin moves to 1.15.2+dc.14, the
  first release with this change.

## PEP 695 type parameter delivery

- A type parameter declared as `class C[T, **P, *Ts]` now evaluates to one
  runtime type variable per declaration, like `T = TypeVar("T")`. Before, it
  was unknown, so `class C[T](Protocol[T])` raised `Protocol parameters must
  be type variables` in every project.
- A starred subscription is evaluated element by element. The parser wraps
  `C[*Ts]` in a tuple, and only a bare starred key was handled, so the
  classic `Protocol[*Ts]` failed too.
- Consumer: FLEXT Infra
  `test_protocol_marker_beside_concrete_parts_is_refused` with
  `parameterized=True` fails until the pin moves to 1.15.2+dc.14, the first
  release with this change (fork PR #110).
