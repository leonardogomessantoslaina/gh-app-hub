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

# Metadados das categorias (ordem = ordem de exibição direta na página /ia/)
CATEGORIES = {
    "texto":       {"group": "llm",   "label": "💬 Texto & Chat",          "desc": "LLMs de propósito geral, chat e raciocínio (IA Estreita / ANI)"},
    "codigo":      {"group": "llm",   "label": "💻 Desenvolvimento",       "desc": "LLMs e ferramentas focadas em programação e geração de código"},
    "apps":        {"group": "agent", "label": "🛠️ Criar Apps",            "desc": "IAs que criam aplicativos e sites completos em linguagem natural (vibe coding)"},
    "agentes":     {"group": "agent", "label": "🤖 IA Agêntica",           "desc": "Agentes autônomos de IA (CrewAI, AutoGen, LangGraph, OpenHands, browser-use)"},
    "local":       {"group": "agent", "label": "🖥️ Rodar Local",           "desc": "Apps e motores para executar LLMs, imagem e áudio no seu próprio PC"},
    "imagem":      {"group": "model", "label": "🖼️ Imagem",                "desc": "Geração e edição de imagens e modelos de difusão"},
    "video":       {"group": "model", "label": "🎬 Vídeo",                 "desc": "Modelos de geração, animação e entendimento de vídeo"},
    "audio":       {"group": "model", "label": "🎵 Áudio & Música",        "desc": "Transcrição (ASR), síntese de voz (TTS) e geração musical"},
    "vlm":         {"group": "llm",   "label": "🧠 Multimodal (VLM)",      "desc": "Modelos que unem visão, documentos e linguagem"},
    "visao":       {"group": "model", "label": "👁️ Visão Computacional",   "desc": "Detecção, segmentação, OCR, classificação e CLIP"},
    "nlp":         {"group": "llm",   "label": "📝 PLN / NLP",             "desc": "Processamento de Linguagem Natural: tradução, entidades, análise de texto (spaCy, Transformers, NLTK)"},
    "preditiva":   {"group": "model", "label": "📊 IA Preditiva",          "desc": "IA Analítica, previsão de séries temporais e dados tabulares (XGBoost, LightGBM, Prophet, TimesFM, Chronos)"},
    "robotica":    {"group": "model", "label": "🦾 Robótica & Embodied",   "desc": "IA Incorporada (Embodied AI), controle robótico e simulação física (LeRobot, OpenVLA, OpenPI, Genesis)"},
    "simbolica":   {"group": "model", "label": "🧩 Simbólica & Neuro-simb.", "desc": "IA baseada em regras, prova de teoremas e raciocínio neuro-simbólico (Z3, Lean 4, Prolog, AlphaGeometry, DSPy)"},
    "edge":        {"group": "agent", "label": "📡 Edge AI (Borda)",       "desc": "IA rodando direto em celulares, IoT e dispositivos de borda (MediaPipe, ExecuTorch, MLC-LLM, NCNN, ONNX)"},
    "slm":         {"group": "llm",   "label": "⚡ Pequenos (SLM)",        "desc": "Modelos de linguagem leves para celular e PCs modestos"},
    "portugues":   {"group": "llm",   "label": "🇧🇷 Português",             "desc": "LLMs treinados ou adaptados para português (Sabiá, Tucano, GAIA)"},
    "embeddings":  {"group": "model", "label": "🧲 Embeddings & RAG",      "desc": "Embeddings, busca vetorial e recuperação de conhecimento"},
    "ciencia":     {"group": "model", "label": "🧬 Ciência & 3D",          "desc": "Modelos de medicina, biologia, pesquisa científica e geração 3D"},
    "rl":          {"group": "model", "label": "🎮 Aprendizado (RL)",      "desc": "Algoritmos e ambientes de aprendizado por reforço"},
    "sem-censura": {"group": "llm",   "label": "🔓 Sem Censura",           "desc": "Modelos open-weight sem recusas (uncensored / abliterated / Dolphin) para pesquisa e uso local"},
    "agi":         {"group": "agent", "label": "🌌 Pesquisa AGI & ASI",    "desc": "Nota: todas as IAs atuais são IA Estreita (ANI); AGI e ASI ainda não existem prontas — aqui estão os benchmarks e pesquisas abertas rumo à AGI (ARC-AGI, AI Scientist, AutoGPT)"},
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
    ("llm", "codigo", "codegeex in:name stars:>200"),
    ("llm", "codigo", "codestral in:name stars:>100"),
    ("llm", "codigo", "qwen3-coder in:name stars:>100"),
    ("llm", "codigo", "topic:code-generation stars:>200"),
    ("agent", "apps", "topic:vibe-coding stars:>100"),
    ("agent", "apps", "\"app builder\" ai in:description stars:>200"),
    ("agent", "apps", "\"natural language\" app generator ai in:description stars:>150"),
    ("agent", "agentes", "topic:ai-agent stars:>1500"),
    ("agent", "agentes", "topic:coding-agent stars:>300"),
    ("agent", "agentes", "topic:ai-agents stars:>120 created:>{days_ago:60}"),
    ("agent", "local", "topic:local-llm stars:>300"),
    ("agent", "edge", "topic:edge-ai stars:>300"),
    ("agent", "agi", "topic:agi stars:>500"),
    ("llm", "nlp", "topic:nlp stars:>3000"),
    ("llm", "sem-censura", "uncensored llm in:name,description stars:>100"),
    ("llm", "vlm", "llava in:name stars:>800"),
    ("llm", "vlm", "topic:vision-language-model stars:>500"),
    ("llm", "slm", "tinyllama in:name stars:>100"),
    ("llm", "slm", "smollm in:name stars:>100"),
    ("llm", "slm", "minicpm in:name stars:>100"),
    ("llm", "slm", "phi3 in:name stars:>100"),
    ("llm", "slm", "\"small language model\" in:description stars:>300"),
    ("llm", "portugues", "portuguese llm in:name,description stars:>30"),
    ("model", "preditiva", "topic:time-series-forecasting stars:>800"),
    ("model", "robotica", "topic:embodied-ai stars:>200"),
    ("model", "simbolica", "topic:neuro-symbolic stars:>100"),
    ("model", "imagem", "stable-diffusion in:name stars:>2000"),
    ("model", "imagem", "org:black-forest-labs"),
    ("model", "imagem", "diffusers in:name stars:>3000"),
    ("model", "imagem", "topic:diffusion-models stars:>80 created:>{days_ago:60}"),
    ("model", "visao", "yolo in:name stars:>4000"),
    ("model", "visao", "segment-anything in:name stars:>1000"),
    ("model", "audio", "whisper in:name stars:>2000"),
    ("model", "audio", "text to speech in:description stars:>2000"),
    ("model", "audio", "topic:text-to-speech stars:>50 created:>{days_ago:60}"),
    ("model", "audio", "topic:music-generation stars:>150"),
    ("model", "video", "animatediff in:name stars:>800"),
    ("model", "video", "cogvideo in:name stars:>800"),
    ("model", "video", "ltx-video in:name,description stars:>100"),
    ("model", "video", "wan2 in:name video stars:>100"),
    ("model", "video", "skyreels in:name stars:>100"),
    ("model", "video", "topic:video-generation stars:>150"),
    ("model", "embeddings", "sentence-transformers in:name,description stars:>1000"),
    ("model", "embeddings", "\"embedding model\" in:description stars:>400"),
    ("model", "ciencia", "topic:text-to-3d stars:>200"),
    ("model", "ciencia", "medical llm in:name,description stars:>200"),
    ("model", "rl", "reinforcement learning in:name,description stars:>4000"),
    ("llm", "texto", "topic:llm stars:>80 created:>{days_ago:45}"),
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
    ("llm", "vlm", "allenai/molmo"),
    ("llm", "slm", "OpenBMB/MiniCPM"),
    ("llm", "portugues", "maritaca-ai/maritalk-api"),
    # PLN / NLP
    ("llm", "nlp", "huggingface/transformers"),
    ("llm", "nlp", "explosion/spaCy"),
    ("llm", "nlp", "nltk/nltk"),
    ("llm", "nlp", "flairNLP/flair"),
    ("llm", "nlp", "stanfordnlp/stanza"),
    ("llm", "nlp", "argosopentech/argos-translate"),
    # Sem Censura (abliteration / uncensored)
    ("llm", "sem-censura", "Sumandora/remove-refusals-with-transformers"),
    ("llm", "sem-censura", "FailSpy/abliterator"),
    # IA Preditiva / Analítica
    ("model", "preditiva", "scikit-learn/scikit-learn"),
    ("model", "preditiva", "google-research/timesfm"),
    ("model", "preditiva", "dmlc/xgboost"),
    ("model", "preditiva", "meta/prophet"),
    ("model", "preditiva", "lightgbm-org/LightGBM"),
    ("model", "preditiva", "catboost/catboost"),
    ("model", "preditiva", "amazon-science/chronos-forecasting"),
    # Robótica & Embodied AI
    ("model", "robotica", "Genesis-Embodied-AI/genesis-world"),
    ("model", "robotica", "huggingface/lerobot"),
    ("model", "robotica", "Physical-Intelligence/openpi"),
    ("model", "robotica", "isaac-sim/IsaacLab"),
    ("model", "robotica", "openvla/openvla"),
    # Simbólica & Neuro-simbólica
    ("model", "simbolica", "stanfordnlp/dspy"),
    ("model", "simbolica", "Z3Prover/z3"),
    ("model", "simbolica", "leanprover/lean4"),
    ("model", "simbolica", "google-deepmind/alphageometry"),
    ("model", "simbolica", "SWI-Prolog/swipl-devel"),
    # Imagem, Visão, Áudio, Vídeo, Embeddings, Ciência, RL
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
    ("model", "audio", "resemble-ai/chatterbox"),
    ("model", "audio", "fishaudio/fish-speech"),
    ("model", "audio", "ACE-Music/ACE-Step"),
    ("model", "audio", "multimodal-art-projection/YuE"),
    ("model", "video", "THUDM/CogVideo"),
    ("model", "video", "Tencent-Hunyuan/HunyuanVideo"),
    ("model", "video", "guoyww/AnimateDiff"),
    ("model", "video", "hpcaitech/Open-Sora"),
    ("model", "video", "Lightricks/LTX-Video"),
    ("model", "embeddings", "UKPLab/sentence-transformers"),
    ("model", "embeddings", "FlagOpen/FlagEmbedding"),
    ("model", "embeddings", "huggingface/text-embeddings-inference"),
    ("model", "embeddings", "embeddings-benchmark/mteb"),
    ("model", "ciencia", "google-deepmind/alphafold"),
    ("model", "ciencia", "google-deepmind/alphafold3"),
    ("model", "ciencia", "Biohub/esm-archive"),
    ("model", "ciencia", "Tencent-Hunyuan/Hunyuan3D-2"),
    ("model", "ciencia", "VAST-AI-Research/TripoSR"),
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
    # Criação de aplicações em linguagem natural (vibe coding / app builders open source)
    ("agent", "apps", "stackblitz-labs/bolt.diy"),
    ("agent", "apps", "dyad-sh/dyad"),
    ("agent", "apps", "firecrawl/open-lovable"),
    ("agent", "apps", "AntonOsika/gpt-engineer"),
    ("agent", "apps", "Pythagora-io/gpt-pilot"),
    ("agent", "apps", "abi/screenshot-to-code"),
    ("agent", "apps", "e2b-dev/fragments"),
    # IA Agêntica (Agentes de IA)
    ("agent", "agentes", "Aider-AI/aider"),
    ("agent", "agentes", "OpenHands/OpenHands"),
    ("agent", "agentes", "browser-use/browser-use"),
    ("agent", "agentes", "PrimeIntellect-ai/prime"),
    ("agent", "agentes", "cline/cline"),
    ("agent", "agentes", "aaif-goose/goose"),
    ("agent", "agentes", "anomalyco/opencode"),
    ("agent", "agentes", "crewAIInc/crewAI"),
    ("agent", "agentes", "microsoft/autogen"),
    ("agent", "agentes", "langchain-ai/langgraph"),
    # Edge AI (IA de Borda)
    ("agent", "edge", "google-ai-edge/mediapipe"),
    ("agent", "edge", "Tencent/ncnn"),
    ("agent", "edge", "mlc-ai/mlc-llm"),
    ("agent", "edge", "pytorch/executorch"),
    ("agent", "edge", "microsoft/onnxruntime"),
    # Pesquisa AGI & ASI (benchmarks e agentes de fronteira)
    ("agent", "agi", "Significant-Gravitas/AutoGPT"),
    ("agent", "agi", "SakanaAI/AI-Scientist"),
    ("agent", "agi", "fchollet/ARC-AGI"),
    # Apps e motores para rodar IA localmente
    ("agent", "local", "ollama/ollama"),
    ("agent", "local", "ggml-org/llama.cpp"),
    ("agent", "local", "vllm-project/vllm"),
    ("agent", "local", "Comfy-Org/ComfyUI"),
    ("agent", "local", "janhq/jan"),
    ("agent", "local", "open-webui/open-webui"),
]

