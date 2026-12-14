#!/usr/bin/env bash
# Run the versioned rope benchmark over the frozen FLEXT corpus and print the
# median METRIC lines of ROUNDS runs.
#
# Refuses to start while load5 is above make.admission.max_load5 from the
# FLEXT codegen configuration (override with MAX_LOAD5; point the lookup at
# another checkout with FLEXT_CODEGEN_YAML).
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-.venv/bin/python}"
CORPUS_SOURCE="${CORPUS_SOURCE:-$HOME/flext/flext-infra/src}"
CODEGEN_YAML="${FLEXT_CODEGEN_YAML:-$HOME/flext/flext-infra/src/flext_infra/config/codegen.yaml}"
ROUNDS="${ROUNDS:-3}"

if [ -n "${MAX_LOAD5:-}" ]; then
  max_load="$MAX_LOAD5"
else
  max_load="$("$PYTHON" - "$CODEGEN_YAML" <<'PY'
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
if not path.is_file():
    raise SystemExit(f"error: FLEXT codegen config not found: {path}; set MAX_LOAD5")
stack = []
for line in path.read_text(encoding="utf-8").splitlines():
    stripped = line.split("#", 1)[0].rstrip()
    if not stripped:
        continue
    indent = len(stripped) - len(stripped.lstrip())
    while stack and stack[-1][0] >= indent:
        stack.pop()
    match = re.match(r"\s*([\w-]+):\s*(.*)$", stripped)
    if not match:
        continue
    key, value = match.groups()
    stack.append((indent, key))
    if [k for _, k in stack][-3:] == ["make", "admission", "max_load5"] and value:
        print(value.strip("'\""))
        raise SystemExit(0)
raise SystemExit(
    f"error: make.admission.max_load5 is not declared in {path}; set MAX_LOAD5"
)
PY
)"
fi

load5="$("$PYTHON" -c 'import os; print(round(os.getloadavg()[0], 2))')"
if ! "$PYTHON" -c "import sys; sys.exit(0 if float('$load5') <= float('$max_load') else 1)"; then
  echo "error: load5 $load5 exceeds make.admission.max_load5 ($max_load); refusing to benchmark" >&2
  exit 1
fi

mkdir -p bench/.scratch
if [ ! -d bench/corpus/flext ]; then
  "$PYTHON" bench/corpus.py "$CORPUS_SOURCE" bench/corpus/flext
fi
echo "corpus identity: $(cat bench/corpus/flext/.corpus-identity)" | tee -a bench/.scratch/run.log

for round in $(seq 1 "$ROUNDS"); do
  "$PYTHON" bench/bench_rope.py --corpus flext --repeats 1 \
    > "bench/.scratch/run-$round.json" 2>> bench/.scratch/run.log
done

"$PYTHON" - "$ROUNDS" <<'PY' | tee -a bench/.scratch/run.log
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

rounds = int(sys.argv[1])
root = Path("bench/.scratch")
runs = []
for round in range(1, rounds + 1):
    metrics = {}
    for line in (root / f"run-{round}.json").read_text().splitlines():
        if line.startswith("METRIC "):
            key, _, value = line[len("METRIC "):].partition("=")
            metrics[key] = float(value)
    runs.append(metrics)
medians = {
    key: round(statistics.median(run[key] for run in runs), 4) for key in runs[0]
}
for key, value in medians.items():
    print(f"METRIC {key}={value}")
record = {
    "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "rounds": runs,
    "medians": medians,
}
with Path("autoresearch.jsonl").open("a", encoding="utf-8") as stream:
    stream.write(json.dumps(record) + "\n")
PY
