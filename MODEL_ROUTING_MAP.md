# E.D.I.T.H Free Model & Fast-Connect Routing Map

This document maps every task category and intensity tier to the best free models configured in [`src/edith/server/edith_brain.py`](src/edith/server/edith_brain.py). E.D.I.T.H automatically classifies each request, picks the best healthy candidates, **warms TLS keep-alive sockets at startup with zero token spend**, and **races/hedges** the top candidates so whichever connects first interacts.

> OpenRouter is strictly **free-only** (`:free` models and `openrouter/free`). Auto routing never selects paid OpenRouter models.

## Fast-Connect Strategies

Set in **Settings → Cloud Models & Free APIs → Connect strategy**, via `POST /v1/edith/brain` (`{"race_mode": "..."}`), or with `EDITH_RACE_MODE`:

| Strategy | Behavior | Best For |
| --- | --- | --- |
| `hedge` (default) | Starts the #1 task-best model at `0 ms`. If it fails immediately or hasn't returned its first token within `EDITH_RACE_STAGGER_MS` (`200 ms`), launches #2 and #3 in parallel. First valid token wins; losers are closed immediately. | Fastest real-world response while protecting free-tier RPM/RPD quotas and keeping the best task model first. |
| `race` | Launches the top `EDITH_RACE_TOP_N` (`3`) task-best models simultaneously at `0 ms`. Whichever emits its first valid token wins immediately. | Absolute fastest first-to-connect interaction across multiple free keys. |
| `sequential` | Tries one model at a time in strict task-priority order. | Tightest free-tier quota conservation. |

### Speed Tuning Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `EDITH_CONNECT_TIMEOUT` | `4.0` | TCP/TLS connect timeout (seconds) so stalled endpoints fail fast |
| `EDITH_READ_TIMEOUT` | `18.0` | Read timeout (seconds) per streaming attempt |
| `EDITH_RACE_MODE` | `hedge` | Default connect strategy: `hedge`, `race`, or `sequential` |
| `EDITH_RACE_TOP_N` | `3` | Number of top candidates in each race/hedge wave (1–6) |
| `EDITH_RACE_STAGGER_MS` | `200` | Stagger delay (ms) between candidates in `hedge` mode |

On server startup, `warm_brain()` sends zero-token `GET /models` requests concurrently across all configured providers using the shared keep-alive `_HTTP` pool. This pre-opens TLS sockets, measures network RTT, and immediately cools down invalid keys (`401`/`403`) before your first message.

---

## Free API Providers (`~/.edith/cloud-keys.env`)

| Priority | Provider | Env Key | Signup | Highlight Free Models |
| --- | --- | --- | --- | --- |
| 1 | **Groq** | `GROQ_API_KEY` | console.groq.com/keys | `llama-3.1-8b-instant`, `llama-3.3-70b-versatile`, `qwen/qwen3-32b`, `openai/gpt-oss-120b`, `openai/gpt-oss-20b` |
| 2 | **Cerebras** | `CEREBRAS_API_KEY` | cloud.cerebras.ai | `llama3.1-8b`, `llama-3.3-70b`, `gpt-oss-120b`, `qwen-3.8-27b`, `inkling-2-small` |
| 3 | **NVIDIA NIM** | `NVIDIA_API_KEY` | build.nvidia.com | `nvidia/nemotron-3.5-lightning-30b-a3b`, `nvidia/nemotron-3.5-bolt-e4b`, `nvidia/nemotron-3-ultra-550b-a55b` |
| 4 | **Google Gemini** | `GEMINI_API_KEY` | aistudio.google.com/apikey | `gemini-3.5-flash-lite`, `gemini-3.5-flash`, `gemini-2.5-flash-lite`, `gemini-2.5-flash`, `gemini-3.8-flash` |
| 5 | **SambaNova** | `SAMBANOVA_API_KEY` | cloud.sambanova.ai/apis | `Meta-Llama-3.3-70B-Instruct`, `Meta-Llama-3.1-8B-Instruct` |
| 6 | **OpenRouter** *(free only)* | `OPENROUTER_API_KEY` | openrouter.ai/keys | `nvidia/nemotron-3-ultra-550b-a55b:free`, `nvidia/nemotron-3.5-lightning:free`, `nvidia/nemotron-3.5-super-vl:free`, `cohere/north-mini-code:free`, `z-ai/glm-5.3:free`, `prime-intellect/intellect-4:free`, `google/gemma-4-31b-it:free`, `google/gemma-4-26b-a4b-it:free`, `liquid/lfm-3-1.7b:free`, `deepseek/deepseek-r1:free`, `openrouter/free` |
| 7 | **Mistral** | `MISTRAL_API_KEY` | console.mistral.ai/api-keys | `mistral-small-latest`, `open-mistral-nemo`, `codestral-latest` |
| 8 | **Cohere** | `COHERE_API_KEY` | dashboard.cohere.com/api-keys | `command-a-03-2025`, `command-r-08-2024` |
| 9 | **Hugging Face** | `HF_TOKEN` | huggingface.co/settings/tokens | `meta-llama/Llama-3.3-70B-Instruct`, `Qwen/Qwen2.5-72B-Instruct`, `Qwen/Qwen2.5-Coder-32B-Instruct` |
| 10 | **GitHub Models** | `GITHUB_TOKEN` | github.com/settings/tokens | `openai/gpt-4.1-mini`, `openai/gpt-4o`, `deepseek/DeepSeek-R1`, `meta/Llama-3.3-70B-Instruct` |
| 11 | **Cloudflare Workers AI** | `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` | dash.cloudflare.com | `@cf/meta/llama-3.3-70b-instruct-fp8-fast`, `@cf/meta/llama-3.1-8b-instruct`, `@cf/deepseek-ai/deepseek-r1-distill-qwen-32b`, `@cf/qwen/qwen2.5-7b-chat` |
| 12 | **Z.AI (GLM)** | `ZAI_API_KEY` | z.ai | `glm-5.3-flash` |