# Modelos curados do Hugging Face (inclui lançamentos exclusivos do HF) — (group, category, hf_id, desc_fallback)
HF_PINNED = [
    ("llm", "texto", "Amazon-FMR/Ergo", "Modelo open weight da Amazon (Frontier Model Research) publicado no Hugging Face."),
    ("llm", "texto", "MiniMaxAI/MiniMax-H3", "Modelo de linguagem MiniMax H3 (open weight com restrições regionais/comerciais)."),
    ("llm", "texto", "deepseek-ai/DeepSeek-V3.2", "DeepSeek V3.2 — LLM open source de alta capacidade para raciocínio e chat."),
    ("llm", "texto", "Qwen/Qwen3-14B", "Qwen3 14B — LLM multilíngue com modo de raciocínio e licença Apache 2.0."),
    ("llm", "vlm", "allenai/Molmo2-8B", "Molmo 2 (AllenAI) — modelo multimodal visão-linguagem totalmente aberto."),
    ("llm", "portugues", "TucanoBR/Tucano-2b4-Instruct", "Tucano 2.4B Instruct — LLM open source treinado nativamente em português."),
    ("llm", "portugues", "Polygl0t/Tucano2-qwen-3.7B-Instruct", "Tucano 2 (3.7B) — modelo de linguagem aberto focado em português brasileiro."),
    ("llm", "portugues", "CEIA-UFG/Gemma-3-Gaia-PT-BR-4b-it", "GAIA (CEIA-UFG) — modelo Gemma 3 adaptado para português brasileiro."),
    ("llm", "portugues", "maritaca-ai/S5-nano", "Maritaca AI S5-nano — modelo compacto otimizado para português."),
    ("llm", "sem-censura", "dphn/dolphin-2.9.1-yi-1.5-34b", "Dolphin 2.9.1 (Eric Hartford) — LLM open-weight sem censura para pesquisa e uso local."),
    ("llm", "sem-censura", "huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF", "Qwen3.8 27B Abliterated — versão sem recusas artificiais para uso local privado."),
    ("llm", "sem-censura", "SC117/Qwen4-35B-A3B-abliterated-UD-GGUF", "Qwen4 35B Abliterated — modelo sem censura de alta capacidade para execução local."),
    ("model", "preditiva", "google/timesfm-3.0-pytorch", "TimesFM 3.0 (Google Research) — modelo fundacional de previsão de séries temporais."),
    ("model", "preditiva", "google/timesfm-2.5-200m-pytorch", "TimesFM 2.5 (200M) — IA preditiva do Google para séries temporais e análise quantitativa."),
    ("model", "preditiva", "amazon/chronos-t5-base", "Chronos (Amazon Science) — modelo pré-treinado de previsão de séries temporais."),
    ("model", "robotica", "openvla/openvla-7b", "OpenVLA 7B — modelo Vision-Language-Action open source para robótica e IA incorporada."),
    ("model", "video", "Lightricks/LTX-2.5", "LTX-2.5 (Lightricks) — geração de vídeo de alta velocidade em open weight."),
    ("model", "audio", "mistralai/Voxtral-Mini-4B-Realtime-2602", "Voxtral Mini 4B Realtime (Mistral AI) — modelo de voz e áudio em tempo real."),
    ("model", "audio", "ResembleAI/chatterbox", "Chatterbox (Resemble AI) — síntese de voz (TTS) open source de alta naturalidade."),
    ("model", "audio", "ACE-Music/Ace-Step1.5", "ACE-Step 1.5 — modelo aberto de geração musical completa."),
    ("model", "audio", "hexgrad/Kokoro-82M", "Kokoro-82M — modelo TTS ultraleve de 82M parâmetros com licença Apache 2.0."),
    ("model", "imagem", "black-forest-labs/FLUX.1-dev", "FLUX.1-dev (Black Forest Labs) — geração de imagens fotorrealistas (uso não comercial)."),
    ("agent", "agentes", "PrimeIntellect/INTELLECT-4", "INTELLECT-4 (Prime Intellect) — modelo aberto de raciocínio e agentes."),
]

