#!/bin/bash
# Serve openai/gpt-oss-120b on a GB10 Spark. Deployed on spark-d5dd 2026-09-15,
# replacing the qwen38 profile there (qwen38 stays as the rollback profile).
# Chosen from a same-day model-bench comparison (~/projects/model-bench,
# tasks 5 + 11) as the fast lane: ~37 tok/s vs the 27B's ~19.5, 125/125 on
# the refactor task in 21 s at low effort, 88-104/104 on the 4-file task
# across three runs (the 27B is 103-104 every time — this model trades some
# spec-coverage consistency for 3.6x wall-clock; see project memory).
#
#   - 117B total / 5.1B active MoE, MXFP4 native, 65 GB on disk. Fits one
#     Spark; the pinned nvcr 26.04 image (vLLM 0.19.0) registers
#     GptOssForCausalLM, no image bump needed.
#
#   - gpu-memory-utilization 0.70, NOT the 0.85 the qwen38 profile uses. This
#     is unified memory: vLLM's KV pool is committed up front and comes out of
#     the same 121 GB the host OS and every other container use. Measured
#     2026-09-15: 0.80 left the host at 9.6 GB available; 0.70 leaves ~22 GB
#     during generation. KV here is ~36 KB/token (18 full-attention layers,
#     8 KV heads, head_dim 64 — the other 18 layers are 128-token sliding
#     window), so even 0.70 leaves a pool far larger than any single-stream
#     use needs. Go up only if concurrent users ever make KV the constraint.
#
#   - max-model-len 131072 is this model's native window (vs 262k on the
#     27B). A real limit for the biggest repo contexts — route those to the
#     27B lane.
#
#   - NO --reasoning-parser and NO tool-call parser flags. vLLM renders the
#     harmony format natively for this model: reasoning comes back in the
#     message field `reasoning` (NOT `reasoning_content`), content is clean,
#     finish_reason=stop. Verified with a real call before the benchmark.
#     Adding --reasoning-parser qwen3 here would be the content:null landmine
#     documented in start-qwen38.sh.
#
#   - reasoning_effort is a TOP-LEVEL request field (low|medium|high) that
#     vLLM folds into the harmony system prompt; chat_template_kwargs is not
#     honoured for it. The router already sends it top-level. Never use
#     'high' for coding: it reasoned past a 32k-token cap with zero content
#     on the 4-file task (132k chars of reasoning) — the same
#     reasoning-eats-the-budget pathology as the 27B at xhigh. low or medium.
#
#   - No --speculative-config: this checkpoint ships no MTP head, so the
#     ~37 tok/s is raw decode. vLLM's n-gram speculative decoding is a
#     lossless, model-agnostic lever that has NOT been tried yet.
#
#   - Prefix caching is on by default for this model in this vLLM build
#     (logged enable_prefix_caching=True) — kept implicit rather than
#     re-stated so the flag surface stays small on a new checkpoint.
set -e

echo "[gptoss] Serving ${GPTOSS_MODEL} on port ${GPTOSS_PORT:-8001}..."
exec vllm serve "${GPTOSS_MODEL}" \
    --host 0.0.0.0 \
    --port "${GPTOSS_PORT:-8001}" \
    --tensor-parallel-size 1 \
    --gpu-memory-utilization 0.70 \
    --max-model-len 131072 \
    --api-key "${VLLM_API_KEY}"
