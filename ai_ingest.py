"""Coletor do compilado de IA do GitHub.

Divide o compilado em duas frentes:
  - LLMs          (group "llm"):   texto/chat, código, multimodal (VLM), pequenos (SLM)
  - Modelos de IA (group "model"): imagem, visão computacional, áudio/voz, vídeo,
                                   embeddings e aprendizado por reforço

Fontes:
  1. PINNED  — repos de modelos/labs emblemáticos consultados via /repos/{owner}/{repo}
               (gasta cota "core", não a cota de busca).
  2. SOURCES — queries de busca (famílias, organizações e tópicos) com orçamento por
               execução e round-robin via `cursor`.

O resultado é persistido em ai_state.json (versionado), de modo que o workflow do
GitHub Actions acumula e atualiza o catálogo entre execuções.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

from github_api import GitHub, RateLimited

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.environ.get("HUB_AI_STATE", os.path.join(BASE, "ai_state.json"))
BUDGET = int(os.environ.get("HUB_AI_BUDGET", "18"))
PER_PAGE = int(os.environ.get("HUB_AI_PER_PAGE", "60"))
DO_PINNED = os.environ.get("HUB_AI_PINNED", "1") != "0"
# APK & release discovery for the AI catalogue: 1 core-quota request per repo;
# re-checked immediately after a fresh push or every APK_RECHECK_DAYS days.
APK_REFRESH = int(os.environ.get("HUB_AI_APK_REFRESH", "10"))
APK_RECHECK_DAYS = int(os.environ.get("HUB_APK_RECHECK_DAYS", "2"))

_DAYS_AGO_RE = re.compile(r"\{days_ago:(\d+)\}")


def expand_query(q, now_dt=None):
    base = now_dt or datetime.now(timezone.utc)
    return _DAYS_AGO_RE.sub(
        lambda m: (base - timedelta(days=int(m.group(1)))).strftime("%Y-%m-%d"),
        q,
    )

# Metadados das categorias (ordem = ordem de exibição dos filtros)
CATEGORIES = {
    # LLMs
    "texto":      {"group": "llm", "label": "Texto & Chat", "desc": "LLMs de propósito geral, chat e raciocínio"},
    "codigo":     {"group": "llm", "label": "Código", "desc": "LLMs para programação e geração de código"},
    "vlm":        {"group": "llm", "label": "Multimodal / VLM", "desc": "Modelos que unem visão e linguagem"},
    "slm":        {"group": "llm", "label": "Pequenos (SLM)", "desc": "Modelos de linguagem pequenos e eficientes"},
    # Modelos de IA
    "imagem":     {"group": "model", "label": "Imagem & Difusão", "desc": "Geração de imagem e modelos de difusão"},
    "visao":      {"group": "model", "label": "Visão Computacional", "desc": "Detecção, segmentação, classificação e CLIP"},
    "audio":      {"group": "model", "label": "Áudio & Voz", "desc": "Transcrição (ASR), síntese de voz (TTS) e música"},
    "video":      {"group": "model", "label": "Vídeo", "desc": "Modelos de geração e entendimento de vídeo"},
    "embeddings": {"group": "model", "label": "Embeddings", "desc": "Embeddings e representação vetorial"},
    "rl":         {"group": "model", "label": "Aprendizado por Reforço", "desc": "Algoritmos e modelos de RL"},
}

# (grupo_hint, categoria_hint, query) — hints orientam quando as palavras-chave não bastam
SOURCES = [
    ("llm", "texto", "org:deepseek-ai"),
    ("llm", "texto", "org:QwenLM"),
    ("llm", "texto", "llama in:name stars:>5000"),
    ("llm", "texto", "mistral in:name stars:>2000"),
    ("llm", "texto", "gemma in:name stars:>1000"),
    ("llm", "texto", "deepseek in:name stars:>8000"),
    ("llm", "codigo", "starcoder in:name stars:>200"),
    ("llm", "codigo", "codellama in:name stars:>300"),
    ("llm", "codigo", "org:QwenLM coder"),
    ("llm", "vlm", "llava in:name stars:>800"),
    ("llm", "vlm", "topic:vision-language-model stars:>500"),
    ("llm", "slm", "tinyllama in:name stars:>100"),
    ("llm", "slm", "smollm in:name stars:>100"),
    ("llm", "slm", "minicpm in:name stars:>100"),
    ("llm", "slm", "phi3 in:name stars:>100"),
    ("llm", "slm", "\"small language model\" in:description stars:>300"),
    ("model", "imagem", "stable-diffusion in:name stars:>2000"),
    ("model", "imagem", "org:black-forest-labs"),
    ("model", "imagem", "diffusers in:name stars:>3000"),
    ("model", "visao", "yolo in:name stars:>4000"),
    ("model", "visao", "segment-anything in:name stars:>1000"),
    ("model", "audio", "whisper in:name stars:>2000"),
    ("model", "audio", "text to speech in:description stars:>2000"),
    ("model", "video", "animatediff in:name stars:>800"),
    ("model", "video", "cogvideo in:name stars:>800"),
    ("model", "embeddings", "sentence-transformers in:name,description stars:>1000"),
    ("model", "rl", "reinforcement learning in:name,description stars:>4000"),
    ("llm", "codigo", "codegeex in:name stars:>200"),
    ("llm", "codigo", "codestral in:name stars:>100"),
    ("llm", "codigo", "qwen3-coder in:name stars:>100"),
    ("model", "video", "wan2 in:name video stars:>100"),
    ("model", "video", "skyreels in:name stars:>100"),
    ("model", "embeddings", "\"embedding model\" in:description stars:>400"),
    ("llm", "texto", "topic:llm stars:>80 created:>{days_ago:45}"),
    ("model", "audio", "topic:text-to-speech stars:>50 created:>{days_ago:60}"),
    ("model", "imagem", "topic:diffusion-models stars:>80 created:>{days_ago:60}"),
]

# Modelos emblemáticos buscados diretamente (curadoria) — (grupo_hint, categoria_hint, full_name)
PINNED = [
    ("llm", "texto", "meta-llama/llama"),
    ("llm", "texto", "meta-llama/llama3"),
    ("llm", "texto", "meta-llama/llama-models"),
    ("llm", "texto", "mistralai/mistral-inference"),
    ("llm", "texto", "openai/gpt-2"),
    ("llm", "texto", "EleutherAI/gpt-neox"),
    ("llm", "texto", "allenai/OLMo"),
    ("llm", "texto", "vllm-project/vllm"),
    ("llm", "texto", "ollama/ollama"),
    ("llm", "texto", "ggml-org/llama.cpp"),
    ("llm", "codigo", "deepseek-ai/DeepSeek-Coder"),
    ("llm", "codigo", "deepseek-ai/DeepSeek-Coder-V2"),
    ("llm", "codigo", "bigcode-project/starcoder"),
    ("llm", "codigo", "bigcode-project/starcoder2"),
    ("llm", "codigo", "facebookresearch/codellama"),
    ("llm", "codigo", "QwenLM/Qwen2.5-Coder"),
    ("llm", "codigo", "QwenLM/Qwen3-Coder"),
    ("llm", "vlm", "haotian-liu/LLaVA"),
    ("llm", "vlm", "QwenLM/Qwen-VL"),
    ("llm", "vlm", "QwenLM/Qwen2-VL"),
    ("llm", "vlm", "QwenLM/Qwen2.5-VL"),
    ("llm", "slm", "OpenBMB/MiniCPM"),
    ("model", "imagem", "CompVis/stable-diffusion"),
    ("model", "imagem", "Stability-AI/generative-models"),
    ("model", "imagem", "black-forest-labs/flux"),
    ("model", "imagem", "huggingface/diffusers"),
    ("model", "imagem", "lllyasviel/ControlNet"),
    ("model", "visao", "openai/CLIP"),
    ("model", "visao", "facebookresearch/segment-anything"),
    ("model", "visao", "facebookresearch/sam2"),
    ("model", "visao", "ultralytics/ultralytics"),
    ("model", "visao", "WongKinYiu/yolov7"),
    ("model", "visao", "google-research/vision_transformer"),
    ("model", "visao", "rwightman/pytorch-image-models"),
    ("model", "visao", "facebookresearch/dinov2"),
    ("model", "visao", "IDEA-Research/GroundingDINO"),
    ("model", "visao", "facebookresearch/detr"),
    ("model", "visao", "facebookresearch/detectron2"),
    ("model", "audio", "openai/whisper"),
    ("model", "audio", "coqui-ai/TTS"),
    ("model", "audio", "suno-ai/bark"),
    ("model", "audio", "facebookresearch/audiocraft"),
    ("model", "audio", "myshell-ai/OpenVoice"),
    ("model", "audio", "SWivid/F5-TTS"),
    ("model", "audio", "RVC-Boss/GPT-SoVITS"),
    ("model", "video", "THUDM/CogVideo"),
    ("model", "video", "Tencent-Hunyuan/HunyuanVideo"),
    ("model", "video", "guoyww/AnimateDiff"),
    ("model", "video", "hpcaitech/Open-Sora"),
    ("model", "embeddings", "UKPLab/sentence-transformers"),
    ("model", "embeddings", "FlagOpen/FlagEmbedding"),
    ("model", "embeddings", "huggingface/text-embeddings-inference"),
    ("model", "embeddings", "embeddings-benchmark/mteb"),
    ("model", "rl", "DLR-RM/stable-baselines3"),
    ("model", "rl", "vwxyzjn/cleanrl"),
    ("model", "rl", "Farama-Foundation/Gymnasium"),
    ("model", "rl", "huggingface/trl"),
    ("model", "rl", "openai/baselines"),
    ("llm", "slm", "jzhang38/TinyLlama"),
    ("llm", "texto", "openai/gpt-oss"),
    ("llm", "texto", "deepseek-ai/DeepSeek-Math"),
    ("model", "video", "Wan-Video/Wan2.1"),
    ("model", "video", "SkyworkAI/SkyReels-V1"),
]

# Nomes que não representam modelos/ferramentas de IA (listas, cursos etc.)
NOISE_NAME_EXACT = {
    "code-server", "kronos", "ai-guide", "cookbook", "gpt4-unlimited-phin",
    "examples", "reinforcement-learning",
}
NOISE_PREFIX = ("awesome",)
NOISE_SUBSTR = (
    "courses", "course", "tutorial", "book", "from-scratch", "beginners",
    "cookbook", "curriculum", "cheatsheet", "roadmap", "interview", "prompts_leaks",
    "phish", "philosophies",
)


def is_noise(item):
    name = (item.get("name") or item.get("full_name", "").split("/")[-1]).lower()
    if name in NOISE_NAME_EXACT:
        return True
    if name.startswith(NOISE_PREFIX):
        return True
    return any(s in name for s in NOISE_SUBSTR)


def classify(item, hint_group, hint_cat):
    """Classifica deterministicamente por conteúdo; usa o hint da fonte como fallback."""
    name = (item.get("name") or item.get("full_name", "").split("/")[-1]).lower()
    desc = (item.get("description") or "").lower()
    topics = " ".join(t.lower() for t in (item.get("topics") or []))
    text = f"{name} {desc} {topics}"

    def has(*words):
        return any(w in text for w in words)

    # LLM código
    if has("codellama", "starcoder", "deepseek-coder", "qwen2.5-coder", "qwen3-coder",
           "code llm", "code-llm", "coding llm"):
        return "llm", "codigo"
    # VLM / multimodal com linguagem
    if (hint_group == "llm" or has("llm", "language model", "llava", "qwen", "internvl", "minicpm-v")) and \
       has("-vl", "vlm", "vision-language", "vision language", "multimodal", "llava", "visual language"):
        return "llm", "vlm"
    # SLM (pequenos)
    if (hint_group == "llm" or has("small language model", "slm")) and \
       (has("small language model", "slm", "tinyllama", "smollm", "minicpm", "phi-3", "phi-4", "phi3", "phi4")
            or name.startswith("phi")):
        return "llm", "slm"

    # Modalidades não-LLM (priorizadas para fontes do grupo model ou sinais fortes de não-LLM)
    if hint_group == "model" or has("whisper", "yolo", "stable diffusion", "diffusion", "text-to-speech"):
        if has("text-to-speech", "tts", "speech recognition", "asr", "voice clon",
               "speech synthesis") or name.startswith("tts") or has("whisper"):
            if not has("video generation"):
                return "model", "audio"
        if has("text-to-video", "text to video", "video generation", "video diffusion", "animatediff",
               "cogvideo", "hunyuanvideo", "opensora"):
            return "model", "video"
        if has("stable diffusion", "diffusion model", "text-to-image", "text to image", "flux.1",
               "image generation", "controlnet", "sdxl") or name in ("flux", "sdxl"):
            return "model", "imagem"
        if has("sentence-transformers", "sentence transformers", "text embedding", "text embeddings",
               "embedding model", "embeddings model"):
            return "model", "embeddings"
        if has("reinforcement learning", "rlhf", "ppo algorithm", "deep rl") or name in ("cleanrl", "gymnasium"):
            return "model", "rl"
        if has("object detection", "computer vision", "image classification", "semantic segmentation",
               "image segmentation", "vision transformer", "instance segmentation"):
            return "model", "visao"

    # fallback: o hint da fonte de origem (fontes org:/família são precisas)
    if hint_cat in CATEGORIES:
        return CATEGORIES[hint_cat]["group"], hint_cat
    return hint_group, hint_cat


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_state():
    if os.path.isfile(STATE_PATH):
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"version": 1, "updated_at": None, "cursor": 0, "items": {}}


def save_state(state):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(tmp, STATE_PATH)


def merge_item(items, it, group, category, ts):
    fn = it["full_name"]
    row = items.get(fn)
    if row is None:
        items[fn] = {
            "full_name": fn,
            "name": it.get("name") or fn.split("/")[-1],
            "owner": it.get("owner") or fn.split("/")[0],
            "description": (it.get("description") or "")[:400],
            "html_url": it.get("html_url"),
            "homepage": it.get("homepage") or "",
            "owner_avatar": it.get("owner_avatar"),
            "language": it.get("language"),
            "license": it.get("license"),
            "topics": (it.get("topics") or [])[:12],
            "stars": it.get("stars") or 0,
            "forks": it.get("forks") or 0,
            "open_issues": it.get("open_issues") or 0,
            "archived": bool(it.get("archived", False)),
            "created_at": it.get("created_at"),
            "pushed_at": it.get("pushed_at"),
            "first_seen": ts,
            "group": group,
            "category": category,
            "history": [[ts, it.get("stars") or 0]],
        }
        return "new"
    for k in ("description", "html_url", "homepage", "owner_avatar", "language", "license",
              "topics", "stars", "forks", "open_issues", "pushed_at"):
        v = it.get(k)
        if v is not None and v != "":
            row[k] = v[:400] if k == "description" and isinstance(v, str) else v
    row["archived"] = bool(it.get("archived", False))
    g, c = classify(it, group, category)
    row["group"], row["category"] = g, c
    hist = row.setdefault("history", [])
    if not hist or hist[-1][1] != row["stars"]:
        hist.append([ts, row["stars"]])
        row["history"] = hist[-24:]
    return "updated"


def refresh_apks(items, client, limit=None, recheck_days=None):
    """Fill apk_* and release_* on AI items from their repos' recent releases.

    Priority:
      1. Never-checked items (most-starred first)
      2. Items pushed since last check (pushed_at > apk_checked_at)
      3. Stalest checks older than `recheck_days` (default 2 days)
    Stops quietly on rate limit. merge_item never touches apk_* or release_*
    fields, so a catalogue refresh cannot erase them.
    """
    limit = APK_REFRESH if limit is None else limit
    if limit <= 0:
        return 0
    days = APK_RECHECK_DAYS if recheck_days is None else recheck_days
    cutoff = datetime.now(timezone.utc).timestamp() - int(days) * 86400

    def is_fresh_push(row):
        ts = row.get("apk_checked_at") or ""
        pushed = row.get("pushed_at") or ""
        return bool(ts and pushed and pushed > ts)

    def stale(row):
        ts = row.get("apk_checked_at")
        if not ts:
            return True
        if is_fresh_push(row):
            return True
        try:
            return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc).timestamp() < cutoff
        except Exception:
            return True

    def priority(row):
        if not row.get("apk_checked_at"):
            tier = 0
        elif is_fresh_push(row):
            tier = 1
        else:
            tier = 2
        return (tier, row.get("apk_checked_at") or "", -(row.get("stars") or 0))

    queue = sorted((r for r in items.values() if stale(r)), key=priority)[:limit]
    done = 0
    for row in queue:
        try:
            if hasattr(client, "release_info_for_repo"):
                info = client.release_info_for_repo(row["full_name"]) or {}
            else:
                info = client.apk_for_repo(row["full_name"]) or {}
        except RateLimited:
            break
        except Exception:
            continue
        for k in ("apk_url", "apk_name", "apk_size", "apk_version",
                  "release_tag", "release_name", "release_body",
                  "release_date", "release_url", "release_prerelease",
                  "release_assets"):
            row[k] = info.get(k)
        from github_api import extract_android_store_links
        row["android_stores"] = extract_android_store_links(
            row.get("homepage"), row.get("description"), info.get("release_body")
        )
        row["apk_checked_at"] = now_iso()
        done += 1
    return done


def main():
    state = load_state()
    items = state.setdefault("items", {})
    client = GitHub()
    ts = now_iso()

    # 1) pinados: sem custo de cota de busca
    pinned_ok = 0
    if DO_PINNED:
        for g, c, fn in PINNED:
            try:
                it = client.repo(fn)
                if it and not is_noise(it):
                    merge_item(items, it, g, c, ts)
                    pinned_ok += 1
                time.sleep(0.12)
            except Exception as e:
                print(f"  pin {fn} falhou: {e}")

    # 2) buscas com orçamento, round-robin e alternância stars/updated
    cursor = int(state.get("cursor", 0)) % len(SOURCES)
    round_num = int(state.get("round", 0))
    sort_mode = "updated" if (round_num % 2 == 1) else "stars"
    budget = min(BUDGET, len(SOURCES))
    used = 0
    for i in range(budget):
        idx = (cursor + i) % len(SOURCES)
        group, category, raw_q = SOURCES[idx]
        q = expand_query(raw_q)
        res = None
        for attempt in range(2):
            try:
                res = client.search(q, sort=sort_mode, per_page=PER_PAGE)
                break
            except RateLimited as e:
                wait = max(5, min(60, e.reset - time.time()))
                print(f"  rate limit em {q}; aguardando {wait:.0f}s")
                time.sleep(wait)
            except Exception as e:
                print(f"  erro em {q}: {e}")
                time.sleep(2)
        if res is None:
            continue
        added = 0
        for it in res.get("items", []):
            if is_noise(it) or (it.get("stars") or 0) < 50:
                continue
            merge_item(items, it, group, category, ts)
            added += 1
        used += 1
        print(f"[{idx:02d}] {group}/{category} ({sort_mode}): {added} itens | {q}")
        time.sleep(2.2)

    apk_done = refresh_apks(items, client)
    print(f"APK: {apk_done} repos verificados nesta execução")

    next_cursor = cursor + max(used, 1)
    if next_cursor >= len(SOURCES):
        state["round"] = round_num + 1
    state["cursor"] = next_cursor % len(SOURCES)
    state["updated_at"] = ts
    save_state(state)

    llm_n = sum(1 for r in items.values() if r["group"] == "llm")
    model_n = len(items) - llm_n
    by_cat = {}
    for r in items.values():
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
    print(f"OK pinned={pinned_ok} | total={len(items)} (LLMs={llm_n}, modelos={model_n}) | por categoria={by_cat}")


if __name__ == "__main__":
    main()