# Buscas rotativas no Hugging Face (descoberta contínua mundo afora por modalidade)
HF_DISCOVERY = [
    ("llm", "texto", "pipeline_tag=text-generation&sort=downloads&direction=-1&limit=15"),
    ("llm", "codigo", "pipeline_tag=text-generation&search=coder&sort=downloads&direction=-1&limit=12"),
    ("llm", "vlm", "pipeline_tag=image-text-to-text&sort=downloads&direction=-1&limit=15"),
    ("llm", "portugues", "search=portuguese&pipeline_tag=text-generation&sort=downloads&direction=-1&limit=12"),
    ("llm", "nlp", "pipeline_tag=token-classification&sort=downloads&direction=-1&limit=12"),
    ("llm", "sem-censura", "search=uncensored&pipeline_tag=text-generation&sort=downloads&direction=-1&limit=12"),
    ("model", "preditiva", "pipeline_tag=time-series-forecasting&sort=downloads&direction=-1&limit=12"),
    ("model", "robotica", "pipeline_tag=robotics&sort=downloads&direction=-1&limit=12"),
    ("model", "imagem", "pipeline_tag=text-to-image&sort=downloads&direction=-1&limit=15"),
    ("model", "video", "pipeline_tag=text-to-video&sort=downloads&direction=-1&limit=15"),
    ("model", "audio", "pipeline_tag=text-to-speech&sort=downloads&direction=-1&limit=15"),
    ("model", "audio", "pipeline_tag=automatic-speech-recognition&sort=downloads&direction=-1&limit=15"),
    ("model", "visao", "pipeline_tag=object-detection&sort=downloads&direction=-1&limit=12"),
    ("model", "embeddings", "pipeline_tag=feature-extraction&sort=downloads&direction=-1&limit=15"),
    ("model", "ciencia", "search=medical&pipeline_tag=text-generation&sort=downloads&direction=-1&limit=12"),
    ("model", "rl", "pipeline_tag=reinforcement-learning&sort=downloads&direction=-1&limit=12"),
]

