#!/bin/bash
# Serve openai/gpt-oss-120b on a GB10 Spark. Host-neutral. Served on spark-d5dd
# 2026-09-15 -> 10-08 (vLLM 0.19, nvcr 26.04 image); on spark-06ad since
# 2026-11-06 (vLLM 0.31, vllm/vllm-openai:v0.31.0), replacing Muse Glimmer there.
# Chosen from a same-day model-bench comparison (~/projects/model-bench,
# tasks 5 + 11) as the fast lane: ~37 tok/s vs the 27B's ~19.5, 125/125 on
# the refactor task in 21 s at low effort, 88-104/104 on the 4-file task
# across three runs (the 27B is 103-104 every time — this model trades some
# spec-coverage consistency for 3.6x wall-clock; see project memory).
#
#   - 117B total / 5.1B active MoE, MXFP4 native, 65 GB on disk. Fits one
#     Spark. The HF repo's 130 GB is original/ duplicating the checkpoint.
#
#   - GPTOSS_MOE_BACKEND (default auto) passes through to --moe-backend so a
#     kernel A/B is an env change. Every community 55-63 tok/s report on a GB10
#     forces a real MXFP4 path (marlin on patched vLLM 0.17, flashinfer CUTLASS
#     on eugr's build); we measured ~37 on stock 0.19. VLLM_MXFP4_BACKEND from
#     those recipes does NOT exist in 0.31 and would be silently ignored.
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
#   - --tool-call-parser openai + --enable-auto-tool-choice are REQUIRED for
#     tools. Without them the model emits a real call (stop_reason 200012 =
#     harmony <|call|>) and vLLM silently drops it: finish=stop, no tool_calls,
#     content null. Plain chat looks perfectly healthy, so it hides until an
#     agent client tries to use a tool (found 2026-11-06).
#
#   - NO --reasoning-parser. vLLM splits the harmony channels natively:
#     reasoning comes back in the message field `reasoning` (NOT
#     `reasoning_content`), content is clean, finish_reason=stop. Community
#     recipes add openai_gptoss, one reports it causing content:null. Adding
#     --reasoning-parser qwen3 here would be the landmine in start-qwen38.sh.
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
    --moe-backend "${GPTOSS_MOE_BACKEND:-auto}" \
    --enable-auto-tool-choice \
    --tool-call-parser openai \
    --api-key "${VLLM_API_KEY}"
