"""
title: Auto (Spark) Router
author: local
version: 0.10.0
license: MIT
description: Sends every turn to Meta's Muse Glimmer 30B on spark-d5dd (DFlash drafter, reasoning_strength medium); coding turns also get a self-check instruction. Streams the reply.

2026-11-24 (v0.10.0): EVERYTHING ON MUSE @ spark-d5dd (Theo). spark-06ad has
served Qwen/Qwen3.8-27B-FP8 since 2026-11-20, so the old coding lane (Muse on
06ad) was returning model-not-found; coder_url now defaults to d5dd. Coding
turns also get the `self_check` instruction merged into the system message:
model-bench 2026-11-21..24, 26 single-shot tasks / 1,809 tests, 3 runs each:
Muse medium 1470 -> 1603 with it (27B: 1631), whole-task load failures 7 -> 3.
Lower temperature (0.6) and a second review turn were also tried and did not
beat it. Caveat: both lanes on one box means concurrent requests on d5dd, the
suspected cause of the 2026-11-16 vllm-muse crash. Rollback:
router-backup/auto_spark_router.2026-11-24.py (v0.9.0).

2026-10-19: BOTH SPARKS NOW SERVE meta-models/Muse-Glimmer-30B (compose
profile `muse`, online FP8, DFlash drafter, 262k context). model-bench at
reasoning_strength=medium: 591/601 single-shot in ~55 min (27B: 596 in
104 min), agentic 228/229 in 22.6 min (27B no-think: 220 in 40.1 min). The
heuristic below is still a pure LOAD SPLIT. Reasoning is controlled by the
chat-template kwarg `reasoning_strength` (low|medium|high|xhigh, template
default high) — NOT by top-level reasoning_effort, which Muse silently
ignores (verified: reasoning_effort=low spent the same 213 tokens as high;
reasoning_strength=low spent 63). So the router now sends
chat_template_kwargs.reasoning_strength (valve, default medium) and maps a
caller's reasoning_effort onto it. The 27B-era coding_thinking and
smart_reasoning_effort valves are gone. Rollback: both Sparks back to
profile `qwen38-dflash` and restore router-backup/auto_spark_router.2026-10-19.py.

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

  coding (spark-d5dd since 2026-11-24, same endpoint as smart; + self-check)
        was spark-06ad http://100.102.222.96:8001/v1/chat/completions:
        Muse 2026-10-18 -> 11-06, Qwen3.8-27B-FP8 + DFlash2 2026-10-08 -> 10-18
        (2026-08-18 → 09-02 this lane was Qwen3.6-35B-A3B-FP8, 35B MoE ~3B
         active; that profile `qwen36` is kept on 06ad as a rollback)
  smart (spark-d5dd) Muse-Glimmer-30B      dense + DFlash drafter (since 2026-10-19;
        Qwen3.8-27B-FP8 + DFlash2 2026-10-08 -> 10-19)
        endpoint http://100.108.158.44:8001/v1/chat/completions
        (2026-09-15 → 10-08 this lane was openai/gpt-oss-120b; that
         profile `gptoss` is kept on d5dd as the rollback)

Both lanes are the same model on the same box (see the note at the top), so
the keyword heuristic below no longer splits load: it only decides whether a
turn gets the self-check instruction.
"""
import json
import requests
from pydantic import BaseModel, Field

OPENAI_PASSTHROUGH = (
    "temperature", "top_p", "max_tokens", "stop", "seed",
    "frequency_penalty", "presence_penalty", "tools", "tool_choice",
    # Caller reasoning controls: chat_template_kwargs is forwarded (merged with
    # the reasoning_strength default in pipe()); reasoning_effort is NOT sent
    # upstream — Muse ignores it — but is mapped onto reasoning_strength.
    "chat_template_kwargs",
)

REASONING_LEVELS = ("low", "medium", "high", "xhigh")

# The checklist is the exact text benchmarked in model-bench/prompts-selfcheck.md;
# only the opening sentence differs (the keyword heuristic also fires on turns
# that are not asking for code, so it is conditional here).
SELF_CHECK = (
    "When your answer includes code, write it to be complete and working as given; "
    "assume nobody will run it or fix it for you first.\n"
    "Before you give your final answer, re-read the finished code once as a reviewer and fix anything you find:\n"
    "- every import resolves, every imported file is one you actually wrote, and no two modules import from each other at load time (put shared exceptions and base types in one module that imports nothing else from the package);\n"
    "- no attribute shares a name with a method on the same class;\n"
    "- every name used is defined, and the code is syntactically valid with no leftover notes or half-finished lines;\n"
    "- every rule in the specification, including the edge cases, is handled."
)


