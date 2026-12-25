"""Export the hub catalogue as a static site (GitHub Pages / any static host).

Reads the SQLite database and writes:

    docs/index.html      catalogue (search, sort, filters) – works offline via data/apps.json
    docs/app/<owner>/<repo>/index.html   detail page for each app (self-contained)
    docs/data/apps.json  full catalogue (list view)
    docs/data/stats.json totals
    docs/data/apps/<owner>/<repo>.json   detail payload per app (snapshots, languages)

The site is fully static: no backend needed. Run after each ingestion cycle:

    python3 build_static.py            # -> ./docs
    python3 build_static.py --out /tmp/site
"""
import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone

import db

BASE = os.path.dirname(os.path.abspath(__file__))

LANG_COLORS = {
    "Python": "#3572A5", "JavaScript": "#f1e05a", "TypeScript": "#3178c6", "Java": "#b07219",
    "Go": "#00ADD8", "Rust": "#dea584", "C++": "#f34b7d", "C": "#555555", "C#": "#178600",
    "Ruby": "#701516", "PHP": "#4F5D95", "Swift": "#F05138", "Kotlin": "#A97BFF",
    "Dart": "#00B4AB", "Shell": "#89e051", "HTML": "#e34c26", "CSS": "#563d7c",
    "Vue": "#41b883", "Jupyter Notebook": "#DA5B0B", "Objective-C": "#438eff",
    "Scala": "#c22d40", "Elixir": "#6e4a7e", "Haskell": "#5e5086", "Lua": "#000080",
    "R": "#198CE7", "Perl": "#0298c3", "Zig": "#ec915c", "Nix": "#7e7eff",
    "Dockerfile": "#384d54", "PowerShell": "#012456", "Clojure": "#db5855",
    "OCaml": "#3be133", "Julia": "#a270ba", "Solidity": "#AA6746", "Assembly": "#6E4C13",
    "TeX": "#3D6117", "Vim Script": "#199f4b", "Makefile": "#427819", "CMake": "#DA3434",
}

