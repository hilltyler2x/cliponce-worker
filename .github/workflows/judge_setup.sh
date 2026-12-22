#!/usr/bin/env bash
# The free local model that watches moments (cliponce/judge.py): llama.cpp plus Qwen3-VL.
set -e
mkdir -p models/llama
A=${LLAMA_URL:-https://github.com/ggml-org/llama.cpp/releases/download/b13590/llama-b13590-bin-ubuntu-x64.tar.gz}   # pinned: newest one tested
echo "llama.cpp $A"
curl -sSfL --retry 3 -o /tmp/llama.pkg "$A"
case "$A" in *.zip) unzip -q /tmp/llama.pkg -d models/llama;; *) tar xzf /tmp/llama.pkg -C models/llama;; esac
M=${JUDGE_MODEL:-Qwen3-VL-8B-Instruct}; Q=${JUDGE_QUANT:-Q4_K_M}
B="https://huggingface.co/Qwen/$M-GGUF/resolve/main"
[ -f models/judge.gguf ] || curl -sSfL --retry 3 -o models/judge.gguf "$B/${M//-VL/VL}-$Q.gguf"
[ -f models/judge-mmproj.gguf ] || curl -sSfL --retry 3 -o models/judge-mmproj.gguf "$B/mmproj-${M//-VL/VL}-F16.gguf"
ls -la models
