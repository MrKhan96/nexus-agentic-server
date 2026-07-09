# Hardware Requirements — Hosting Local LLMs

This guide covers the hardware needed to run the Nexus AI Agent against a **self-hosted**
language model instead of a hosted API. The agent's model layer is provider-agnostic and
speaks the standard OpenAI-compatible chat API, so any local server that exposes that API
(e.g. vLLM, Ollama, llama.cpp / LM Studio, Text Generation Inference, SGLang) can be pointed
at it by changing two settings — see [§6](#6-pointing-the-agent-at-a-local-model).

> **What this agent needs from a model:** reliable **tool / function calling**, adherence to
> a fixed response format, and a context window of at least ~16K tokens (the agent budgets its
> prompt to ~10K). Pick a model explicitly trained for tool use; raw base models are not
> suitable.

---

## 1. The three things that consume memory

1. **Model weights** — the dominant cost. Roughly:
   | Precision | Memory per 1B parameters | Notes |
   |---|---|---|
   | FP16 / BF16 (full) | ~2.0 GB | Best quality, largest footprint |
   | 8-bit (Q8) | ~1.0 GB | Near-lossless, good default |
   | 4-bit (Q4) | ~0.5–0.6 GB | Big savings, small quality cost — most common for local |
2. **KV cache (context)** — grows with context length **× concurrent requests**. Budget an
   extra ~15–40% of the weight footprint for comfortable context + a few simultaneous users.
3. **Runtime overhead** — the server, CUDA/Metal buffers, etc. Budget ~1–2 GB.

**Rule of thumb:** *usable VRAM needed ≈ (weights at your quantization) × 1.3.*

---

## 2. VRAM by model size (approximate)

| Model size | FP16 | 8-bit | 4-bit | Smallest GPU that fits (4-bit) |
|---|---|---|---|---|
| **7–8B** | ~16 GB | ~9 GB | ~6 GB | 8–12 GB GPU (e.g. RTX 4060 Ti 16GB / 3060 12GB) |
| **13–14B** | ~28 GB | ~15 GB | ~9–10 GB | 12–16 GB GPU |
| **32–34B** | ~68 GB | ~36 GB | ~20–22 GB | 24 GB GPU (RTX 3090 / 4090) |
| **70B** | ~140 GB | ~72 GB | ~40–48 GB | 48 GB GPU, or 2× 24 GB |
| **~120B+ / MoE** | 240 GB+ | 120 GB+ | 70–90 GB+ | Multi-GPU (2–4× 48–80 GB) |

Numbers include a modest KV-cache/overhead margin. Longer contexts and more concurrent users
push them up.

---

## 3. Recommended tiers for this agent

### Tier 0 — Development / single user (minimum viable)
- **Model:** a tool-calling **7–8B** model at 4-bit.
- **GPU:** 12–16 GB VRAM (e.g. RTX 4060 Ti 16GB, RTX 3060 12GB), or Apple Silicon with ≥16 GB
  unified memory.
- **System RAM:** 16–32 GB. **Disk:** 30–50 GB (models + cache), SSD.
- **Expectation:** fine for demos and one user; tool-calling accuracy is acceptable but below
  the larger tiers.

### Tier 1 — Small team / pilot (recommended baseline)
- **Model:** a **32–34B** tool-calling model at 4-bit (best quality-per-GB for agent work).
- **GPU:** **1× 24 GB** (RTX 4090 / 3090, or workstation equivalents).
- **System RAM:** 32–64 GB. **Disk:** 100 GB SSD/NVMe.
- **Expectation:** strong tool-calling and instruction-following; handles a handful of
  concurrent users comfortably.

### Tier 2 — Production / concurrent multi-user
- **Model:** a **70B** tool-calling model at 4-/8-bit, *or* the 32B tier scaled out for
  throughput.
- **GPU:** **48–80 GB** (RTX 6000 Ada 48GB, A100/H100 80GB), or **2× 24 GB**.
- **System RAM:** 64–128 GB. **Disk:** 200 GB+ NVMe.
- **Serving:** use a throughput-oriented server (vLLM / SGLang) with continuous batching to
  serve many of the agent's concurrent sessions efficiently.

### Tier 3 — High concurrency / low latency
- **Multiple GPUs** (2–8× 80 GB) behind a batching server, horizontally scaled. Size by target
  **concurrent requests** and **tokens/sec**, not just model size — the agent's multi-user
  server can drive many parallel sessions.

---

## 4. CPU-only and Apple Silicon

- **Apple Silicon (M-series):** unified memory is shared between CPU and GPU. A Mac with
  **32–64 GB** runs 8–34B models well at 4-bit via Metal (Ollama / llama.cpp / LM Studio); a
  **64–128 GB** machine can run 70B at 4-bit (slower). Great for development and single-user.
- **CPU-only (x86):** possible with llama.cpp for small (7–8B) models, but **latency is high**
  (often seconds per response) — acceptable only for offline/batch, not interactive use. Budget
  **RAM ≥ the 4-bit weight size + 8–16 GB**, and use AVX2/AVX-512 CPUs.

---

## 5. Sizing checklist

- [ ] Chosen a model with **verified tool/function-calling** support.
- [ ] Context window ≥ 16K; server configured for it (KV cache sized accordingly).
- [ ] VRAM ≥ *(4-bit weights) × 1.3*, plus headroom per concurrent user.
- [ ] Throughput-oriented server (vLLM/SGLang) if serving **more than ~2 concurrent users**.
- [ ] Fast NVMe for model load; enough disk for multiple model versions.
- [ ] Plan for the agent's **concurrency**: size by peak simultaneous sessions, not just one.

---

## 6. Pointing the agent at a local model

The agent talks to any OpenAI-compatible endpoint. In `.env`:

```env
# Example: a local vLLM / Ollama / LM Studio server
NEXUS_DEEPSEEK_BASE_URL=http://localhost:11434/v1     # your local server's OpenAI-compatible URL
NEXUS_DEEPSEEK_API_KEY=not-needed-locally             # any placeholder if the server ignores auth
NEXUS_LLM_MODEL=<your-local-model-name>               # the model id your server serves
```

No code changes are required — the model layer is provider-agnostic. Keep a hosted model
configured as a fallback if you want automatic failover during local-server maintenance.

---

## 7. Quick reference

| You have… | You can comfortably run (4-bit, tool-calling) |
|---|---|
| 12 GB GPU / 16 GB Mac | 7–8B (single user) |
| 24 GB GPU / 32–64 GB Mac | 32–34B (small team) — **recommended baseline** |
| 48 GB GPU | 70B (team / light production) |
| 80 GB GPU (or 2×) | 70B with headroom for concurrency |
| Multi-GPU (2–8×) | 70B+ at production concurrency / low latency |

*All figures are planning approximations; validate against your specific model, quantization,
context length, and concurrency before purchasing.*
