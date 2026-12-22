#!/usr/bin/env bash
# The free local model that watches moments (cliponce/judge.py): llama.cpp plus Qwen3-VL.
set -e
mkdir -p models/llama
gh api "repos/ggml-org/llama.cpp/releases?per_page=20" --jq '.[]|.tag_name+" "+([.assets[].name|select(test("ubuntu|linux"))]|join(" "))' | head -12 || true
A=${LLAMA_URL:-$(gh api "repos/ggml-org/llama.cpp/releases?per_page=50" --jq '[.[].assets[]|select(.name|test("ubuntu-x64\\.(tar\\.gz|zip)$"))|.browser_download_url][0]')}
echo "llama.cpp $A"
curl -sSfL --retry 3 -o /tmp/llama.pkg "$A"
case "$A" in *.zip) unzip -q /tmp/llama.pkg -d models/llama;; *) tar xzf /tmp/llama.pkg -C models/llama;; esac
M=${JUDGE_MODEL:-Qwen3-VL-8B-Instruct}; Q=${JUDGE_QUANT:-Q4_K_M}
curl -s "https://huggingface.co/api/models/Qwen/$M-GGUF" | grep -o '"rfilename":"[^"]*"' || true
B="https://huggingface.co/Qwen/$M-GGUF/resolve/main"
[ -f models/judge.gguf ] || curl -sSfL --retry 3 -o models/judge.gguf "$B/${M//-VL/VL}-$Q.gguf"
[ -f models/judge-mmproj.gguf ] || curl -sSfL --retry 3 -o models/judge-mmproj.gguf "$B/mmproj-${M//-VL/VL}-F16.gguf"
ls -la models
