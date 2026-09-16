#!/bin/bash
# Serve Qwen3.5-122B-A10B (NVFP4) on the spark-d5dd GB10 — replaces Qwen3.8-27B.
# Swap rationale: Qwen3.8-27B is dense (27B active on every token); this is a
# 122B-total / 10B-active MoE, so it reads fewer bytes per token on GB10's
# bandwidth-bound decode path despite being a much larger, more capable model.
#
#   - Model repo: txn545/Qwen3.5-122B-A10B-NVFP4 (77.8GB). This is a THIRD-PARTY
#     community requantization, not an official Qwen/NVIDIA release — the prior
#     NVFP4 quant from a different author ("alpertor") was pulled for critical
#     issues. If output quality looks off (garbled text, tool-calling failures),
#     suspect the quant first, not the serve flags below. Rollback is
#     `COMPOSE_PROFILES=qwen38` — no file edits, same pattern as the
#     nemotron->qwen38 swap this replaces.
#
#   - --quantization compressed-tensors, not nvfp4/modelopt directly: this is
#     how the ModelOpt-produced NVFP4 checkpoint is packaged for vLLM to load.
#
#   - --gpu-memory-utilization 0.76, well under the 0.85 Qwen3.8 used. Two
#     reasons: 77.8GB weights vs 27GB leaves much less headroom in 128GB to
#     begin with, and the source recipe warns fastsafetensors loading can
#     thrash unified memory above ~0.76 during the (~11 minute) load.
#
#   - --kv-cache-dtype: DISQUALIFIED, don't reopen this without new evidence.
#     First deploy (fp8 kv-cache, matching the source recipe) failed 3/3 on
#     real build tasks — 2x repetition collapse, 1x a 376K-char runaway
#     reasoning trace with zero content. Tried removing the flag entirely and
#     also explicitly forcing `--kv-cache-dtype auto`: in BOTH cases the boot
#     log still showed `kv_cache_dtype=fp8_e4m3` with the same uncalibrated
#     "scaling factor 1.0" warning — this checkpoint's own quantization config
#     hardcodes fp8 KV cache and vLLM honors that over the CLI flag. There is
#     no way to actually test "without fp8 KV cache" on this specific
#     checkpoint. Ran one more build task anyway on the `auto` config (which
#     was really the same fp8_e4m3 config under a different flag) and got a
#     4th distinct failure — fast (26s), complete (finish_reason: stop), and
#     fully incoherent: it echoed the prompt's own requirement bullets back as
#     fake pseudo-HTML tags (`<control type="WASD">`, `<speed
#     type="setInterval">`) with no real CSS or JS at all, then declared
#     itself done. 4 attempts, 4 different severe failures, 0 successes.
#     DISQUALIFIED — this is a generation-quality defect in the checkpoint
#     itself, not a flag to tune. Don't redeploy this profile without either a
#     different quantization source or a specific new reason to believe this
#     one has since been fixed upstream.
#
#   - --trust-remote-code: this checkpoint's custom modeling code needs it.
#
#   - Env vars below are GB10/SM121-specific per the source recipe: the default
#     FLASHINFER MoE backend uses .e2m1x2 instructions unsupported on
#     Blackwell/SM121, so MARLIN is forced instead. Not cosmetic — omitting
#     these is reported to fail to load or fall back to a broken backend.
#
#   - No speculative decoding here (unlike Qwen3.8-27B's MTP setup) — the
#     source recipe doesn't document MTP support for this checkpoint, and this
#     is a first deploy of a new model, so keeping the flag surface small for
#     the first boot. Worth benchmarking and adding later if it's supported.
#
#   - HOST-LEVEL PREREQUISITE (not handled by this script or the container):
#     the source recipe recommends `sudo sysctl vm.swappiness=1` on the host
#     before the ~11 minute load, to reduce swap thrash while ~78GB streams
#     into unified memory. Run that manually before starting this profile.
set -e

echo "[qwen35] Serving ${QWEN35_MODEL} on port ${QWEN35_PORT:-8001}..."
export VLLM_NVFP4_GEMM_BACKEND=marlin
export VLLM_TEST_FORCE_FP8_MARLIN=1
export VLLM_USE_FLASHINFER_MOE_FP4=0
exec vllm serve "${QWEN35_MODEL}" \
    --host 0.0.0.0 \
    --port "${QWEN35_PORT:-8001}" \
    --tensor-parallel-size 1 \
    --gpu-memory-utilization 0.76 \
    --max-model-len 262144 \
    --kv-cache-dtype auto \
    --quantization compressed-tensors \
    --trust-remote-code \
    --reasoning-parser qwen3 \
    --enable-auto-tool-choice \
    --tool-call-parser qwen3_xml \
    --api-key "${VLLM_API_KEY}"
