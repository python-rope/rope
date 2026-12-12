"""Smoke test for the versioned benchmark harness in ``bench/``."""

import importlib.util
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent.parent / "bench"


def load_bench_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, BENCH_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_fixture_package(source):
    package = source / "pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("from pkg.alpha import shared\n")
    (package / "alpha.py").write_text(
        "def shared(value):\n"
        "    return value + 1\n"
        "\n"
        "\n"
        "class Alpha:\n"
        "    def run(self):\n"
        "        return shared(1)\n"
    )
    (package / "beta.py").write_text(
        "from pkg.alpha import shared\n"
        "\n"
        "\n"
        "def consume():\n"
        "    return shared(2)\n"
    )


def test_flext_scenario_reports_metrics(tmp_path):
    corpus = load_bench_module("bench_corpus", "corpus.py")
    bench = load_bench_module("bench_rope", "bench_rope.py")
    source = tmp_path / "source"
    write_fixture_package(source)
    frozen = tmp_path / "corpus"
    identity = corpus.freeze(source, frozen)
    assert identity
    assert sorted(p.name for p in frozen.rglob("*.py")) == ["__init__.py", "alpha.py", "beta.py"]

    metrics = bench.scenario_flext(frozen, repeats=1)

    for key in (
        "walk_s",
        "resolve_s",
        "occurrences_s",
        "restructure_s",
        "autoimport_s",
        "total_s",
    ):
        assert key in metrics, key
        assert metrics[key] >= 0, key
    assert metrics["edit_seen"] is True
