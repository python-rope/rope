"""Benchmark rope indexing/refactoring performance.

Runs identical scenarios against whatever ``rope`` is installed in the
interpreting environment, over a frozen corpus under ``bench/corpus/``
(gitignored). Freeze a corpus once with ``bench/corpus.py``::

    python bench/corpus.py <source-tree> bench/corpus/stdlib
    python bench/corpus.py ~/flext/flext-infra/src bench/corpus/flext

Scenarios (each reports median/min seconds over repeats plus per-item errors)
------------------------------------------------------------------------------
rescan       project resource scan of the corpus tree (5 repeats)
parse120     build pyobjects for a fixed 120-file sample (3 repeats)
analyze40    pycore.analyze_module (SOA object-db indexing) over 40 files (2)
occurrences  create_finder + find_occurrences over 40 files (3)
rename       two cross-module renames over the email package (3)
assist       25 code_assist completions (3)
getdef       find_definition through imports across up to 40 files (3)
autoimport   sqlite cache build over 48 stdlib modules + 40 queries (2)
flext        the FLEXT workload: walk, resolve, occurrences, restructure,
             autoimport and one edit through the project (`--corpus flext`)

Prints one JSON document to stdout plus ``METRIC <name>=<value>`` lines.
"""

import argparse
import json
import os

try:
    import resource
except ImportError:  # Windows has no resource module.
    resource = None
import statistics
import sys
import sysconfig
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CORPUS_ROOT = ROOT / "corpus"
SCRATCH = ROOT / ".scratch"


def timed(fn, repeats):
    samples, last_errors = [], 0
    for _ in range(repeats):
        t0 = time.perf_counter()
        last_errors = fn()
        samples.append(time.perf_counter() - t0)
    return {
        "median": round(statistics.median(samples), 4),
        "min": round(min(samples), 4),
        "repeats": repeats,
        "errors_last_run": last_errors,
    }


def corpus_files(corpus):
    return sorted(Path(corpus).rglob("*.py"))


def sampled(files, count, stride):
    return [f for i, f in enumerate(files) if i % stride == 0][:count]


def make_project(rope, corpus, name):
    folder = SCRATCH / name
    folder.mkdir(parents=True, exist_ok=True)
    return rope.base.project.Project(str(corpus), ropefolder=str(folder))


def rel(resource, corpus):
    return str(Path(resource.real_path).relative_to(corpus))


def scenario_rescan(rope, corpus):
    def run():
        errors = 0
        project = make_project(rope, corpus, "rescan")
        try:
            files = list(project.get_files())
            if len(files) < 400:
                errors += 1
        finally:
            project.close()
        return errors

    return timed(run, 5)


def scenario_parse(rope, corpus):
    files = sampled(corpus_files(corpus), 120, 4)

    def run():
        errors = 0
        project = make_project(rope, corpus, "parse")
        try:
            for path in files:
                resource = project.get_file(str(path.relative_to(corpus)))
                try:
                    project.get_pymodule(resource)
                except Exception:
                    errors += 1
        finally:
            project.close()
        return errors

    return timed(run, 3)


def scenario_analyze(rope, corpus):
    files = sampled(corpus_files(corpus), 40, 12)

    def run():
        errors = 0
        project = make_project(rope, corpus, "analyze")
        try:
            for path in files:
                resource = project.get_file(str(path.relative_to(corpus)))
                try:
                    project.pycore.analyze_module(resource)
                except Exception:
                    errors += 1
        finally:
            project.close()
        return errors

    return timed(run, 2)


def occurrence_targets(project, corpus, files, limit=40):
    targets = []
    for path in files:
        resource = project.get_file(str(path.relative_to(corpus)))
        try:
            pymod = project.get_pymodule(resource)
        except Exception:
            continue
        name = None
        for child in pymod.get_ast().body:
            if child.__class__.__name__ in ("FunctionDef", "AsyncFunctionDef"):
                name = child.name
                break
        if name is None:
            continue
        source = resource.read()
        if source.count(name) < 2:
            continue
        targets.append((resource, pymod, name))
        if len(targets) >= limit:
            break
    return targets