*(Adding more free keys immediately widens every race wave and fallback chain.)*

---

## Task × Intensity → Best Free Model Map

E.D.I.T.H evaluates each prompt via `classify_task()` (and escalates intensity automatically across multi-round tool calls).

| Task | Trait | Low (Fastest) | Medium (Balanced) | High (Best Output) |
| --- | --- | --- | --- | --- |
| **Instant Chat & Voice** (`chat`) | Ultra-low latency | `groq/llama-3.1-8b-instant` → `cerebras/llama3.1-8b` → `nvidia/nemotron-3.5-lightning-30b-a3b` → `openrouter/nvidia/nemotron-3.5-lightning:free` → `gemini/gemini-3.5-flash-lite` | `gemini/gemini-3.5-flash` → `nvidia/nemotron-3.5-lightning-30b-a3b` → `groq/llama-3.3-70b-versatile` → `cerebras/llama-3.3-70b` → `openrouter/z-ai/glm-5.3:free` | `nvidia/nemotron-3-ultra-550b-a55b` → `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `openrouter/z-ai/glm-5.3:free` → `gemini/gemini-3.5-flash` → `groq/openai/gpt-oss-120b` |
| **PC & Browser Control** (`pc`) | Tool-calling precision | `nvidia/nemotron-3.5-lightning-30b-a3b` → `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `openrouter/openrouter/free` → `gemini/gemini-3.5-flash-lite` | `nvidia/nemotron-3.5-lightning-30b-a3b` → `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `gemini/gemini-3.5-flash-lite` → `openrouter/openrouter/free` → `groq/llama-3.3-70b-versatile` | `nvidia/nemotron-3-ultra-550b-a55b` → `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `gemini/gemini-3.5-flash` → `openrouter/openrouter/free` → `openrouter/prime-intellect/intellect-4:free` |
| **Research & Summaries** (`research`) | Long context & accuracy | `gemini/gemini-3.5-flash-lite` → `nvidia/nemotron-3.5-lightning-30b-a3b` → `openrouter/google/gemma-4-26b-a4b-it:free` → `groq/llama-3.3-70b-versatile` | `gemini/gemini-3.5-flash` → `openrouter/nvidia/nemotron-3.5-super-vl:free` → `openrouter/z-ai/glm-5.3:free` → `openrouter/google/gemma-4-31b-it:free` | `nvidia/nemotron-3-ultra-550b-a55b` → `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `openrouter/nvidia/nemotron-3.5-super-vl:free` → `openrouter/prime-intellect/intellect-4:free` → `github/openai/gpt-4o` |
| **Writing & Creative** (`creative`) | Prose quality | `gemini/gemini-3.5-flash-lite` → `nvidia/nemotron-3.5-lightning-30b-a3b` → `openrouter/google/gemma-4-26b-a4b-it:free` | `gemini/gemini-3.5-flash` → `openrouter/google/gemma-4-31b-it:free` → `openrouter/z-ai/glm-5.3:free` → `mistral/mistral-small-latest` → `cohere/command-a-03-2025` | `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `nvidia/nemotron-3-ultra-550b-a55b` → `openrouter/z-ai/glm-5.3:free` → `github/openai/gpt-4o` → `cohere/command-a-03-2025` |
| **Coding & Debugging** (`code`) | Code intelligence | `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `openrouter/cohere/north-mini-code:free` → `openrouter/z-ai/glm-5.3:free` → `mistral/codestral-latest` → `groq/qwen/qwen3-32b` | `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `openrouter/cohere/north-mini-code:free` → `openrouter/z-ai/glm-5.3:free` → `gemini/gemini-3.5-flash` → `groq/qwen/qwen3-32b` → `mistral/codestral-latest` | `nvidia/nemotron-3-ultra-550b-a55b` → `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `openrouter/prime-intellect/intellect-4:free` → `openrouter/cohere/north-mini-code:free` → `groq/openai/gpt-oss-120b` → `github/deepseek/DeepSeek-R1` |
| **Deep Reasoning & Math** (`reasoning`) | Reasoning depth | `gemini/gemini-3.5-flash-lite` → `openrouter/google/gemma-4-26b-a4b-it:free` → `cerebras/qwen-3.8-27b` → `groq/qwen/qwen3-32b` | `gemini/gemini-3.5-flash` → `openrouter/z-ai/glm-5.3:free` → `openrouter/deepseek/deepseek-r1:free` → `cloudflare/@cf/deepseek-ai/deepseek-r1-distill-qwen-32b` → `groq/openai/gpt-oss-120b` | `nvidia/nemotron-3-ultra-550b-a55b` → `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free` → `openrouter/prime-intellect/intellect-4:free` → `openrouter/deepseek/deepseek-r1:free` → `github/deepseek/DeepSeek-R1` → `groq/openai/gpt-oss-120b` |

Live routing status and per-model latency are always available from `GET /v1/edith/brain`, `GET /v1/edith/brain/map`, or **Settings → Task model map**.