# ---------------------------------------------------------------- helpers
def esc(s):
    return (str(s if s is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def fmt(n):
    return f"{int(n or 0):,}".replace(",", ".")


def fmt_size(n):
    """Human APK size, e.g. 12,4 MB (empty when unknown)."""
    try:
        n = float(n)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            txt = f"{n:.0f}" if unit in ("B", "KB") else f"{n:.1f}".replace(".", ",")
            return f"{txt} {unit}"
        n /= 1024
    return ""


def apk_button(a, cls="btn tiny apk-btn"):
    """'Instalar APK' button for the app's own APK; '' when it has none.

    The card title keeps downloading the App Hub APK (unchanged); this
    button downloads the programme's own APK so Android opens its installer.
    """
    if not a.get("apk_url"):
        return ""
    bits = [b for b in (a.get("apk_version"), fmt_size(a.get("apk_size"))) if b]
    title = "Baixar o APK deste programa" + (f" ({' · '.join(bits)})" if bits else "")
    label = "⬇ Instalar APK" + (f" {' · '.join(bits)}" if bits else "")
    return (f'<a class="{cls}" href="{esc(a["apk_url"])}" download rel="noopener" '
            f'title="{esc(title)}">{esc(label)}</a>')


def _rel_root(depth):
    """Relative prefix from a page at `depth` folders below docs/ to docs/."""
    return "../" * depth if depth else "./"


_SELF_HEAL_JS = r"""
(function(){var n=0,healing=false;
function cssOk(){for(var i=0;i<document.styleSheets.length;i++){var sh=document.styleSheets[i];
  try{if(sh.href&&sh.href.indexOf("style.css")>-1&&sh.cssRules&&sh.cssRules.length>0)return true;}catch(e){return true;}}
  return false;}
function attach(){var l=document.createElement("link");l.rel="stylesheet";l.id="css-heal-"+n;
  l.href="https://leonardogomessantoslaina.github.io/gh-app-hub/style.css?h="+(++n);
  l.onerror=function(){setTimeout(function(){if(healing)tryHeal();},400);};document.head.appendChild(l);}
function tryHeal(){if(n>=5){healing=false;return;}attach();setTimeout(function(){if(cssOk()){healing=false;}else if(healing){tryHeal();}},700);}
function run(){if(cssOk())return;if(healing)return;healing=true;tryHeal();}
if(document.readyState==="complete")setTimeout(run,0);else window.addEventListener("load",function(){setTimeout(run,0);});})();
"""


def _apk_banner(root):
    """Faixa que leva à instalação do app Android (HTML estático)."""
    return (f'<section class="apk-banner">'
            f'<p><b>Instale o App Hub no Android</b> — o catálogo completo dentro de um aplicativo, '
            f'com busca offline e atualização automática.</p>'
            f'<a class="btn primary" href="{root}downloads/app-hub.apk" download>⬇ Baixar APK</a>'
            f'</section>')


def _base_html(root, title, body, extra_head="", extra_script="", page="catalog", banner=True):
    site = "https://leonardogomessantoslaina.github.io/gh-app-hub/"
    abs_root = site + root[2:] if root.startswith("./") else site
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<link rel="stylesheet" href="{root}style.css" onerror="this.onerror=null;this.href='{abs_root}style.css'">
<link rel="manifest" href="{root}manifest.json">
<meta name="theme-color" content="#0a0f1c">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="App Hub">
<link rel="icon" type="image/png" sizes="192x192" href="{root}icon-192.png">
<link rel="apple-touch-icon" href="{root}apple-touch-icon.png">
{extra_head}
</head>
<body>
<header class="topbar">
  <a class="brand" href="{root}index.html"><span class="logo">◈</span> GitHub App Hub</a>
  <nav>
    <a href="{root}index.html" class="{'active' if page == 'catalog' else ''}">Catálogo</a>
    <a href="{root}ia/index.html" class="{'active' if page == 'ai' else ''}">Compilado de IA</a>
  </nav>
  <div class="topbar-right">
    <span class="pill" title="Site gerado estaticamente, sem servidor">● site estático</span>
    <a class="btn" href="{root}downloads/app-hub.apk" download title="Baixar o aplicativo Android">⬇ Baixar APK</a>
    <button id="btn-install" class="btn" hidden title="Instalar este site como aplicativo">Instalar como app</button>
  </div>
</header>
<main>
{_apk_banner(root) if banner else ""}
{body}
</main>
<footer>
  <span>Dados públicos da API do GitHub · site estático, sem servidor</span>
  <span id="gen-at"></span>
</footer>
<script>window.__ROOT__ = "{root}";window.LANG_COLORS = {json.dumps(LANG_COLORS, ensure_ascii=False)};</script>
<script>{_SELF_HEAL_JS}</script>
<script src="{root}static_site.js"></script>
{extra_script}
</body>
</html>"""


# ---------------------------------------------------------------- index
def _card(a):
    lang = (f'<span class="tag lang" style="--c:{LANG_COLORS.get(a.get("language"), "#888")}">'
            f'{esc(a.get("language"))}</span>') if a.get("language") else ""
    # the card is re-rendered by the client: carry the language colour with it
    lang = lang.replace('style="--c:', 'style="--c:')
    topics = "".join(f'<span class="tag">#{esc(t)}</span>' for t in (a.get("topics") or [])[:3])
    lic = f'<span class="muted">{esc(a.get("license"))}</span>' if a.get("license") else ""
    desc = a.get("description") or ""
    d = esc(desc[:160]) + ("…" if len(desc) > 160 else "")
    avatar = (f'<img src="{esc(a["owner_avatar"])}" alt="" loading="lazy">'
              if a.get("owner_avatar") else "")
    owner = a.get("owner") or ""
    name = a.get("name") or ""
    return f"""<article class="card">
    <a class="card-top" href="downloads/app-hub.apk" download title="Instalar o App Hub no Android">
      {avatar}
      <div><h3>{esc(name)}</h3><div class="muted">{esc(owner)}/{esc(name)}</div></div>
    </a>
    <p class="desc">{d}</p>
    <div class="tags">{lang}{topics}</div>
    <div class="card-foot">
      <span title="estrelas">★ {fmt(a.get("stars"))}</span>
      <span title="forks">⑂ {fmt(a.get("forks"))}</span>
      {lic}
      <span class="spacer"></span>
      {apk_button(a)}
      <a class="btn tiny" href="app/{esc(a['full_name'])}/index.html">Ver detalhes</a>
      <a class="btn tiny" href="{esc(a.get('html_url') or '#')}" target="_blank" rel="noopener">Ver no GitHub ↗</a>
    </div></article>"""


def build_index(out, stats, apps):
    cards = "".join(_card(a) for a in apps)
    if not cards:
        cards = '<p class="empty">Nenhuma aplicação ainda.</p>'
    langs = "".join(
        f'<span class="tag lang" style="--c:{LANG_COLORS.get(l["l"], "#888")}" '
        f'data-lang="{esc(l["l"])}">{esc(l["l"])} <b>{l["c"]}</b></span>'
        for l in stats.get("langs", []))
    body = f"""
<section class="hero">
  <div>
    <h1>Catálogo de aplicações open source no GitHub</h1>
    <p>Um índice atualizado sozinho, com {fmt(stats.get("apps"))} projetos coletados direto da API do GitHub.
       Filtre por linguagem, ordene por popularidade e abra o código-fonte de cada um.</p>
  </div>
  <div class="stats">
    <div class="stat"><b id="st-apps">{fmt(stats.get("apps"))}</b><span>aplicações catalogadas</span></div>
    <div class="stat"><b id="st-stars">{fmt(stats.get("stars"))}</b><span>estrelas somadas</span></div>
    <div class="stat"><b>{fmt(stats.get("new_7d"))}</b><span>novas nos últimos 7 dias</span></div>
    <div class="stat"><b>{len(stats.get("langs", []))}</b><span>linguagens mapeadas</span></div>
  </div>
</section>

<section class="toolbar">
  <div class="field">
    <label for="q">Buscar no catálogo</label>
    <input id="q" type="search" autocomplete="off" spellcheck="false"
           placeholder="Nome, descrição, tópico ou dono do repositório…"
           aria-label="Buscar no catálogo">
  </div>
  <div class="field">
    <span class="field-label">Ordenar por</span>
    <div class="seg" id="sort-seg" role="group" aria-label="Ordenar por">
      <button type="button" data-sort="stars" class="active">Mais estrelas</button>
      <button type="button" data-sort="updated">Atualizadas recentemente</button>
      <button type="button" data-sort="new">Adicionadas recentemente</button>
      <button type="button" data-sort="name">Nome (A–Z)</button>
    </div>
  </div>
</section>
<section class="field-block">
  <span class="field-label">Filtrar por linguagem</span>
  <div class="tags" id="lang-filter" style="margin-bottom:14px">{langs}</div>
  <label class="apk-filter"><input type="checkbox" id="only-apk"> Só com APK
    <span class="muted">(programas com instalador Android nas releases)</span></label>
</section>
<p class="muted" id="result-count" role="status" aria-live="polite"></p>
<section id="grid" class="grid"><!--PRERENDER_GRID--></section>
"""
    html = _base_html("./", "GitHub App Hub — catálogo de aplicações", body)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)


# ---------------------------------------------------------------- detail
def build_detail(out, a):
    snap = a.get("snapshots") or []
    langs = a.get("langs") or []
    topics = "".join(
        f'<a class="tag" href="../../../index.html?q={esc(t)}">#{esc(t)}</a>'
        for t in (a.get("topics") or []))
    langbar = ""
    if langs:
        total = sum(l.get("bytes", 0) for l in langs) or 1
        seg = "".join(
            f'<div style="width:{(l.get("bytes", 0) / total * 100):.1f}%;'
            f'background:{LANG_COLORS.get(l["lang"], "#8b949e")}" '
            f'title="{esc(l["lang"])}"></div>' for l in langs)
        legend = "".join(
            f'<span><i style="background:{LANG_COLORS.get(l["lang"], "#8b949e")}"></i>'
            f'{esc(l["lang"])} {(l.get("bytes", 0) / total * 100):.1f}%</span>' for l in langs)
        langbar = f"""<section class="panel">
    <div class="panel-head"><h2>Composição por linguagem</h2></div>
    <div class="langbar">{seg}</div>
    <div class="legend">{legend}</div>
  </section>"""

    chart = ""
    if snap:
        chart = f"""<section class="panel">
    <div class="panel-head"><h2>Histórico de estrelas</h2><span class="muted">{len(snap)} leitura{"s" if len(snap) > 1 else ""} · {fmt(a.get("stars"))} agora</span></div>
    <canvas id="stars-chart"></canvas>
    {"<p class='muted chart-note'>Gráfico em construção — cada novo ciclo de coleta adiciona uma leitura e amplia a linha do tempo.</p>" if len(snap) < 2 else ""}
  </section>"""

    body = f"""
<a class="back" href="../../../index.html">← Voltar ao catálogo</a>
<section class="detail">
  <div class="detail-head">
    <div class="detail-title">
      {f'<img src="{esc(a["owner_avatar"])}" alt="" class="avatar">' if a.get("owner_avatar") else ""}
      <div>
        <h1>{esc(a.get("name"))}</h1>
        <div class="muted">{esc(a.get("owner"))} · {esc(a.get("full_name"))}</div>
      </div>
    </div>
    <div class="detail-actions">
      {apk_button(a, cls="btn primary apk-btn")}
      <a class="btn{"" if a.get("apk_url") else " primary"}" href="../../../downloads/app-hub.apk" download>⬇ Instalar o App Hub no Android</a>
      <a class="btn" href="{esc(a.get('html_url') or '#')}" target="_blank" rel="noopener">Abrir repositório no GitHub ↗</a>
    </div>
  </div>

  <p class="lead">{esc(a.get("description"))}</p>

  <div class="metrics">
    <div class="metric"><b>★ {fmt(a.get("stars"))}</b><span>estrelas</span></div>
    <div class="metric"><b>⑂ {fmt(a.get("forks"))}</b><span>forks</span></div>
    <div class="metric"><b>{esc(a.get("language") or "—")}</b><span>linguagem principal</span></div>
    <div class="metric"><b>{esc(a.get("license") or "—")}</b><span>licença</span></div>
    <div class="metric"><b>{esc((a.get("last_pushed") or "")[:10] or "—")}</b><span>último commit</span></div>
    <div class="metric"><b>{esc((a.get("first_seen") or "")[:10])}</b><span>no catálogo desde</span></div>
  </div>

  {f'<div class="tags">{topics}</div>' if topics else ""}
  {langbar}
  {chart}
</section>
<script>window.__APP__ = {json.dumps(a, ensure_ascii=False)};</script>
"""
    title = f"{a.get('full_name')} · GitHub App Hub"
    html = _base_html("../../../", title, body)
    path = os.path.join(out, "app", a["full_name"], "index.html")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


# ---------------------------------------------------------------- assets
SW_JS = """/* GitHub App Hub – static PWA service worker */
const CACHE = "gh-hub-static-v5";
const SHELL = ["./index.html", "./style.css", "./static_site.js", "./ai_site.js", "./manifest.json",
               "./icon-192.png", "./icon-512.png"];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).catch(() => {}).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  // rede primeiro, sem cache HTTP, para uma visita nunca ver catálogo velho
  const fresh = req.mode === "navigate" || url.pathname.endsWith(".json") || url.pathname.endsWith(".html");
  e.respondWith(
    fetch(req, fresh ? { cache: "no-store" } : undefined).then((res) => {
      if (res && res.ok) {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
      }
      return res;
    }).catch(() => caches.match(req, { ignoreSearch: true }).then((m) => {
      if (m) return m;
      if (req.mode === "navigate") return caches.match("./index.html");
      return new Response("", { status: 504, statusText: "offline" });
    }))
  );
});
"""


def build_assets(out):
    static_src = os.path.join(BASE, "static")
    for name in ("style.css", "icon-192.png", "icon-512.png", "apple-touch-icon.png"):
        shutil.copyfile(os.path.join(static_src, name), os.path.join(out, name))
    shutil.copyfile(os.path.join(static_src, "sw.js"), os.path.join(out, "sw.js"))
    # static manifest: relative paths so it works under /<repo>/ on GitHub Pages
    manifest = {
        "name": "GitHub App Hub", "short_name": "App Hub",
        "description": "Catálogo de aplicações open source do GitHub, atualizado automaticamente.",
        "start_url": "./index.html", "scope": "./", "display": "standalone",
        "background_color": "#0a0f1c", "theme_color": "#0a0f1c", "lang": "pt-BR",
        "icons": [
            {"src": "icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    shutil.copyfile(os.path.join(BASE, "static_site.js"), os.path.join(out, "static_site.js"))
    # service worker: network-first (o site reflete cada atualização do catálogo)
    with open(os.path.join(out, "sw.js"), "w", encoding="utf-8") as f:
        f.write(SW_JS)



# ---------------------------------------------------------------- compilado de IA
def build_ai(out, apk_map=None):
    """Gera a página compilada de IA (LLMs × Modelos de IA) a partir de ai_state.json."""
    from ai_ingest import CATEGORIES
    state_path = os.path.join(BASE, "ai_state.json")
    state = {"items": {}, "updated_at": None}
    if os.path.isfile(state_path):
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)

    raw = state.get("items", {})
    items_list = raw.values() if isinstance(raw, dict) else raw
    items = []
    for r in items_list:
        items.append({
            "full_name": r.get("full_name"),
            "name": r.get("name"),
            "owner": r.get("owner"),
            "description": r.get("description") or "",
            "html_url": r.get("html_url"),
            "owner_avatar": r.get("owner_avatar"),
            "language": r.get("language"),
            "license": r.get("license"),
            "topics": (r.get("topics") or [])[:8],
            "stars": r.get("stars") or 0,
            "forks": r.get("forks") or 0,
            "open_issues": r.get("open_issues") or 0,
            "created_at": r.get("created_at"),
            "pushed_at": r.get("pushed_at"),
            "apk_url": r.get("apk_url") or (apk_map or {}).get(r.get("full_name"), {}).get("apk_url"),
            "apk_name": r.get("apk_name") or (apk_map or {}).get(r.get("full_name"), {}).get("apk_name"),
            "apk_size": r.get("apk_size") or (apk_map or {}).get(r.get("full_name"), {}).get("apk_size"),
            "apk_version": r.get("apk_version") or (apk_map or {}).get(r.get("full_name"), {}).get("apk_version"),
            "group": r.get("group") or "model",
            "category": r.get("category") or "texto",
            "history": (r.get("history") or [])[-24:],
        })
    items.sort(key=lambda x: -(x.get("stars") or 0))

    llm_n = sum(1 for x in items if x["group"] == "llm")
    model_n = len(items) - llm_n
    payload = {
        "updated_at": state.get("updated_at"),
        "categories": CATEGORIES,
        "items": items,
    }

    body = f"""
