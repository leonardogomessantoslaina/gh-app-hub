#!/usr/bin/env python3
"""Coletor contínuo de cursos, treinamentos, simulados e guias de certificação de IA.

Roda localmente ou no GitHub Actions (a cada 30 minutos em pages.yml), rotacionando
consultas globais e em português na API do GitHub e acumulando resultados em
`courses_state.json` (sem perder cursos já descobertos).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

from github_api import GitHub, RateLimited

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "courses_state.json")

# Consultas rotativas cobrindo cursos globais, Brasil/PT-BR, provas, simulados e universidades
COURSE_QUERIES: list[tuple[str, str, str]] = [
    # (query, default_kind, default_topic)
    # --- Brasil & Português ---
    ('"inteligencia artificial" curso stars:>3', "curso", "fundamentos"),
    ('"machine learning" curso portugues stars:>3', "curso", "ml"),
    ('"ciencia de dados" curso stars:>5', "curso", "ml"),
    ('"ia generativa" OR "deep learning" curso stars:>3', "curso", "llms"),
    # --- Certificações, Provas e Simulados Oficiais ---
    ('AI-900 OR AI-102 OR DP-100 stars:>5', "simulado", "cloud"),
    ('AIF-C01 OR MLA-C01 OR MLS-C01 stars:>3', "simulado", "cloud"),
    ('"AWS Certified" machine learning OR AI stars:>10', "certificacao", "cloud"),
    ('"Azure AI" certification OR exam stars:>5', "certificacao", "cloud"),
    ('"Google Cloud" "machine learning" exam OR certification stars:>5', "certificacao", "cloud"),
    ('GH-300 OR "GitHub Copilot" certification OR exam stars:>3', "certificacao", "dev"),
    # --- LLMs, Agentes, RAG, MCP & Prompting ---
    ('"llm" course OR bootcamp OR zoomcamp stars:>20', "curso", "llms"),
    ('"ai agents" course OR tutorial OR beginners stars:>20', "trilha", "llms"),
    ('"prompt engineering" guide OR course OR tutorial stars:>30', "curso", "fundamentos"),
    ('"retrieval augmented generation" OR rag tutorial OR course stars:>30', "trilha", "llms"),
    ('"model context protocol" tutorial OR course OR workshop stars:>15', "trilha", "dev"),
    ('fine-tuning llm tutorial OR course OR notebook stars:>25', "trilha", "llms"),
    # --- Machine Learning, Deep Learning & MLOps ---
    ('"machine learning" course OR curriculum stars:>100', "curso", "ml"),
    ('"machine learning" "for beginners" stars:>50', "curso", "ml"),
    ('"deep learning" course OR tutorial stars:>100', "curso", "ml"),
    ('pytorch tutorial OR course stars:>100', "trilha", "ml"),
    ('tensorflow course OR tutorial stars:>100', "trilha", "ml"),
    ('"reinforcement learning" course OR tutorial stars:>50', "curso", "ml"),
    ('mlops OR llmops course OR zoomcamp stars:>30', "trilha", "cloud"),
    # --- Visão, NLP, Áudio, Vídeo & IA Generativa ---
    ('"computer vision" course OR tutorial stars:>50', "curso", "generativa"),
    ('"natural language processing" course OR tutorial stars:>50', "curso", "llms"),
    ('"generative ai" course OR beginners stars:>30', "curso", "generativa"),
    ('diffusion tutorial OR course stars:>30', "trilha", "generativa"),
    # --- Universidades, Roadmaps & Engenharia de IA ---
    ('cs229 OR cs224n OR cs231n stars:>50', "curso", "ml"),
    ('cs50 ai OR "stanford" "machine learning" stars:>50', "curso", "ml"),
    ('"mit" "deep learning" OR "artificial intelligence" course stars:>50', "curso", "ml"),
    ('"ai engineering" course OR handbook OR roadmap stars:>30', "trilha", "dev"),
    ('"artificial intelligence" roadmap OR curriculum stars:>100', "trilha", "fundamentos"),
    ('deeplearning.ai OR fastai course OR notebooks stars:>50', "curso", "ml"),
    # --- Especialidades & Espanhol ---
    ('"aprendizaje automatico" OR "inteligencia artificial" curso stars:>5', "curso", "fundamentos"),
    ('tinyml OR "edge ai" course OR tutorial stars:>15', "curso", "dev"),
    ('robotics "deep learning" OR "embodied ai" course OR tutorial stars:>25', "curso", "ml"),
    ('"ai safety" OR "ai ethics" course OR curriculum stars:>10', "curso", "negocios"),
]

_EXAM_RE = re.compile(
    r"\b(AI-900|AI-901|AI-102|AI-103|DP-100|AIF-C01|MLA-C01|MLS-C01|GH-300|NCA-GENL|NCP-GENL|NCA-AIIO|1Z0-1122|1Z0-1127|AIGP|CPMAI|CAIPC|LCAE)\b",
    re.I,
)
_PT_RE = re.compile(
    r"\b(curso|portugu[eê]s|pt-br|brasil|intelig[eê]ncia artificial|aprendizado de m[aá]quina|ci[eê]ncia de dados|apostila|aulas|exerc[ií]cios|simulado)\b",
    re.I,
)
_CERT_RE = re.compile(r"\b(certif|exam|prova|simulado|practice[- ]test|practice[- ]exam|study[- ]guide)\b", re.I)
_BEGINNER_RE = re.compile(r"\b(beginner|iniciante|intro|introduction|fundamentals|101|zero[- ]to|basics|essentials|for[- ]everyone)\b", re.I)
_ADV_RE = re.compile(r"\b(advanced|avancado|from[- ]scratch|research|phd|distributed|kernel|cs229|cs224n|cs231n|cs336|production)\b", re.I)
_NOISE_RE = re.compile(r"\b(crack|keygen|pirate|dump[- ]free|warez|test-repo)\b", re.I)


def load_state(path: str = STATE_PATH) -> dict[str, Any]:
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("items"), dict):
                return data
        except Exception:
            pass
    return {"cursor": 0, "items": {}, "updated_at": None}


def save_state(state: dict[str, Any], path: str = STATE_PATH) -> None:
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def _infer_topic(blob: str, fallback: str) -> str:
    low = blob.lower()
    if any(k in low for k in ("ai-900", "ai-102", "ai-103", "aif-c01", "mla-c01", "mlops", "llmops", "azure", "aws", "gcp", "vertex", "bedrock")):
        return "cloud"
    if any(k in low for k in ("agent", "llm", "rag", "langchain", "langgraph", "transformer", "chatgpt", "claude", "gemini", "ollama")):
        return "llms"
    if any(k in low for k in ("prompt", "beginner", "intro", "fundamentals", "roadmap")):
        return "fundamentos"
    if any(k in low for k in ("diffusion", "computer vision", "image", "video", "audio", "speech", "multimodal", "stable-diffusion")):
        return "generativa"
    if any(k in low for k in ("governance", "ethics", "safety", "business", "management", "aigp", "cpmai")):
        return "negocios"
    if any(k in low for k in ("deep learning", "machine learning", "neural", "pytorch", "tensorflow", "reinforcement", "robotics")):
        return "ml"
    return fallback


def normalize_course_repo(repo: dict[str, Any], default_kind: str = "opensource", default_topic: str = "dev") -> dict[str, Any] | None:
    full = str(repo.get("full_name") or "").strip()
    if not full or repo.get("archived"):
        return None
    name = str(repo.get("name") or full.split("/")[-1]).strip()
    desc = str(repo.get("description") or "").strip()
    topics = repo.get("topics") or []
    blob = f"{full} {name} {desc} {' '.join(topics)}"
    if _NOISE_RE.search(blob):
        return None
    stars = int(repo.get("stars") or 0)

    exam_m = _EXAM_RE.search(blob)
    exam_code = exam_m.group(1).upper() if exam_m else ""

    if exam_code or _CERT_RE.search(blob):
        kind = "simulado" if re.search(r"\b(practice|simulado|questions|quiz|mock|prep)\b", blob, re.I) else "certificacao"
    elif default_kind in ("curso", "trilha", "simulado", "certificacao"):
        kind = default_kind
    else:
        kind = "opensource"

    if _ADV_RE.search(blob):
        level = "avancado"
    elif _BEGINNER_RE.search(blob):
        level = "iniciante"
    else:
        level = "intermediario"

    lang = "pt" if _PT_RE.search(blob) else "en"
    topic = _infer_topic(blob, default_topic)

    has_cert = bool(re.search(r"\b(free certificate|certificado gr[aá]tis|com certificado)\b", blob, re.I))
    price_type = "free_cert" if has_cert else "free"
    price_label = "100% Grátis + Certificado" if has_cert else "100% Gratuito (Open Source)"

    owner = full.split("/")[0]
    url = str(repo.get("html_url") or f"https://github.com/{full}")
    summary = desc[:210] if desc else f"Material aberto de estudo e prática de IA mantido por {owner} no GitHub."

    item: dict[str, Any] = {
        "id": "gh-" + re.sub(r"[^a-z0-9]+", "-", full.lower()).strip("-"),
        "title": name.replace("-", " ").replace("_", " ").strip(),
        "provider": f"{owner} (GitHub)",
        "domain": "github.com",
        "repo": full,
        "url": url,
        "summary": summary,
        "price_type": price_type,
        "price_label": price_label,
        "kind": kind,
        "level": level,
        "lang": lang,
        "topic": topic,
        "duration": "Autodidata",
        "stars": stars,
        "featured": False,
    }
    if exam_code:
        item["exam_code"] = exam_code
    return item


def collect(budget: int = 12, per_page: int = 50, max_items: int = 1200) -> dict[str, Any]:
    state = load_state()
    items: dict[str, dict[str, Any]] = state.get("items") or {}
    cursor = int(state.get("cursor") or 0) % len(COURSE_QUERIES)
    gh = GitHub()

    added = 0
    updated = 0
    calls = 0

    for _ in range(min(budget, len(COURSE_QUERIES))):
        q, def_kind, def_topic = COURSE_QUERIES[cursor]
        cursor = (cursor + 1) % len(COURSE_QUERIES)
        try:
            res = gh.search(q, sort="stars", order="desc", per_page=per_page, page=1)
            calls += 1
        except RateLimited as rl:
            print(f"[courses_ingest] rate limit atingido após {calls} consultas (reset={rl})")
            break
        except Exception as exc:
            print(f"[courses_ingest] aviso na consulta '{q[:45]}...': {exc}")
            continue

        for repo in res.get("items") or []:
            norm = normalize_course_repo(repo, default_kind=def_kind, default_topic=def_topic)
            if not norm:
                continue
            key = norm["repo"].lower()
            if key in items:
                items[key]["stars"] = norm["stars"]
                if norm.get("summary"):
                    items[key]["summary"] = norm["summary"]
                updated += 1
            else:
                items[key] = norm
                added += 1

        if calls < budget:
            time.sleep(2.1)

    # Mantém os top max_items mais estrelados / relevantes para não inflar o repositório
    if len(items) > max_items:
        ranked = sorted(
            items.items(),
            key=lambda kv: (
                1 if kv[1].get("lang") == "pt" else 0,
                1 if kv[1].get("exam_code") else 0,
                int(kv[1].get("stars") or 0),
            ),
            reverse=True,
        )[:max_items]
        items = dict(ranked)

    state["cursor"] = cursor
    state["items"] = items
    save_state(state)
    summary = {"calls": calls, "added": added, "updated": updated, "total_discovered": len(items), "cursor": cursor}
    print("[courses_ingest]", json.dumps(summary, ensure_ascii=False))
    return summary


# ═══════════════════════════════════════════════════════════════════════════════
# CRAWLER OFICIAL DE ACADEMIAS (Sitemaps + Microsoft Learn Catalog API PT-BR)
# ═══════════════════════════════════════════════════════════════════════════════

_ACRONYMS: dict[str, str] = {
    "ai": "AI", "llm": "LLM", "llms": "LLMs", "nlp": "NLP", "rag": "RAG",
    "mcp": "MCP", "api": "API", "apis": "APIs", "gpu": "GPU", "ml": "ML",
    "mlops": "MLOps", "llmops": "LLMOps", "sql": "SQL", "aws": "AWS",
    "gcp": "GCP", "oci": "OCI", "lcae": "LCAE", "dspy": "DSPy", "vlm": "VLM",
    "genai": "GenAI", "graphrag": "GraphRAG", "langchain": "LangChain",
    "langgraph": "LangGraph", "langsmith": "LangSmith", "deepagents": "DeepAgents",
    "openai": "OpenAI", "claude": "Claude", "pytorch": "PyTorch",
    "tensorflow": "TensorFlow", "crewai": "CrewAI", "llamaindex": "LlamaIndex",
    "neo4j": "Neo4j", "owasp": "OWASP", "nist": "NIST", "aigp": "AIGP",
    "python": "Python", "javascript": "JavaScript", "typescript": "TypeScript",
    "k12": "K-12", "github": "GitHub", "copilot": "Copilot", "azure": "Azure",
}

_STOP_SMALL = {"for", "and", "of", "the", "to", "in", "with", "on", "a", "an", "by", "from", "at", "into", "using"}


def _slug_to_title(slug: str) -> str:
    slug = re.sub(r"^foundation-", "", slug.strip("/"))
    parts = [p for p in re.split(r"[-_]+", slug) if p]
    out: list[str] = []
    for i, w in enumerate(parts):
        lw = w.lower()
        if lw in _ACRONYMS:
            out.append(_ACRONYMS[lw])
        elif re.fullmatch(r"[a-z]{2,4}\d{2,4}[a-z]?", lw):
            out.append(w.upper())
        elif i > 0 and lw in _STOP_SMALL:
            out.append(lw)
        else:
            out.append(w.capitalize())
    return " ".join(out)


SITEMAP_ACADEMIES: list[dict[str, Any]] = [
    {
        "id_prefix": "timson",
        "sitemap": "https://timsonaiacademy.com/sitemap.xml",
        "url_re": r"^https://timsonaiacademy\.com/academy/([^/]+)/?$",
        "exclude_slugs": {"how-these-courses-were-made"},
        "provider": "Timson AI Academy",
        "domain": "timsonaiacademy.com",
        "price_type": "free",
        "price_label": "100% Gratuito (sem cadastro)",
        "kind": "curso",
        "lang": "en",
        "duration": "Autodidata (módulos interativos)",
        "summary_tpl": "Curso gratuito interativo da Timson AI Academy (sem cadastro): {title}, com exercícios práticos e código no navegador.",
    },
    {
        "id_prefix": "timson-exam",
        "sitemap": "https://timsonaiacademy.com/sitemap.xml",
        "url_re": r"^https://timsonaiacademy\.com/exam-prep/([^/]+)/?$",
        "exclude_slugs": set(),
        "provider": "Timson AI Academy",
        "domain": "timsonaiacademy.com",
        "price_type": "free",
        "price_label": "100% Gratuito (Simulado oficial)",
        "kind": "simulado",
        "lang": "en",
        "duration": "Simulado + Revisão",
        "is_exam_slug": True,
        "summary_tpl": "Simulado gratuito e preparação estruturada da Timson AI Academy para a prova/certificação {title}.",
    },
    {
        "id_prefix": "dlai",
        "sitemap": "https://www.deeplearning.ai/sitemap.xml",
        "url_re": r"^https://www\.deeplearning\.ai/(?:short-courses|courses)/([^/]+)/?$",
        "exclude_slugs": set(),
        "provider": "DeepLearning.AI",
        "domain": "deeplearning.ai",
        "price_type": "free",
        "price_label": "Grátis (Short Course / DeepLearning.AI)",
        "kind": "curso",
        "lang": "en",
        "duration": "1h a 3h (prático)",
        "summary_tpl": "Curso prático oficial da DeepLearning.AI (Andrew Ng & parceiros) sobre {title}, com labs interativos.",
    },
    {
        "id_prefix": "langchain",
        "sitemap": "https://academy.langchain.com/sitemap.xml",
        "url_re": r"^https://academy\.langchain\.com/courses/([^/]+)/?$",
        "exclude_slugs": set(),
        "provider": "LangChain Academy",
        "domain": "academy.langchain.com",
        "price_type": "free",
        "price_label": "100% Gratuito (LangChain Academy)",
        "kind": "trilha",
        "lang": "en",
        "duration": "2h a 6h",
        "summary_tpl": "Curso oficial gratuito da LangChain Academy sobre {title} (agentes, LangGraph, LangSmith e produção).",
    },
    {
        "id_prefix": "learnprompting",
        "sitemap": "https://learnprompting.org/sitemap.xml",
        "url_re": r"^https://learnprompting\.org/courses/([^/]+)/?$",
        "exclude_slugs": set(),
        "provider": "Learn Prompting",
        "domain": "learnprompting.org",
        "price_type": "freemium",
        "price_label": "Aulas iniciais grátis · Certificado/Plus pago",
        "kind": "curso",
        "lang": "en",
        "duration": "Autodidata + Playground",
        "summary_tpl": "Curso oficial da Learn Prompting sobre {title}, com exercícios interativos em playground e opção de certificado.",
    },
    {
        "id_prefix": "claude-acad",
        "sitemap": "https://academy.claude.com/sitemap.xml",
        "url_re": r"^https://academy\.claude\.com/courses/([^/]+)/?$",
        "exclude_slugs": set(),
        "provider": "Anthropic · Claude Academy",
        "domain": "academy.claude.com",
        "price_type": "free_cert",
        "price_label": "100% Grátis + Certificado Anthropic",
        "kind": "curso",
        "lang": "en",
        "duration": "1h a 4h",
        "summary_tpl": "Curso oficial gratuito da Claude Academy (Anthropic) sobre {title}, com quiz e certificado verificável.",
    },
    {
        "id_prefix": "neo4j-ai",
        "sitemap": "https://graphacademy.neo4j.com/sitemap.xml",
        "url_re": r"^https://graphacademy\.neo4j\.com/courses/([^/]*(?:llm|genai|ai|rag|vector|mcp|agent)[^/]*)/?$",
        "exclude_slugs": set(),
        "provider": "Neo4j GraphAcademy",
        "domain": "graphacademy.neo4j.com",
        "price_type": "free_cert",
        "price_label": "100% Grátis + Certificado Neo4j",
        "kind": "curso",
        "lang": "en",
        "duration": "3h a 6h",
        "summary_tpl": "Curso oficial gratuito da Neo4j GraphAcademy sobre {title}, com labs práticos e certificado oficial.",
    },
]

_MS_AI_RE = re.compile(
    r"\b(intelig[êe]ncia artificial|azure ai|openai|copilot|machine learning|"
    r"agentes de ia|foundry|generativa|llm|llms|vis[ãa]o computacional|linguagem natural|ia respons[áa]vel)\b",
    re.I,
)


def collect_academies() -> dict[str, Any]:
    """Atualiza cursos individuais diretamente dos sitemaps oficiais das academias e da API Microsoft Learn PT-BR."""
    import requests

    state = load_state()
    acad: dict[str, dict[str, Any]] = state.get("academy_items") or {}
    sess = requests.Session()
    sess.headers["User-Agent"] = "Mozilla/5.0 (compatible; GHAppHub/1.0)"
    sitemap_cache: dict[str, list[str]] = {}
    added = 0
    updated = 0
    per_source: dict[str, int] = {}

    for spec in SITEMAP_ACADEMIES:
        sm_url = spec["sitemap"]
        if sm_url not in sitemap_cache:
            try:
                r = sess.get(sm_url, timeout=18)
                r.raise_for_status()
                sitemap_cache[sm_url] = re.findall(r"<loc>([^<]+)</loc>", r.text)
            except Exception as exc:
                print(f"[academies] aviso sitemap {sm_url}: {exc}")
                sitemap_cache[sm_url] = []

        rx = re.compile(spec["url_re"], re.I)
        cnt = 0
        for loc in sitemap_cache[sm_url]:
            m = rx.match(loc.strip())
            if not m:
                continue
            slug = m.group(1).strip("/")
            if not slug or slug.lower() in spec.get("exclude_slugs", set()):
                continue
            if spec.get("is_exam_slug"):
                code = slug.upper()
                title = f"Simulado {code} — Preparação para Certificação"
                exam_code = code
            else:
                title = _slug_to_title(slug)
                em = _EXAM_RE.search(slug)
                exam_code = em.group(1).upper() if em else ""

            blob = f"{slug} {title} {spec['provider']}"
            level = "avancado" if _ADV_RE.search(blob) else ("iniciante" if _BEGINNER_RE.search(blob) else "intermediario")
            topic = _infer_topic(blob, "llms")
            kind = spec["kind"]
            if re.search(r"security|red-team|safety", slug, re.I) and spec["id_prefix"] == "learnprompting":
                kind = "certificacao"

            key = loc.strip().lower().rstrip("/")
            item: dict[str, Any] = {
                "id": f"{spec['id_prefix']}-{re.sub(r'[^a-z0-9]+', '-', slug.lower()).strip('-')}",
                "title": title,
                "provider": spec["provider"],
                "domain": spec["domain"],
                "url": loc.strip(),
                "summary": spec["summary_tpl"].format(title=title),
                "price_type": spec["price_type"],
                "price_label": spec["price_label"],
                "kind": kind,
                "level": level,
                "lang": spec["lang"],
                "topic": topic,
                "duration": spec["duration"],
                "featured": False,
                "official_academy": True,
            }
            if exam_code:
                item["exam_code"] = exam_code

            if key in acad:
                updated += 1
            else:
                added += 1
            acad[key] = item
            cnt += 1
        per_source[spec["id_prefix"]] = cnt

    # Microsoft Learn Official Catalog API (PT-BR!)
    ms_cnt = 0
    try:
        r = sess.get("https://learn.microsoft.com/api/catalog/?locale=pt-br&type=learningPaths", timeout=25)
        r.raise_for_status()
        lps = r.json().get("learningPaths") or []
        ai_lps = []
        for lp in lps:
            title = str(lp.get("title") or "").strip()
            summary = str(lp.get("summary") or "").strip()
            blob = f"{title} {summary} {' '.join(lp.get('products') or [])}"
            if not title or not _MS_AI_RE.search(blob):
                continue
            ai_lps.append(lp)
        ai_lps.sort(key=lambda x: str(x.get("last_modified") or ""), reverse=True)
        for lp in ai_lps[:140]:
            raw_url = str(lp.get("url") or "").split("?")[0].strip()
            if not raw_url:
                continue
            title = str(lp.get("title") or "").strip()
            summary = re.sub(r"<[^>]+>", "", str(lp.get("summary") or "")).strip()[:210]
            mins = int(lp.get("duration_in_minutes") or 0)
            dur = f"{mins // 60}h {mins % 60}m" if mins >= 60 else (f"{mins} min" if mins > 0 else "Autodidata")
            lvls = [str(x).lower() for x in (lp.get("levels") or [])]
            level = "avancado" if "advanced" in lvls else ("iniciante" if "beginner" in lvls else "intermediario")
            topic = _infer_topic(f"{title} {summary}", "cloud")
            em = _EXAM_RE.search(f"{title} {summary}")
            key = raw_url.lower().rstrip("/")
            item = {
                "id": "mslearn-" + re.sub(r"[^a-z0-9]+", "-", str(lp.get("uid") or title).lower()).strip("-")[:60],
                "title": title,
                "provider": "Microsoft Learn (PT-BR)",
                "domain": "learn.microsoft.com",
                "url": raw_url,
                "summary": summary or "Trilha oficial gratuita da Microsoft Learn em português sobre Inteligência Artificial e Azure AI.",
                "price_type": "free_cert",
                "price_label": "100% Grátis + Troféu Microsoft Learn",
                "kind": "trilha",
                "level": level,
                "lang": "pt",
                "topic": topic,
                "duration": dur,
                "featured": False,
                "official_academy": True,
            }
            if em:
                item["exam_code"] = em.group(1).upper()
            if key in acad:
                updated += 1
            else:
                added += 1
            acad[key] = item
            ms_cnt += 1
    except Exception as exc:
        print(f"[academies] aviso Microsoft Learn API: {exc}")
    per_source["mslearn_pt"] = ms_cnt

    state["academy_items"] = acad
    save_state(state)
    res = {"added": added, "updated": updated, "total_academies": len(acad), "sources": per_source}
    print("[courses_academies]", json.dumps(res, ensure_ascii=False))
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description="Coletor contínuo de cursos, academias e certificações de IA")
    ap.add_argument("--budget", type=int, default=int(os.environ.get("HUB_COURSES_BUDGET", "10")),
                    help="Número de consultas na API do GitHub por execução")
    ap.add_argument("--per-page", type=int, default=int(os.environ.get("HUB_COURSES_PER_PAGE", "50")),
                    help="Itens por página de busca (máx 100)")
    ap.add_argument("--max-items", type=int, default=int(os.environ.get("HUB_COURSES_MAX", "1500")),
                    help="Máximo de cursos GitHub mantidos no estado")
    ap.add_argument("--academies-only", action="store_true",
                    help="Atualiza apenas as academias oficiais (sitemaps + MS Learn API)")
    ap.add_argument("--skip-academies", action="store_true",
                    help="Pula a coleta das academias oficiais")
    args = ap.parse_args()
    if not args.skip_academies:
        collect_academies()
    if not args.academies_only:
        collect(budget=args.budget, per_page=min(args.per_page, 100), max_items=args.max_items)


if __name__ == "__main__":
    main()

