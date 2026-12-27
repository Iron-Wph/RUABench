#!/usr/bin/env bash
# Worker stdout carries JSON headers and binary previews. Keep setup output on stderr.
set -eo pipefail
umask 077
action=$1
wanted=$2
task=$3
wd=$PWD
envfile="$HOME/.config/ruabench/${RUABENCH_CONSOLE_PROFILE:-skydive}.env"
fail() { echo "$*" >&2; exit 75; }
[[ -r "$envfile" ]] || fail "Missing $envfile (see remote-env.example.sh)"
requested_codec=${RUABENCH_CONSOLE_CODEC:-auto}
requested_encoder=${RUABENCH_CONSOLE_ENCODER:-nvenc}
source "$envfile" >&2 </dev/null
export RUABENCH_CONSOLE_CODEC="$requested_codec" RUABENCH_CONSOLE_ENCODER="$requested_encoder"
cd "$wd"
set -u
[[ -x "${ENV_PY:-}" && -x "${PLANNER_PY:-}" ]] || fail "Check ENV_PY and PLANNER_PY"
[[ -f "${RUABENCH_PROJECT_ROOT:-}/ruabench/runner/interactive.py" ]] || fail "Check RUABENCH_PROJECT_ROOT"
assets=${RUABENCH_USD_ASSETS:?Set RUABENCH_USD_ASSETS}
if [[ "$action" == list ]]; then
    # Read the same catalogue as ruabench.task.registry, without importing Isaac Sim.
    exec "$ENV_PY" -B -c '
import json, sys
from pathlib import Path
root, assets = map(Path, sys.argv[1:])
rows = json.loads((root / "ruabench/task/catalogue.json").read_text(encoding="utf-8"))
legacy = (not any("source_task_id" in row for row in rows)
          and (root / "ruabench/configs/robots/fr3_sharpa.yaml").is_file()
          and (assets / "robots/fr3_sharpa/FR3_Sharpa_right.usd").is_file()
          and (assets / "robots/fr3_sharpa/fr3_sharpa_planner.urdf").is_file())
print(json.dumps(dict(entries=rows, legacy_fr3=legacy)))' "$RUABENCH_PROJECT_ROOT" "$assets"
fi
for tool in tar head wc awk nvidia-smi flock; do
    command -v "$tool" >/dev/null || fail "Missing $tool"
done
[[ -d "$assets/robots" || -d "$assets/models/robots" ]] || fail "Missing robot assets"
export PYTHONPATH="$RUABENCH_PROJECT_ROOT${PYTHONPATH:+:$PYTHONPATH}"
export RUABENCH_PROJECT_ROOT RUABENCH_USD_ASSETS PLANNER_PY
export RUABENCH_ASSET_DIR="${RUABENCH_ASSET_DIR:-$assets}"
export RUABENCH_WORKCELL_LIBRARY="${RUABENCH_WORKCELL_LIBRARY:-$assets}"
export PYTHONDONTWRITEBYTECODE=1
pick_gpu() {
    local busy
    busy=$(nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader) || return 1
    nvidia-smi --query-gpu=index,uuid,memory.used,utilization.gpu --format=csv,noheader,nounits |
        awk -v wanted="$1" -v allowed="${CUDA_VISIBLE_DEVICES-ALL}" -v busy="$busy" -F, '
        BEGIN { gsub(/ /, "", allowed) }
        { gsub(/ /,"") }
        $1 ~ /^[0-9]+$/ && $2 ~ /^GPU-/ && $3 ~ /^[0-9]+$/ && $4 ~ /^[0-9]+$/ &&
        !index(busy, $2) && $3 < 400 && $4 < 10 && (wanted=="auto" || $1==wanted) &&
        (allowed=="ALL" || index("," allowed ",", "," $1 ",")) && !found { print $1 ":" $2; found=1 }'
}
choice=$(pick_gpu "$wanted")
gpu=${choice%%:*}
select_device() {
    [[ "$(pick_gpu "$gpu")" == "$choice" ]] || exit 74
    export CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES="$gpu"
    export RUABENCH_CONSOLE_GPU_UUID="${choice#*:}"
}
if [[ "$action" == check ]]; then
    if [[ -n "$gpu" ]]; then select_device; fi
    "$ENV_PY" -B -m app.remote.runtime "$gpu" "$task" "${4:-0}" "${5:-offline}" "${6:-vision}" "${7:-}"
    "$PLANNER_PY" -B -c 'import importlib.util as u
if u.find_spec("curobo") is None:
    raise SystemExit("Missing curobo")'
    echo "Checked $task. Idle GPU: ${gpu:-none}"
    exit 0
fi
[[ "$action" == run ]] || fail "Unknown operation"
[[ -n "$gpu" ]] || exit 74
shared=$(cd ../.. && pwd)
export RUABENCH_KIT_ROOT="$wd/kit" RUABENCH_KIT_CACHE="${RUABENCH_KIT_CACHE:-$shared/kit-cache}"
export RUABENCH_COMPILER_TMP_ROOT="${RUABENCH_COMPILER_TMP_ROOT:-$shared/build}"
export RUABENCH_CPU_THREADS="${RUABENCH_CPU_THREADS:-4}" RUABENCH_RENDER_THREADS="${RUABENCH_RENDER_THREADS:-3}"
export RUABENCH_COLLECTION_STARTUP_TIMEOUT_S=600
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
mkdir -p "$RUABENCH_KIT_ROOT" "$RUABENCH_KIT_CACHE" "$RUABENCH_COMPILER_TMP_ROOT" "$shared/planner-cache"
select_device
printf '{"type":"loading","gpu":%d,"message":"Preparing scene and motion planner"}\n' "$gpu"
exec "$ENV_PY" -Bu -m app.remote.worker "$gpu" "$task" "${@:4}"
