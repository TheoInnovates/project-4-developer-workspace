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

# Start-time warm-up (2026-11-27). vLLM 0.31 JIT-compiles its Triton sampler
# kernels lazily, the first time a sampling-parameter combination is used after
# an engine start. On 2026-11-16 one of those first-time loads failed mid-run
# ("Triton Error [CUDA]: operation not permitted" in apply_top_k_top_p_triton ->
# load_binary) and killed the engine, three days after it had started. It was
# NOT concurrency: overlapping requests are routine in the logs. This sends one
# short request per combination as soon as the server is healthy, so every
# variant loads at start, where a failed load costs a restart nobody is waiting
# on. It does not cure the fault. Runs in a background subshell so `exec vllm
# serve` below stays PID 1 (signals, exit code, restart policy unchanged) and a
# warm-up failure can never stop the server. MUSE_WARMUP=0 disables it.
if [ "${MUSE_WARMUP:-1}" != "0" ]; then
(
    set +e
    python3 - <<'PYEOF'
import base64, json, os, struct, threading, time, urllib.request, zlib
port = os.environ.get("MUSE_PORT", "8001")
base = "http://127.0.0.1:%s" % port
hdr = {"Content-Type": "application/json", "Authorization": "Bearer " + os.environ.get("VLLM_API_KEY", "")}
def say(*a): print("[muse-warmup]", *a, flush=True)
deadline = time.time() + 3600
while time.time() < deadline:
    try:
        if urllib.request.urlopen(base + "/health", timeout=5).status == 200: break
    except Exception: pass
    time.sleep(10)
else:
    say("server never became healthy; giving up"); raise SystemExit(0)
model = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/v1/models", headers=hdr), timeout=30).read())["data"][0]["id"]
def call(name, extra, content="Count from 1 to 20, comma separated.", max_tokens=60):
    body = {"model": model, "messages": [{"role": "user", "content": content}], "max_tokens": max_tokens,
            "chat_template_kwargs": {"reasoning_strength": "low"}}
    body.update(extra)
    try:
        urllib.request.urlopen(urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(body).encode(), headers=hdr), timeout=900).read()
        return True
    except Exception as e:
        say("request", name, "failed:", repr(e)[:120]); return False
def png(w=64, h=64):
    raw = b"".join(b"\x00" + b"".join(bytes([(x * 4) % 256, (y * 4) % 256, 128]) for x in range(w)) for y in range(h))
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
tool = [{"type": "function", "function": {"name": "get_weather", "description": "Get weather for a city",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}]
combos = {
    "defaults": {},
    "top_p_only": {"temperature": 1.0, "top_p": 0.95},
    "top_k+top_p": {"temperature": 1.0, "top_p": 0.95, "top_k": 64},
    "top_k_only": {"temperature": 1.0, "top_p": 1.0, "top_k": 20},
    "greedy": {"temperature": 0},
    "temp_only": {"temperature": 0.7, "top_p": 1.0, "top_k": 0},
    "penalties": {"temperature": 0.8, "top_p": 0.95, "frequency_penalty": 0.3, "presence_penalty": 0.2, "repetition_penalty": 1.05},
    "seeded": {"temperature": 1.0, "top_p": 0.95, "seed": 7},
    "logprobs": {"temperature": 1.0, "top_p": 0.95, "logprobs": True, "top_logprobs": 3},
    "json_top_p": {"temperature": 1.0, "top_p": 0.95, "response_format": {"type": "json_object"}},
    "json_top_k": {"temperature": 1.0, "top_p": 0.95, "top_k": 64, "response_format": {"type": "json_object"}},
    "tools": {"temperature": 1.0, "top_p": 0.95, "tools": tool},
}
t0 = time.time(); ok = 0
for n, e in combos.items(): ok += call(n, e)
ok += call("tool_call", combos["tools"], content="What is the weather in Dallas? Use the tool.", max_tokens=200)
ok += call("image", combos["top_p_only"], content=[{"type": "text", "text": "What colour is this?"},
           {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png()).decode()}}])
ok += call("long_prompt", combos["top_p_only"], content=("The quick brown fox jumps over the lazy dog. " * 2500) + "\nReply with the word ok.", max_tokens=20)
ts = [threading.Thread(target=call, args=("batch:" + n, e)) for n, e in combos.items()]
[t.start() for t in ts]; [t.join() for t in ts]
say("done: %d single requests ok, plus one batch of %d, in %.0fs" % (ok, len(combos), time.time() - t0))
PYEOF
) &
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
