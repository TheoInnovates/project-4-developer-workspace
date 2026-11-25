#!/bin/bash
# Serve meta-models/Muse-Glimmer-30B on a GB10 Spark — tested on spark-06ad
# 2026-10-18, serving on both Sparks since 2026-10-19 in place of the
# Qwen3.8-27B lane (host-neutral: weights + the 262k drafter copy must be in
# each host's HF_CACHE_DIR).
#
#   - Dense ~29.6B (incl. a ~1.8B vision tower), BF16-only checkpoint (~60GB).
#     --quantization fp8 quantizes it online so the comparison is on the same
#     footing as the 27B, which runs FP8: decode here is bandwidth-bound, so
#     BF16 would roughly halve speed for a quality difference this test is not
#     trying to measure.
#
#   - DFlash drafter = meta-models/Muse-Glimmer-30B-assistant, trained block 16,
#     so 15 drafts. Not more: on 2026-10-18 the 27B's DFlash2 drafter run past
#     its trained block (12 vs 8) broke task 5 in 3 of 4 runs.
#
#   - MUSE_MAX_MODEL_LEN defaults to 131072, the model's validated window
#     (max_position_embeddings). Going past it needs
#     VLLM_ALLOW_LONG_MAX_MODEL_LEN=1. It is plausible here because RoPE is
#     applied only in the 39 sliding-window (2048) layers; the 13 global layers
#     are NoPE, so there is no position scale to overrun — but long-range
#     recall past 131k must be measured, not assumed (2026-10-19 test).
#     Raising --max-model-len alone is NOT enough: vLLM sizes each model's RoPE
#     cos/sin cache from max_position_embeddings, so the first prompt past
#     131072 died with a device-side "index out of bounds" assert and took the
#     engine down (125k fine, 131.3k fatal). MUSE_HF_OVERRIDES raises it for the
#     target; the drafter needs its own copy with an edited config.json
#     (MUSE_DRAFTER), because vLLM does not pass dict --hf-overrides to drafts.
#     Safe in principle: RoPE only ever sees relative distances <= 2048 here.
#
#   - Reasoning strength is a chat-template kwarg (`reasoning_strength`:
#     low|medium|high|xhigh), defaulting to 'high' — the vendor's recommendation
#     for coding/agentic work. Parsers are vLLM's own muse_glimmer ones.
set -e

DRAFTER="${MUSE_DRAFTER:-meta-models/Muse-Glimmer-30B-assistant}"
HF_OVERRIDES="${MUSE_HF_OVERRIDES:-}"
if [ -z "$HF_OVERRIDES" ]; then
    HF_OVERRIDES='{}'
fi

echo "[muse] Serving ${MUSE_MODEL} on port ${MUSE_PORT:-8001}..."
exec vllm serve "${MUSE_MODEL}" \
    --host 0.0.0.0 \
    --port "${MUSE_PORT:-8001}" \
    --tensor-parallel-size 1 \
    --quantization fp8 \
    --gpu-memory-utilization 0.85 \
    --max-model-len "${MUSE_MAX_MODEL_LEN:-131072}" \
    --reasoning-parser muse_glimmer \
    --enable-auto-tool-choice \
    --tool-call-parser muse_glimmer \
    --enable-prefix-caching \
    --hf-overrides "${HF_OVERRIDES}" \
    --speculative-config "{\"method\":\"dflash\",\"model\":\"${DRAFTER}\",\"num_speculative_tokens\":15}" \
    --api-key "${VLLM_API_KEY}"
