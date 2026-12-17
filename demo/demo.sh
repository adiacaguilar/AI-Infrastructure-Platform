#!/usr/bin/env bash
# Scripted terminal demo for the README cast. Real commands, real output.
#   asciinema rec demo/demo.cast --cols 120 --rows 32 --idle-time-limit 2 -c "bash demo/demo.sh"
# (--idle-time-limit compresses the silent minute while S1 replays the trace.)
set -uo pipefail
cd "$(dirname "$0")/.."
export UV_NO_PROGRESS=1 PYTHONWARNINGS=ignore

type_cmd() {  # print a prompt and "type" the command, then run it
  printf '\033[1;32m$\033[0m '
  local s="$1"; for ((i = 0; i < ${#s}; i++)); do printf '%s' "${s:i:1}"; sleep 0.02; done
  printf '\n'; sleep 0.3
  eval "$1" 2>/dev/null
  local code=$?; sleep 1.5; return $code
}
say() { printf '\n\033[1;36m# %s\033[0m\n' "$1"; sleep 1.5; }

say "Four nodes, five workloads: where does each one go, and why?"
type_cmd "uv run ai-infra plan examples/cluster.json | jq -r '.placements[] | [.workload_id, .status, (.node // .reason)] | @tsv'"

say "Real cluster: Alibaba's 2023 GPU trace. 1,523 nodes, 6,212 GPUs, 8,152 pods, five policies."
type_cmd "uv run python benchmarks/s1_trace_packing.py | tail -7"

say "Spread (Kubernetes-style) leaves 43 multi-GPU jobs waiting while 2,189 GPUs sit idle. Best-fit places all of them."

say "Distributed training: gang scheduling vs placing replicas one by one (500 seeded runs)."
type_cmd "uv run python benchmarks/s2_gang_vs_naive.py"

say "Decision latency on the 1,523-node cluster."
type_cmd "uv run python benchmarks/s3_decision_latency.py"
sleep 2
