#!/usr/bin/env bash
# Ricursive Ripple-65B Preview (dense 65B, Apache 2.0) — spark-06ad, 2026-11-20.
# Replaces gpt-oss-120b on that host (Theo). Rollback: stop vllm-ripple, start
# vllm-gptoss, deploy.sh spark-06ad PROFILES back to `gptoss`.
#
# Why each flag is what it is:
#   image v0.34.0      First vLLM release with RicursiveForCausalLM + the
#                      `ripple` parsers (PR #65745, merged 2026-11-05). v0.31.0,
#                      which the other services pin, cannot load this model.
#   NVFP4 checkpoint   ricursiveAI/Ripple-65B-Preview-NVFP4 (ModelOpt: NVFP4 MLP,
#                      BF16 attention, ~57 GB). BF16 is 130 GB — does not fit.
#                      Vendor labels this build "Experimental"; its own card has
#                      it 4.5 pts under BF16 on Terminal-Bench 2.1 (76.0 vs 80.5).
#   max-model-len      131072 = the vendor's own DGX Spark cap. The model
#                      supports 1M+, but KV for that does not fit in 121 GB.
#   parsers            Both REQUIRED (recipes.vllm.ai): without the tool parser,
#                      tool calls vanish silently, as gpt-oss taught us.
#   speculative-config DFlash2 drafter, block_size 16. Plain decode on a GB10 is
#                      ~5 tok/s (bandwidth floor for 57 GB of weights), so the
#                      drafter is not optional. 7 drafts = the vLLM recipe value.
#   GB10 is NOT a validated target in the vLLM PR (B300 only); the vendor's own
#   Spark path is SGLang 0.5.19 (inference/local/spark.py in the NVFP4 repo).
#   If this stack misbehaves, that is the fallback — do not tune around it.
set -e

DRAFTER="${RIPPLE_DRAFTER:-ricursiveAI/Ripple-65B-Preview-DFlash2}"

echo "[ripple] Serving ${RIPPLE_MODEL} on port ${RIPPLE_PORT:-8001} (drafter ${DRAFTER}, ${RIPPLE_DRAFTS:-7} drafts)..."

exec vllm serve "${RIPPLE_MODEL}" \
    --host 0.0.0.0 \
    --port "${RIPPLE_PORT:-8001}" \
    --tensor-parallel-size 1 \
    --gpu-memory-utilization "${RIPPLE_GPU_UTIL:-0.85}" \
    --max-model-len "${RIPPLE_MAX_MODEL_LEN:-131072}" \
    --reasoning-parser ripple \
    --enable-auto-tool-choice \
    --tool-call-parser ripple \
    --enable-prefix-caching \
    --speculative-config "{\"method\":\"dflash\",\"model\":\"${DRAFTER}\",\"num_speculative_tokens\":${RIPPLE_DRAFTS:-7}}" \
    --api-key "${VLLM_API_KEY}"
