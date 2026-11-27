#!/usr/bin/env bash
# Deploy project-4-workspace to one of the supported targets.
#
# Usage:
#   ./scripts/deploy.sh pve            # Proxmox VM: dev stack, no GPU services
#   ./scripts/deploy.sh spark-d5dd     # Spark 1: Muse Glimmer 30B vLLM only (GPU)
#   ./scripts/deploy.sh spark-06ad     # Spark 2: gpt-oss-120b vLLM only (GPU)
#   ./scripts/deploy.sh devstack       # Legacy: OCI cloud (Tailscale)
#
# The target argument picks the env file, overlay, and COMPOSE_PROFILES.
# When the target is the current host, runs `docker compose` locally; otherwise
# uses `tailscale ssh` to drive the remote host.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"

TARGET="${1:-}"
if [[ -z "$TARGET" ]]; then
  echo "Usage: $0 <pve|spark-d5dd|spark-06ad|devstack>" >&2
  exit 1
fi

case "$TARGET" in
  pve)
    ENV_FILE=".env.pve"
    OVERLAY="docker-compose.pve.yml"
    # Same as spark-d5dd minus `nemotron` — this host has no GPU.
    PROFILES="dev,monitoring,storage,security,infra,webui,search,ide,status"
    SSH_TARGET="tforrester@192.168.1.220"                  # devhub VM on pve1
    REMOTE_DIR="/home/tforrester/projects/project-4-workspace"
    ;;
  spark-d5dd)
    ENV_FILE=".env.spark-d5dd"
    OVERLAY="docker-compose.spark-d5dd.yml"
    # GPU-only now: the dev/monitoring/storage/security/infra/webui/search/ide/
    # status groups moved to the devhub VM on pve1 (see the `pve` target above),
    # and vllm-qwen38 runs at 0.85 GPU-memory-utilization on the assumption they
    # stay there — restoring them here would contend for that memory.
    #
    # 2026-08-18: tried swapping to qwen35 (Qwen3.5-122B-A10B, txn545's NVFP4
    # requant) for a smart-lane upgrade. DISQUALIFIED after testing: 4/4
    # independent attempts at the same simple build task (Snake game) failed,
    # each a DIFFERENT pathological failure — repetition collapse twice, a
    # 376K-char runaway reasoning trace with zero content once, and once a
    # fast/complete-but-fully-incoherent response that just echoed the
    # prompt's requirement bullets back as fake pseudo-HTML tags. The old
    # dense model handled the same task correctly on its first real attempt.
    # Also ruled out --kv-cache-dtype as the cause: this checkpoint's own
    # quantization config hardcodes fp8 KV cache (uncalibrated, scale=1.0)
    # regardless of the CLI flag — removing it and explicitly forcing `auto`
    # both still logged kv_cache_dtype=fp8_e4m3 at boot. There's no config
    # knob left to try; see scripts/vllm/start-qwen35.sh for the full log of
    # what was attempted. Short trivial-prompt smoke tests looked fine and did
    # NOT catch any of this — it only showed up on real generation tasks.
    # Reverted to qwen38. qwen35's compose service/scripts/env vars are left
    # in place only as a record — don't re-enable this profile against this
    # checkpoint; a different quant source would need its own testing from
    # scratch, not a re-run of this one.
    # Rollback to Nemotron: swap `qwen38` for `nemotron`.
    #
    # 2026-09-15: switched to `gptoss` (openai/gpt-oss-120b) as the fast lane
    # after a same-day model-bench comparison — ~37 tok/s vs the 27B's ~19.5,
    # 125/125 on the refactor task in 21 s, 88-104/104 on the 4-file task
    # (the 27B is 103-104 every run: it stays the reliability lane on 06ad).
    # Runs at 0.70 GPU-memory-utilization, not 0.85 — see start-gptoss.sh.
    # Rollback to the 27B on this host: swap `gptoss` for `qwen38`, then
    # repoint the router's smart_model valve back to Qwen/Qwen3.8-27B-FP8.
    #
    # 2026-10-08: both Sparks now serve the same lane — the FP8 27B drafted by
    # DFlash2 (`qwen38-dflash`, see the 06ad entry below). gpt-oss is retired
    # from this host; rollback: swap back to `gptoss` and repoint the router's
    # smart_model valve to openai/gpt-oss-120b.
    #
    # 2026-10-19: both Sparks switched to Meta's Muse Glimmer 30B (`muse`, see
    # start-muse.sh) after model-bench at reasoning_strength=medium: 591/601
    # single-shot in ~55 min (27B 596 / 104 min), agentic 228/229 in 22.6 min
    # (27B no-think 220 / 40.1 min), 262k context verified to 255k. Rollback:
    # swap back to `qwen38-dflash`, stop vllm-muse first (both bind :8001).
    PROFILES="muse"
    SSH_TARGET=""                                          # run locally on spark-d5dd
    REMOTE_DIR="$REPO_ROOT"
    ;;
  spark-06ad)
    ENV_FILE=".env.spark-06ad"
    OVERLAY="docker-compose.spark-06ad.yml"
    # 2026-09-02: same model as spark-d5dd, so the two boxes can split lanes
    # (or share load) without any quality difference between them. The shared
    # vllm-qwen38 service + start-qwen38.sh are host-neutral; only the
    # VLLM_QWEN38_* vars in .env.spark-06ad are per-host.
    # Rollback to Qwen3.6-35B-A3B: swap `qwen38` for `qwen36`; to Coder-Next:
    # `coder`. Only one of the three may run at a time — all bind :8001.
    # 2026-10-08: same FP8 27B, drafted by DFlash2 (vllm-qwen38-dflash) —
    # ~1.4-1.6x decode at unchanged quality. Rollback to MTP: `qwen38`. Stop
    # the old container first when switching: both bind :8001.
    # 2026-10-18: Muse Glimmer 30B test, kept; 2026-10-19 made permanent on
    # both hosts (see the spark-d5dd entry). Rollback: `qwen38-dflash`.
    # 2026-11-06: openai/gpt-oss-120b. Rollback: `muse` (stop vllm-gptoss first;
    # both bind :8001).
    # 2026-11-20: Ricursive Ripple-65B Preview NVFP4. Rollback: `gptoss` (stop
    # vllm-ripple first; both bind :8001).
    # 2026-11-20 (later): Theo retired Ripple the same day ("do not bring Ripple
    # back up"); 06ad serves the 27B + DFlash2 again. vllm-ripple and
    # vllm-gptoss containers are stopped, not removed.
    # 2026-11-25: back to openai/gpt-oss-120b (Theo). Opt-in only: the OpenWebUI
    # router and opencode default to Muse on d5dd; gpt-oss is a manual pick in
    # the OpenWebUI model list and the `gptoss` opencode agent.
    # Rollback: `qwen38-dflash` (stop vllm-gptoss first; both bind :8001).
    PROFILES="gptoss"
    SSH_TARGET="spark-06ad"                                # plain ssh as $USER
    REMOTE_DIR="/home/tforrester/project-4-workspace"
    ;;
  devstack)
    ENV_FILE=".env.cloud"
    OVERLAY="docker-compose.cloud.yml"
    PROFILES="dev,monitoring,storage,security,infra"
    SSH_TARGET="tailscale_ubuntu_devstack"
    REMOTE_DIR="/opt/devstack"
    ;;
  *)
    echo "Unknown target: $TARGET" >&2
    echo "Valid targets: pve, spark-d5dd, spark-06ad, devstack" >&2
    exit 1
    ;;