<section class="hero">
  <div>
    <h1>Compilado de IA: LLMs e modelos de inteligência artificial</h1>
    <p>Modelos e ferramentas de IA coletados direto do GitHub, separados em dois grupos
       — LLMs e demais modelos de IA — e filtrados por tipo de tarefa. O acervo é
       reindexado a cada ciclo de coleta.</p>
  </div>
  <div class="stats">
    <div class="stat"><b>{llm_n}</b><span>LLMs catalogados</span></div>
    <div class="stat"><b>{model_n}</b><span>modelos de IA</span></div>
    <div class="stat"><b>{len(CATEGORIES)}</b><span>tipos diferentes</span></div>
  </div>
</section>

<div class="ai-tabs" role="tablist" aria-label="Grupos de modelos de IA">
  <button type="button" id="tab-llm" class="ai-tab active" role="tab" aria-selected="true"></button>
  <button type="button" id="tab-model" class="ai-tab" role="tab" aria-selected="false"></button>
</div>

<div class="field-block">
  <span class="field-label">Filtrar por tipo de modelo</span>
  <div class="ai-cats" id="ai-cats" role="group" aria-label="Filtrar por tipo de modelo"></div>
  <p class="muted" id="ai-cat-desc" style="margin:8px 0 16px"></p>
</div>