# Classificação de licença (semáforo): "free" (🟢), "cond" (🟡), "nc" (🔴), "unknown" ("")
_FREE_LICENSES = {
    "mit", "apache-2.0", "apache", "bsd-2-clause", "bsd-3-clause", "bsd",
    "isc", "unlicense", "cc0-1.0", "mpl-2.0", "gpl-2.0", "gpl-3.0",
    "lgpl-2.1", "lgpl-3.0", "agpl-3.0", "cc-by-4.0", "zlib", "epl-2.0", "0bsd",
}
_NC_HINTS = (
    "cc-by-nc", "non-commercial", "noncommercial", "nc-4.0", "flux-1-dev",
    "flux.1-dev", "research-only", "academic",
)
_COND_HINTS = (
    "llama", "gemma", "rail", "openrail", "qwen-research", "flux", "minimax",
    "deepfloyd", "stability", "other", "noassertion", "custom", "bsl",
    "elastic", "source-available", "fal", "modified-mit",
)
_COND_REPOS = (
    "black-forest-labs/flux", "minimax-h3", "minimaxai/", "meta-llama/",
    "gemma", "fish-speech", "open-webui/open-webui", "janhq/jan",
)
_NC_REPOS = (
    "black-forest-labs/flux.1-dev",
)


def classify_license(lic, full_name="", desc=""):
    """Classifica licença em ('free'|'cond'|'nc'|'unknown', label PT-BR)."""
    raw = (lic or "").strip().lower()
    fn = (full_name or "").strip().lower()
    if fn.startswith("hf:"):
        fn = fn[3:]
    if fn.startswith("hf/"):
        fn = fn[3:]

    if any(r in fn for r in _NC_REPOS):
        return "nc", "🔴 Não comercial"
    if raw:
        if any(h in raw for h in _NC_HINTS):
            return "nc", "🔴 Não comercial"
        if raw in _FREE_LICENSES:
            if any(r in fn for r in _COND_REPOS):
                return "cond", "🟡 Com condições"
            return "free", "🟢 Livre"
        if any(h in raw for h in _COND_HINTS):
            return "cond", "🟡 Com condições"
        if "gpl" in raw or "apache" in raw or "mit" in raw or "bsd" in raw:
            return "free", "🟢 Livre"
        return "cond", "🟡 Com condições"
    if any(r in fn for r in _COND_REPOS):
        return "cond", "🟡 Com condições"
    return "unknown", ""