def scenario_occurrences(rope, corpus):
    from rope.refactor import occurrences

    files = sampled(corpus_files(corpus), 200, 1)

    def run():
        errors = 0
        project = make_project(rope, corpus, "occ")
        try:
            targets = occurrence_targets(project, corpus, files)
            if len(targets) < 30:
                errors += 1
            for resource, pymod, name in targets:
                try:
                    pyname = pymod[name]
                    finder = occurrences.create_finder(project, name, pyname)
                    total = sum(1 for _ in finder.find_occurrences(resource=resource))
                    if total == 0:
                        errors += 1
                except Exception:
                    traceback.print_exc()
                    errors += 1
        finally:
            project.close()
        return errors

    return timed(run, 3)


def scenario_rename(rope, corpus):
    email_files = sorted((Path(corpus) / "email").glob("*.py"))[:12]

    def run():
        errors = 0
        project = make_project(rope, corpus, "rename")
        try:
            resources = [
                project.get_file(str(f.relative_to(corpus))) for f in email_files
            ]
            msg = project.get_file("email/message.py")
            utils = project.get_file("email/utils.py")
            for resource, marker, new_name in (
                (msg, "def get_all(", "get_all_renamed"),
                (utils, "def parseaddr(", "parseaddr_renamed"),
            ):
                source = resource.read()
                idx = source.find(marker)
                if idx == -1:
                    errors += 1
                    continue
                offset = idx + len("def ")
                try:
                    from rope.refactor.rename import Rename

                    Rename(project, resource, offset).get_changes(
                        new_name, resources=resources
                    )
                except Exception:
                    traceback.print_exc()
                    errors += 1
        finally:
            project.close()
        return errors

    return timed(run, 3)


def scenario_rename_all(rope, corpus):
    """Project-wide method rename; also a correctness signal: the set of
    changed files is recorded, so version-specific occurrence regressions
    show up as different change counts.
    """

    def run():
        errors = 0
        project = make_project(rope, corpus, "rename_all")
        try:
            msg = project.get_file("email/message.py")
            source = msg.read()
            idx = source.find("def get_all(")
            from rope.refactor.rename import Rename

            changes = Rename(project, msg, idx + len("def ")).get_changes(
                "get_all_renamed"
            )
            files = sorted(c.resource.path for c in changes.changes)
            if len(files) < 2:
                errors += 1
            scenario_rename_all.last_files = [
                f.replace(str(corpus) + "/", "") for f in files
            ]
        finally:
            project.close()
        return errors

    scenario_rename_all.last_files = []
    return timed(run, 3)


def scenario_findit(rope, corpus):
    from rope.contrib.findit import find_occurrences

    def run():
        errors = 0
        project = make_project(rope, corpus, "findit")
        try:
            msg = project.get_file("email/message.py")
            idx = msg.read().find("def get_all(")
            locations = list(find_occurrences(project, msg, idx + len("def ")))
            if len(locations) < 2:
                errors += 1
        finally:
            project.close()
        return errors

    return timed(run, 3)


ASSIST_TARGETS = ["difflib.py", "http/client.py", "email/message.py"]


def assist_offsets(source, limit):
    offsets = []
    start = 0
    while len(offsets) < limit:
        idx = source.find("self.", start)
        if idx == -1:
            break
        offsets.append(idx + len("self."))
        start = idx + 1
    return offsets


def scenario_assist(rope, corpus):
    from rope.contrib import codeassist

    def run():
        errors = 0
        project = make_project(rope, corpus, "assist")
        try:
            for target in ASSIST_TARGETS:
                resource = project.get_file(target)
                source = resource.read()
                for offset in assist_offsets(source, 10):
                    try:
                        proposals = codeassist.code_assist(
                            project, source, offset, resource
                        )
                        len(list(proposals))
                    except Exception:
                        errors += 1
        finally:
            project.close()
        return errors

    return timed(run, 3)


AUTOIMPORT_MODULES = [
    "json",
    "email",
    "http",
    "logging",
    "unittest",
    "difflib",
    "asyncio",
    "collections",
    "pathlib",
    "dataclasses",
    "typing",
    "functools",
    "argparse",
    "ast",
    "base64",
    "csv",
    "datetime",
    "decimal",
    "enum",
    "gzip",
    "hashlib",
    "hmac",
    "html",
    "inspect",
    "ipaddress",
    "mimetypes",
    "operator",
    "pickle",
    "queue",
    "random",
    "re",
    "shutil",
    "socket",
    "sqlite3",
    "ssl",
    "string",
    "subprocess",
    "tarfile",
    "tempfile",
    "textwrap",
    "threading",
    "time",
    "traceback",
    "uuid",
    "xml",
    "zipfile",
    "zlib",
    "platform",
]