<section class="toolbar">
  <div class="field">
    <label for="ai-q">Buscar no compilado</label>
    <input id="ai-q" type="search" autocomplete="off" spellcheck="false"
           placeholder="Nome do modelo, descrição, tópico ou organização…"
           aria-label="Buscar no compilado de IA">
  </div>
  <div class="field">
    <span class="field-label">Ordenar por</span>
    <div class="seg" id="ai-sort" role="group" aria-label="Ordenar por">
      <button type="button" data-sort="stars" class="active">Mais estrelas</button>
      <button type="button" data-sort="updated">Atualizados recentemente</button>
      <button type="button" data-sort="new">Adicionados recentemente</button>
      <button type="button" data-sort="name">Nome (A–Z)</button>
    </div>
  </div>
</section>
<p class="muted" id="ai-count" role="status" aria-live="polite"></p>
<section class="grid" id="ai-grid"><!--PRERENDER_AI--></section>
<div style="text-align:center;margin-bottom:30px">
  <button type="button" class="btn" id="btn-more" hidden></button>
</div>

<div id="ai-modal" class="ai-modal" hidden>
  <div class="ai-modal-card panel">
    <div style="display:flex;justify-content:flex-end;margin-bottom:6px">
      <button type="button" id="ai-modal-close" class="btn tiny">Fechar ✕</button>
    </div>
    <div id="ai-modal-body"></div>
  </div>