_API_ONLY_REPOS = {
    "maritaca-ai/maritalk-api",
}


def is_infinite_ai(item):
    """Retorna True se a IA roda localmente / open-weight sem cota ou gateway sem limite rígido."""
    fn = (item.get("full_name") or "").lower()
    if fn in _API_ONLY_REPOS:
        return False
    cat = (item.get("category") or "").lower()
    src = (item.get("source") or "").lower()
    desc = (item.get("description") or "").lower()
    # Modelos publicados no Hugging Face (pesos locais) e ferramentas locais/edge/SLM/sem-censura
    if src == "huggingface" or fn.startswith("hf/"):
        return True
    if cat in ("local", "edge", "slm", "sem-censura", "portugues", "embeddings", "preditiva", "nlp", "simbolica"):
        return True
    if any(w in desc for w in ("offline", "locally", "local llm", "self-hosted", "open weight", "open-weight", "gguf", "ollama")):
        return True
    lic_tier, _ = classify_license(item.get("license"), fn, desc)
    if lic_tier == "free" and cat in ("texto", "codigo", "vlm", "imagem", "video", "audio", "visao", "ciencia", "robotica", "rl"):
        return True
    return False


def classify_ease(item, pl=None):
    """Classifica facilidade de uso em (1='🟢 Fácil', 2='🟡 Médio', 3='🔴 Técnico')."""
    if item.get("apk_url"):
        return 1, "🟢 Fácil"
    if pl and any(pl.get(k) for k in ("windows", "linux", "macos")):
        return 1, "🟢 Fácil"
    hp = (item.get("homepage") or "").strip().lower()
    if hp.startswith("http") and "github.com/" not in hp and "huggingface.co/" not in hp:
        return 1, "🟢 Fácil"
    cat = (item.get("category") or "").lower()
    src = (item.get("source") or "").lower()
    if cat in ("local", "apps", "agentes") or src == "huggingface":
        return 2, "🟡 Médio"
    return 3, "🔴 Técnico"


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


_APPS_AI_EXACT = {
    "stackblitz-labs/bolt.diy", "dyad-sh/dyad", "firecrawl/open-lovable",
    "mendableai/open-lovable", "antonosika/gpt-engineer", "pythagora-io/gpt-pilot",
    "abi/screenshot-to-code", "e2b-dev/fragments",
}
_LOCAL_AI_EXACT = {
    "ollama/ollama", "ggml-org/llama.cpp", "vllm-project/vllm",
    "comfy-org/comfyui", "comfyanonymous/comfyui", "janhq/jan",
    "open-webui/open-webui",
}
_AGENT_EXACT = {
    "aider-ai/aider", "openhands/openhands", "all-hands-ai/openhands",
    "browser-use/browser-use", "primeintellect-ai/prime", "cline/cline",
    "aaif-goose/goose", "block/goose", "anomalyco/opencode",
    "opencode-ai/opencode", "primeintellect/intellect-4",
    "crewaiinc/crewai", "microsoft/autogen", "langchain-ai/langgraph",
}
_PT_EXACT = {
    "maritaca-ai/maritalk-api", "maritaca-ai/s5-nano",
    "tucanobr/tucano-2b4-instruct", "polygl0t/tucano2-qwen-3.7b-instruct",
    "ceia-ufg/gemma-3-gaia-pt-br-4b-it",
}
_SCIENCE_EXACT = {
    "google-deepmind/alphafold", "google-deepmind/alphafold3",
    "biohub/esm-archive", "tencent-hunyuan/hunyuan3d-2", "vast-ai-research/triposr",
}
_PRED_EXACT = {
    "scikit-learn/scikit-learn", "google-research/timesfm", "dmlc/xgboost",
    "meta/prophet", "lightgbm-org/lightgbm", "catboost/catboost",
    "amazon-science/chronos-forecasting", "google/timesfm-3.0-pytorch",
    "google/timesfm-2.5-200m-pytorch", "amazon/chronos-t5-base",
}
_NLP_EXACT = {
    "huggingface/transformers", "explosion/spacy", "nltk/nltk",
    "flairnlp/flair", "stanfordnlp/stanza", "argosopentech/argos-translate",
}
_ROBOTICS_EXACT = {
    "genesis-embodied-ai/genesis-world", "huggingface/lerobot",
    "physical-intelligence/openpi", "isaac-sim/isaaclab",
    "openvla/openvla", "openvla/openvla-7b",
}
_SYMBOLIC_EXACT = {
    "stanfordnlp/dspy", "z3prover/z3", "leanprover/lean4",
    "google-deepmind/alphageometry", "swi-prolog/swipl-devel",
}
_EDGE_EXACT = {
    "google-ai-edge/mediapipe", "tencent/ncnn", "mlc-ai/mlc-llm",
    "pytorch/executorch", "microsoft/onnxruntime",
}
_AGI_EXACT = {
    "significant-gravitas/autogpt", "sakanaai/ai-scientist", "fchollet/arc-agi",
}
_UNCENSORED_EXACT = {
    "sumandora/remove-refusals-with-transformers", "failspy/abliterator",
    "dphn/dolphin-2.9.1-yi-1.5-34b",
    "huihui-ai/huihui-qwen3.8-27b-abliterated-gguf",
    "sc117/qwen4-35b-a3b-abliterated-ud-gguf",
    "51bodila/all-uncensored-ai", "techjarves/usb-uncensored-llm",
}


