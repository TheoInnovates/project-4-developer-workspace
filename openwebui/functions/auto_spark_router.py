"""
title: Auto (Spark) Router
author: local
version: 0.8.0
license: MIT
description: One model that auto-routes each turn between the two Spark vLLM lanes (coding -> spark-06ad, everything else -> spark-d5dd; both serve Qwen3.8-27B-FP8 drafted by DFlash2). Streams the chosen lane's reply.

2026-10-08: BOTH SPARKS SERVE THE SAME MODEL AGAIN — Qwen/Qwen3.8-27B-FP8
with the DFlash2 block-diffusion drafter (compose profile `qwen38-dflash`,
vllm/vllm-openai:v0.31.0). Measured against the old MTP drafter on the same
engine: +37% on reasoning prose (13.2 -> 18.1 tok/s), +55% on code
(21.9 -> 34.0), refactor task 125/125 in 107-120 s (was 202 s), 4-file task
104 and 103/104 — quality unchanged. gpt-oss-120b is retired from d5dd, so
smart_model is back to the 27B and the keyword heuristic below is once more
a pure LOAD SPLIT (same model, same quality on either box). reasoning_effort
still goes out top-level at 'low', which this deployment honours. Rollback:
d5dd to profile `gptoss` and smart_model back to openai/gpt-oss-120b.

2026-09-15: SMART LANE IS NOW openai/gpt-oss-120b on spark-d5dd (compose
profile `gptoss`, replacing qwen38 there). Same-day model-bench comparison:
~37 tok/s vs the 27B's ~19.5; 125/125 on the refactor task in 21 s at low
effort; 88-104/104 on the 4-file task across three runs where the 27B scores
103-104 every run — so the keyword heuristic below is a QUALITY split again:
coding turns go to the 27B on 06ad (reliability), everything else to the
faster gpt-oss on d5dd. reasoning_effort goes out top-level, which is exactly
what gpt-oss requires (low|medium; never high — it reasons past a 32k budget
with no answer). Reasoning arrives in the `reasoning` field. Rollback: d5dd
back to profile `qwen38` and smart_model back to Qwen/Qwen3.8-27B-FP8.

2026-09-02: FAST LANE BACK, SAME MODEL ON BOTH SPARKS. spark-06ad now runs
the identical Qwen3.8-27B-FP8 deployment as spark-d5dd (shared `qwen38`
compose profile, same start script, patched template and flags — see
project-4-workspace/scripts/deploy.sh). coder_url points at 06ad again, so
the coding heuristic below is now purely a LOAD SPLIT between two equal
GPUs: coding turns go to 06ad, everything else to d5dd, with the same
quality either way. Both lanes think at reasoning_effort=low by default
(coding_thinking valve, see 2026-08-24 note in pipe()).
If 06ad goes back to video duty (vllm-qwen38 stopped for ComfyUI), set
coder_url to the smart lane URL so coding turns keep working; the
2026-08-19 → 09-02 period ran exactly that way.

2026-08-18: fast lane swapped to Qwen3.6-35B-A3B-FP8 (kept). Smart lane's
planned swap to Qwen3.5-122B-A10B-NVFP4 (txn545's 3rd-party requant) was
DISQUALIFIED after testing: 3/3 independent attempts at a simple build task
(Snake game) produced different pathological generation failures —
repetition collapse twice, a 376K-character runaway reasoning trace that
never produced content once — where the old dense model this replaced
succeeded on its first real attempt. Short trivial-prompt smoke tests looked
completely fine and did NOT catch this; it only showed up on longer
generations. Reverted smart_url/smart_model to Qwen3.8-27B-FP8 below. Full
writeup: see project memory / deploy.sh comment on the spark-d5dd target.
Don't re-attempt this swap without re-running that test against whatever
quant is being considered.

  fast  (spark-06ad) Qwen3.8-27B-FP8       27B dense + DFlash2 drafter (since 2026-10-08)
        endpoint http://100.102.222.96:8001/v1/chat/completions
        (2026-08-18 → 09-02 this lane was Qwen3.6-35B-A3B-FP8, 35B MoE ~3B
         active; that profile `qwen36` is kept on 06ad as a rollback)
  smart (spark-d5dd) Qwen3.8-27B-FP8       27B dense + DFlash2 drafter (since 2026-10-08)
        endpoint http://100.108.158.44:8001/v1/chat/completions
        (2026-09-15 → 10-08 this lane was openai/gpt-oss-120b; that
         profile `gptoss` is kept on d5dd as the rollback)

Since 2026-10-08 both lanes serve the same model (see the note at the top),
so the keyword heuristic below only splits load. It is still keyword-based rather than round-robin so a coding
session tends to land on one box and benefit from that box's prefix cache.
"""
import json
import requests
from pydantic import BaseModel, Field

