#!/usr/bin/env bash
# CPU replay by default. All intermediate results stay under this checkout.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
mode="${1:-replay}"
case "$mode" in
  check|replay|full|seed|seed-full) ;;
  *) echo 'Usage: ./run.sh [check|replay|full|seed|seed-full]' >&2; exit 2 ;;
esac
unset http_proxy https_proxy ftp_proxy all_proxy HTTP_PROXY HTTPS_PROXY FTP_PROXY ALL_PROXY
unset PYTHONOPTIMIZE PYTHONHOME PYTHONPATH PYTHONPYCACHEPREFIX
export NO_PROXY='*' no_proxy='*' PYTHONUTF8=1 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 OMP_NUM_THREADS=2
PY="${PYTHON:-python3}"
"$PY" -c 'import sys; assert sys.version_info>=(3,10), "Python 3.10+ required"; assert __debug__'
mkdir -p .cache reproductions
out=$(mktemp -d "reproductions/$(date +%Y%m%d-%H%M%S)-$mode-XXXXXX")
echo "Output: $out"
exec > >(tee "$out/run.log") 2>&1
export TMPDIR="$PWD/.cache" UV_CACHE_DIR="$PWD/.cache/uv" PIP_DISABLE_PIP_VERSION_CHECK=1
"$PY" src/integrity.py
"$PY" src/prepare.py
# Z3 can choose different valid counterexamples if bytecode caching changes
# the order in which Python objects are finalized. Keep the original settings.
unset UV_COMPILE_BYTECODE
export PYTHONPATH="$PWD/.cache/z3"
z3_ok() { "$PY" -c 'import z3; assert z3.get_version_string()=="4.13.3"' 2>/dev/null; }
if [[ ! -f .cache/z3/z3/__init__.py ]] || ! z3_ok; then
  pkgs=("z3-solver==4.13.3.0")
  if [[ -n "${Z3_WHEEL:-}" ]]; then
    pkgs=(--no-index "$Z3_WHEEL")
  fi
  if "$PY" -m pip --version >/dev/null 2>&1; then
    install_z3() { "$PY" -m pip --isolated install --no-cache-dir --no-compile --no-deps --only-binary=:all: --target "$PYTHONPATH" --upgrade "$@"; }
  elif command -v uv >/dev/null; then
    install_z3() { uv pip install --python "$PY" --no-deps --only-binary=:all: --target "$PYTHONPATH" "$@"; }
  else
    echo 'Install pip or uv, to install the pinned solver in .cache/z3.' >&2; exit 2
  fi
  install_z3 --index-url https://pypi.org/simple/ "${pkgs[@]}" ||
    install_z3 --index-url https://mirrors.aliyun.com/pypi/simple/ "${pkgs[@]}"
  z3_ok
fi
echo "Z3 4.13.3"
"$PY" -u src/selftest.py "$out/vc_checks.json"
if [[ "$mode" == check ]]; then
  "$PY" -u src/check_certificates.py "$out"
  echo "Completed check: $out"
  exit 0
fi
if [[ "$mode" == full || "$mode" == seed-full ]]; then
  MODEL="${MODEL:-$PWD/models/Qwen3-8B}"
  if [[ ! -d "$MODEL" ]]; then
    echo 'Provide the local Qwen3-8B directory via MODEL or models/Qwen3-8B. See README.md.' >&2; exit 2
  fi
  command -v nvidia-smi >/dev/null || { echo "Full generation requires an NVIDIA GPU." >&2; exit 2; }
  (cd "$MODEL"; sha256sum -c --quiet "$OLDPWD/reference/model_files.sha256")
  if [[ -z "${GENPY:-}" ]]; then
    GENPY="$PWD/.cache/gpu/bin/python"
    if [[ ! -x "$GENPY" ]]; then
      if command -v uv >/dev/null; then
        uv venv --python "$PY" .cache/gpu
      else
        "$PY" -m venv .cache/gpu
      fi
    fi
    if [[ ! -f .cache/gpu/ready ]]; then
      if command -v uv >/dev/null; then
        uv pip install --python "$GENPY" --index-url https://mirrors.aliyun.com/pypi/simple/ -r requirements-gpu.txt
      else
        "$GENPY" -m pip --isolated install --no-cache-dir --index-url https://mirrors.aliyun.com/pypi/simple/ -r requirements-gpu.txt
      fi
      touch .cache/gpu/ready
    fi
  fi
  GPU=$(nvidia-smi --query-gpu=index,memory.free,utilization.gpu --format=csv,noheader,nounits |
        awk -F, -v requested="${GPU:-}" '($1==requested || requested=="") && $2+0>=20480 && $3+0<10 && $2+0>best {best=$2+0;id=$1} END{if(best>0)print id}')
  [[ "$GPU" =~ ^[0-9]+$ ]] || { echo "No idle GPU with at least 20 GiB free."; exit 3; }
  export CUDA_VISIBLE_DEVICES="$GPU"
  echo "Generating on GPU $GPU"
  if [[ "$mode" == seed-full ]]; then
    "$GENPY" -u src/generate.py --model "$MODEL" --out "$out/main" --seed 20271217
  else
    "$GENPY" -u src/generate.py --model "$MODEL" --out "$out/main"
  fi
elif [[ "$mode" == seed ]]; then
  "$PY" src/sensitivity.py unpack "$out"
else
  "$PY" src/frozen.py "$out"
fi
"$PY" -u src/evaluate.py --input "$out/main" --out "$out/eval-main"
if [[ "$mode" == seed || "$mode" == seed-full ]]; then
  "$PY" src/sensitivity.py "$mode" "$out"
  echo "Completed $mode: $out"
  exit 0
fi
if [[ "$mode" == full ]]; then
  "$GENPY" -u src/revise.py --model "$MODEL" --main "$out/main" --evaluation "$out/eval-main" --out "$out/retry"
fi
ids=$("$PY" -c 'import json,sys; print(",".join(map(str,json.load(open(sys.argv[1]))["ids"])))' "$out/retry/generation.json")
for arm in review feedback; do
  "$PY" -u src/evaluate.py --input "$out/retry/$arm" --cases "$ids" --out "$out/eval-$arm"
done
"$PY" -u src/report.py --eval-root "$out" --source "$out"
"$PY" -u src/extended.py "$out"
"$PY" -u src/recheck.py "$out" "$out/checked.csv"
"$PY" -u src/tables.py "$out" "$out"
"$PY" analysis/check_counts.py "$out" > "$out/counts.json"
"$PY" src/compare_runs.py "$out" "$mode"
echo "Completed $mode: $out"