def classify(item, hint_group, hint_cat):
    """Classifica deterministicamente por conteúdo; usa o hint da fonte como fallback."""
    fn_raw = (item.get("full_name") or "").lower()
    fn = fn_raw[3:] if fn_raw.startswith(("hf:", "hf/")) else fn_raw
    if fn in _APPS_AI_EXACT:
        return "agent", "apps"
    if fn in _LOCAL_AI_EXACT:
        return "agent", "local"
    if fn in _AGENT_EXACT:
        return "agent", "agentes"
    if fn in _EDGE_EXACT:
        return "agent", "edge"
    if fn in _AGI_EXACT:
        return "agent", "agi"
    if fn in _UNCENSORED_EXACT:
        return "llm", "sem-censura"
    if fn in _PT_EXACT:
        return "llm", "portugues"
    if fn in _NLP_EXACT:
        return "llm", "nlp"
    if fn in _PRED_EXACT:
        return "model", "preditiva"
    if fn in _ROBOTICS_EXACT:
        return "model", "robotica"
    if fn in _SYMBOLIC_EXACT:
        return "model", "simbolica"
    if fn in _SCIENCE_EXACT:
        return "model", "ciencia"

    name = (item.get("name") or fn.split("/")[-1]).lower()
    desc = (item.get("description") or "").lower()
    topics = " ".join(t.lower() for t in (item.get("topics") or []))
    text = f"{name} {desc} {topics}"

    def has(*words):
        return any(w in text for w in words)

    # Sem censura / abliterated / uncensored
    if hint_cat == "sem-censura" or has("uncensored", "abliterated", "abliterator", "dolphin-2", "dolphin3"):
        return "llm", "sem-censura"

    # Pesquisa AGI / ASI
    if hint_cat == "agi" or has("arc-agi", "autogpt", "ai-scientist"):
        return "agent", "agi"

    # Edge AI (IA de Borda)
    if hint_cat == "edge" or has("edge-ai", "edge ai", "executorch", "onnxruntime", "mediapipe", "ncnn", "mlc-llm"):
        return "agent", "edge"

    # Robótica & Embodied AI
    if hint_cat == "robotica" or has("embodied-ai", "embodied ai", "lerobot", "openvla", "isaaclab", "robot policy"):
        return "model", "robotica"

    # Simbólica & Neuro-simbólica
    if hint_cat == "simbolica" or has("neuro-symbolic", "neurosymbolic", "theorem prover", "smt solver", "prolog", "alphageometry"):
        return "model", "simbolica"

    # IA Preditiva / Analítica
    if hint_cat == "preditiva" or has("time-series-forecasting", "time series forecasting", "timesfm", "chronos-t5", "gradient boosting", "xgboost", "lightgbm", "catboost"):
        return "model", "preditiva"

    # PLN / NLP clássico e pipelines
    if hint_cat == "nlp" or has("named entity recognition", "token-classification", "spacy", "part-of-speech", "natural language processing"):
        if not has("large language model", "llm", "chat"):
            return "llm", "nlp"

    # Criação de apps em linguagem natural (vibe coding)
    if hint_cat == "apps" or has("vibe-coding", "vibe coding", "app builder", "screenshot-to-code", "open-lovable", "bolt.diy"):
        return "agent", "apps"

    # Ciência, Medicina & 3D
    if hint_cat == "ciencia" or has("alphafold", "protein folding", "biomedical", "medical llm", "text-to-3d", "image-to-3d", "hunyuan3d", "triposr"):
        return "model", "ciencia"

    # Português
    if hint_cat == "portugues" or has("portuguese", "pt-br", "pt_br", "tucano", "sabiá", "sabia-"):
        if has("llm", "language model", "instruct", "gemma", "qwen", "llama", "chat", "maritaca", "tucano", "gaia", "portuguese"):
            return "llm", "portugues"

    # Agentes & Ferramentas locais
    if hint_group == "agent" or has("coding agent", "coding-agent", "ai-agent", "ai-agents", "autonomous agent", "browser-use", "openhands"):
        if hint_cat == "local" or has("local-llm", "run llms locally", "llama.cpp", "ollama", "comfyui", "open-webui"):
            return "agent", "local"
        return "agent", "agentes"

    # LLM código / desenvolvimento
    if has("codellama", "starcoder", "deepseek-coder", "qwen2.5-coder", "qwen3-coder",
           "code llm", "code-llm", "coding llm", "code-generation"):
        return "llm", "codigo"
    # VLM / multimodal com linguagem
    if (hint_group == "llm" or has("llm", "language model", "llava", "qwen", "internvl", "minicpm-v", "molmo")) and \
       has("-vl", "vlm", "vision-language", "vision language", "multimodal", "llava", "visual language", "molmo"):
        return "llm", "vlm"
    # SLM (pequenos)
    if (hint_group == "llm" or has("small language model", "slm")) and \
       (has("small language model", "slm", "tinyllama", "smollm", "minicpm", "phi-3", "phi-4", "phi3", "phi4")
            or name.startswith("phi")):
        return "llm", "slm"

    # Modalidades não-LLM (priorizadas para fontes do grupo model ou sinais fortes de não-LLM)
    if hint_group == "model" or has("whisper", "yolo", "stable diffusion", "diffusion", "text-to-speech", "voxtral", "chatterbox", "ltx-"):
        if has("text-to-speech", "tts", "speech recognition", "asr", "voice clon",
               "speech synthesis", "voxtral", "chatterbox", "kokoro", "ace-step", "music generation") or name.startswith("tts") or has("whisper"):
            if not has("video generation"):
                return "model", "audio"
        if has("text-to-video", "text to video", "video generation", "video diffusion", "animatediff",
               "cogvideo", "hunyuanvideo", "opensora", "ltx-video", "ltx-2", "mochi"):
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
    g, c = classify(it, group, category)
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
            "downloads": it.get("downloads") or 0,
            "likes": it.get("likes") or 0,
            "source": it.get("source") or "github",
            "open_issues": it.get("open_issues") or 0,
            "archived": bool(it.get("archived", False)),
            "created_at": it.get("created_at"),
            "pushed_at": it.get("pushed_at"),
            "first_seen": ts,
            "group": g,
            "category": c,
            "history": [[ts, it.get("stars") or 0]],
        }
        return "new"
    for k in ("description", "html_url", "homepage", "owner_avatar", "language", "license",
              "topics", "stars", "forks", "downloads", "likes", "source", "open_issues", "pushed_at"):
        v = it.get(k)
        if v is not None and v != "":
            row[k] = v[:400] if k == "description" and isinstance(v, str) else v
    row["archived"] = bool(it.get("archived", False))
    row["group"], row["category"] = g, c
    hist = row.setdefault("history", [])
    if not hist or hist[-1][1] != row["stars"]:
        hist.append([ts, row["stars"]])
        row["history"] = hist[-24:]
    return "updated"


