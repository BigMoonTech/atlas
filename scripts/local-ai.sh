#!/usr/bin/env bash
# An optional language-model server on this machine, for Storylines and Ask.
# Any OpenAI-compatible server on 127.0.0.1 works (vLLM, llama.cpp, Ollama);
# this script runs vLLM in Docker as one way to get there.
#
#   scripts/local-ai.sh up       start it (a few minutes to load the model)
#   scripts/local-ai.sh down     stop it and free the GPU memory
#   scripts/local-ai.sh status   is it answering?
#   scripts/local-ai.sh logs     follow its output
#
# It listens on 127.0.0.1:8000 only, joins the `local-ai` Docker network under
# the name `chat` (where the dashboard container looks for it), runs fully
# offline once the weights are on disk, and reports no usage statistics.
#
# Settings (environment):
#   LOCAL_AI_MODEL    folder holding the model weights   (required)
#   LOCAL_AI_IMAGE    vLLM image to run                  default vllm/vllm-openai:latest
#   LOCAL_AI_CACHE    writable cache folder              default ~/.cache/atlas-local-ai
#   LOCAL_AI_CONTEXT  context length in tokens           default 32768
#   LOCAL_AI_GPU_MEM  share of GPU memory to use (0-1)   default 0.85
#   LOCAL_AI_ARGS     extra arguments for `vllm serve`
set -euo pipefail
NAME=local-ai
IMAGE="${LOCAL_AI_IMAGE:-vllm/vllm-openai:latest}"
MODEL="${LOCAL_AI_MODEL:-}"
CACHE="${LOCAL_AI_CACHE:-$HOME/.cache/atlas-local-ai}"

dk() { if docker info >/dev/null 2>&1; then docker "$@"; else sg docker -c "docker $(printf '%q ' "$@")"; fi; }

case "${1:-status}" in
  up)
    [ -n "$MODEL" ] && [ -d "$MODEL" ] || { echo "Set LOCAL_AI_MODEL to a folder holding the model weights." >&2; exit 1; }
    if curl -sf -m 3 -o /dev/null http://127.0.0.1:8000/v1/models; then echo "A model server is already answering on port 8000."; exit 0; fi
    mkdir -p "$CACHE"
    dk rm -f "$NAME" >/dev/null 2>&1 || true
    dk network inspect local-ai >/dev/null 2>&1 || dk network create local-ai >/dev/null
    # shellcheck disable=SC2086
    dk run -d --name "$NAME" --restart unless-stopped --gpus all --shm-size 4g \
      --network local-ai --network-alias chat -p 127.0.0.1:8000:8000 \
      -v "${MODEL%/}:/model:ro" -v "$CACHE:/cache" \
      -e HOME=/cache -e HF_HOME=/cache/hf -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
      -e VLLM_NO_USAGE_STATS=1 -e DO_NOT_TRACK=1 \
      "$IMAGE" \
      --model /model --served-model-name local-ai --host 0.0.0.0 --port 8000 \
      --max-model-len "${LOCAL_AI_CONTEXT:-32768}" --gpu-memory-utilization "${LOCAL_AI_GPU_MEM:-0.85}" \
      --enable-prefix-caching ${LOCAL_AI_ARGS:-} >/dev/null
    echo "Starting. The model takes a few minutes to load: scripts/local-ai.sh status"
    ;;
  down) dk rm -f "$NAME" >/dev/null 2>&1 && echo "Stopped; GPU memory is free." || echo "It was not running." ;;
  logs) dk logs -f --tail 40 "$NAME" ;;
  status)
    if curl -sf -m 3 http://127.0.0.1:8000/v1/models | grep -q '"id"'; then echo "Answering on 127.0.0.1:8000."
    elif dk ps --format '{{.Names}}' | grep -qx "$NAME"; then echo "Container is up; the model is still loading."
    else echo "Not running. Start it with: scripts/local-ai.sh up"; fi ;;
  *) sed -n 2,10p "$0"; exit 2 ;;
esac