esac

COMPOSE_CMD="docker compose -f docker-compose.yml -f $OVERLAY --env-file $ENV_FILE --profile ${PROFILES//,/ --profile }"

echo "Deploying $TARGET..."
echo "  env file: $ENV_FILE"
echo "  overlay:  $OVERLAY"
echo "  profiles: $PROFILES"

if [[ -z "$SSH_TARGET" ]]; then
  cd "$REPO_ROOT"
  COMPOSE_PROFILES="$PROFILES" $COMPOSE_CMD up -d
elif [[ "$SSH_TARGET" == "tailscale_ubuntu_devstack" ]]; then
  tailscale ssh ubuntu@devstack \
    "cd $REMOTE_DIR && git pull && COMPOSE_PROFILES=$PROFILES $COMPOSE_CMD up -d"
else
  # Remote Spark via plain ssh — sync repo first, then compose up
  rsync -az --delete \
    --exclude='.git' --exclude='volumes/' --exclude='.env' --exclude='.env.*' \
    "$REPO_ROOT/" "$SSH_TARGET:$REMOTE_DIR/"
  # Copy the target env file separately so secrets aren't excluded by the rule above
  rsync -az "$REPO_ROOT/$ENV_FILE" "$SSH_TARGET:$REMOTE_DIR/$ENV_FILE"
  ssh "$SSH_TARGET" \
    "cd $REMOTE_DIR && COMPOSE_PROFILES=$PROFILES $COMPOSE_CMD up -d"
fi

echo "Deploy complete: $TARGET"