_HF_PIPELINE_MAP = {
    "text-generation": ("llm", "texto"),
    "text2text-generation": ("llm", "texto"),
    "image-text-to-text": ("llm", "vlm"),
    "visual-question-answering": ("llm", "vlm"),
    "text-to-image": ("model", "imagem"),
    "image-to-image": ("model", "imagem"),
    "text-to-video": ("model", "video"),
    "image-to-video": ("model", "video"),
    "text-to-speech": ("model", "audio"),
    "text-to-audio": ("model", "audio"),
    "automatic-speech-recognition": ("model", "audio"),
    "audio-to-audio": ("model", "audio"),
    "feature-extraction": ("model", "embeddings"),
    "sentence-similarity": ("model", "embeddings"),
    "object-detection": ("model", "visao"),
    "image-segmentation": ("model", "visao"),
    "image-classification": ("model", "visao"),
    "reinforcement-learning": ("model", "rl"),
}


def _hf_record_to_item(m, fallback_group="llm", fallback_cat="texto", desc_fallback=""):
    """Converte um registro da API pública do Hugging Face no formato do ai_state.json."""
    mid = (m.get("id") or m.get("modelId") or "").strip()
    if not mid or "/" not in mid:
        return None, fallback_group, fallback_cat
    owner, name = mid.split("/", 1)
    tags = [str(t) for t in (m.get("tags") or []) if isinstance(t, str)]
    lic = ""
    topics = []
    for t in tags:
        if t.startswith("license:"):
            lic = t.split(":", 1)[1].strip()
        elif not any(t.startswith(p) for p in ("arxiv:", "base_model:", "dataset:", "region:", "endpoints_", "autotrain")):
            if len(t) <= 28:
                topics.append(t)
    pipe = (m.get("pipeline_tag") or "").strip().lower()
    g, c = _HF_PIPELINE_MAP.get(pipe, (fallback_group, fallback_cat))
    downloads = int(m.get("downloads") or 0)
    likes = int(m.get("likes") or 0)
    desc = desc_fallback or (
        f"Modelo {pipe or 'open weight'} de {owner} no Hugging Face"
        + (f" ({downloads:,} downloads)." if downloads else ".")
    ).replace(",", ".")
    pushed = m.get("lastModified") or m.get("createdAt") or ""
    created = m.get("createdAt") or pushed
    item = {
        "full_name": f"hf/{mid}",
        "name": name,
        "owner": owner,
        "description": desc,
        "html_url": f"https://huggingface.co/{mid}",
        "homepage": f"https://huggingface.co/{mid}",
        "owner_avatar": "",
        "language": m.get("library_name") or "Hugging Face",
        "license": lic or None,
        "topics": topics[:10],
        "stars": likes,
        "forks": 0,
        "downloads": downloads,
        "likes": likes,
        "source": "huggingface",
        "open_issues": 0,
        "archived": bool(m.get("disabled") or m.get("gated") == "manual"),
        "created_at": created,
        "pushed_at": pushed,
    }
    return item, g, c