</div>
"""
    extra_css = """
<style>
.ai-tabs{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:16px}
.ai-tab{background:var(--panel);color:var(--muted);border:1px solid var(--border);
  border-radius:12px;padding:12px 22px;font-size:16px;font-weight:600;cursor:pointer}
.ai-tab.active{color:var(--text);border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
.ai-tab .n{display:inline-block;margin-left:8px;font-size:13px;background:var(--panel-2);
  padding:1px 8px;border-radius:14px}
.ai-cats{display:flex;gap:8px;flex-wrap:wrap}
.ai-chip{background:var(--panel);color:var(--text);border:1px solid var(--border);
  border-radius:20px;padding:6px 12px;font-size:13px;cursor:pointer}
.ai-chip:hover{border-color:var(--cc, var(--accent))}
.ai-chip.active{color:var(--text);border-color:var(--cc, var(--accent));background:var(--panel-2)}
.ai-chip .n{color:var(--muted);font-size:11px;margin-left:4px}
.ai-modal{position:fixed;inset:0;background:rgba(0,0,0,.7);z-index:50;display:flex;
  align-items:center;justify-content:center;padding:16px}
.ai-modal[hidden]{display:none}
.ai-modal-card{max-width:680px;width:100%;max-height:90vh;overflow:auto;margin:0}
</style>
"""
    data_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/").replace("<!--", "<\\!--")
    body = f"<script>window.__AI_DATA__ = {data_json};</script>\n" + body
    html = _base_html("../", "Compilado de IA — LLMs e Modelos de IA · GitHub App Hub", body,
                      extra_head=extra_css, page="ai")
    html = html.replace("{_SELF_HEAL_JS}", _SELF_HEAL_JS)
    ia_dir = os.path.join(out, "ia")
    os.makedirs(ia_dir, exist_ok=True)
    with open(os.path.join(ia_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html.replace("{_SELF_HEAL_JS}", _SELF_HEAL_JS))

    os.makedirs(os.path.join(out, "data"), exist_ok=True)
    with open(os.path.join(out, "data", "ai.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))

    # a página já tem o payload inline (data_tag); só falta o script da interface
    script = '<script src="../ai_site.js"></script>'
    full_html = html.replace("</body>", script + "\n</body>")
    full_html = full_html.replace("{_SELF_HEAL_JS}", _SELF_HEAL_JS)
    with open(os.path.join(ia_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(full_html)
    shutil.copyfile(os.path.join(BASE, "ai_site.js"), os.path.join(out, "ai_site.js"))
    print(f"compilado de IA em {out}/ia/index.html: {len(items)} itens (LLMs={llm_n}, modelos={model_n})")


# ---------------------------------------------------------------- main
def build(out):
    db.init()
    out = os.path.abspath(out)
    keep_apk = os.path.join(out, "downloads", "app-hub.apk")
    # preserve an APK that already lives in docs/downloads (e.g. committed by CI)
    apk_backup = None
    if os.path.isfile(keep_apk):
        with open(keep_apk, "rb") as f:
            apk_backup = f.read()
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(os.path.dirname(keep_apk), exist_ok=True)
    src_apk = os.path.join(BASE, "android", "app", "build", "outputs", "apk", "release", "app-release.apk")
    if os.path.isfile(src_apk):
        shutil.copyfile(src_apk, keep_apk)
    elif apk_backup:
        with open(keep_apk, "wb") as f:
            f.write(apk_backup)
    os.makedirs(os.path.join(out, "data", "apps"), exist_ok=True)

    stats = db.stats()
    stats["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # full catalogue (all active apps) for the client-side search/sort
    apps = []
    offset = 0
    while True:
        batch, total = db.list_apps(sort="stars", limit=200, offset=offset)
        apps.extend(batch)
        offset += len(batch)
        if not batch or offset >= total:
            break
    for a in apps:
        a.pop("status", None)

    with open(os.path.join(out, "data", "apps.json"), "w", encoding="utf-8") as f:
        json.dump({"total": len(apps), "items": apps}, f, ensure_ascii=False)
    with open(os.path.join(out, "data", "stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False)

    for a in apps:
        detail = db.get_app(a["full_name"])
        if not detail:
            continue
        detail.pop("status", None)
        build_detail(out, detail)
        p = os.path.join(out, "data", "apps", f"{a['full_name']}.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(detail, f, ensure_ascii=False)

    build_index(out, stats, apps)
    build_assets(out)
    build_ai(out, apk_map={a["full_name"]: a for a in apps if a.get("apk_url")})
    prerender(out)
    # Jekyll must not process the site on GitHub Pages
    open(os.path.join(out, ".nojekyll"), "w").close()
    print(f"site estático em {out}: {len(apps)} apps, {stats.get('stars', 0)} estrelas")
    return out



# ---------------------------------------------------------------- render sem JS + auto-recuperação de CSS
_RENDER_GRID_JS = r"""
(function(){var R=window.__APPS__;if(!R)return;var A=Array.isArray(R)?R:(R.items||[]);var ROOT=window.__ROOT__||"./";
function f(n){return Number(n||0).toLocaleString("pt-BR");}
function e(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"})[c];});}
function card(a){var l=a.language?'<span class="tag lang" style="--c:'+((window.LANG_COLORS||{})[a.language]||"#888")+'">'+e(a.language)+'</span>':"";
var li=a.license?'<span class="muted">'+e(a.license)+'</span>':"";
var t=(a.topics||[]).slice(0,3).map(function(x){return '<span class="tag">#'+e(x)+'</span>';}).join("");
var d=(a.description||"");var dd=e(d.slice(0,160))+(d.length>160?"…":"");
var apkb=[a.apk_version,a.apk_size?(a.apk_size/1048576).toFixed(1).replace(".",",")+" MB":""].filter(Boolean).join(" · ");var apk=a.apk_url?'<a class="btn tiny apk-btn" href="'+e(a.apk_url)+'" download rel="noopener" title="Baixar o APK deste programa'+(apkb?' ('+e(apkb)+')':'')+'">⬇ Instalar APK'+(apkb?' '+e(apkb):'')+'</a>':"";
return '<article class="card"><a class="card-top" href="'+ROOT+'downloads/app-hub.apk" download title="Instalar o App Hub no Android">'+(a.owner_avatar?'<img src="'+e(a.owner_avatar)+'" alt="" loading="lazy">':"")+'<div><h3>'+e(a.name)+'</h3><div class="muted">'+e(a.owner)+'/'+e(a.name)+'</div></div></a><p class="desc">'+dd+'</p><div class="tags">'+l+t+'</div><div class="card-foot"><span title="estrelas">★ '+f(a.stars)+'</span><span title="forks">⑂ '+f(a.forks)+'</span>'+li+'<span class="spacer"></span>'+apk+'<a class="btn tiny" href="'+ROOT+'app/'+e(a.full_name)+'/index.html">Ver detalhes</a><a class="btn tiny" href="'+e(a.html_url)+'" target="_blank" rel="noopener">Ver no GitHub ↗</a></div></article>';}
var s=(A.slice().sort(function(x,y){return (y.stars||0)-(x.stars||0);}));var g=document.getElementById("grid");
if(g){g.innerHTML=s.map(card).join("");}
var rc=document.getElementById("result-count");if(rc)rc.textContent=f(s.length)+" aplicações no catálogo";
})();"""

_RENDER_MODEL_JS = r"""
(function(){try{var D=window.__AI_DATA__;if(!D||!D.items)return;var CC={texto:"#2f81f7",codigo:"#3fb950",vlm:"#bc8cff",slm:"#39c5cf",imagem:"#f778ba",visao:"#58a6ff",audio:"#d29922",video:"#ff7b72",embeddings:"#a5d6ff",rl:"#56d364"};
function f(n){return Number(n||0).toLocaleString("pt-BR");}
function e(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"})[c];});}
var items=D.items.filter(function(x){return x.group==="llm";}).sort(function(a,b){return (b.stars||0)-(a.stars||0);});
function card(x){var l=x.language?'<span class="tag lang" style="--c:'+((window.LANG_COLORS||{})[x.language]||"#888")+'">'+e(x.language)+'</span>':"";
var lab=(D.categories[x.category]||{}).label||x.category;var col=CC[x.category]||"#2f81f7";
var t=(x.topics||[]).slice(0,3).map(function(z){return '<span class="tag">#'+e(z)+'</span>';}).join("");
var d=(x.description||"");var dd=e(d.slice(0,170))+(d.length>170?"…":"");
var apkb=[x.apk_version,x.apk_size?(x.apk_size/1048576).toFixed(1).replace(".",",")+" MB":""].filter(Boolean).join(" · ");var apk=x.apk_url?'<a class="btn tiny apk-btn" href="'+e(x.apk_url)+'" download rel="noopener" title="Baixar o APK deste programa'+(apkb?' ('+e(apkb)+')':'')+'">⬇ Instalar APK'+(apkb?' '+e(apkb):'')+'</a>':"";
return '<article class="card" data-fn="'+e(x.full_name)+'"><a class="card-top" href="'+ROOT+'downloads/app-hub.apk" download title="Instalar o App Hub no Android">'+(x.owner_avatar?'<img src="'+e(x.owner_avatar)+'" alt="" loading="lazy">':"")+'<div><h3>'+e(x.name)+'</h3><div class="muted">'+e(x.owner)+'</div></div></a><p class="desc">'+dd+'</p><div class="tags"><span class="tag" style="color:'+col+';border-color:'+col+'">'+e(lab)+'</span>'+l+t+'</div><div class="card-foot"><span title="estrelas">★ '+f(x.stars)+'</span><span title="forks">⑂ '+f(x.forks)+'</span><span class="spacer"></span>'+apk+'<button class="btn tiny ai-detail-btn" type="button" data-fn="'+e(x.full_name)+'">Ver detalhes</button><a class="btn tiny" href="'+e(x.html_url)+'" target="_blank" rel="noopener">Ver no GitHub ↗</a></div></article>';}
var g=document.getElementById("ai-grid");if(g)g.innerHTML=items.map(card).join("");
var c=document.getElementById("ai-count");if(c)c.textContent=f(items.length)+" LLMs encontrados";
}catch(__e){console.error(__e);}})();"""


def prerender(out):
    """Pré-renderiza os cartões no HTML para a página funcionar mesmo sem JavaScript.

    Lê data/apps.json e data/ai.json (mesmos dados do front-end) e gera os
    cartões em Python; também anexa o script do renderizador com o payload
    inline (para funcionar sem serviço de dados, ex.: file://).
    """
    out = os.path.abspath(out)
    home_cards = ai_cards = ""
    dp = os.path.join(out, "data", "apps.json")
    if os.path.isfile(dp):
        with open(dp, encoding="utf-8") as f:
            d = json.load(f)
        items = d.get("items", []) if isinstance(d, dict) else d
        items = sorted(items, key=lambda a: -(a.get("stars") or 0))
        home_cards = "".join(_card(a) for a in items)
        if not home_cards:
            home_cards = '<p class="empty">Nenhuma aplicação ainda.</p>'
    ap = os.path.join(out, "data", "ai.json")
    if os.path.isfile(ap):
        with open(ap, encoding="utf-8") as f:
            d = json.load(f)
        items = [x for x in d.get("items", []) if x.get("group") == "llm"]
        items = sorted(items, key=lambda x: -(x.get("stars") or 0))
        ai_cards = "".join(_ai_card(x, d.get("categories", {})) for x in items)

    targets = (
        ("index.html", "<!--PRERENDER_GRID-->", "data/apps.json", "__APPS__", _RENDER_GRID_JS, home_cards),
        ("ia/index.html", "<!--PRERENDER_AI-->", "data/ai.json", "__AI_DATA__", _RENDER_MODEL_JS, ai_cards),
    )
    for page, marker, data_file, key, renderer, cards in targets:
        fp = os.path.join(out, page)
        if not os.path.isfile(fp):
            continue
        h = open(fp, encoding="utf-8").read()
        if marker in h:
            h = h.replace(marker, cards, 1)
        dp = os.path.join(out, data_file)
        data = json.load(open(dp, encoding="utf-8")) if os.path.isfile(dp) else {"items": []}
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        payload = payload.replace("</", "<\\/").replace("<!--", "<\\!--")
        close = h.rfind("</body>")
        if close < 0:
            continue
        pre = ("window." + key + "=window." + key + "||" + payload + ";" if key == "__APPS__" else
               "if(!window." + key + "){window." + key + "=" + payload + ";}")
        snip = "<script>" + pre + renderer + "</script>"
        h = h[:close] + snip + "\n" + h[close:]
        open(fp, "w", encoding="utf-8").write(h)


def _ai_card(x, cats):
    """Cartão da página de IA (mesmo markup do ai_site.js)."""
    colors = {"texto": "#2f81f7", "codigo": "#3fb950", "vlm": "#bc8cff", "slm": "#39c5cf",
              "imagem": "#f778ba", "visao": "#58a6ff", "audio": "#d29922", "video": "#ff7b72",
              "embeddings": "#a5d6ff", "rl": "#56d364"}
    lang = (f'<span class="tag lang" style="--c:{LANG_COLORS.get(x.get("language"), "#888")}">'
            f'{esc(x.get("language"))}</span>' if x.get("language") else "")
    lab = (cats.get(x.get("category")) or {}).get("label") or x.get("category") or ""
    col = colors.get(x.get("category"), "#2f81f7")
    topics = "".join(f'<span class="tag">#{esc(t)}</span>' for t in (x.get("topics") or [])[:3])
    desc = x.get("description") or ""
    dd = esc(desc[:170]) + ("…" if len(desc) > 170 else "")
    av = (f'<img src="{esc(x["owner_avatar"])}" alt="" loading="lazy">' if x.get("owner_avatar") else "")
    return (f'<article class="card" data-fn="{esc(x.get("full_name"))}">'
            f'<a class="card-top" href="../downloads/app-hub.apk" download title="Instalar o App Hub no Android">{av}'
            f'<div><h3>{esc(x.get("name"))}</h3><div class="muted">{esc(x.get("owner"))}</div></div></a>'
            f'<p class="desc">{dd}</p><div class="tags"><span class="tag" style="color:{col};border-color:{col}">'
            f'{esc(lab)}</span>{lang}{topics}</div>'
            f'<div class="card-foot"><span title="estrelas">★ {fmt(x.get("stars"))}</span>'
            f'<span title="forks">⑂ {fmt(x.get("forks"))}</span><span class="spacer"></span>'
            f'{apk_button(x)}'
            f'<button class="btn tiny ai-detail-btn" type="button" data-fn="{esc(x.get("full_name"))}">Ver detalhes</button>'
            f'<a class="btn tiny" href="{esc(x.get("html_url"))}" target="_blank" rel="noopener">Ver no GitHub ↗</a>'
            f'</div></article>')


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(BASE, "docs"))
    ap.add_argument("--ai-only", action="store_true", help="gera apenas a página de IA")
    args = ap.parse_args()
    if args.ai_only:
        build_ai(args.out)
    else:
        build(args.out)