class Pipe:
    class Valves(BaseModel):
        smart_url: str = Field(default="http://100.108.158.44:8001/v1/chat/completions", description="Smart lane (spark-d5dd) chat-completions URL.")
        smart_model: str = Field(default="meta-models/Muse-Glimmer-30B", description="Smart lane model id — what spark-d5dd's vLLM serves. Since 2026-10-19: Muse Glimmer 30B (compose profile `muse`). Rollback if d5dd goes back to profile `qwen38-dflash`: Qwen/Qwen3.8-27B-FP8 (and restore router v0.8.0, which drives the 27B's reasoning_effort).")
        coder_url: str = Field(default="http://100.108.158.44:8001/v1/chat/completions", description="Coding lane chat-completions URL. Since 2026-11-24 this is spark-d5dd too (06ad serves the Qwen 27B, not Muse). Only point it at http://100.102.222.96:8001/v1/chat/completions if 06ad serves coder_model again.")
        coder_model: str = Field(default="meta-models/Muse-Glimmer-30B", description="Coding lane model id (must be what the coder_url host serves).")
        self_check: bool = Field(default=True, description="Add the self-check instruction to the system message on coding turns (model-bench 2026-11-24: Muse single-shot 1470 -> 1603 of 1809 with it). Turn off to send coding turns unmodified.")
        reasoning_strength: str = Field(default="medium", description="Muse reasoning_strength for both lanes (low|medium|high|xhigh), sent as chat_template_kwargs when the caller hasn't chosen one. model-bench 2026-10-19: medium matched high's scores at ~40% of the time (591 vs 587/601); low is fast on easy work but abandons hard tasks (2/23 on one, leaving NotImplementedError stubs); high reasons 2-4x longer. Anything else omits the kwarg (template default: high).")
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

    def _with_self_check(self, messages):
        """Return a copy of messages with SELF_CHECK merged into the system
        message (one system message only: appended to an existing first one,
        otherwise inserted at index 0)."""
        out = [dict(m) for m in (messages or [])]
        if out and out[0].get("role") == "system":
            c = out[0].get("content")
            if isinstance(c, list):
                out[0]["content"] = list(c) + [{"type": "text", "text": "\n\n" + SELF_CHECK}]
            else:
                out[0]["content"] = ((c or "") + "\n\n" + SELF_CHECK).strip()
        else:
            out.insert(0, {"role": "system", "content": SELF_CHECK})
        return out

    def pipe(self, body: dict):
        messages = body.get("messages", [])
        coding = self._is_coding(self._last_user(messages))
        if coding and self.valves.self_check:
            messages = self._with_self_check(messages)
        if coding:
            url, model = self.valves.coder_url, self.valves.coder_model
            label = self._label(url, model, "coding")
        else:
            url, model = self.valves.smart_url, self.valves.smart_model
            label = self._label(url, model, "smart")

        payload = {"model": model, "messages": messages}
        for k in OPENAI_PASSTHROUGH:
            if k in body and body[k] is not None:
                payload[k] = body[k]
        # Muse's reasoning depth is the chat-template kwarg reasoning_strength.
        # Precedence: caller's chat_template_kwargs.reasoning_strength, then a
        # caller's reasoning_effort (OpenWebUI's per-chat setting) mapped onto
        # it, then the valve. Top-level reasoning_effort is never forwarded:
        # Muse ignores it, so passing it through would only mislead.
        # (Neither this router nor OpenWebUI sets max_tokens, so vLLM uses the
        # remaining context: thinking can't be truncated by a small cap.)
        kwargs = dict(payload.get("chat_template_kwargs") or {})
        if "reasoning_strength" not in kwargs:
            asked = str(body.get("reasoning_effort") or "").strip().lower()
            level = asked if asked in REASONING_LEVELS else (self.valves.reasoning_strength or "").strip().lower()
            if level in REASONING_LEVELS:
                kwargs["reasoning_strength"] = level
        if kwargs:
            payload["chat_template_kwargs"] = kwargs
        label += ", reasoning " + kwargs.get("reasoning_strength", "default")
        if coding and self.valves.self_check:
            label += ", self-check"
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