OPENAI_PASSTHROUGH = (
    "temperature", "top_p", "max_tokens", "stop", "seed",
    "frequency_penalty", "presence_penalty", "tools", "tool_choice",
    # Without these two the smart lane's thinking controls are unreachable:
    # reasoning_effort would always fall through to the valve default, and
    # OpenWebUI's thinking toggle would silently no-op.
    "reasoning_effort", "chat_template_kwargs",
)


class Pipe:
    class Valves(BaseModel):
        smart_url: str = Field(default="http://100.108.158.44:8001/v1/chat/completions", description="Smart lane (spark-d5dd) chat-completions URL.")
        smart_model: str = Field(default="Qwen/Qwen3.8-27B-FP8", description="Smart lane model id — what spark-d5dd's vLLM serves. Since 2026-10-08 that is Qwen/Qwen3.8-27B-FP8 with the DFlash2 drafter (compose profile `qwen38-dflash`), the same deployment as 06ad. Rollback if d5dd goes back to profile `gptoss`: openai/gpt-oss-120b. (2026-08-18: the Qwen3.5-122B-A10B-NVFP4 swap was disqualified for generation instability — see module docstring.)")
        smart_reasoning_effort: str = Field(default="low", description="reasoning_effort for the smart lane, sent TOP-LEVEL (which is what gpt-oss requires; chat_template_kwargs is not honoured for it). Only 'low' and 'medium' are passed through; anything else omits the field. For gpt-oss-120b: low = 21 s on the refactor task and 92/104 on the 4-file task, medium = 104 and 88 across two runs — medium reasons ~2x longer for a coverage gain that is not consistent. NEVER 'high': it reasoned past a 32k-token cap with zero content. (When the lane was Qwen3.8-27B this valve also kept it off its xhigh default.) Callers may override per request.")
        coding_thinking: bool = Field(default=True, description="Thinking ON for the coding lane. Set 2026-08-24 from ~/projects/model-bench (290 hidden tests): thinking at reasoning_effort=low beat thinking-off 88/90 vs 26/90 on a spec-dense task and 104/104 vs 3/104 on a multi-file one, tied 40/40 on bug-fixing and within noise on single-file modules. Cost is latency: coding turns run roughly 1.5-6x longer. Set False to restore the pre-2026-08-24 snappy default.")
        coder_url: str = Field(default="http://100.102.222.96:8001/v1/chat/completions", description="Fast lane (spark-06ad) chat-completions URL. Since 2026-09-02 06ad serves the same Qwen3.8-27B-FP8 as d5dd, so this lane is a load split, not a different model. If 06ad is handed back to video duty (vllm-qwen38 stopped), set this to the smart lane URL http://100.108.158.44:8001/v1/chat/completions so coding turns keep working.")
        coder_model: str = Field(default="Qwen/Qwen3.8-27B-FP8", description="Fast lane model id (what 06ad's vLLM serves). Rollback if 06ad's `qwen36` profile is ever restored: Qwen/Qwen3.6-35B-A3B-FP8 — and set coding_thinking=False for that model (its thinking-on default burned a whole 300-token budget with no content, 2026-08-18).")
        api_key: str = Field(default="local-vllm-key", description="vLLM API key.")
        show_route: bool = Field(default=True, description="Prefix replies with a small banner showing which model was chosen.")
        timeout: int = Field(default=600, description="Upstream timeout (seconds).")

    def __init__(self):
        self.valves = self.Valves()

    def pipes(self):
        return [{"id": "auto-spark", "name": "Auto (Spark)"}]

    # Banner text is derived from the valves rather than hard-coded so it stays
    # truthful when someone repoints a lane (e.g. coder_url -> d5dd while 06ad
    # is on video duty). Unknown hosts fall back to the bare hostname/IP.
    _HOSTS = {"100.102.222.96": "spark-06ad", "100.108.158.44": "spark-d5dd"}

    def _label(self, url: str, model: str, lane: str) -> str:
        host = url.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0]
        short = model.rsplit("/", 1)[-1].replace("-FP8", "")
        return f"{short} @ {self._HOSTS.get(host, host)} ({lane})"

    def _is_coding(self, text: str) -> bool:
        if "```" in text:
            return True
        t = text.lower()
        kws = (
            "code", "debug", "bug ", "error", "traceback", "exception", "stack trace",
            "compile", "refactor", "function", "def ", "class ", "import ", "regex",
            "sql", "docker", "kubernetes", "yaml", "json schema", "unit test", "pytest",
            "python", "javascript", "typescript", "rust", "golang", " git ", "endpoint",
            "implement", "syntax", "script", "snippet", "stacktrace",
        )
        return any(k in t for k in kws)

    def _last_user(self, messages):
        for m in reversed(messages or []):
            if m.get("role") == "user":
                c = m.get("content")
                if isinstance(c, list):
                    return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
                return c or ""
        return ""

    def pipe(self, body: dict):
        messages = body.get("messages", [])
        coding = self._is_coding(self._last_user(messages))
        if coding:
            url, model = self.valves.coder_url, self.valves.coder_model
            label = self._label(url, model, "coding, thinking low" if self.valves.coding_thinking else "coding, no-think")
        else:
            url, model = self.valves.smart_url, self.valves.smart_model
            label = self._label(url, model, "smart")

        payload = {"model": model, "messages": messages}
        for k in OPENAI_PASSTHROUGH:
            if k in body and body[k] is not None:
                payload[k] = body[k]
        # Fast lane's whole reason to exist is low-latency mechanical turns,
        # but Qwen3.6-35B-A3B thinks by default like the smart lane does —
        # verified 2026-08-18: with thinking on, "write a python function to
        # reverse a string" burned an entire 300-token budget on a reasoning
        # trace and never emitted content at all (content: null). Default
        # thinking OFF for this lane; callers can still opt back in by
        # sending their own chat_template_kwargs.
        # 2026-08-24: default flipped to thinking-ON for coding (coding_thinking
        # valve). The 2026-08-18 finding below still holds for the OLD fast-lane
        # model (Qwen3.6-35B-A3B); on Qwen3.8-27B, benchmarking showed thinking
        # off collapses on spec-dense and multi-file work. Truncation is not a
        # risk here: neither this router nor OpenWebUI sets max_tokens, so vLLM
        # uses the remaining 262k context.
        if coding and "chat_template_kwargs" not in payload and not self.valves.coding_thinking:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        # Qwen3.8 thinks at reasoning_effort=xhigh unless told otherwise, and
        # that thinking is invisible latency: measured on spark-d5dd, "is 91
        # prime?" spends ~140 reasoning tokens at ~8.3 tok/s. Apply the valve
        # default only when the caller hasn't asked for something specific.
        #
        # 'xhigh' is requested by OMITTING the field, never by naming it. Two
        # validation layers disagree: vLLM's request schema checks against
        # OpenAI's enum (none|low|medium|high) and rejects 'xhigh', while the
        # model's chat template accepts (xhigh|medium|low) and rejects 'high'.
        # Only 'low' and 'medium' pass both; the template defaults to xhigh
        # when the field is absent. So anything else here means "send nothing".
        if (not coding or self.valves.coding_thinking) and "reasoning_effort" not in payload:
            effort = (self.valves.smart_reasoning_effort or "").strip().lower()
            if effort in ("low", "medium"):
                payload["reasoning_effort"] = effort
        stream = bool(body.get("stream", False))
        payload["stream"] = stream
        headers = {"Authorization": "Bearer " + self.valves.api_key, "Content-Type": "application/json"}
        banner = f"> *routed to {label}*\n\n" if self.valves.show_route else ""

        if not stream:
            try:
                r = requests.post(url, json=payload, headers=headers, timeout=self.valves.timeout)
                r.raise_for_status()
                content = r.json()["choices"][0]["message"]["content"]
                return banner + (content or "")
            except Exception as e:
                return f"Auto (Spark) routing error to {label}: {str(e)[:200]}"

        def gen():
            if banner:
                yield banner
            try:
                with requests.post(url, json=payload, headers=headers, stream=True, timeout=self.valves.timeout) as r:
                    r.raise_for_status()
                    for raw in r.iter_lines():
                        if not raw:
                            continue
                        line = raw.decode("utf-8", "ignore")
                        if not line.startswith("data: "):
                            continue
                        data = line[6:]
                        if data.strip() == "[DONE]":
                            break
                        try:
                            delta = json.loads(data)["choices"][0]["delta"].get("content")
                        except Exception:
                            continue
                        if delta:
                            yield delta
            except Exception as e:
                yield f"\n\n[Auto (Spark) routing error to {label}: {str(e)[:200]}]"

        return gen()