AUTOIMPORT_QUERIES = [
    "join",
    "split",
    "Message",
    "Path",
    "dump",
    "load",
    "Event",
    "Thread",
    "deque",
    "datetime",
    "Decimal",
    "Enum",
    "GzipFile",
    "md5",
    "HTMLParser",
    "inspect",
    "IPv4Address",
    "floor",
    "guess_type",
    "itemgetter",
] * 2


def scenario_autoimport(rope, corpus):
    import shutil as _shutil

    from rope.contrib.autoimport.sqlite import AutoImport

    def run():
        errors = 0
        dbdir = SCRATCH / "autoimport-db"
        if dbdir.exists():
            _shutil.rmtree(dbdir)
        dbdir.mkdir(parents=True)
        project = make_project(rope, corpus, "autoimport")
        try:
            autoimport = AutoImport(
                project, observe=False, underlined=False, memory=True
            )
            autoimport.generate_modules_cache(modules=list(AUTOIMPORT_MODULES))
            for query in AUTOIMPORT_QUERIES:
                try:
                    autoimport.get_modules(query)
                except Exception:
                    errors += 1
            autoimport.close()
        except Exception:
            traceback.print_exc()
            errors += 1
        finally:
            project.close()
        return errors

    return timed(run, 2)


def module_names_for(corpus, files):
    names = []
    for path in files:
        parts = list(path.relative_to(corpus).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        if parts:
            names.append(".".join(parts))
    return sorted(set(names))


def top_level_names(modules):
    counts = {}
    for pymodule in modules:
        try:
            source = pymodule.get_resource().read()
        except Exception:
            continue
        for child in pymodule.get_ast().body:
            name = getattr(child, "name", None)
            if isinstance(name, str) and name:
                counts[name] = counts.get(name, 0) + source.count(name)
    return [
        name for name, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def flext_occurrence_targets(project, modules, names, limit=40):
    targets = []
    for name in names:
        for pymodule in modules:
            resource = pymodule.get_resource()
            try:
                pyname = pymodule[name]
            except Exception:
                continue
            targets.append((resource, name, pyname))
            break
        if len(targets) >= limit:
            break
    return targets


def scenario_flext(corpus_root, repeats=1):
    """Replay the FLEXT workload over a frozen corpus.

    Returns the median of each stage: ``walk_s`` (get_python_files),
    ``resolve_s`` (get_pymodule for every file plus pycore.get_module for the
    module names), ``occurrences_s`` (create_finder + find_occurrences for the
    40 most-referenced top-level names), ``restructure_s`` (one Restructure
    over the corpus, changes only), ``autoimport_s`` (cache build plus 40
    queries), ``edit_s`` (one file edited through the project and re-resolved)
    and ``total_s``; ``edit_seen`` reports whether the edit was observed.
    """
    import rope.base.project
    from rope.contrib.autoimport.sqlite import AutoImport
    from rope.refactor import occurrences, restructure

    corpus_root = Path(corpus_root).resolve()
    files = corpus_files(corpus_root)
    if not files:
        raise ValueError(f"empty corpus: {corpus_root}")
    module_names = module_names_for(corpus_root, files)
    samples = []
    edit_seen = False
    errors = 0
    for _ in range(max(1, repeats)):
        ropefolder = SCRATCH / "flext"
        ropefolder.mkdir(parents=True, exist_ok=True)
        project = rope.base.project.Project(
            str(corpus_root), ropefolder=str(ropefolder)
        )
        metrics = {
            "walk_s": 0.0,
            "resolve_s": 0.0,
            "occurrences_s": 0.0,
            "restructure_s": 0.0,
            "autoimport_s": 0.0,
            "edit_s": 0.0,
        }
        try:
            start = time.perf_counter()
            resources = list(project.get_python_files())
            metrics["walk_s"] = time.perf_counter() - start

            start = time.perf_counter()
            modules = []
            for resource in resources:
                try:
                    modules.append(project.get_pymodule(resource))
                except Exception:
                    errors += 1
            for name in module_names[:40]:
                try:
                    project.pycore.get_module(name)
                except Exception:
                    errors += 1
            metrics["resolve_s"] = time.perf_counter() - start

            names = top_level_names(modules)
            start = time.perf_counter()
            for resource, name, pyname in flext_occurrence_targets(
                project, modules, names
            ):
                try:
                    finder = occurrences.create_finder(project, name, pyname)
                    sum(1 for _ in finder.find_occurrences(resource=resource))
                except Exception:
                    errors += 1
            metrics["occurrences_s"] = time.perf_counter() - start

            start = time.perf_counter()
            restructuring = restructure.Restructure(
                project,
                "def ${name}(${args}):\n    ${body}",
                "def ${name}(${args}):\n    ${body}",
            )
            restructuring.get_changes()
            metrics["restructure_s"] = time.perf_counter() - start

            start = time.perf_counter()
            autoimport = AutoImport(
                project, observe=False, underlined=False, memory=True
            )
            try:
                autoimport.generate_modules_cache(modules=module_names)
                for query in [name.split(".")[-1] for name in names[:40]]:
                    autoimport.get_modules(query)
            finally:
                autoimport.close()
            metrics["autoimport_s"] = time.perf_counter() - start

            start = time.perf_counter()
            edited = resources[0]
            edited.write(edited.read() + "\n\ndef bench_added():\n    return 1\n")
            edit_seen = "bench_added" in project.get_pymodule(edited)
            metrics["edit_s"] = time.perf_counter() - start
        finally:
            project.close()
        metrics["total_s"] = sum(
            metrics[key]
            for key in (
                "walk_s",
                "resolve_s",
                "occurrences_s",
                "restructure_s",
                "autoimport_s",
                "edit_s",
            )
        )
        samples.append(metrics)
    result = {
        key: round(statistics.median(sample[key] for sample in samples), 4)
        for key in samples[0]
    }
    result["repeats"] = max(1, repeats)
    result["edit_seen"] = edit_seen
    result["errors"] = errors
    return result


def peak_rss_mb():
    if resource is None:
        return 0.0
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def _version():
    import importlib.metadata as im

    return im.version("rope")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", choices=("stdlib", "flext"), default="stdlib")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="source tree to freeze when the corpus is absent",
    )
    args = parser.parse_args(argv)

    import rope
    import rope.base.project  # noqa: F401  (ensures rope.base is attached)

    SCRATCH.mkdir(parents=True, exist_ok=True)
    corpus = CORPUS_ROOT / args.corpus
    if not corpus.is_dir():
        source = args.source
        if source is None and args.corpus == "stdlib":
            source = Path(sysconfig.get_path("stdlib"))
        if source is None:
            parser.error(
                f"corpus {corpus} is missing; pass --source or run bench/corpus.py"
            )
        sys.path.insert(0, str(ROOT))
        import corpus as corpus_module

        identity = corpus_module.freeze(source, corpus)
        print(
            f"[bench] froze {args.corpus} from {source} ({identity})", file=sys.stderr
        )

    results = {}
    meta = {
        "rope_version": _version(),
        "corpus": args.corpus,
        "corpus_files": len(corpus_files(corpus)),
    }
    if args.corpus == "flext":
        print("[bench] flext", file=sys.stderr)
        results["flext"] = scenario_flext(corpus, repeats=args.repeats)
        print(f"METRIC flext_total_s={results['flext']['total_s']}")
    else:
        scenarios = {
            "rescan": scenario_rescan,
            "parse120": scenario_parse,
            "analyze40": scenario_analyze,
            "occurrences40": scenario_occurrences,
            "rename_email": scenario_rename,
            "rename_all": scenario_rename_all,
            "findit_all": scenario_findit,
            "assist25": scenario_assist,
            "autoimport48": scenario_autoimport,
        }
        for name, factory in scenarios.items():
            t0 = time.perf_counter()
            try:
                results[name] = factory(rope, corpus)
            except Exception:
                traceback.print_exc()
                results[name] = {"error": "scenario aborted"}
            results[name]["scenario_seconds"] = round(time.perf_counter() - t0, 2)
            if name == "rename_all":
                results[name]["changed_files"] = scenario_rename_all.last_files
            print(f"[bench] {name}: {results[name]}", file=sys.stderr)
            if "median" in results[name]:
                print(f"METRIC {name}_s={results[name]['median']}")
    print(f"METRIC rss_mb={peak_rss_mb()}")
    print(f"METRIC load5={round(os.getloadavg()[0], 2)}")
    print(json.dumps({"meta": meta, "results": results}))


if __name__ == "__main__":
    main()
