#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "Usage: bash scripts/download_layouts.sh [--use-mirror]"
  echo "Download RUABench public layouts from Hugging Face into ./layouts/."
}

for arg in "$@"; do
  case "$arg" in
    -h|--help) usage; exit 0 ;;
    --use-mirror)
      export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
      export UV_DEFAULT_INDEX="${UV_DEFAULT_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"
      ;;
    *) echo "Unknown argument: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

# Listing the entire dataset also walks the demonstration videos and checkpoints.
python3 - <<'PY'
from huggingface_hub import HfApi, hf_hub_download
from huggingface_hub.hf_api import RepoFile
from tqdm.contrib.concurrent import thread_map

repo = "RLinf/RUABench"
api = HfApi()
revision = api.dataset_info(repo, expand=["sha"]).sha
entries = api.list_repo_tree(
    repo, "layouts", recursive=True, revision=revision, repo_type="dataset"
)
files = [entry.path for entry in entries if isinstance(entry, RepoFile)]


def download(path):
    hf_hub_download(repo, path, repo_type="dataset", revision=revision, local_dir=".")


thread_map(download, files, max_workers=8, desc="Downloading layouts")
print(f"Layouts ready in ./layouts/ ({revision})")
PY