def fetch_huggingface_models(items, ts, trending_limit=24, state=None, discovery_budget=4):
    """Puxa modelos curados (HF_PINNED), em alta (trendingScore) e buscas rotativas por modalidade no HF."""
    import urllib.parse
    import urllib.request

    headers = {"User-Agent": "gh-app-hub/1.0 (+https://github.com/leonardogomessantoslaina/gh-app-hub)"}

    def _get_json(url):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _is_generic_quant(mid):
        low = mid.lower()
        return any(s in low for s in ("-gguf", "-awq", "-gptq", "-exl2", "-fp8-dynamic", "mlx-community/", "bartowski/", "mradermacher/", "unsloth/"))

    ok = 0
    # 1) Modelos curados no Hugging Face
    for g, c, mid, desc_fb in HF_PINNED:
        try:
            data = _get_json(f"https://huggingface.co/api/models/{urllib.parse.quote(mid, safe='/')}")
            it, _, _ = _hf_record_to_item(data, fallback_group=g, fallback_cat=c, desc_fallback=desc_fb)
            if it:
                merge_item(items, it, g, c, ts)
                ok += 1
            time.sleep(0.08)
        except Exception as e:
            print(f"  HF pin {mid} falhou: {e}")

    # 2) Modelos em alta no Hugging Face (descoberta automática global)
    if trending_limit > 0:
        try:
            url = f"https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit={int(trending_limit)}"
            rows = _get_json(url)
            if isinstance(rows, list):
                for m in rows:
                    mid = (m.get("id") or "").strip()
                    if not mid or "/" not in mid or _is_generic_quant(mid):
                        continue
                    it, g, c = _hf_record_to_item(m)
                    if it and not is_noise(it) and (it.get("downloads", 0) >= 1000 or it.get("likes", 0) >= 30):
                        merge_item(items, it, g, c, ts)
                        ok += 1
        except Exception as e:
            print(f"  HF trending falhou: {e}")

    # 3) Descoberta contínua por modalidade (round-robin entre execuções)
    if HF_DISCOVERY and discovery_budget > 0:
        hf_cur = int((state or {}).get("hf_cursor", 0)) % len(HF_DISCOVERY)
        steps = min(discovery_budget, len(HF_DISCOVERY))
        for i in range(steps):
            idx = (hf_cur + i) % len(HF_DISCOVERY)
            g_hint, c_hint, qs = HF_DISCOVERY[idx]
            try:
                rows = _get_json(f"https://huggingface.co/api/models?{qs}")
                if isinstance(rows, list):
                    for m in rows:
                        mid = (m.get("id") or "").strip()
                        if not mid or "/" not in mid or _is_generic_quant(mid):
                            continue
                        it, _, _ = _hf_record_to_item(m, fallback_group=g_hint, fallback_cat=c_hint)
                        if it and not is_noise(it) and (it.get("downloads", 0) >= 500 or it.get("likes", 0) >= 10):
                            merge_item(items, it, g_hint, c_hint, ts)
                            ok += 1
                time.sleep(0.15)
            except Exception as e:
                print(f"  HF discovery [{idx}] falhou: {e}")
        if isinstance(state, dict):
            state["hf_cursor"] = (hf_cur + steps) % len(HF_DISCOVERY)
    return ok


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
        if row.get("source") == "huggingface" or str(row.get("full_name", "")).startswith("hf/"):
            return False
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

    # Reclassifica itens já armazenados para refletir novas categorias (ex.: Agentes & Local, Português)
    for r in items.values():
        g, c = classify(r, r.get("group") or "llm", r.get("category") or "texto")
        r["group"], r["category"] = g, c

    # 1) pinados no GitHub: sem custo de cota de busca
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

    # 2) buscas no GitHub com orçamento, round-robin e alternância stars/updated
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

    # 3) Hugging Face (modelos curados + em alta + rodízio por modalidade)
    hf_ok = 0
    if os.environ.get("HUB_AI_HF", "1") != "0":
        hf_budget = int(os.environ.get("HUB_AI_HF_BUDGET", "4"))
        hf_ok = fetch_huggingface_models(items, ts, state=state, discovery_budget=hf_budget)
        print(f"HF: {hf_ok} modelos coletados/atualizados do Hugging Face")

    apk_done = refresh_apks(items, client)
    print(f"APK: {apk_done} repos verificados nesta execução")

    next_cursor = cursor + max(used, 1)
    if next_cursor >= len(SOURCES):
        state["round"] = round_num + 1
    state["cursor"] = next_cursor % len(SOURCES)
    state["updated_at"] = ts
    save_state(state)

    llm_n = sum(1 for r in items.values() if r["group"] == "llm")
    model_n = sum(1 for r in items.values() if r["group"] == "model")
    agent_n = sum(1 for r in items.values() if r["group"] == "agent")
    by_cat = {}
    for r in items.values():
        by_cat[r["category"]] = by_cat.get(r["category"], 0) + 1
    print(f"OK pinned={pinned_ok} hf={hf_ok} | total={len(items)} (LLMs={llm_n}, modelos={model_n}, agentes={agent_n}) | por categoria={by_cat}")


if __name__ == "__main__":
    main()
