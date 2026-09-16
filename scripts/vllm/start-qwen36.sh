#!/bin/bash
# Serve Qwen3.6-35B-A3B-FP8 on the spark-06ad GB10 — replaces Qwen3-Coder-Next.
# Same weight class (3B active / ~35B total MoE) as Coder-Next, so this should
# be a near drop-in on decode speed, with a materially better coding score
# (73.4% SWE-bench Verified vs Coder-Next's 70.6%).
#
#   - Official quant: Qwen/Qwen3.6-35B-A3B-FP8 (fine-grained FP8, block size
#     128) — same naming convention and provenance tier as the model it
#     replaces, unlike qwen35's third-party requant on spark-d5dd.
#
#   - --tool-call-parser qwen3_coder, not qwen3_xml (what Coder-Next used) —
#     this is the format the Qwen3.6 model card documents for this model.
#     Don't carry qwen3_xml over by habit; verify tool-calling after first boot.
#
#   - --reasoning-parser qwen3 is NEW versus Coder-Next's script, which has no
#     reasoning parser at all. Qwen3.6-35B-A3B thinks by default — this is a
#     real behavior change for this host's "fast lane" role, not just a serve
#     flag. If the router/OpenWebUI expects instant, non-thinking completions
#     from this endpoint, disable per-request with
#     chat_template_kwargs={"enable_thinking": false} (same mechanism
#     documented in start-qwen38.sh) rather than assuming it's off by default.
#
#   - No --speculative-config on this first boot. The model card documents MTP
#     support (`{"method":"qwen3_next_mtp","num_speculative_tokens":2}`), and
#     Qwen3.8-27B's MTP setup was worth 2.4x here — worth benchmarking on this
#     model too, but keeping the flag surface small for the first real boot of
#     a checkpoint this deployment has never run before.
#
#   - gpu-memory-utilization 0.90 (Coder-Next's value) OOM-crash-looped this
#     host 312 times on first deploy. Root cause: Qwen3.6-35B-A3B is NOT the
#     same architecture as Coder-Next — it's a hybrid Mamba/gated-linear-
#     attention MoE (logs: "Resolved architecture: Qwen3_5MoeForConditional
#     Generation", "Setting attention block size ... mamba page size"), with a
#     different (apparently larger, less predictable) memory profile: CUDA
#     graph capture up to batch 512 plus a Mamba cache on top of KV cache.
#     Also: GB10 is unified memory, so 0.90 of 121GB leaves only ~12GB for the
#     host OS/desktop (Xorg/gnome-shell were both running) — much tighter
#     headroom here than on a discrete-GPU box where OS processes never touch
#     VRAM at all. Backed off to 0.80. If it still crashes, go lower before
#     assuming something else is wrong — this is a memory-budget problem, not
#     a config-correctness one.
#
#   - --enable-prefix-caching REMOVED (Coder-Next had it): it's what triggers
#     "Mamba cache mode set to 'align'", which vLLM's own log flags as
#     "currently... experimental" for Mamba layers. Cutting it removes both
#     memory pressure and an experimental code path on this model's first
#     stable boot. Worth re-adding later once the base deploy is proven.
#
#   - kv-cache-dtype fp8 carried over unchanged. Watch first-boot logs for a
#     KV-cache-scale accuracy warning the way qwen35's script does — if it
#     appears, drop --kv-cache-dtype fp8.
set -e

echo "[qwen36] Serving ${QWEN36_MODEL} on port ${QWEN36_PORT:-8001}..."
exec vllm serve "${QWEN36_MODEL}" \
    --host 0.0.0.0 \
    --port "${QWEN36_PORT:-8001}" \
    --tensor-parallel-size 1 \
    --gpu-memory-utilization 0.80 \
    --max-model-len 262144 \
    --kv-cache-dtype fp8 \
    --reasoning-parser qwen3 \
    --enable-auto-tool-choice \
    --tool-call-parser qwen3_coder \
    --api-key "${VLLM_API_KEY}"
