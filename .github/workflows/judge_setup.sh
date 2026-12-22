#!/usr/bin/env bash
# The free local model that watches moments (cliponce/judge.py): llama.cpp plus Qwen3-VL.
set -e
mkdir -p models/llama
TAG=${LLAMA_TAG:-$(curl -sI https://github.com/ggml-org/llama.cpp/releases/latest | tr -d '\r' | sed -n 's#^[Ll]ocation:.*/tag/##p')}
echo "llama.cpp $TAG"
curl -sSL "https://github.com/ggml-org/llama.cpp/releases/expanded_assets/$TAG" | grep -o 'href="[^"]*ubuntu[^"]*"' || true
A=$(curl -sSL "https://github.com/ggml-org/llama.cpp/releases/expanded_assets/$TAG" | grep -o "/ggml-org/llama.cpp/releases/download/[^\"]*ubuntu-x64.tar.gz" | head -1)
curl -sSfL --retry 3 "https://github.com$A" | tar xz -C models/llama
M=${JUDGE_MODEL:-Qwen3-VL-8B-Instruct}; Q=${JUDGE_QUANT:-Q4_K_M}
curl -s "https://huggingface.co/api/models/Qwen/$M-GGUF" | grep -o '"rfilename":"[^"]*"' || true
B="https://huggingface.co/Qwen/$M-GGUF/resolve/main"
[ -f models/judge.gguf ] || curl -sSfL --retry 3 -o models/judge.gguf "$B/${M//-VL/VL}-$Q.gguf"
[ -f models/judge-mmproj.gguf ] || curl -sSfL --retry 3 -o models/judge-mmproj.gguf "$B/mmproj-${M//-VL/VL}-F16.gguf"
ls -la models
