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


def _read_app_version():
    """Read versionName and versionCode from android/app/build.gradle (single source of truth)."""
    ver, code = "1.3.0", "4"
    gradle = os.path.join(BASE, "android", "app", "build.gradle")
    if os.path.isfile(gradle):
        try:
            with open(gradle, encoding="utf-8") as f:
                txt = f.read()
            m_ver = re.search(r'versionName\s+"([^"]+)"', txt)
            m_code = re.search(r'versionCode\s+(\d+)', txt)
            if m_ver:
                ver = m_ver.group(1).strip()
            if m_code:
                code = m_code.group(1).strip()
        except Exception:
            pass
    return ver, code


APP_VERSION, APP_VERSION_CODE = _read_app_version()

DEFAULT_SITE_CONFIG = {
    "site_name": "GitHub App Hub",
    "site_url": "https://leonardogomessantoslaina.github.io/gh-app-hub/",
    "custom_domain": "",
    "contact_email": "leonardogomeslaina@gmail.com",
    "pix_key": "",
    "pix_name": "Leonardo Gomes",
    "sponsors_url": "https://github.com/sponsors/leonardogomessantoslaina",
    "kofi_url": "",
    "adsense_client": "",
    "google_verification_file": "",
}


def load_site_config():
    """Load site_config.json (domain, SEO base URL, Pix/Sponsors, optional AdSense)."""
    cfg = dict(DEFAULT_SITE_CONFIG)
    p = os.path.join(BASE, "site_config.json")
    try:
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if k in cfg and isinstance(v, str):
                        cfg[k] = v.strip()
    except Exception:
        pass
    return cfg


def site_base_url(cfg=None):
    """Canonical HTTPS base URL ending with '/' (prefers custom_domain when set)."""
    c = cfg or load_site_config()
    dom = (c.get("custom_domain") or "").strip().strip("/")
    if dom:
        dom = dom.replace("https://", "").replace("http://", "").split("/")[0]
        return f"https://{dom}/"
    base = (c.get("site_url") or DEFAULT_SITE_CONFIG["site_url"]).strip()
    if not base.startswith(("http://", "https://")):
        base = "https://" + base
    return base.rstrip("/") + "/"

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


def safe_http_url(url):
    """Allow only http(s) URLs for external links such as repository homepages."""
    u = (url or "").strip()
    if u.startswith(("https://", "http://")):
        return u
    return ""


def fmt_date_br(iso):
    """Format an ISO date/timestamp as DD/MM/AAAA (empty when invalid)."""
    s = (iso or "").strip()
    if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return ""


def _is_web_app(a):
    """True when the repo has a non-GitHub homepage or web/PWA topics."""
    u = safe_http_url(a.get("homepage"))
    if u:
        low = u.lower()
        if not ("github.com/" in low and "github.io" not in low):
            return True
    topics = {str(t).lower() for t in (a.get("topics") or [])}
    return bool(topics & _WEB_TOPICS)


def platform_installers(a):
    """Return dict of best detected installers per OS: android, windows, linux, macos."""
    import github_api as gh_mod
    out = {}
    if a.get("apk_url"):
        out["android"] = {
            "name": a.get("apk_name") or "app.apk",
            "size": a.get("apk_size") or 0,
            "url": a.get("apk_url"),
            "fmt": "APK",
            "version": a.get("apk_version") or a.get("release_tag") or "",
        }
    desktop = gh_mod.pick_platform_assets(a.get("release_assets") or [])
    ver = a.get("release_tag") or a.get("apk_version") or ""
    for os_key, asset in desktop.items():
        item = dict(asset)
        item["version"] = ver
        out[os_key] = item
    return out


def install_mode(a):
    """Primary access/install mode for card badges: 'apk' | 'web' | 'cli'."""
    if a.get("apk_url"):
        return "apk"
    if _is_web_app(a):
        return "web"
    return "cli"


OS_SVGS = {
    "android": '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" fill="#3DDC84" aria-hidden="true"><path d="M17.6 9.48l1.84-3.18a.48.48 0 0 0-.17-.65.48.48 0 0 0-.65.17l-1.87 3.23A11.43 11.43 0 0 0 12 8c-1.74 0-3.36.4-4.75 1.05L5.38 5.82a.48.48 0 0 0-.65-.17.48.48 0 0 0-.17.65L6.4 9.48A10.78 10.78 0 0 0 1 18h22a10.78 10.78 0 0 0-5.4-8.52zM7 15.25a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5zm10 0a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5z"/></svg>',
    "windows": '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="2" width="9.5" height="9.5" fill="#F25022"/><rect x="12.5" y="2" width="9.5" height="9.5" fill="#7FBA00"/><rect x="2" y="12.5" width="9.5" height="9.5" fill="#00A4EF"/><rect x="12.5" y="12.5" width="9.5" height="9.5" fill="#FFB900"/></svg>',
    "linux": '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path fill="#1e293b" d="M12 2c-2.6 0-4.2 1.8-4.2 4.5 0 1.4.2 2.4-.5 3.6-1 1.7-2.6 3.5-2.6 6 0 2.3 1.7 4 4.1 4.4h6.4c2.4-.4 4.1-2.1 4.1-4.4 0-2.5-1.6-4.3-2.6-6-.7-1.2-.5-2.2-.5-3.6C16.2 3.8 14.6 2 12 2z"/><ellipse cx="12" cy="14.6" rx="4" ry="4.6" fill="#ffffff"/><circle cx="10.4" cy="6.2" r="1.1" fill="#ffffff"/><circle cx="13.6" cy="6.2" r="1.1" fill="#ffffff"/><circle cx="10.5" cy="6.2" r=".5" fill="#0f172a"/><circle cx="13.5" cy="6.2" r=".5" fill="#0f172a"/><path fill="#f59e0b" d="M10.2 8.2c1.1.9 2.5.9 3.6 0-.5-.7-1.1-1-1.8-1s-1.3.3-1.8 1z"/><ellipse cx="8.6" cy="20.2" rx="2.4" ry="1.2" fill="#f59e0b"/><ellipse cx="15.4" cy="20.2" rx="2.4" ry="1.2" fill="#f59e0b"/></svg>',
    "macos": '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M18.71 19.5c-.83 1.24-1.71 2.45-3.05 2.47-1.34.03-1.77-.79-3.29-.79-1.53 0-2 .77-3.27.82-1.31.05-2.3-1.32-3.14-2.53C4.25 17 2.94 12.45 4.7 9.39c.87-1.52 2.43-2.48 4.12-2.51 1.28-.02 2.5.87 3.29.87.78 0 2.26-1.07 3.81-.91.65.03 2.47.26 3.64 1.98-.09.06-2.17 1.28-2.15 3.81.03 3.02 2.65 4.03 2.68 4.04-.03.07-.42 1.44-1.38 2.83M15.96 6.32c.67-.81 1.12-1.94 1-3.07-.96.04-2.13.64-2.82 1.45-.62.71-1.16 1.86-1.01 2.96 1.07.08 2.16-.54 2.83-1.34z"/></svg>',
}


def apk_badge(a):
    """Subtle 'APK' tag on listing cards; '' when the app has no known APK."""
    if not a.get("apk_url"):
        return ""
    bits = [b for b in (a.get("apk_version"), fmt_size(a.get("apk_size"))) if b]
    tip = "Possui instalador Android (APK) — abra a página para baixar" + (f" ({' · '.join(bits)})" if bits else "")
    return f'<span class="tag apk-tag" title="{esc(tip)}">{OS_SVGS["android"]} APK</span>'


_DESKTOP_BADGE_META = (
    ("windows", "win-tag", f'{OS_SVGS["windows"]} Microsoft', "Possui instalador para Microsoft"),
    ("linux", "linux-tag", f'{OS_SVGS["linux"]} Linux', "Possui instalador para Linux"),
    ("macos", "mac-tag", f'{OS_SVGS["macos"]} macOS', "Possui instalador para macOS"),
)


def desktop_badges_html(a):
    """OS badges for Microsoft Windows, Linux, and macOS when release installers exist."""
    inst = platform_installers(a)
    parts = []
    for key, cls, label, tip_base in _DESKTOP_BADGE_META:
        item = inst.get(key)
        if not item:
            continue
        bits = [b for b in (item.get("fmt"), fmt_size(item.get("size"))) if b]
        tip = f"{tip_base} ({' · '.join(bits)}) — abra a página para baixar" if bits else tip_base
        parts.append(f'<span class="tag {cls}" title="{esc(tip)}">{label}</span>')
    return "".join(parts)


def install_mode_badge(a):
    """Clear badges on every card indicating Android APK, Windows, Linux, macOS, Web, or CLI."""
    parts = []
    if a.get("apk_url"):
        parts.append(apk_badge(a))
    desk = desktop_badges_html(a)
    if desk:
        parts.append(desk)
    if not a.get("apk_url") and _is_web_app(a):
        parts.append('<span class="tag web-tag" title="Acesso pelo navegador (Web / PWA) — funciona em qualquer sistema">🌐 Web (Navegador)</span>')
    if not parts:
        parts.append('<span class="tag cli-tag" title="Instalação e uso via linha de comando (terminal / PowerShell / Termux)">&gt;_ Linha de comando</span>')
    return "".join(parts)


def apk_button(a, cls="btn primary apk-btn", elem_id="", with_name=False):
    """Download button for the app's own APK (used inside the detail page)."""
    if not a.get("apk_url"):
        return ""
    bits = [b for b in (a.get("apk_version"), fmt_size(a.get("apk_size"))) if b]
    name = (a.get("name") or "").strip()
    base = f"⬇ Baixar APK de {name}" if (with_name and name) else "⬇ Baixar APK"
    label = base + (f" ({' · '.join(bits)})" if (bits and not with_name) else "")
    title = f"Baixar o APK de {name or 'deste programa'}" + (f" ({' · '.join(bits)})" if bits else "")
    id_attr = f' id="{esc(elem_id)}"' if elem_id else ""
    return (f'<a class="{cls}"{id_attr} href="{esc(a["apk_url"])}" download rel="noopener" '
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
    """Faixa compacta que leva à instalação do app Android (HTML estático)."""
    return (f'<section class="apk-banner">'
            f'<p><b>App Hub no Android</b>'
            f'<span class="apk-banner-sub"> · offline e alertas de releases</span></p>'
            f'<a class="btn primary tiny" href="{root}downloads/app-hub.apk" download>⬇ APK</a>'
            f'</section>')


def _support_dialog_html(cfg):
    """Modal nativo 'Apoiar o projeto' (Pix, GitHub Sponsors, Ko-fi, Anunciar/Destacar)."""
    email = (cfg.get("contact_email") or "").strip()
    pix_key = (cfg.get("pix_key") or "").strip()
    pix_name = (cfg.get("pix_name") or "GitHub App Hub").strip()
    sponsors = safe_http_url(cfg.get("sponsors_url"))
    kofi = safe_http_url(cfg.get("kofi_url"))

    if pix_key:
        pix_block = (
            f'<div class="support-card">'
            f'<div class="support-card-head"><strong>💚 Pix (Brasil · instantâneo)</strong>'
            f'<span class="muted">{esc(pix_name)}</span></div>'
            f'<div class="support-pix-row">'
            f'<code id="support-pix-key" class="support-pix-code">{esc(pix_key)}</code>'
            f'<span class="copy">'
            f'<button type="button" class="btn tiny primary copy-button" command="--copy" commandfor="support-pix-key">Copiar chave</button>'
            f'<span class="copy-tip" role="status"></span>'
            f'</span>'
            f'</div>'
            f'</div>'
        )
    else:
        pix_block = (
            '<div class="support-card">'
            '<div class="support-card-head"><strong>💚 Pix (Brasil)</strong>'
            '<span class="muted">Em breve</span></div>'
            '<p class="muted" style="margin:6px 0 0;font-size:.86rem">'
            'Quer contribuir via Pix? Envie um e-mail pelo botão de contato abaixo ou apoie via GitHub Sponsors.'
            '</p>'
            '</div>'
        )

    links = []
    if sponsors:
        links.append(f'<a class="btn primary tiny" href="{esc(sponsors)}" target="_blank" rel="noopener">💖 GitHub Sponsors ↗</a>')
    if kofi:
        links.append(f'<a class="btn tonal tiny" href="{esc(kofi)}" target="_blank" rel="noopener">☕ Apoiar no Ko-fi ↗</a>')
    links.append('<a class="btn tonal tiny" href="https://github.com/leonardogomessantoslaina/gh-app-hub" target="_blank" rel="noopener">⭐ Dar estrela no GitHub ↗</a>')
    if email:
        ad_href = f"mailto:{email}?subject=Parceria%20ou%20Destaque%20no%20GitHub%20App%20Hub"
        links.append(f'<a class="btn tiny" href="{esc(ad_href)}">📢 Anunciar / Destacar app</a>')
    actions_html = "".join(links)

    return f"""<dialog id="support-dialog" class="about-dialog" closedby="any" aria-labelledby="support-dialog-title">
  <div class="about-head">
    <div class="about-head-title">
      <span class="logo" aria-hidden="true">❤️</span>
      <h1 id="support-dialog-title">Apoiar o GitHub App Hub</h1>
    </div>
    <button type="button" class="icon-btn notif-close" command="close" commandfor="support-dialog" aria-label="Fechar janela Apoiar" autofocus>✕</button>
  </div>
  <div class="about-body">
    <p>O <strong>GitHub App Hub</strong> é 100% gratuito e open source. Seu apoio ajuda a manter o catálogo atualizado automaticamente a cada 30 minutos, novos recursos no app Android e o domínio próprio no ar.</p>
    {pix_block}
    <div class="support-actions">{actions_html}</div>
  </div>
  <div class="about-foot">
    <span class="muted" style="font-size:.82rem;margin-right:auto">Obrigado por apoiar software livre!</span>
    <button type="button" class="btn tiny primary" command="close" commandfor="support-dialog">Fechar</button>
  </div>
</dialog>"""


def _base_html(root, title, body, extra_head="", extra_script="", page="catalog", banner=True, is_home=False,
               description="", canonical_path="", og_image="", json_ld=None):
    cfg = load_site_config()
    site = site_base_url(cfg)
    abs_root = site + root[2:] if root.startswith("./") else site
    site_name = cfg.get("site_name") or "GitHub App Hub"
    meta_desc = (description or "Loja open source de aplicativos do GitHub para Android (APK), Microsoft, Linux, macOS, Web e IA — atualizada automaticamente.").strip()
    if len(meta_desc) > 165:
        meta_desc = meta_desc[:162].rstrip() + "…"
    canon_rel = canonical_path.lstrip("/") if canonical_path else ""
    canonical_url = site + canon_rel
    og_img = safe_http_url(og_image) or (site + "icon-512.png")

    seo_tags = (
        f'<meta name="description" content="{esc(meta_desc)}">\n'
        f'<link rel="canonical" href="{esc(canonical_url)}">\n'
        f'<meta property="og:site_name" content="{esc(site_name)}">\n'
        f'<meta property="og:locale" content="pt_BR">\n'
        f'<meta property="og:type" content="website">\n'
        f'<meta property="og:title" content="{esc(title)}">\n'
        f'<meta property="og:description" content="{esc(meta_desc)}">\n'
        f'<meta property="og:url" content="{esc(canonical_url)}">\n'
        f'<meta property="og:image" content="{esc(og_img)}">\n'
        f'<meta name="twitter:card" content="summary">\n'
        f'<meta name="twitter:title" content="{esc(title)}">\n'
        f'<meta name="twitter:description" content="{esc(meta_desc)}">\n'
        f'<meta name="twitter:image" content="{esc(og_img)}">\n'
    )
    if json_ld:
        ld_txt = json.dumps(json_ld, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        seo_tags += f'<script type="application/ld+json">{ld_txt}</script>\n'
    ads_client = (cfg.get("adsense_client") or "").strip()
    if ads_client.startswith("ca-pub-"):
        seo_tags += (
            f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={esc(ads_client)}" '
            f'crossorigin="anonymous"></script>\n'
        )

    if is_home:
        nav_desktop = (
            f'<button type="button" class="nav-tab active" data-tab="explore" aria-current="page">🧭 Explorar</button>'
            f'<button type="button" class="nav-tab" data-tab="charts">🏆 Top Charts</button>'
            f'<a href="{root}ia/index.html">✨ IA</a>'
            f'<a href="{root}cursos-ia/index.html">🎓 Cursos IA</a>'
            f'<button type="button" class="nav-tab" data-tab="library">📚 Biblioteca <span class="nav-badge" id="nav-fav-badge" hidden></span></button>'
        )
        nav_bottom = (
            f'<button type="button" class="bnav-item active" data-tab="explore" aria-current="page">'
            f'<span class="bnav-ico" aria-hidden="true">🧭</span><span class="bnav-lbl">Explorar</span></button>'
            f'<button type="button" class="bnav-item" data-tab="charts">'
            f'<span class="bnav-ico" aria-hidden="true">🏆</span><span class="bnav-lbl">Top Charts</span></button>'
            f'<a class="bnav-item" href="{root}ia/index.html">'
            f'<span class="bnav-ico" aria-hidden="true">✨</span><span class="bnav-lbl">IA</span></a>'
            f'<a class="bnav-item" href="{root}cursos-ia/index.html">'
            f'<span class="bnav-ico" aria-hidden="true">🎓</span><span class="bnav-lbl">Cursos IA</span></a>'
            f'<button type="button" class="bnav-item" data-tab="library">'
            f'<span class="bnav-ico" aria-hidden="true">📚</span><span class="bnav-lbl">Biblioteca</span>'
            f'<span class="bnav-badge" id="bnav-fav-badge" hidden></span></button>'
        )
    else:
        ai_curr = ' class="active" aria-current="page"' if page == "ai" else ""
        b_ai_curr = ' active" aria-current="page' if page == "ai" else ""
        co_curr = ' class="active" aria-current="page"' if page == "courses" else ""
        b_co_curr = ' active" aria-current="page' if page == "courses" else ""
        nav_desktop = (
            f'<a href="{root}index.html">🧭 Explorar</a>'
            f'<a href="{root}index.html?tab=charts">🏆 Top Charts</a>'
            f'<a href="{root}ia/index.html"{ai_curr}>✨ IA</a>'
            f'<a href="{root}cursos-ia/index.html"{co_curr}>🎓 Cursos IA</a>'
            f'<a href="{root}index.html?tab=library">📚 Biblioteca <span class="nav-badge" id="nav-fav-badge" hidden></span></a>'
        )
        nav_bottom = (
            f'<a class="bnav-item" href="{root}index.html">'
            f'<span class="bnav-ico" aria-hidden="true">🧭</span><span class="bnav-lbl">Explorar</span></a>'
            f'<a class="bnav-item" href="{root}index.html?tab=charts">'
            f'<span class="bnav-ico" aria-hidden="true">🏆</span><span class="bnav-lbl">Top Charts</span></a>'
            f'<a class="bnav-item{b_ai_curr}" href="{root}ia/index.html">'
            f'<span class="bnav-ico" aria-hidden="true">✨</span><span class="bnav-lbl">IA</span></a>'
            f'<a class="bnav-item{b_co_curr}" href="{root}cursos-ia/index.html">'
            f'<span class="bnav-ico" aria-hidden="true">🎓</span><span class="bnav-lbl">Cursos IA</span></a>'
            f'<a class="bnav-item" href="{root}index.html?tab=library">'
            f'<span class="bnav-ico" aria-hidden="true">📚</span><span class="bnav-lbl">Biblioteca</span>'
            f'<span class="bnav-badge" id="bnav-fav-badge" hidden></span></a>'
        )

    layout_btn = (
        '<button id="btn-layout" type="button" class="icon-btn" title="Alternar entre Lista e Grade" '
        'aria-label="Alternar visualização entre lista e grade">☰</button>'
        if (is_home or page == "ai") else ""
    )

    preload_home = '<link rel="preload" as="fetch" href="./data/apps-index.json" crossorigin>\n' if is_home else ""

    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<script>try{{var _cs=localStorage.getItem("color-scheme");if(_cs==="light"||_cs==="dark")document.querySelector('meta[name="color-scheme"]').content=_cs;}}catch(e){{}}</script>
<title>{esc(title)}</title>
{seo_tags}<link rel="preconnect" href="https://avatars.githubusercontent.com" crossorigin>
{preload_home}<link rel="stylesheet" href="{root}style.css?v=29" onerror="this.onerror=null;this.href='{abs_root}style.css?v=29'">
<link rel="manifest" href="{root}manifest.json">
<meta name="theme-color" content="#0c0f14">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="App Hub">
<link rel="icon" type="image/png" sizes="192x192" href="{root}icon-192.png">
<link rel="apple-touch-icon" href="{root}apple-touch-icon.png">
{extra_head}
</head>
<body>
<header class="topbar">
  <a class="brand" href="{root}index.html"><span class="logo" aria-hidden="true">◈</span> App Hub</a>
  <nav aria-label="Navegação principal">
    {nav_desktop}
  </nav>
  <div class="topbar-right">
    {layout_btn}
    <select id="lang-switch" class="lang-switch" aria-label="Idioma / Language / Idioma" title="Idioma (PT / EN / ES)">
      <option value="pt">PT</option>
      <option value="en">EN</option>
      <option value="es">ES</option>
    </select>
    <button id="btn-notif" type="button" class="icon-btn notif-btn" popovertarget="notif-panel" aria-controls="notif-panel" aria-expanded="false" title="Notificações e novidades" aria-label="Notificações e novidades">
      <span aria-hidden="true">🔔</span>
      <span class="notif-badge" id="notif-badge" hidden></span>
    </button>
    <button id="btn-theme" type="button" class="icon-btn" title="Alternar tema claro/escuro" aria-label="Alternar tema claro e escuro">
      <span class="theme-light-label" aria-hidden="true">☀️</span>
      <span class="theme-dark-label" aria-hidden="true">🌙</span>
    </button>
    <button id="btn-auth" type="button" class="btn tiny tonal auth-btn" command="show-modal" commandfor="auth-dialog" title="Entrar com Google, GitHub ou E-mail" aria-label="Entrar na sua conta">
      <span aria-hidden="true">👤</span><span class="auth-btn-label">Entrar</span>
    </button>
    <a class="btn tiny tonal apk-topbar-btn" href="{root}downloads/index.html" title="Baixar o App Hub para Android (APK) e Microsoft Windows (.exe)">⬇ Downloads</a>
    <button id="btn-install" type="button" class="btn tiny" hidden title="Instalar este site como aplicativo">Instalar</button>
  </div>
</header>
<section id="notif-panel" class="notif-panel" popover="auto" role="region" aria-label="Notificações e novidades">
  <div class="notif-head">
    <strong>Notificações</strong>
    <div class="notif-head-actions">
      <button type="button" class="btn tiny" id="notif-mark-read" hidden>Marcar lidas</button>
      <button type="button" class="icon-btn notif-close" id="notif-close" popovertarget="notif-panel" popovertargetaction="hide" aria-label="Fechar notificações">✕</button>
    </div>
  </div>
  <div id="notif-body" class="notif-body">
    <p class="muted notif-loading">Carregando novidades…</p>
  </div>
</section>
<main>
<div id="app-update-banner" class="app-update-banner" role="region" aria-label="Atualização do App Hub" hidden></div>
{_apk_banner(root) if banner else ""}
{body}
</main>
<footer>
  <div class="footer-left">
    <strong>GitHub App Hub</strong>
    <span class="ver-pill" id="app-version">v{esc(APP_VERSION)}</span>
    <span aria-hidden="true">·</span>
    <span>Loja open source para Android, Microsoft, Linux e macOS</span>
  </div>
  <div class="footer-right">
    <button type="button" class="footer-link footer-support" id="btn-support" command="show-modal" commandfor="support-dialog">❤️ Apoiar</button>
    <a class="footer-link" href="{root}cursos-ia/index.html">🎓 Cursos IA</a>
    <a class="footer-link" href="{root}downloads/index.html">⬇️ Downloads</a>
    <a class="footer-link" href="{root}colecoes/index.html">📚 Coleções</a>
    <button type="button" class="footer-link" id="btn-about" command="show-modal" commandfor="about-dialog">ℹ️ Sobre</button>
    <a class="footer-link" href="{root}privacidade/index.html">Privacidade</a>
    <a class="footer-link" href="{root}termos/index.html">Termos</a>
    <a class="footer-link" href="https://github.com/leonardogomessantoslaina/gh-app-hub" target="_blank" rel="noopener">GitHub ↗</a>
    <span id="gen-at"></span>
  </div>
</footer>
<dialog id="about-dialog" class="about-dialog" closedby="any" aria-labelledby="about-dialog-title">
  <div class="about-head">
    <div class="about-head-title">
      <span class="logo" aria-hidden="true">◈</span>
      <h1 id="about-dialog-title">Sobre o GitHub App Hub</h1>
      <span class="ver-pill">v{esc(APP_VERSION)}</span>
    </div>
    <button type="button" class="icon-btn notif-close" command="close" commandfor="about-dialog" aria-label="Fechar janela Sobre" autofocus>✕</button>
  </div>
  <div class="about-body">
    <p>O <strong>GitHub App Hub</strong> é uma loja open source que descobre, organiza e monitora automaticamente aplicativos publicados no GitHub, com download direto de instaladores oficiais para <strong>Android (APK)</strong>, <strong>Microsoft</strong>, <strong>Linux</strong> e <strong>macOS</strong>, além de apps <strong>Web (PWA)</strong>, ferramentas de terminal e compilado de <strong>IA (LLMs e Modelos)</strong>.</p>
    <dl class="about-facts">
      <div class="about-fact">
        <dt>Versão da aplicação</dt>
        <dd>v{esc(APP_VERSION)} (build {esc(APP_VERSION_CODE)})</dd>
      </div>
      <div class="about-fact">
        <dt>Plataformas</dt>
        <dd>Android · Microsoft · Linux · macOS · Web</dd>
      </div>
      <div class="about-fact">
        <dt>Atualização do catálogo</dt>
        <dd>Automática a cada 30 min (GitHub Actions)</dd>
      </div>
      <div class="about-fact">
        <dt>Última sincronização</dt>
        <dd id="about-gen-at">Carregando…</dd>
      </div>
      <div class="about-fact" style="grid-column:1/-1">
        <dt>Acervo atual</dt>
        <dd id="about-catalog-stats">Catálogo em constante crescimento direto do GitHub</dd>
      </div>
    </dl>
    <ul class="about-features">
      <li><strong>Downloads diretos:</strong> instaladores oficiais vindos diretamente das releases de cada repositório.</li>
      <li><strong>Instalador temporário no Android:</strong> os arquivos <code>.apk</code> são excluídos automaticamente após instalar ou atualizar para não ocupar espaço no celular.</li>
      <li><strong>Destaque inteligente:</strong> reconhece seu sistema operacional e destaca o instalador compatível.</li>
      <li><strong>Biblioteca &amp; Notificações:</strong> salve seus apps favoritos, sincronize na nuvem com Google, GitHub ou E-mail e receba alertas de novos releases no Android.</li>
    </ul>
  </div>
  <div class="about-foot">
    <a class="btn tiny tonal apk-topbar-btn" href="{root}downloads/app-hub.apk" download>⬇ App Android (v{esc(APP_VERSION)})</a>
    <a class="btn tiny" href="https://github.com/leonardogomessantoslaina/gh-app-hub" target="_blank" rel="noopener">Código-fonte no GitHub ↗</a>
    <button type="button" class="btn tiny primary" command="close" commandfor="about-dialog">Fechar</button>
  </div>
</dialog>
<dialog id="auth-dialog" class="about-dialog auth-dialog" closedby="any" aria-labelledby="auth-dialog-title">
  <div class="auth-modal-top">
    <button type="button" class="auth-close-btn" command="close" commandfor="auth-dialog" aria-label="Fechar janela de login">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>
    </button>
    <div class="auth-brand-badge" aria-hidden="true">◈</div>
    <h1 id="auth-dialog-title" class="auth-title">Entrar no App Hub</h1>
    <p class="auth-subtitle">Sincronize sua Biblioteca entre PC, navegador e Android</p>
  </div>
  <div class="auth-body">
    <div id="auth-msg" class="auth-msg" role="alert" hidden></div>
    <div id="auth-signed-out">
      <div class="auth-providers">
        <button type="button" class="auth-provider-btn auth-google" id="btn-auth-google">
          <svg class="auth-brand-svg" width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
            <path fill="#4285F4" d="M23.49 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.47a5.54 5.54 0 0 1-2.4 3.63v3h3.88c2.27-2.09 3.54-5.17 3.54-8.87Z"/>
            <path fill="#34A853" d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.09A12 12 0 0 0 12 24Z"/>
            <path fill="#FBBC05" d="M5.28 14.29a7.21 7.21 0 0 1 0-4.58V6.62H1.29a12 12 0 0 0 0 10.76l3.99-3.09Z"/>
            <path fill="#EA4335" d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.29 6.62l3.99 3.09c.95-2.85 3.6-4.96 6.72-4.96Z"/>
          </svg>
          <span>Continuar com Google</span>
        </button>
        <button type="button" class="auth-provider-btn auth-github" id="btn-auth-github">
          <svg class="auth-brand-svg" width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d="M12 .5C5.65.5.5 5.65.5 12a11.5 11.5 0 0 0 7.86 10.91c.58.11.79-.25.79-.55v-2.14c-3.2.7-3.87-1.36-3.87-1.36-.52-1.33-1.28-1.69-1.28-1.69-1.04-.71.08-.7.08-.7 1.15.08 1.76 1.19 1.76 1.19 1.03 1.76 2.7 1.25 3.36.96.1-.74.4-1.25.73-1.54-2.55-.29-5.24-1.28-5.24-5.68 0-1.26.45-2.28 1.18-3.09-.12-.29-.51-1.46.11-3.04 0 0 .97-.31 3.16 1.18a10.95 10.95 0 0 1 5.76 0c2.2-1.49 3.16-1.18 3.16-1.18.63 1.58.23 2.75.12 3.04.74.81 1.18 1.83 1.18 3.09 0 4.41-2.69 5.38-5.26 5.67.42.36.79 1.07.79 2.15v3.19c0 .31.21.67.8.55A11.5 11.5 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5Z"/>
          </svg>
          <span>Continuar com GitHub</span>
        </button>
      </div>
      <div class="auth-divider"><span>ou use seu e-mail</span></div>
      <div class="auth-mode-tabs" role="tablist" aria-label="Modo de acesso por e-mail">
        <button type="button" class="auth-mode-tab active" data-auth-mode="signin">Entrar</button>
        <button type="button" class="auth-mode-tab" data-auth-mode="signup">Criar conta</button>
      </div>
      <form id="auth-email-form" class="auth-form" novalidate>
        <label class="auth-field" id="auth-name-row" hidden>
          <span>Nome</span>
          <input type="text" id="auth-name" autocomplete="name" maxlength="120" placeholder="Como prefere ser chamado">
        </label>
        <label class="auth-field">
          <span>E-mail</span>
          <input type="email" id="auth-email" autocomplete="email" required placeholder="voce@exemplo.com">
        </label>
        <label class="auth-field">
          <span class="auth-field-row">
            <span>Senha</span>
            <button type="button" class="auth-forgot-btn" id="btn-auth-reset">Esqueci minha senha</button>
          </span>
          <span class="auth-pass-wrap">
            <input type="password" id="auth-password" autocomplete="current-password" required minlength="6" placeholder="••••••••">
            <button type="button" class="auth-pass-toggle" id="btn-auth-toggle-pass" aria-label="Mostrar ou ocultar senha" title="Mostrar senha">
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>
            </button>
          </span>
        </label>
        <button type="submit" class="btn primary auth-submit" id="auth-email-submit">Entrar com E-mail</button>
      </form>
      <p class="auth-footnote">O login é opcional — seus apps continuam disponíveis mesmo sem conta.</p>
    </div>
    <div id="auth-signed-in" hidden>
      <div class="auth-profile-card">
        <div class="auth-profile-avatar" id="auth-profile-avatar" aria-hidden="true">U</div>
        <div class="auth-profile-info">
          <strong id="auth-profile-name">Usuário</strong>
          <div class="muted" id="auth-profile-email"></div>
          <span class="ver-pill" id="auth-profile-provider">Conectado na nuvem</span>
        </div>
      </div>
      <p class="muted auth-sync-note">☁️ Sua Biblioteca (apps salvos com ★) é sincronizada automaticamente na nuvem em tempo real.</p>
      <div class="auth-signed-actions">
        <button type="button" class="btn tiny" id="btn-auth-signout">Sair da conta</button>
      </div>
    </div>
  </div>
</dialog>
{_support_dialog_html(cfg)}
<nav class="bottom-nav" aria-label="Menu inferior">
  {nav_bottom}
</nav>
<script>window.__ROOT__ = "{root}";window.LANG_COLORS = {json.dumps(LANG_COLORS, ensure_ascii=False)};</script>
<script>{_SELF_HEAL_JS}</script>
<script src="{root}static_site.js"></script>
<script type="module" src="{root}auth.js"></script>
{extra_script}
</body>
</html>"""


# ---------------------------------------------------------------- index
def _card(a):
    lang = (f'<span class="tag lang" style="--c:{LANG_COLORS.get(a.get("language"), "#888")}">'
            f'{esc(a.get("language"))}</span>') if a.get("language") else ""
    topics = "".join(f'<span class="tag">#{esc(t)}</span>' for t in (a.get("topics") or [])[:2])
    lic = f'<span class="muted">{esc(a.get("license"))}</span>' if a.get("license") else ""
    desc = a.get("description") or ""
    d = esc(desc[:160]) + ("…" if len(desc) > 160 else "")
    owner = a.get("owner") or ""
    name = a.get("name") or ""
    fn = a.get("full_name") or ""
    initial = esc((name or fn or "A")[:1].upper())
    av_url = a.get("owner_avatar") or ""
    if av_url and "avatars.githubusercontent.com" in av_url and "s=" not in av_url:
        av_url += ("&s=96" if "?" in av_url else "?s=96")
    avatar = (f'<img src="{esc(av_url)}" alt="" width="46" height="46" loading="lazy" decoding="async">'
              if av_url else f'<span class="app-monogram" aria-hidden="true">{initial}</span>')
    detail_href = f"app/{esc(fn)}/index.html"
    sg = int(a.get("sg") or 0)
    sg_html = f'<span class="tag trend-tag" title="Crescimento recente de estrelas">🔥 +{fmt(sg)}</span>' if sg > 0 else ""
    return f"""<article class="card">
    <a class="card-top" href="{detail_href}" title="Abrir página de {esc(name)} (detalhes, último release e APK)">
      {avatar}
      <div><h3>{esc(name)}</h3><div class="muted">{esc(owner)}</div></div>
    </a>
    <p class="desc">{d}</p>
    <div class="tags">{install_mode_badge(a)}{sg_html}{lang}{topics}</div>
    <div class="card-foot">
      <span title="estrelas">★ {fmt(a.get("stars"))}</span>
      <span title="forks">⑂ {fmt(a.get("forks"))}</span>
      {lic}
      <span class="spacer"></span>
      <button type="button" class="btn tiny fav-btn" data-fav="{esc(fn)}" aria-pressed="false" title="Salvar na biblioteca">☆</button>
      <a class="btn tiny tonal" href="{detail_href}">Ver detalhes</a>
      <a class="btn tiny" href="{esc(a.get('html_url') or '#')}" target="_blank" rel="noopener">Ver no GitHub ↗</a>
    </div></article>"""


def build_index(out, stats, apps):
    apk_count = 0
    win_count = 0
    linux_count = 0
    mac_count = 0
    desktop_count = 0
    web_count = 0
    cli_count = 0
    for a in apps:
        inst = platform_installers(a)
        has_apk = bool(inst.get("android"))
        has_win = bool(inst.get("windows"))
        has_lin = bool(inst.get("linux"))
        has_mac = bool(inst.get("macos"))
        if has_apk:
            apk_count += 1
        if has_win:
            win_count += 1
        if has_lin:
            linux_count += 1
        if has_mac:
            mac_count += 1
        if has_win or has_lin or has_mac:
            desktop_count += 1
        m = install_mode(a)
        if m == "web":
            web_count += 1
        elif m == "cli":
            cli_count += 1
    langs = "".join(
        f'<span class="tag lang" style="--c:{LANG_COLORS.get(l["l"], "#888")}" '
        f'data-lang="{esc(l["l"])}">{esc(l["l"])} <b>{l["c"]}</b></span>'
        for l in stats.get("langs", []))
    body = f"""
<section class="store-head">
  <div class="store-head-top">
    <div>
      <h1 id="store-title">Explorar aplicativos</h1>
      <p class="muted" id="store-subtitle" style="margin:0">Descubra e baixe instaladores para Android, Microsoft, Linux e macOS direto do GitHub.</p>
    </div>
    <div class="store-kpis">
      <span class="store-kpi"><b id="st-apps">{fmt(stats.get("apps"))}</b> apps</span>
      <span class="store-kpi"><b id="st-apk">{fmt(apk_count)}</b> APKs</span>
      <span class="store-kpi"><b id="st-desktop">{fmt(desktop_count)}</b> PC/Mac</span>
      <span class="store-kpi"><b id="st-stars">{fmt(stats.get("stars"))}</b> ★</span>
    </div>
  </div>

  <div class="search-shell">
    <span class="search-ico" aria-hidden="true">🔍</span>
    <label for="q" class="sr-only">Buscar aplicativos no catálogo</label>
    <input id="q" type="search" autocomplete="off" spellcheck="false"
           placeholder="Buscar por nome, linguagem, licença, .exe/.dmg/.apk ou estrelas:>1000…"
           aria-label="Buscar no catálogo">
    <button type="button" id="q-clear" class="search-clear" aria-label="Limpar busca" hidden>×</button>
  </div>

  <div class="quick-bar" aria-label="Recomendador e coleções em destaque">
    <button type="button" class="btn tiny primary finder-cta" id="btn-finder" command="show-modal" commandfor="finder-dialog">🎯 Qual app ou IA usar?</button>
    <a class="col-pill" href="./downloads/index.html">⬇️ Downloads App</a>
    <a class="col-pill" href="./colecoes/index.html">📚 Coleções</a>
    <a class="col-pill" href="./colecoes/melhores-apps-android-open-source/index.html">{OS_SVGS["android"]} Top Android</a>
    <a class="col-pill" href="./colecoes/melhores-jogos-open-source/index.html">🎮 Top Jogos</a>
    <a class="col-pill" href="./colecoes/melhores-apps-microsoft/index.html">{OS_SVGS["windows"]} Top Microsoft</a>
    <a class="col-pill" href="./colecoes/melhores-ias-criar-apps/index.html">🛠️ Criar Apps IA</a>
    <a class="col-pill" href="./colecoes/melhores-ias-gratis-portugues/index.html">🇧🇷 IAs PT-BR</a>
  </div>

  <div class="cat-rail" id="cat-rail" role="group" aria-label="Categorias da loja">
    <button type="button" class="cat-chip active" data-cat="">✨ Todos</button>
    <button type="button" class="cat-chip" data-cat="games">🎮 Jogos</button>
    <button type="button" class="cat-chip" data-cat="android">{OS_SVGS["android"]} Android</button>
    <button type="button" class="cat-chip" data-cat="desktop">🖥️ Desktop</button>
    <button type="button" class="cat-chip" data-cat="ai">🤖 IA &amp; Agentes</button>
    <button type="button" class="cat-chip" data-cat="tools">🛠️ Ferramentas</button>
    <button type="button" class="cat-chip" data-cat="media">🎵 Mídia &amp; Leitura</button>
    <button type="button" class="cat-chip" data-cat="privacy">🔒 Privacidade</button>
    <button type="button" class="cat-chip" data-cat="web">🌐 Web &amp; Self-hosted</button>
    <button type="button" class="cat-chip" data-cat="dev">💻 Dev</button>
  </div>

  <div class="store-controls">
    <div class="quick-filters" id="mode-filter" role="group" aria-label="Filtrar por sistema ou formato">
      <button type="button" class="q-chip active" data-mode="">Todos</button>
      <button type="button" class="q-chip" data-mode="apk">{OS_SVGS["android"]} Android (APK) <span class="n" id="mode-apk-count">{fmt(apk_count)}</span></button>
      <button type="button" class="q-chip" data-mode="windows">{OS_SVGS["windows"]} Microsoft <span class="n" id="mode-win-count">{fmt(win_count)}</span></button>
      <button type="button" class="q-chip" data-mode="linux">{OS_SVGS["linux"]} Linux <span class="n" id="mode-linux-count">{fmt(linux_count)}</span></button>
      <button type="button" class="q-chip" data-mode="macos">{OS_SVGS["macos"]} macOS <span class="n" id="mode-mac-count">{fmt(mac_count)}</span></button>
      <button type="button" class="q-chip" data-mode="web">🌐 Web (Navegador) <span class="n" id="mode-web-count">{fmt(web_count)}</span></button>
      <button type="button" class="q-chip" data-mode="termux">&gt;_ Linha de comando <span class="n" id="mode-cli-count">{fmt(cli_count)}</span></button>
      <button type="button" class="q-chip" data-mode="fav">★ Biblioteca <span class="n" id="fav-count">0</span></button>
    </div>

    <div class="seg" id="sort-seg" role="group" aria-label="Ordenar por">
      <button type="button" data-sort="stars" class="active">Estrelas</button>
      <button type="button" data-sort="trending">🔥 Em alta</button>
      <button type="button" data-sort="updated">Atualizados</button>
      <button type="button" data-sort="new">Novos</button>
      <button type="button" data-sort="forks">Forks</button>
      <button type="button" data-sort="name">A–Z</button>
    </div>
  </div>

  <div class="meta-filters" id="meta-filters" role="group" aria-label="Filtros por estrelas e informações">
    <select id="min-stars" class="meta-select" aria-label="Número mínimo de estrelas">
      <option value="0">★ Estrelas: qualquer</option>
      <option value="100">★ 100+ estrelas</option>
      <option value="500">★ 500+ estrelas</option>
      <option value="1000">★ 1.000+ estrelas</option>
      <option value="5000">★ 5.000+ estrelas</option>
      <option value="10000">★ 10.000+ estrelas</option>
      <option value="50000">★ 50.000+ estrelas</option>
    </select>
    <select id="license-filter" class="meta-select" aria-label="Filtrar por licença">
      <option value="">⚖️ Licença: todas</option>
    </select>
    <select id="updated-filter" class="meta-select" aria-label="Filtrar por última atualização">
      <option value="0">🕒 Atualizado: qualquer data</option>
      <option value="7">🕒 Últimos 7 dias</option>
      <option value="30">🕒 Últimos 30 dias</option>
      <option value="90">🕒 Últimos 90 dias</option>
      <option value="365">🕒 Último ano</option>
    </select>
    <label class="meta-check"><input type="checkbox" id="only-release"> 🏷️ Com release</label>
    <button type="button" class="btn tiny" id="btn-clear-filters" hidden>✕ Limpar filtros</button>
  </div>

  <div class="library-tools" id="library-tools" role="region" aria-label="Backup e sincronização da Biblioteca" hidden>
    <span class="muted" id="library-sync-status">Sincronize sua Biblioteca entre PC e Android (faça login ou use backup .json):</span>
    <div class="library-tools-actions">
      <button type="button" class="btn tiny tonal" id="btn-fav-export">⬇ Exportar (.json)</button>
      <button type="button" class="btn tiny tonal" id="btn-fav-import">⬆ Importar (.json)</button>
      <input type="file" id="fav-import-file" accept=".json,application/json" hidden>
      <button type="button" class="btn tiny" id="btn-fav-share">🔗 Compartilhar lista</button>
    </div>
  </div>

  <div class="result-bar">
    <p class="muted" id="result-count" role="status" aria-live="polite"></p>
    <label class="apk-filter"><input type="checkbox" id="only-apk"> Só com APK (<span id="apk-count">{fmt(apk_count)}</span>)</label>
  </div>

  <details class="lang-drawer">
    <summary>Filtrar por linguagem</summary>
    <div class="tags" id="lang-filter">{langs}</div>
  </details>
</section>
<section id="grid" class="grid"><!--PRERENDER_GRID--></section>
<div class="load-more-wrap">
  <button type="button" class="btn tonal" id="btn-more-home" hidden></button>
</div>
<dialog id="finder-dialog" class="about-dialog finder-dialog" closedby="any" aria-labelledby="finder-title">
  <div class="about-head">
    <div class="about-head-title">
      <span class="logo" aria-hidden="true">🎯</span>
      <h1 id="finder-title">Qual app ou IA usar?</h1>
    </div>
    <button type="button" class="icon-btn notif-close" command="close" commandfor="finder-dialog" aria-label="Fechar recomendador" autofocus>✕</button>
  </div>
  <div class="about-body">
    <div class="finder-step">
      <strong class="finder-label">1. O que você quer fazer?</strong>
      <div class="finder-chips" id="finder-goals" role="group" aria-label="Objetivo">
        <button type="button" class="finder-chip active" data-goal="create-app">🛠️ Criar um app</button>
        <button type="button" class="finder-chip" data-goal="ai-chat">💬 Conversar / Estudar com IA</button>
        <button type="button" class="finder-chip" data-goal="media">🎬 Vídeo, Imagem &amp; Música</button>
        <button type="button" class="finder-chip" data-goal="games">🎮 Jogar grátis</button>
        <button type="button" class="finder-chip" data-goal="privacy">🔒 Privacidade &amp; Senhas</button>
        <button type="button" class="finder-chip" data-goal="dev">💻 Programar</button>
        <button type="button" class="finder-chip" data-goal="local-ai">🖥️ Rodar IA offline</button>
      </div>
    </div>
    <div class="finder-step">
      <strong class="finder-label">2. Em qual aparelho?</strong>
      <div class="finder-chips" id="finder-devices" role="group" aria-label="Aparelho">
        <button type="button" class="finder-chip active" data-dev="any">✨ Qualquer</button>
        <button type="button" class="finder-chip" data-dev="android">📱 Android</button>
        <button type="button" class="finder-chip" data-dev="windows">🪟 Microsoft</button>
        <button type="button" class="finder-chip" data-dev="linux">🐧 Linux</button>
        <button type="button" class="finder-chip" data-dev="macos">🍎 macOS</button>
        <button type="button" class="finder-chip" data-dev="web">🌐 Navegador</button>
      </div>
    </div>
    <div id="finder-results" class="finder-results" aria-live="polite"></div>
  </div>
  <div class="about-foot">
    <a class="btn tiny tonal" href="./colecoes/index.html">📚 Ver coleções prontas</a>
    <button type="button" class="btn tiny primary" command="close" commandfor="finder-dialog">Fechar</button>
  </div>
</dialog>
"""
    site_url = site_base_url()
    total_apps = len(apps)
    home_desc = (
        f"Explore {fmt(total_apps)} aplicativos open source do GitHub com download direto de instaladores "
        f"para Android (APK), Microsoft, Linux, macOS, Web e IA."
    )
    home_ld = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "GitHub App Hub",
        "url": site_url,
        "inLanguage": "pt-BR",
        "description": home_desc,
        "potentialAction": {
            "@type": "SearchAction",
            "target": site_url + "?q={search_term_string}",
            "query-input": "required name=search_term_string",
        },
    }
    html = _base_html(
        "./",
        "GitHub App Hub — loja de aplicações open source",
        body,
        is_home=True,
        description=home_desc,
        canonical_path="",
        json_ld=home_ld,
    )
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)


# ---------------------------------------------------------------- detail
_ANDROID_TOPICS = {
    "android", "android-app", "f-droid", "fdroid", "foss-android",
    "flutter", "flutter-app", "flutter-apps", "react-native",
    "jetpack-compose", "apk", "capacitor", "ionic", "maui", "kotlin-android",
}
_WEB_TOPICS = {
    "webapp", "web-app", "pwa", "self-hosted", "selfhosted", "dashboard",
    "web", "website", "frontend", "nextjs", "react", "vue", "svelte",
}
_AI_TOPICS = {
    "llm", "llms", "large-language-model", "stable-diffusion", "diffusion",
    "text-to-image", "text-to-speech", "tts", "whisper", "yolo",
    "vision-language-model", "reinforcement-learning", "transformers",
    "pytorch", "vlm", "slm",
}
_TERMUX_PKGS = {
    "Python": "git python",
    "JavaScript": "git nodejs",
    "TypeScript": "git nodejs",
    "Go": "git golang",
    "Rust": "git rust",
    "C": "git clang make cmake",
    "C++": "git clang make cmake",
    "Ruby": "git ruby",
    "PHP": "git php",
    "Java": "git openjdk-17",
    "Kotlin": "git openjdk-17",
}


def _clean_web_homepage(a):
    """Return a non-GitHub http(s) homepage URL if present, else ''."""
    u = safe_http_url(a.get("homepage"))
    if not u:
        return ""
    low = u.lower()
    if "github.com/" in low and "github.io" not in low:
        return ""
    return u


def android_install_guide(a, *, is_ai=False, readme=""):
    """Build a tailored Android download/install guide for any catalog or AI app."""
    import github_api as gh_mod
    name = (a.get("name") or a.get("full_name") or "este programa").strip()
    html_url = safe_http_url(a.get("html_url")) or f"https://github.com/{a.get('full_name', '')}"
    homepage = _clean_web_homepage(a)
    lang = (a.get("language") or "").strip()
    topics = {str(t).lower() for t in (a.get("topics") or [])}
    desc_low = (a.get("description") or "").lower()
    stores = []
    seen_store = set()
    for s in list(a.get("android_stores") or []) + gh_mod.extract_android_store_links(
        a.get("homepage"), a.get("description"), a.get("release_body"), readme
    ):
        k = (s or {}).get("key")
        u = safe_http_url((s or {}).get("url"))
        if k and u and k not in seen_store:
            seen_store.add(k)
            stores.append({"key": k, "label": s.get("label") or k, "url": u})

    if a.get("apk_url"):
        return {
            "kind": "apk",
            "title": f"Como instalar o APK de {name} no Android",
            "summary": "",
            "stores": stores,
            "homepage": homepage,
            "steps": [
                f"Toque em Baixar APK de {name} acima e aguarde o download concluir.",
                "Abra o arquivo .apk pela notificação de download ou no app Arquivos / Downloads.",
                "Se o Android pedir permissão de segurança, toque em Configurações → Permitir desta fonte e volte para confirmar a instalação.",
                f"Pronto! O ícone de {name} ficará disponível na tela inicial do seu Android.",
            ],
            "commands": "",
        }

    is_android_proj = (
        lang in ("Kotlin", "Dart")
        or bool(topics & _ANDROID_TOPICS)
        or "android" in desc_low
        or bool(stores)
    )
    is_web_proj = bool(homepage) or bool(topics & _WEB_TOPICS)
    is_ai_proj = bool(is_ai) or bool(topics & _AI_TOPICS)

    if is_android_proj:
        return {
            "kind": "android_source",
            "title": f"Como instalar {name} no Android (sem APK pronto nas releases)",
            "summary": (
                "Este projeto tem relação com Android, mas ainda não traz um arquivo .apk "
                "anexado diretamente nas releases recentes do GitHub (pode estar em loja "
                "como F-Droid/Google Play ou disponível apenas em código-fonte)."
            ),
            "stores": stores,
            "homepage": homepage,
            "steps": [
                "Se houver botão da F-Droid ou Google Play abaixo, baixe diretamente pela loja oficial.",
                f"Instale o app Obtainium no Android (open source) e adicione o link deste repositório ({html_url}) para baixar e atualizar automaticamente quando um APK for publicado.",
                "Abra a aba Releases (ou Actions) no GitHub para conferir se existe um pacote .apk, .aab ou .zip de teste.",
                "Para gerar o APK manualmente, clone o projeto no PC e compile com Android Studio ou Gradle (./gradlew assembleRelease).",
            ],
            "commands": "",
        }

    if is_web_proj and not is_ai_proj:
        if homepage:
            steps = [
                f"Toque em Abrir versão Web ↗ abaixo para abrir {name} no Chrome (ou Edge/Firefox) no Android.",
                "Toque no menu (⋮) no canto superior direito do navegador.",
                "Selecione Instalar aplicativo ou Adicionar à tela inicial e confirme.",
                f"O atalho de {name} aparecerá na tela inicial e abrirá em tela cheia como um app.",
            ]
        else:
            steps = [
                f"Este projeto é uma aplicação web/self-hosted: siga o README para hospedar {name} em um PC, servidor ou Docker.",
                "No Android, abra o endereço da sua instância no navegador Chrome.",
                "Toque no menu (⋮) → Adicionar à tela inicial para usar como aplicativo no celular.",
            ]
        return {
            "kind": "web",
            "title": f"Como instalar {name} como app no Android (versão Web / PWA)",
            "summary": (
                "Este programa funciona pelo navegador e não precisa de um instalador .apk separado. "
                "Você pode instalá-lo na tela inicial do Android como aplicativo web:"
            ),
            "stores": stores,
            "homepage": homepage,
            "steps": steps,
            "commands": "",
        }

    if is_ai_proj:
        pkg = _TERMUX_PKGS.get(lang, "git python")
        cmd = f"pkg update && pkg install -y {pkg}\ngit clone {html_url}.git\ncd {name}"
        steps = [
            "Para rodar modelos de linguagem (GGUF) offline no Android: instale um app cliente como PocketPal AI ou ChatterUI e carregue uma versão quantizada do modelo.",
            f"Para modelos pesados ou interface completa: execute {name} no PC/servidor (seguindo o README) e acesse pelo navegador do Android usando Adicionar à tela inicial.",
            "Se quiser testar ferramentas CLI em Python/C++ direto no celular, use o Termux (instalado via F-Droid) com os comandos abaixo.",
        ]
        if homepage:
            steps.insert(0, f"Toque em Abrir versão Web ↗ abaixo se quiser acessar o site/interface oficial de {name} pelo navegador do Android.")
        return {
            "kind": "ai",
            "title": f"Como usar {name} no Android (modelo/ferramenta de IA)",
            "summary": (
                "Projetos e modelos de IA geralmente não possuem arquivo .apk próprio porque "
                "exigem PC/GPU ou rodam em servidor. Veja as formas práticas de usar no Android:"
            ),
            "stores": stores,
            "homepage": homepage,
            "steps": steps,
            "commands": cmd,
        }

    pkg = _TERMUX_PKGS.get(lang, "git")
    extra = "\nnpm install" if lang in ("JavaScript", "TypeScript") else (
        "\ncargo build --release" if lang == "Rust" else ""
    )
    cmd = f"pkg update && pkg install -y {pkg}\ngit clone {html_url}.git\ncd {name}{extra}"
    return {
        "kind": "termux",
        "title": f"Como rodar {name} no Android (via Termux)",
        "summary": (
            f"Este repositório é uma ferramenta de terminal, biblioteca ou programa para PC/servidor"
            f"{f' ({lang})' if lang else ''}, por isso não possui instalador .apk nativo. "
            "Você pode executá-lo no Android pelo terminal Linux Termux:"
        ),
        "stores": stores,
        "homepage": homepage,
        "steps": [
            "Instale o app Termux no Android baixando pelo F-Droid (evite a versão desatualizada da Play Store).",
            f"Abra o Termux e execute os comandos abaixo para instalar as dependências{f' de {lang}' if lang else ''} e baixar o projeto.",
            "Siga as instruções de uso no README acima para executar o programa.",
        ],
        "commands": cmd,
    }


def _android_guide_html(a, releases_url, *, is_ai=False, readme=""):
    """Render the Android download / installation guide block inside the detail page."""
    guide = android_install_guide(a, is_ai=is_ai, readme=readme)
    store_btns = [
        f'<a class="btn primary apk-btn" href="{esc(s["url"])}" target="_blank" rel="noopener">⬇ Baixar no {esc(s["label"])} ↗</a>'
        for s in guide["stores"]
    ]
    if guide["kind"] != "apk" and guide["homepage"]:
        store_btns.append(
            f'<a class="btn primary" href="{esc(guide["homepage"])}" target="_blank" rel="noopener">🌐 Abrir versão Web ↗</a>'
        )
    if store_btns:
        stores_html = f'<div class="store-links" id="android-store-links">{"".join(store_btns)}</div>'
    else:
        stores_html = '<div class="store-links" id="android-store-links" hidden></div>'

    steps_li = "".join(f"<li>{esc(s)}</li>" for s in guide["steps"])
    if guide["kind"] == "apk":
        return (f'{stores_html}'
                f'<details class="install-help" id="android-guide">'
                f'<summary>{esc(guide["title"])}</summary>'
                f'<ol>{steps_li}</ol>'
                f'</details>')

    cmd_html = ""
    if guide["commands"]:
        cmd_html = (f'<div class="cmd-wrap">'
                    f'<span class="copy">'
                    f'<button type="button" class="btn tiny copy-button" command="--copy" commandfor="termux-cmd">Copiar comandos</button>'
                    f'<span class="copy-tip" role="status"></span>'
                    f'</span>'
                    f'<pre class="cmd-box" role="region" aria-label="Comandos para Termux no Android" tabindex="0">'
                    f'<code id="termux-cmd">{esc(guide["commands"])}</code></pre>'
                    f'</div>')
    return (f'<div class="android-guide" id="android-guide">'
            f'<h3>{esc(guide["title"])}</h3>'
            f'<p>{esc(guide["summary"])}</p>'
            f'{stores_html}'
            f'<ol class="guide-steps">{steps_li}</ol>'
            f'{cmd_html}'
            f'</div>')


_OS_CARD_META = (
    ("windows", OS_SVGS["windows"], "Microsoft", "Microsoft", "win-card"),
    ("linux", OS_SVGS["linux"], "Linux", "Linux", "linux-card"),
    ("macos", OS_SVGS["macos"], "macOS", "macOS", "mac-card"),
)


def _desktop_downloads_html(a):
    """Download cards for Microsoft Windows, Linux, and macOS installers."""
    inst = platform_installers(a)
    cards = []
    for key, ico, full_label, short_label, cls in _OS_CARD_META:
        item = inst.get(key)
        if not item:
            continue
        url = safe_http_url(item.get("url"))
        if not url:
            continue
        fmt_lbl = item.get("fmt") or ""
        fmt_badge = f'<span class="tag">{esc(fmt_lbl)}</span>' if fmt_lbl else ""
        meta_parts = [p for p in (item.get("name"), item.get("version"), fmt_size(item.get("size"))) if p]
        meta = " · ".join(meta_parts)
        cards.append(
            f'<div class="os-card {cls}" data-os="{key}">'
            f'<div class="os-card-head">'
            f'<span class="os-card-title">{ico} <strong>{full_label}</strong></span>'
            f'{fmt_badge}'
            f'</div>'
            f'<div class="muted os-card-meta">{esc(meta)}</div>'
            f'<a class="btn primary tiny os-dl-btn" href="{esc(url)}" download rel="noopener">⬇ Baixar para {short_label}</a>'
            f'</div>'
        )
    if not cards:
        return '<div id="desktop-downloads" class="platform-grid" hidden></div>'
    return f'<div id="desktop-downloads" class="platform-grid">{"".join(cards)}</div>'


def _desktop_guides_html(a):
    """Collapsible installation instructions tailored for Windows, Linux, and macOS."""
    inst = platform_installers(a)
    name = (a.get("name") or a.get("full_name") or "este programa").strip()
    html_url = safe_http_url(a.get("html_url")) or f"https://github.com/{a.get('full_name', '')}"
    lang = (a.get("language") or "").strip()

    win = inst.get("windows")
    if win:
        wfmt = win.get("fmt") or "EXE"
        if wfmt == "ZIP":
            win_txt = f"Extraia o arquivo {win['name']} e execute o executável principal dentro da pasta. Se o Windows SmartScreen exibir aviso, clique em Mais informações → Executar assim mesmo."
        else:
            win_txt = f"Baixe {win['name']} ({wfmt}) acima e clique duas vezes para instalar. Se o Windows SmartScreen exibir aviso, clique em Mais informações → Executar assim mesmo."
    else:
        win_txt = f"Sem instalador .exe/.msi pronto nas releases. Você pode abrir pelo navegador (se houver versão Web), procurar no winget (winget search {name}) ou clonar via PowerShell/Git: git clone {html_url}.git"

    lin = inst.get("linux")
    if lin:
        lfmt = lin.get("fmt") or ""
        lname = lin["name"]
        if lfmt == "AppImage":
            lin_txt = f"Baixe {lname} e dê permissão de execução: chmod +x {lname} && ./{lname}"
        elif lfmt == "DEB":
            lin_txt = f"No Ubuntu/Debian/Mint, baixe {lname} e instale com: sudo apt install ./{lname}"
        elif lfmt == "RPM":
            lin_txt = f"No Fedora/openSUSE, baixe {lname} e instale com: sudo dnf install ./{lname}"
        elif lfmt == "Flatpak":
            lin_txt = f"Baixe {lname} e instale com: flatpak install {lname}"
        elif lfmt == "Snap":
            lin_txt = f"Baixe {lname} e instale com: sudo snap install --dangerous {lname}"
        else:
            lin_txt = f"Baixe {lname}, extraia (tar -xf {lname}) e execute o binário no terminal."
    else:
        lin_txt = f"Sem pacote pronto (.AppImage/.deb/.rpm) nas releases. Use pelo navegador ou compile/rode via terminal: git clone {html_url}.git{f' ({lang})' if lang else ''}"

    mac = inst.get("macos")
    if mac:
        mfmt = mac.get("fmt") or "DMG"
        mname = mac["name"]
        if mfmt == "DMG":
            mac_txt = f"Abra {mname} e arraste {name} para a pasta Aplicativos. Se o macOS bloquear por ser open source não assinado na App Store, clique com botão direito → Abrir (ou Ajustes → Privacidade e Segurança)."
        elif mfmt == "PKG":
            mac_txt = f"Baixe {mname} e siga o assistente de instalação do macOS."
        else:
            mac_txt = f"Descompacte {mname} e mova o aplicativo (.app) para a pasta Aplicativos."
    else:
        mac_txt = f"Sem pacote .dmg/.pkg pronto nas releases. Procure no Homebrew (brew search {name}) ou rode via Terminal: git clone {html_url}.git"

    return (
        f'<details class="install-help desktop-guides" id="desktop-guide">'
        f'<summary>Como instalar {esc(name)} no Microsoft, Linux e macOS</summary>'
        f'<ul class="os-guide-list">'
        f'<li><strong>{OS_SVGS["windows"]} Microsoft:</strong> {esc(win_txt)}</li>'
        f'<li><strong>{OS_SVGS["linux"]} Linux:</strong> {esc(lin_txt)}</li>'
        f'<li><strong>{OS_SVGS["macos"]} macOS:</strong> {esc(mac_txt)}</li>'
        f'</ul>'
        f'</details>'
    )


def _release_assets_html(a):
    """Render cached release assets offline/statically when available."""
    assets = [x for x in (a.get("release_assets") or [])
              if isinstance(x, dict) and x.get("name") and safe_http_url(x.get("url"))]
    if not assets:
        return '<div id="release-assets" class="release-assets" hidden></div>'
    items_html = "".join(
        f'<li class="asset-item">'
        f'<a href="{esc(x["url"])}" download rel="noopener">⬇ {esc(x["name"])}</a>'
        f'<span class="muted">{esc(fmt_size(x.get("size")) or "download")}</span>'
        f'</li>'
        for x in assets[:16]
    )
    return (f'<div id="release-assets" class="release-assets">'
            f'<h3>Arquivos disponíveis para download neste release</h3>'
            f'<ul class="asset-list">{items_html}</ul>'
            f'</div>')


def _apk_download_box(a, releases_url):
    """Highlighted download box for THIS app's APK inside its detail page."""
    if a.get("apk_url"):
        name = a.get("name") or a.get("full_name") or "este programa"
        meta_parts = [p for p in (a.get("apk_name"), a.get("apk_version"), fmt_size(a.get("apk_size"))) if p]
        meta = " · ".join(meta_parts) if meta_parts else "Instalador Android oficial publicado no GitHub"
        return (f'<div id="apk-download-box" class="apk-download-box" data-os="android">'
                f'<div><strong>{OS_SVGS["android"]} Baixar {esc(name)} para Android (.apk)</strong>'
                f'<div class="muted">{esc(meta)}</div></div>'
                f'{apk_button(a, cls="btn primary apk-btn apk-cta", with_name=True)}'
                f'</div>')
    if a.get("release_tag") or a.get("apk_checked_at"):
        inst = platform_installers(a)
        has_desk = any(k in inst for k in ("windows", "linux", "macos"))
        note = (
            "Este projeto disponibiliza instaladores para computador acima, mas não tem arquivo .apk para Android."
            if has_desk else
            "Este projeto não disponibilizou um arquivo .apk nas releases do GitHub. Veja abaixo como baixar ou usar no Android e no computador."
        )
        return (f'<div id="apk-download-box" class="apk-unavailable">'
                f'<span>{esc(note)}</span>'
                f'<a class="btn tiny" href="{esc(releases_url)}" target="_blank" rel="noopener">Ver releases no GitHub ↗</a>'
                f'</div>')
    return '<div id="apk-download-box" hidden></div>'


def _release_content_html(a, releases_url):
    """Static HTML for the latest release panel (hydrated live if not cached yet)."""
    has_release_meta = bool(a.get("release_tag") or a.get("release_name") or a.get("release_body"))
    tag = (a.get("release_tag") or a.get("apk_version") or "").strip()
    rname = (a.get("release_name") or "").strip()
    rbody = (a.get("release_body") or "").strip()
    rdate = fmt_date_br(a.get("release_date"))
    rurl = safe_http_url(a.get("release_url")) or releases_url
    is_pre = bool(a.get("release_prerelease"))
    if not (tag or rname or rbody):
        return (f'<div id="release-content">'
                f'<p class="muted" id="release-status">Consultando o último release deste programa no GitHub…</p>'
                f'<a class="btn tiny" href="{esc(releases_url)}" target="_blank" rel="noopener">Ver releases no GitHub ↗</a>'
                f'</div>')
    badges = []
    if tag:
        badges.append(f'<span class="release-tag">{esc(tag)}</span>')
    if is_pre:
        badges.append('<span class="release-pre">Pré-lançamento</span>')
    if rdate:
        badges.append(f'<span class="muted">Publicado em {esc(rdate)}</span>')
    title_html = f'<h3 class="release-title">{esc(rname)}</h3>' if (rname and rname != tag) else ""
    if rbody:
        notes_html = f'<div class="release-notes" id="release-notes" role="region" aria-label="Notas do último release" tabindex="0">{esc(rbody)}</div>'
    elif has_release_meta:
        notes_html = '<p class="muted">Sem notas detalhadas publicadas neste release.</p>'
    else:
        notes_html = '<p class="muted" id="release-status">Consultando notas do último release no GitHub…</p>'
    return (f'<div id="release-content">'
            f'<div class="release-top">'
            f'<div class="release-badges">{"".join(badges)}</div>'
            f'<a class="btn tiny" href="{esc(rurl)}" target="_blank" rel="noopener">Ver release no GitHub ↗</a>'
            f'</div>'
            f'{title_html}{notes_html}'
            f'</div>')


def build_detail(out, a, *, page="catalog", back_href="../../../index.html",
                 back_label="← Voltar ao catálogo", rel_root="../../../",
                 subdir="app", cat_label=None):
    snap = a.get("snapshots") or []
    langs = a.get("langs") or []
    topic_base = f"{back_href}?q="
    topics = "".join(
        f'<a class="tag" href="{topic_base}{esc(t)}">#{esc(t)}</a>'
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

    html_url = safe_http_url(a.get("html_url")) or f"https://github.com/{a.get('full_name', '')}"
    releases_url = html_url.rstrip("/") + "/releases"
    homepage = safe_http_url(a.get("homepage"))
    desc = (a.get("description") or "").strip() or "Projeto open source hospedado no GitHub."
    pushed = fmt_date_br(a.get("last_pushed") or a.get("pushed_at")) or "—"
    first_seen = fmt_date_br(a.get("first_seen") or a.get("created_at")) or "—"
    cat_html = f'<span class="tag">{esc(cat_label)}</span>' if cat_label else ""
    rel_meta = ""
    if a.get("release_tag"):
        rel_meta = f'Versão {esc(a["release_tag"])}'
    elif a.get("apk_version"):
        rel_meta = f'Versão {esc(a["apk_version"])}'

    fn = a.get("full_name") or ""
    initial = esc(((a.get("name") or fn or "A")[:1]).upper())
    avatar_html = (
        f'<img src="{esc(a["owner_avatar"])}" alt="" width="68" height="68" class="avatar">'
        if a.get("owner_avatar")
        else f'<span class="app-monogram" style="width:68px;height:68px;border-radius:18px;font-size:26px" aria-hidden="true">{initial}</span>'
    )
    ver_pill = f'<span class="release-tag">{esc(a.get("release_tag") or a.get("apk_version"))}</span>' if (a.get("release_tag") or a.get("apk_version")) else ""
    if a.get("apk_url"):
        dock_cta = apk_button(a, cls="btn primary apk-btn dock-cta", elem_id="dock-apk-cta")
    elif homepage:
        dock_cta = f'<a class="btn primary dock-cta" id="dock-apk-cta" href="{esc(homepage)}" target="_blank" rel="noopener">🌐 Abrir Web ↗</a>'
    else:
        dock_cta = f'<a class="btn tonal dock-cta" id="dock-apk-cta" href="{esc(html_url)}" target="_blank" rel="noopener">Ver no GitHub ↗</a>'

    app_json = json.dumps(a, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")
    body = f"""
<a class="back" href="{esc(back_href)}">{esc(back_label)}</a>
<section class="detail">
  <div class="detail-hero">
    <div class="detail-head">
      <div class="detail-title">
        {avatar_html}
        <div>
          <h1>{esc(a.get("name"))}</h1>
          <div class="muted">{esc(a.get("owner"))} · {esc(fn)}</div>
          <div class="detail-badges">{install_mode_badge(a)}{ver_pill}{cat_html}</div>
        </div>
      </div>
      <div class="detail-actions" id="detail-actions">
        {apk_button(a, cls="btn primary apk-btn", elem_id="detail-apk-top")}
        <button type="button" class="btn fav-btn" id="detail-fav-btn" data-fav="{esc(fn)}" aria-pressed="false">☆ Salvar</button>
        <button type="button" class="btn" id="btn-share">Compartilhar</button>
        {f'<a class="btn tonal" href="{esc(homepage)}" target="_blank" rel="noopener">🌐 Abrir Web ↗</a>' if homepage else ""}
        <a class="btn{"" if (a.get("apk_url") or homepage) else " primary"}" id="detail-gh-btn" href="{esc(html_url)}" target="_blank" rel="noopener">GitHub ↗</a>
      </div>
    </div>
    <div class="metrics">
      <div class="metric"><b>★ {fmt(a.get("stars"))}</b><span>estrelas</span></div>
      <div class="metric"><b>⑂ {fmt(a.get("forks"))}</b><span>forks</span></div>
      <div class="metric"><b>{esc(a.get("language") or "—")}</b><span>linguagem</span></div>
      <div class="metric"><b>{esc(a.get("license") or "—")}</b><span>licença</span></div>
      <div class="metric"><b>{esc(pushed)}</b><span>atualizado</span></div>
      <div class="metric"><b>{esc(first_seen)}</b><span>no hub desde</span></div>
    </div>
  </div>

  <section class="panel release-panel" id="release-section" aria-labelledby="release-heading">
    <div class="panel-head">
      <h2 id="release-heading">Último release e downloads por sistema</h2>
      <span class="muted" id="release-meta">{rel_meta}</span>
    </div>
    {_desktop_downloads_html(a)}
    {_apk_download_box(a, releases_url)}
    {_android_guide_html(a, releases_url, is_ai=(page == "ai"))}
    {_desktop_guides_html(a)}
    {_release_content_html(a, releases_url)}
    {_release_assets_html(a)}
  </section>

  <section class="panel" aria-labelledby="about-heading">
    <div class="panel-head">
      <h2 id="about-heading">Sobre a aplicação</h2>
      {cat_html}
    </div>
    <p class="about-text">{esc(desc)}</p>
    {f'<div class="tags">{topics}</div>' if topics else ""}
    <details class="readme-details" id="readme-box" hidden>
      <summary>Ler documentação (README) do projeto</summary>
      <div class="release-notes md-body" id="readme-md" role="region" aria-label="README do repositório" tabindex="0" hidden></div>
      <pre class="readme" id="readme-pre" role="region" aria-label="README do repositório" tabindex="0"><code id="readme-code"></code></pre>
    </details>
  </section>

  <section class="panel" id="similar-section" aria-labelledby="similar-heading" hidden>
    <div class="panel-head">
      <h2 id="similar-heading">Apps semelhantes</h2>
      <span class="muted" id="similar-sub"></span>
    </div>
    <div class="similar-grid" id="similar-grid"></div>
  </section>

  {langbar}
  {chart}
</section>
<div class="detail-dock" role="region" aria-label="Ações rápidas do aplicativo">
  <a class="icon-btn" href="{esc(back_href)}" title="Voltar" aria-label="Voltar">←</a>
  <button type="button" class="icon-btn fav-btn" data-fav="{esc(fn)}" aria-pressed="false" title="Salvar na biblioteca" aria-label="Salvar na biblioteca">☆</button>
  <button type="button" class="icon-btn" data-share="1" title="Compartilhar" aria-label="Compartilhar">↗</button>
  {dock_cta}
</div>
<script>window.__APP__ = {app_json};</script>
"""
    app_name = a.get("name") or a.get("full_name") or "App"
    title = f"{app_name} · GitHub App Hub"
    canon_sub = subdir.replace("\\", "/").strip("/")
    canon_path = f"{canon_sub}/{a['full_name']}/"
    site_url = site_base_url()
    inst = platform_installers(a)
    os_list = []
    if a.get("apk_url"):
        os_list.append("Android")
    if inst.get("windows"):
        os_list.append("Windows")
    if inst.get("linux"):
        os_list.append("Linux")
    if inst.get("macos"):
        os_list.append("macOS")
    if not os_list and homepage:
        os_list.append("Web")
    os_str = ", ".join(os_list) if os_list else "Cross-platform"
    raw_desc = (a.get("description") or "").strip()
    if raw_desc:
        detail_desc = f"{app_name}: {raw_desc}"
    else:
        detail_desc = f"Baixe {app_name} ({a.get('full_name')}) — aplicativo open source no GitHub App Hub ({os_str})."
    soft_ld = {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": app_name,
        "operatingSystem": os_str,
        "applicationCategory": "DeveloperApplication" if page == "ai" else "UtilitiesApplication",
        "url": site_url + canon_path,
        "description": detail_desc[:240],
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "BRL"},
    }
    if a.get("release_tag") or a.get("apk_version"):
        soft_ld["softwareVersion"] = str(a.get("release_tag") or a.get("apk_version"))
    if a.get("apk_url"):
        soft_ld["downloadUrl"] = safe_http_url(a.get("apk_url")) or (site_url + canon_path)
    if a.get("owner_avatar"):
        soft_ld["image"] = a.get("owner_avatar")
    html = _base_html(
        rel_root,
        title,
        body,
        page=page,
        banner=False,
        description=detail_desc,
        canonical_path=canon_path,
        og_image=a.get("owner_avatar") or "",
        json_ld=soft_ld,
    )
    path = os.path.join(out, subdir, a["full_name"], "index.html")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


# ---------------------------------------------------------------- assets
SW_JS = """/* GitHub App Hub – static PWA service worker (fast 3G/4G/5G) */
const CACHE = "gh-hub-static-v30";
const SHELL = ["./index.html", "./style.css", "./static_site.js", "./auth.js", "./ai_site.js", "./courses_site.js", "./manifest.json",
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
  const p = url.pathname;
  // Stale-while-revalidate para ativos estáticos e índices compactos (instantâneo no 3G/4G/5G)
  const swr = p.endsWith("apps-index.json") || p.endsWith("ai-index.json") || p.endsWith("courses.json") || p.endsWith("stats.json")
    || p.endsWith("firebase-config.json") || p.endsWith(".css") || p.endsWith(".js") || p.endsWith(".png");
  if (swr) {
    e.respondWith(
      caches.open(CACHE).then((cache) => cache.match(req, { ignoreSearch: true }).then((cached) => {
        const net = fetch(req).then((res) => {
          if (res && res.ok) cache.put(req, res.clone()).catch(() => {});
          return res;
        }).catch(() => cached || new Response("", { status: 504, statusText: "offline" }));
        return cached || net;
      }))
    );
    return;
  }
  const fresh = req.mode === "navigate" || p.endsWith(".json") || p.endsWith(".html");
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
    auth_js = os.path.join(static_src, "auth.js")
    if os.path.isfile(auth_js):
        shutil.copyfile(auth_js, os.path.join(out, "auth.js"))
    fb_cfg = os.path.join(BASE, "firebase-applet-config.json")
    if os.path.isfile(fb_cfg):
        os.makedirs(os.path.join(out, "data"), exist_ok=True)
        shutil.copyfile(fb_cfg, os.path.join(out, "data", "firebase-config.json"))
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
    courses_js = os.path.join(BASE, "courses_site.js")
    if os.path.isfile(courses_js):
        shutil.copyfile(courses_js, os.path.join(out, "courses_site.js"))
    # service worker: network-first (o site reflete cada atualização do catálogo)
    with open(os.path.join(out, "sw.js"), "w", encoding="utf-8") as f:
        f.write(SW_JS)



# ---------------------------------------------------------------- compilado de IA
FREE_PROPRIETARY_AIS = [
    {
        "name": "ChatGPT", "provider": "OpenAI", "cat": "Chat & Raciocínio",
        "desc": "Assistente multimodal líder com acesso gratuito a chat, busca na web, análise de imagens/arquivos e modo de voz.",
        "limits": "Limite diário de mensagens nos modelos mais avançados; plano pago amplia cota.",
        "url": "https://chatgpt.com/", "badge": "Web · Android · iOS · Desktop",
    },
    {
        "name": "Google Gemini", "provider": "Google", "cat": "Chat & Multimodal",
        "desc": "IA multimodal do Google integrada a texto, imagem, áudio e pesquisa; ótima para português e contexto longo.",
        "limits": "Uso gratuito generoso na web e app; recursos Pro/Deep Research têm cota diária.",
        "url": "https://gemini.google.com/", "badge": "Web · Android · iOS",
    },
    {
        "name": "Google AI Studio", "provider": "Google", "cat": "Desenvolvedores & API",
        "desc": "Ambiente gratuito para testar modelos Gemini com janela de contexto enorme, áudio, vídeo e chave de API grátis.",
        "limits": "Nível gratuito com limite de requisições por minuto (RPM).",
        "url": "https://aistudio.google.com/", "badge": "Web · API Grátis",
    },
    {
        "name": "Claude", "provider": "Anthropic", "cat": "Chat & Código",
        "desc": "Destaque em escrita natural, raciocínio cuidadoso, leitura de documentos longos e programação (Artifacts).",
        "limits": "Cota de mensagens renovada a cada poucas horas no plano grátis.",
        "url": "https://claude.ai/", "badge": "Web · Android · iOS · Desktop",
    },
    {
        "name": "DeepSeek Chat", "provider": "DeepSeek", "cat": "Chat & Raciocínio",
        "desc": "Chat gratuito oficial com modelos DeepSeek (raciocínio profundo e busca web) sem paywall rígido.",
        "limits": "Servidores podem oscilar em horários de pico; dados hospedados na China.",
        "url": "https://chat.deepseek.com/", "badge": "Web · Android · iOS",
    },
    {
        "name": "Perplexity", "provider": "Perplexity AI", "cat": "Pesquisa na Web",
        "desc": "Motor de resposta com busca em tempo real e citações clicáveis para cada afirmação.",
        "limits": "Buscas padrão ilimitadas; pesquisas Pro têm cota diária gratuita.",
        "url": "https://www.perplexity.ai/", "badge": "Web · Android · iOS",
    },
    {
        "name": "NotebookLM", "provider": "Google", "cat": "Estudo & Documentos",
        "desc": "Envie PDFs, sites e vídeos do YouTube para estudar com resumos, perguntas fiéis às fontes e podcasts gerados por IA.",
        "limits": "Gratuito com limite de fontes por caderno e gerações diárias de áudio.",
        "url": "https://notebooklm.google.com/", "badge": "Web · Android · iOS",
    },
    {
        "name": "GitHub Copilot Free", "provider": "GitHub / Microsoft", "cat": "Programação",
        "desc": "Autocompletar e chat de código integrados diretamente ao VS Code, JetBrains e GitHub.",
        "limits": "Plano gratuito inclui cota mensal de completações e mensagens de chat.",
        "url": "https://github.com/features/copilot", "badge": "VS Code · JetBrains · Web",
    },
    {
        "name": "Le Chat", "provider": "Mistral AI", "cat": "Chat & Velocidade",
        "desc": "Assistente europeu ultrarrápido com busca web, geração de imagens e Canvas interativo.",
        "limits": "Plano gratuito generoso com limite diário em geração de imagens/pesquisa.",
        "url": "https://chat.mistral.ai/", "badge": "Web · Android · iOS",
    },
    {
        "name": "Qwen Chat", "provider": "Alibaba Cloud", "cat": "Chat & Código",
        "desc": "Interface oficial gratuita dos modelos Qwen para chat, código, visão, documentos e geração de mídia.",
        "limits": "Gratuito com conta; limites variam por recurso.",
        "url": "https://chat.qwen.ai/", "badge": "Web · App",
    },
    {
        "name": "Kimi", "provider": "Moonshot AI", "cat": "Chat & Contexto Longo",
        "desc": "Forte em leitura de arquivos extensos, código e raciocínio passo a passo.",
        "limits": "Uso gratuito com conta; recursos avançados têm cota diária.",
        "url": "https://www.kimi.com/", "badge": "Web · Android · iOS",
    },
    {
        "name": "Grok", "provider": "xAI", "cat": "Chat & Imagem",
        "desc": "Assistente com acesso a informações em tempo real e geração de imagens integrada.",
        "limits": "Plano grátis com limite de mensagens e imagens por janela de tempo.",
        "url": "https://grok.com/", "badge": "Web · Android · iOS",
    },
    {
        "name": "Suno", "provider": "Suno AI", "cat": "Áudio & Música",
        "desc": "Cria músicas completas com letra e vocal em português a partir de uma descrição simples.",
        "limits": "Créditos diários grátis (~10 músicas/dia); uso não comercial no plano free.",
        "url": "https://suno.com/", "badge": "Web · Android · iOS",
    },
    {
        "name": "Meta AI", "provider": "Meta", "cat": "Chat & Imagem",
        "desc": "Assistente baseado na família Llama integrado à web e ao WhatsApp/Instagram com geração rápida de imagens.",
        "limits": "Gratuito sem limite rígido de mensagens.",
        "url": "https://www.meta.ai/", "badge": "Web · WhatsApp",
    },
    {
        "name": "Lovable", "provider": "Lovable", "cat": "Criar Apps (Linguagem Natural)",
        "desc": "Cria aplicativos web full-stack completos (front-end, banco e deploy) descrevendo o que você quer em português.",
        "limits": "Plano gratuito com créditos diários e mensais limitados.",
        "url": "https://lovable.dev/", "badge": "Web · Full-stack",
    },
    {
        "name": "Bolt.new", "provider": "StackBlitz", "cat": "Criar Apps (Linguagem Natural)",
        "desc": "Gera, edita, executa e publica aplicativos web inteiros direto no navegador usando comandos em linguagem natural.",
        "limits": "Plano grátis com cota diária e mensal de tokens.",
        "url": "https://bolt.new/", "badge": "Web · Node/React",
    },
    {
        "name": "v0", "provider": "Vercel", "cat": "Criar Apps (Linguagem Natural)",
        "desc": "Transforma prompts em português ou capturas de tela em interfaces e apps React/Next.js prontos para publicar.",
        "limits": "Créditos gratuitos mensais no plano Free.",
        "url": "https://v0.app/", "badge": "Web · Next.js/React",
    },
    {
        "name": "Firebase Studio", "provider": "Google", "cat": "Criar Apps (Linguagem Natural)",
        "desc": "Ambiente na nuvem do Google com Gemini para criar, testar e publicar apps web/mobile em linguagem natural.",
        "limits": "Workspaces gratuitos com conta Google.",
        "url": "https://firebase.studio/", "badge": "Web · Cloud IDE",
    },
    {
        "name": "Replit Agent", "provider": "Replit", "cat": "Criar Apps (Linguagem Natural)",
        "desc": "Cria, configura banco de dados e coloca apps no ar a partir de conversas em linguagem natural.",
        "limits": "Plano Starter gratuito com cota inicial de uso do Agent.",
        "url": "https://replit.com/", "badge": "Web · Mobile · Hosting",
    },
    {
        "name": "Cursor", "provider": "Anysphere", "cat": "Criar Apps (Linguagem Natural)",
        "desc": "Editor de código com IA (Composer/Agent) para criar e evoluir projetos completos em linguagem natural.",
        "limits": "Plano Hobby gratuito com cota mensal de completações e requisições.",
        "url": "https://cursor.com/", "badge": "Microsoft · Linux · macOS",
    },
    {
        "name": "Windsurf", "provider": "Codeium", "cat": "Criar Apps (Linguagem Natural)",
        "desc": "IDE com agente Cascade que cria, edita múltiplos arquivos e executa comandos a partir de instruções naturais.",
        "limits": "Plano gratuito com créditos mensais renováveis.",
        "url": "https://windsurf.com/", "badge": "Microsoft · Linux · macOS",
    },
]


def build_ai(out, apk_map=None):
    """Gera a página compilada de IA (LLMs, Modelos, Agentes & Ferramentas, Hugging Face e IAs Grátis)."""
    from ai_ingest import CATEGORIES, classify_license, is_infinite_ai, classify_ease
    state_path = os.path.join(BASE, "ai_state.json")
    state = {"items": {}, "updated_at": None}
    if os.path.isfile(state_path):
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)

    raw = state.get("items", {})
    items_list = raw.values() if isinstance(raw, dict) else raw
    items = []
    for r in items_list:
        fn = r.get("full_name")
        extra = (apk_map or {}).get(fn, {})
        lic = r.get("license")
        lic_tier, lic_label = classify_license(lic, fn or "", r.get("description") or "")
        src = r.get("source") or ("huggingface" if str(fn or "").startswith("hf/") else "github")
        row_full = {
            "full_name": fn,
            "name": r.get("name"),
            "owner": r.get("owner"),
            "description": r.get("description") or "",
            "html_url": r.get("html_url"),
            "homepage": r.get("homepage") or extra.get("homepage") or "",
            "owner_avatar": r.get("owner_avatar"),
            "language": r.get("language"),
            "license": lic,
            "lic_tier": lic_tier,
            "lic_label": lic_label,
            "source": src,
            "downloads": int(r.get("downloads") or 0),
            "likes": int(r.get("likes") or 0),
            "topics": (r.get("topics") or [])[:8],
            "stars": r.get("stars") or 0,
            "forks": r.get("forks") or 0,
            "open_issues": r.get("open_issues") or 0,
            "created_at": r.get("created_at"),
            "pushed_at": r.get("pushed_at"),
            "first_seen": r.get("first_seen") or r.get("created_at"),
            "apk_url": r.get("apk_url") or extra.get("apk_url"),
            "apk_name": r.get("apk_name") or extra.get("apk_name"),
            "apk_size": r.get("apk_size") or extra.get("apk_size"),
            "apk_version": r.get("apk_version") or extra.get("apk_version"),
            "apk_checked_at": r.get("apk_checked_at") or extra.get("apk_checked_at"),
            "release_tag": r.get("release_tag") or extra.get("release_tag"),
            "release_name": r.get("release_name") or extra.get("release_name"),
            "release_body": r.get("release_body") or extra.get("release_body"),
            "release_date": r.get("release_date") or extra.get("release_date"),
            "release_url": r.get("release_url") or extra.get("release_url"),
            "release_prerelease": r.get("release_prerelease") or extra.get("release_prerelease") or False,
            "release_assets": r.get("release_assets") or extra.get("release_assets") or [],
            "android_stores": r.get("android_stores") or extra.get("android_stores") or [],
            "group": r.get("group") or "model",
            "category": r.get("category") or "texto",
            "history": (r.get("history") or [])[-24:],
        }
        inst = platform_installers(row_full)
        row_full["inf"] = is_infinite_ai(row_full)
        ease_n, ease_lbl = classify_ease(row_full, inst)
        row_full["ease"] = ease_n
        row_full["ease_lbl"] = ease_lbl
        items.append(row_full)
    items.sort(key=lambda x: -(x.get("stars") or 0))

    llm_n = sum(1 for x in items if x["group"] == "llm")
    model_n = sum(1 for x in items if x["group"] == "model")
    agent_n = sum(1 for x in items if x["group"] == "agent")
    hf_n = sum(1 for x in items if x.get("source") == "huggingface")
    inf_n = sum(1 for x in items if x.get("inf"))
    free_n = len(FREE_PROPRIETARY_AIS)
    ai_apk_n = sum(1 for x in items if x.get("apk_url"))
    payload = {
        "updated_at": state.get("updated_at"),
        "categories": CATEGORIES,
        "free_ais": FREE_PROPRIETARY_AIS,
        "items": items,
    }

    body = f"""
<section class="store-head">
  <div class="store-head-top">
    <div>
      <h1 id="ai-title">Compilado de IA</h1>
      <p id="ai-subtitle" class="muted" style="margin:0">LLMs (incl. Português), modelos de imagem/vídeo/áudio, agentes open source, Hugging Face e IAs proprietárias grátis.</p>
    </div>
    <div class="store-kpis">
      <span class="store-kpi"><b>{llm_n}</b> LLMs</span>
      <span class="store-kpi"><b>{model_n}</b> modelos</span>
      <span class="store-kpi"><b>{agent_n}</b> agentes</span>
      <span class="store-kpi"><b>{hf_n}</b> 🤗 HF</span>
      <span class="store-kpi"><b>{free_n}</b> grátis</span>
    </div>
  </div>

  <div class="search-shell">
    <span class="search-ico" aria-hidden="true">🔍</span>
    <label for="ai-q" class="sr-only">Buscar no compilado de IA</label>
    <input id="ai-q" type="search" autocomplete="off" spellcheck="false"
           placeholder="Buscar LLMs, agentes, Hugging Face, áudio, vídeo ou IAs grátis…"
           aria-label="Buscar no compilado de IA">
  </div>

  <div class="ai-tabs" role="tablist" aria-label="Grupos do compilado de IA">
    <button type="button" id="tab-llm" class="ai-tab active" role="tab" aria-selected="true"></button>
    <button type="button" id="tab-model" class="ai-tab" role="tab" aria-selected="false"></button>
    <button type="button" id="tab-agent" class="ai-tab" role="tab" aria-selected="false"></button>
    <button type="button" id="tab-free" class="ai-tab" role="tab" aria-selected="false"></button>
  </div>

  <div class="ai-cats" id="ai-cats" role="group" aria-label="Filtrar por tipo de modelo"></div>
  <p class="muted" id="ai-cat-desc" style="margin:8px 0 12px"></p>

  <div class="store-controls" id="ai-controls">
    <div class="quick-filters" id="ai-mode-filter" role="group" aria-label="Filtrar IA por sistema operacional ou formato">
      <button type="button" class="q-chip active" data-ai-mode="">Todos</button>
      <button type="button" class="q-chip" data-ai-mode="apk">{OS_SVGS["android"]} Android (APK) <span class="n" id="ai-mode-apk-count">{fmt(ai_apk_n)}</span></button>
      <button type="button" class="q-chip" data-ai-mode="windows">{OS_SVGS["windows"]} Microsoft <span class="n" id="ai-mode-win-count">0</span></button>
      <button type="button" class="q-chip" data-ai-mode="linux">{OS_SVGS["linux"]} Linux <span class="n" id="ai-mode-linux-count">0</span></button>
      <button type="button" class="q-chip" data-ai-mode="macos">{OS_SVGS["macos"]} macOS <span class="n" id="ai-mode-mac-count">0</span></button>
      <button type="button" class="q-chip" data-ai-mode="web">🌐 Web (Navegador) <span class="n" id="ai-mode-web-count">0</span></button>
      <button type="button" class="q-chip" data-ai-mode="cli">&gt;_ Linha de comando <span class="n" id="ai-mode-cli-count">0</span></button>
      <button type="button" class="q-chip" data-ai-mode="fav">★ Biblioteca <span class="n" id="ai-fav-count">0</span></button>
    </div>
    <div class="filter-row">
      <select id="ai-lic-filter" class="meta-select" aria-label="Filtrar por licença">
        <option value="">⚖️ Licença: todas</option>
        <option value="free">🟢 Livre (open source)</option>
        <option value="cond">🟡 Com condições (open weight)</option>
        <option value="nc">🔴 Não comercial</option>
      </select>
      <select id="ai-src-filter" class="meta-select" aria-label="Filtrar por origem">
        <option value="">🌐 Origem: todas</option>
        <option value="github">GitHub</option>
        <option value="huggingface">🤗 Hugging Face</option>
      </select>
      <label class="apk-filter"><input type="checkbox" id="ai-only-inf"> ♾️ Só uso infinito (<span id="ai-inf-count">{fmt(inf_n)}</span>)</label>
    </div>
    <div class="seg" id="ai-sort" role="group" aria-label="Ordenar por">
      <button type="button" data-sort="stars" class="active">Em alta</button>
      <button type="button" data-sort="easy">Mais fáceis</button>
      <button type="button" data-sort="downloads">Downloads</button>
      <button type="button" data-sort="updated">Atualizados</button>
      <button type="button" data-sort="new">Novos</button>
      <button type="button" data-sort="name">A–Z</button>
    </div>
  </div>
  <div class="result-bar">
    <p class="muted" id="ai-count" role="status" aria-live="polite"></p>
  </div>
</section>
<section class="grid" id="ai-grid"><!--PRERENDER_AI--></section>
<div class="load-more-wrap">
  <button type="button" class="btn tonal" id="btn-more" hidden></button>
</div>
"""
    extra_css = """
<style>
.ai-tabs{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}
.ai-tab{background:var(--panel);color:var(--muted);border:1px solid var(--border);
  border-radius:12px;padding:9px 14px;font-size:clamp(0.86rem, 0.82rem + 0.22vw, 0.96rem);
  font-weight:600;cursor:pointer;flex:1 1 140px;display:inline-flex;align-items:center;justify-content:center;gap:6px}
.ai-tab.active{color:var(--text);border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
.ai-tab .n{display:inline-block;font-size:12px;background:var(--panel-2);
  padding:1px 8px;border-radius:14px}
.ai-cats{display:flex;gap:8px;flex-wrap:wrap}
.ai-chip{background:var(--panel);color:var(--text);border:1px solid var(--border);
  border-radius:20px;padding:6px 12px;font-size:13px;cursor:pointer;display:inline-flex;align-items:center;gap:4px}
.ai-chip:hover{border-color:var(--cc, var(--accent))}
.ai-chip.active{color:var(--text);border-color:var(--cc, var(--accent));background:var(--panel-2)}
.ai-chip .n{color:var(--muted);font-size:11px;margin-left:2px}
.tag.lic-free{color:#34d399;border-color:rgba(52,211,153,.45);background:rgba(52,211,153,.1)}
.tag.lic-cond{color:#fbbf24;border-color:rgba(251,191,36,.45);background:rgba(251,191,36,.1)}
.tag.lic-nc{color:#f87171;border-color:rgba(248,113,113,.45);background:rgba(248,113,113,.1)}
.tag.hf-tag{color:#facc15;border-color:rgba(250,204,21,.45);background:rgba(250,204,21,.1)}
.tag.inf-tag{color:#38bdf8;border-color:rgba(56,189,248,.45);background:rgba(56,189,248,.12);font-weight:700}
@media (prefers-color-scheme: light){
  .tag.lic-free{color:#047857}
  .tag.lic-cond{color:#b45309}
  .tag.lic-nc{color:#b91c1c}
  .tag.hf-tag{color:#a16207}
  .tag.inf-tag{color:#0369a1}
}
.free-limits{margin:6px 0 0;font-size:.82rem;color:var(--muted)}
.free-ico-wrap{width:46px;height:46px;flex:none;border-radius:12px;background:#ffffff;border:1px solid var(--border);display:grid;place-items:center;padding:5px;box-shadow:0 1px 3px rgba(0,0,0,.14)}
.free-ico{width:100%;height:100%;object-fit:contain;border-radius:7px;display:block}
</style>
"""
    compact_ai = []
    for x in items:
        inst = platform_installers(x)
        pl = {k: {"fmt": v["fmt"], "size": v.get("size") or 0}
              for k, v in inst.items() if k in ("windows", "linux", "macos")}
        av = x.get("owner_avatar") or ""
        if av and "avatars.githubusercontent.com" in av and "s=" not in av:
            av += ("&s=96" if "?" in av else "?s=96")
        row = {
            "full_name": x.get("full_name"),
            "name": x.get("name"),
            "owner": x.get("owner"),
            "description": (x.get("description") or "")[:190],
            "html_url": x.get("html_url"),
            "homepage": x.get("homepage") or "",
            "owner_avatar": av,
            "language": x.get("language"),
            "license": x.get("license") or "",
            "lic_tier": x.get("lic_tier") or "unknown",
            "lic_label": x.get("lic_label") or "",
            "source": x.get("source") or "github",
            "downloads": x.get("downloads") or 0,
            "likes": x.get("likes") or 0,
            "inf": bool(x.get("inf")),
            "ease": int(x.get("ease") or 3),
            "ease_lbl": x.get("ease_lbl") or "",
            "topics": (x.get("topics") or [])[:5],
            "stars": x.get("stars") or 0,
            "forks": x.get("forks") or 0,
            "created_at": x.get("created_at"),
            "pushed_at": x.get("pushed_at"),
            "group": x.get("group") or "model",
            "category": x.get("category") or "texto",
        }
        if x.get("apk_url"):
            row["apk_url"] = x["apk_url"]
            if x.get("apk_size"):
                row["apk_size"] = x["apk_size"]
            if x.get("apk_version"):
                row["apk_version"] = x["apk_version"]
        if pl:
            row["pl"] = pl
        compact_ai.append(row)

    compact_payload = {
        "updated_at": state.get("updated_at"),
        "categories": CATEGORIES,
        "free_ais": FREE_PROPRIETARY_AIS,
        "items": compact_ai,
    }
    meta_only = {
        "updated_at": state.get("updated_at"),
        "categories": CATEGORIES,
        "free_ais": FREE_PROPRIETARY_AIS,
        "items": [],
    }
    meta_json = json.dumps(meta_only, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/").replace("<!--", "<\\!--")
    body = f"<script>window.__AI_DATA__ = {meta_json};</script>\n" + body
    ai_desc = (
        f"Compilado de IA com {llm_n} LLMs, {model_n} modelos, {agent_n} agentes/ferramentas open source, "
        f"{hf_n} modelos do Hugging Face e {free_n} IAs proprietárias com plano grátis."
    )
    ai_ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "Compilado de IA — LLMs, Modelos, Agentes e IAs Grátis",
        "url": site_base_url() + "ia/",
        "inLanguage": "pt-BR",
        "description": ai_desc,
    }
    html = _base_html(
        "../",
        "Compilado de IA — LLMs, Modelos, Agentes e IAs Grátis · GitHub App Hub",
        body,
        extra_head='<link rel="preload" as="fetch" href="../data/ai-index.json" crossorigin>\n' + extra_css,
        page="ai",
        description=ai_desc,
        canonical_path="ia/",
        json_ld=ai_ld,
    )
    html = html.replace("{_SELF_HEAL_JS}", _SELF_HEAL_JS)
    ia_dir = os.path.join(out, "ia")
    os.makedirs(ia_dir, exist_ok=True)

    os.makedirs(os.path.join(out, "data"), exist_ok=True)
    with open(os.path.join(out, "data", "ai.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(out, "data", "ai-index.json"), "w", encoding="utf-8") as f:
        json.dump(compact_payload, f, ensure_ascii=False, separators=(",", ":"))

    # a página já tem o payload inline (data_tag); só falta o script da interface
    script = '<script src="../ai_site.js?v=2"></script>'
    full_html = html.replace("</body>", script + "\n</body>")
    full_html = full_html.replace("{_SELF_HEAL_JS}", _SELF_HEAL_JS)
    with open(os.path.join(ia_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(full_html)
    shutil.copyfile(os.path.join(BASE, "ai_site.js"), os.path.join(out, "ai_site.js"))

    # página dedicada para cada modelo/app do compilado de IA
    for x in items:
        fn = x.get("full_name")
        if not fn:
            continue
        detail = dict(x)
        detail["last_pushed"] = x.get("pushed_at")
        detail["snapshots"] = [{"at": p[0], "stars": p[1]} for p in (x.get("history") or []) if len(p) >= 2]
        detail["langs"] = []
        cat_label = (CATEGORIES.get(x.get("category")) or {}).get("label") or x.get("category")
        depth = len(fn.strip("/").split("/"))
        build_detail(
            out,
            detail,
            page="ai",
            back_href=("../" * (depth + 1)) + "index.html",
            back_label="← Voltar ao compilado de IA",
            rel_root="../" * (depth + 2),
            subdir=os.path.join("ia", "app"),
            cat_label=cat_label,
        )

    print(f"compilado de IA em {out}/ia/index.html: {len(items)} itens (LLMs={llm_n}, modelos={model_n}, agentes={agent_n}, HF={hf_n}, gratis={free_n})")


def build_feed(out, apps, generated_at=None):
    """Gera um data/feed.json leve para notificações nativas Android e o sininho na web."""
    out = os.path.abspath(out)
    os.makedirs(os.path.join(out, "data"), exist_ok=True)
    gen_at = generated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    apk_apps = []
    win_n = lin_n = mac_n = 0
    versions = {}
    catalog_fns = set()
    for a in apps:
        fn = a.get("full_name") or ""
        if not fn:
            continue
        catalog_fns.add(fn)
        inst = platform_installers(a)
        if inst.get("windows"):
            win_n += 1
        if inst.get("linux"):
            lin_n += 1
        if inst.get("macos"):
            mac_n += 1
        ver = (a.get("release_tag") or a.get("apk_version") or "").strip()
        if ver:
            versions[fn] = ver
        if a.get("apk_url"):
            apk_apps.append({
                "fn": fn,
                "n": a.get("name") or fn.split("/")[-1],
                "v": ver,
                "fs": a.get("first_seen") or a.get("created_at") or "",
                "rd": a.get("release_date") or a.get("last_pushed") or "",
            })

    # Inclui versões dos itens de /ia/ para que favoritos de IA também recebam alertas de release
    ai_only = []
    ai_json = os.path.join(out, "data", "ai.json")
    if os.path.isfile(ai_json):
        try:
            with open(ai_json, encoding="utf-8") as f:
                ai_items = json.load(f).get("items") or []
            for x in ai_items:
                fn = x.get("full_name") or ""
                if not fn:
                    continue
                if fn not in catalog_fns:
                    ai_only.append(fn)
                ver = (x.get("release_tag") or x.get("apk_version") or "").strip()
                if ver and fn not in versions:
                    versions[fn] = ver
        except Exception:
            pass

    apk_apps.sort(key=lambda x: (x.get("fs") or "", x.get("rd") or ""), reverse=True)
    recent_sorted = sorted(
        apps,
        key=lambda a: (a.get("first_seen") or a.get("created_at") or ""),
        reverse=True,
    )[:40]
    recent_apps = [
        {
            "fn": a["full_name"],
            "n": a.get("name") or a["full_name"].split("/")[-1],
            "m": install_mode(a),
            "p": list(platform_installers(a).keys()),
            "v": (a.get("release_tag") or a.get("apk_version") or "").strip(),
            "fs": a.get("first_seen") or a.get("created_at") or "",
        }
        for a in recent_sorted if a.get("full_name")
    ]
    feed = {
        "generated_at": gen_at,
        "app_hub": {
            "version": APP_VERSION,
            "code": int(APP_VERSION_CODE),
            "apk_url": "https://leonardogomessantoslaina.github.io/gh-app-hub/downloads/app-hub.apk",
        },
        "total_apps": len(apps),
        "total_apk": len(apk_apps),
        "total_windows": win_n,
        "total_linux": lin_n,
        "total_macos": mac_n,
        "apk_apps": apk_apps,
        "recent_apps": recent_apps,
        "versions": versions,
        "ai_only": ai_only,
    }
    with open(os.path.join(out, "data", "feed.json"), "w", encoding="utf-8") as f:
        json.dump(feed, f, ensure_ascii=False, separators=(",", ":"))
    return feed


def compute_star_growth(snapshots):
    """Return positive star growth over the last ~7 days (or available snapshot span)."""
    if not snapshots or len(snapshots) < 2:
        return 0
    latest = snapshots[-1]
    latest_stars = int(latest.get("stars") or 0)
    if latest_stars <= 0:
        return 0
    from datetime import timedelta
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    base_stars = None
    for s in snapshots:
        at = s.get("at") or ""
        if at >= cutoff:
            base_stars = int(s.get("stars") or 0)
            break
    if base_stars is None:
        base_stars = int(snapshots[0].get("stars") or 0)
    return max(0, latest_stars - base_stars)


def compact_app_entry(a, star_growth=0):
    """Build an ultra-light listing record for data/apps-index.json (fast on 3G/4G/5G)."""
    inst = platform_installers(a)
    pl = {k: {"fmt": v["fmt"], "size": v.get("size") or 0}
          for k, v in inst.items() if k in ("windows", "linux", "macos")}
    av = a.get("owner_avatar") or ""
    if av and "avatars.githubusercontent.com" in av and "s=" not in av:
        av += ("&s=96" if "?" in av else "?s=96")
    row = {
        "full_name": a.get("full_name") or "",
        "name": a.get("name") or "",
        "owner": a.get("owner") or "",
        "description": (a.get("description") or "")[:190],
        "html_url": a.get("html_url") or "",
        "stars": int(a.get("stars") or 0),
        "forks": int(a.get("forks") or 0),
    }
    if a.get("homepage"):
        row["homepage"] = a["homepage"]
    if av:
        row["owner_avatar"] = av
    if a.get("language"):
        row["language"] = a["language"]
    if a.get("license"):
        row["license"] = a["license"]
    topics = (a.get("topics") or [])[:6]
    if topics:
        row["topics"] = topics
    if a.get("first_seen"):
        row["first_seen"] = a["first_seen"]
    if a.get("last_pushed"):
        row["last_pushed"] = a["last_pushed"]
    if a.get("apk_url"):
        row["apk_url"] = a["apk_url"]
        if a.get("apk_size"):
            row["apk_size"] = a["apk_size"]
        if a.get("apk_version"):
            row["apk_version"] = a["apk_version"]
    if a.get("release_tag"):
        row["release_tag"] = a["release_tag"]
    if pl:
        row["pl"] = pl
    sg = int(star_growth if star_growth is not None else (a.get("sg") or 0))
    if sg > 0:
        row["sg"] = sg
    return row


def build_compact_index(out, apps, growth_map=None):
    """Write lightweight data/apps-index.json (~85% smaller than apps.json) for 3G/4G/5G."""
    out = os.path.abspath(out)
    os.makedirs(os.path.join(out, "data"), exist_ok=True)
    gm = growth_map or {}
    sorted_apps = sorted(apps, key=lambda a: -(a.get("stars") or 0))
    compact = [compact_app_entry(a, gm.get(a.get("full_name"), a.get("sg") or 0)) for a in sorted_apps]
    payload = {"total": len(compact), "items": compact}
    with open(os.path.join(out, "data", "apps-index.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    return payload


# ---------------------------------------------------------------- páginas legais (LGPD) & SEO
def build_legal_pages(out):
    """Gera páginas obrigatórias de Política de Privacidade (LGPD) e Termos de Uso."""
    out = os.path.abspath(out)
    cfg = load_site_config()
    site_name = cfg.get("site_name") or "GitHub App Hub"
    email = (cfg.get("contact_email") or "leonardogomeslaina@gmail.com").strip()
    updated = datetime.now(timezone.utc).strftime("%d/%m/%Y")

    priv_body = f"""
<article class="panel legal-doc">
  <a class="back" href="../index.html">← Voltar ao catálogo</a>
  <h1>Política de Privacidade</h1>
  <p class="muted">Última atualização: {updated} · Conforme a Lei Geral de Proteção de Dados (LGPD — Lei nº 13.709/2018)</p>

  <h2>1. Quem somos</h2>
  <p>O <strong>{esc(site_name)}</strong> é um diretório open source que organiza e facilita a descoberta de aplicativos publicados publicamente no GitHub para Android, Microsoft, Linux, macOS, Web e IA.</p>

  <h2>2. Quais dados coletamos</h2>
  <ul>
    <li><strong>Navegação sem conta:</strong> você pode usar todo o catálogo sem fazer login. Preferências de tema (claro/escuro), modo de visualização e sua Biblioteca local ficam salvas apenas no navegador (<code>localStorage</code>) do seu dispositivo.</li>
    <li><strong>Login opcional (Firebase Authentication):</strong> se você optar por entrar com Google, GitHub ou E-mail/Senha para sincronizar sua Biblioteca entre dispositivos, recebemos apenas o identificador da conta (UID), nome de exibição e endereço de e-mail fornecidos pelo provedor.</li>
    <li><strong>Biblioteca na nuvem (Cloud Firestore):</strong> quando autenticado, armazenamos apenas a lista de repositórios salvos (favoritos) e a data da última sincronização no documento privado <code>users/{{uid}}</code>, acessível exclusivamente pela sua conta.</li>
  </ul>

  <h2>3. Cookies, cache e anúncios</h2>
  <p>Utilizamos cache local (Service Worker / Cache Storage) para garantir abertura rápida mesmo em redes 3G/4G/5G e uso offline. Caso venhamos a exibir anúncios (como Google AdSense), provedores terceiros poderão usar cookies para medir desempenho e personalizar anúncios de acordo com as configurações de privacidade do seu navegador.</p>

  <h2>4. Downloads e links externos</h2>
  <p>Os arquivos de instalação (<code>.apk</code>, <code>.exe</code>, <code>.dmg</code>, <code>.AppImage</code>, <code>.deb</code>, etc.) são baixados diretamente dos repositórios oficiais no GitHub ou de lojas indicadas pelos próprios autores. O {esc(site_name)} não hospeda binários de terceiros nem monitora arquivos instalados no seu aparelho.</p>

  <h2>5. Seus direitos e exclusão de dados (LGPD)</h2>
  <p>Você pode desconectar sua conta a qualquer momento, limpar os dados locais do navegador ou solicitar a exclusão definitiva dos seus dados sincronizados enviando um e-mail para <a href="mailto:{esc(email)}">{esc(email)}</a>.</p>
</article>
"""
    priv_html = _base_html(
        "../",
        f"Política de Privacidade · {site_name}",
        priv_body,
        page="legal",
        banner=False,
        description=f"Política de Privacidade (LGPD) do {site_name}: como tratamos login opcional, sincronização da Biblioteca, cache e downloads do GitHub.",
        canonical_path="privacidade/",
    )
    priv_dir = os.path.join(out, "privacidade")
    os.makedirs(priv_dir, exist_ok=True)
    with open(os.path.join(priv_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(priv_html)

    terms_body = f"""
<article class="panel legal-doc">
  <a class="back" href="../index.html">← Voltar ao catálogo</a>
  <h1>Termos de Uso</h1>
  <p class="muted">Última atualização: {updated}</p>

  <h2>1. Natureza do serviço</h2>
  <p>O <strong>{esc(site_name)}</strong> é um catálogo informativo e open source que indexa projetos públicos hospedados no GitHub. Não somos desenvolvedores, distribuidores oficiais nem responsáveis pelos softwares listados de terceiros.</p>

  <h2>2. Downloads e segurança</h2>
  <p>Todos os links de download apontam diretamente para as releases públicas oficiais no GitHub (ou lojas oficiais vinculadas pelo autor). Antes de instalar qualquer aplicativo no Android, Microsoft, Linux ou macOS, verifique a página do projeto, a licença e as permissões solicitadas. O uso dos softwares baixados é de responsabilidade do usuário.</p>

  <h2>3. Propriedade intelectual e marcas</h2>
  <p>Cada aplicativo listado pertence aos seus respectivos autores e segue a licença open source definida em seu repositório. As marcas e ícones de GitHub, Android, Google, Microsoft, Linux e Apple pertencem aos seus respectivos proprietários; o {esc(site_name)} não possui afiliação ou endosso oficial dessas empresas.</p>

  <h2>4. Disponibilidade e alterações</h2>
  <p>O catálogo é atualizado automaticamente e pode ser modificado, suspenso ou reorganizado a qualquer momento sem aviso prévio.</p>

  <h2>5. Remoção de projetos e contato</h2>
  <p>Se você é autor de um repositório listado e deseja atualizar informações ou solicitar a remoção do índice, entre em contato pelo e-mail <a href="mailto:{esc(email)}">{esc(email)}</a> ou abra uma issue no repositório oficial do projeto.</p>
</article>
"""
    terms_html = _base_html(
        "../",
        f"Termos de Uso · {site_name}",
        terms_body,
        page="legal",
        banner=False,
        description=f"Termos de Uso do {site_name}: regras de utilização do catálogo open source, downloads de releases do GitHub e canal de contato.",
        canonical_path="termos/",
    )
    terms_dir = os.path.join(out, "termos")
    os.makedirs(terms_dir, exist_ok=True)
    with open(os.path.join(terms_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(terms_html)


# ---------------------------------------------------------------- coleções SEO (/colecoes/)
COLLECTIONS = [
    {
        "slug": "melhores-apps-android-open-source",
        "ico": OS_SVGS["android"],
        "short": "Android (APK)",
        "title": "Melhores Apps Android Open Source (APK grátis e sem anúncios)",
        "desc": "Seleção atualizada automaticamente dos melhores aplicativos open source para Android com download direto do APK oficial no GitHub.",
        "kind": "apps",
        "cta_href": "../../index.html?mode=apk",
        "cta_label": "Ver todos os apps Android (APK) →",
    },
    {
        "slug": "melhores-jogos-open-source",
        "ico": "🎮",
        "short": "Jogos Open Source",
        "title": "Melhores Jogos Open Source (Android, Microsoft, Linux e macOS)",
        "desc": "Os jogos gratuitos e de código aberto mais populares do GitHub, com instaladores diretos para celular e computador.",
        "kind": "apps",
        "cta_href": "../../index.html?cat=games",
        "cta_label": "Explorar todos os jogos →",
    },
    {
        "slug": "melhores-apps-microsoft",
        "ico": OS_SVGS["windows"],
        "short": "Microsoft (Windows)",
        "title": "Melhores Programas Grátis e Open Source para Microsoft (Windows)",
        "desc": "Alternativas gratuitas e open source com instalador oficial (.exe/.msi) para Microsoft Windows, atualizadas direto das releases do GitHub.",
        "kind": "apps",
        "cta_href": "../../index.html?mode=windows",
        "cta_label": "Ver todos os apps para Microsoft →",
    },
    {
        "slug": "melhores-apps-linux-macos",
        "ico": OS_SVGS["linux"],
        "short": "Linux & macOS",
        "title": "Melhores Apps Open Source para Linux e macOS",
        "desc": "Programas gratuitos com pacotes prontos (.AppImage, .deb, .rpm, .dmg, .pkg) para Linux e macOS direto do GitHub.",
        "kind": "apps",
        "cta_href": "../../index.html?mode=linux",
        "cta_label": "Ver todos os apps para Linux/macOS →",
    },
    {
        "slug": "melhores-ias-gratis-portugues",
        "ico": "🇧🇷",
        "short": "IAs em Português",
        "title": "Melhores IAs Grátis em Português (LLMs e Assistentes)",
        "desc": "Modelos de linguagem open source treinados ou adaptados para português (Tucano, GAIA, Sabiá) e assistentes de IA gratuitos.",
        "kind": "ai",
        "cta_href": "../../ia/index.html?tipo=portugues",
        "cta_label": "Abrir todas as IAs em Português →",
    },
    {
        "slug": "melhores-ias-criar-apps",
        "ico": "🛠️",
        "short": "Criar Apps com IA",
        "title": "Melhores IAs para Criar Aplicativos em Linguagem Natural",
        "desc": "Ferramentas open source (Bolt.diy, Dyad, Open Lovable, GPT Engineer) e plataformas grátis (Lovable, Bolt.new, v0, Firebase Studio) para criar apps conversando em português.",
        "kind": "ai",
        "cta_href": "../../ia/index.html?tipo=apps",
        "cta_label": "Ver todas as IAs de Criar Apps →",
    },
]

_GAME_HINTS = ("game", "games", "gaming", "emulator", "retro", "rpg", "voxel", "chess", "minecraft", "roguelike", "godot")


def _select_collection_apps(slug, apps):
    sorted_apps = sorted(apps or [], key=lambda a: -(a.get("stars") or 0))
    if slug == "melhores-apps-android-open-source":
        return [a for a in sorted_apps if a.get("apk_url")][:36]
    if slug == "melhores-jogos-open-source":
        out = []
        for a in sorted_apps:
            txt = " ".join([
                str(a.get("name") or ""),
                str(a.get("description") or ""),
                " ".join(a.get("topics") or []),
            ]).lower()
            if any(h in txt for h in _GAME_HINTS):
                out.append(a)
                if len(out) >= 36:
                    break
        return out
    if slug == "melhores-apps-microsoft":
        return [a for a in sorted_apps if platform_installers(a).get("windows")][:36]
    if slug == "melhores-apps-linux-macos":
        return [a for a in sorted_apps if (platform_installers(a).get("linux") or platform_installers(a).get("macos"))][:36]
    return []


def _col_free_card(x):
    initial = esc((x.get("name") or "A")[:1].upper())
    url = safe_http_url(x.get("url")) or "#"
    return (
        f'<article class="card">'
        f'<a class="card-top" href="{esc(url)}" target="_blank" rel="noopener">'
        f'<span class="app-monogram" aria-hidden="true">{initial}</span>'
        f'<div><h3>{esc(x.get("name"))}</h3><div class="muted">{esc(x.get("provider"))}</div></div></a>'
        f'<p class="desc">{esc(x.get("desc"))}</p>'
        f'<div class="tags"><span class="tag">🔴 Proprietária · Grátis</span><span class="tag">{esc(x.get("cat"))}</span></div>'
        f'<div class="card-foot"><span class="muted">Plano gratuito oficial</span><span class="spacer"></span>'
        f'<a class="btn tiny primary" href="{esc(url)}" target="_blank" rel="noopener">Acessar ↗</a></div></article>'
    )


def build_collections(out, apps):
    """Gera /colecoes/ e páginas individuais de coleção otimizadas para SEO (ItemList JSON-LD)."""
    out = os.path.abspath(out)
    site = site_base_url()
    ai_items = []
    ai_cats = {}
    ai_path = os.path.join(out, "data", "ai-index.json")
    if os.path.isfile(ai_path):
        try:
            with open(ai_path, encoding="utf-8") as f:
                ad = json.load(f)
            ai_items = ad.get("items") or []
            ai_cats = ad.get("categories") or {}
        except Exception:
            pass

    col_root = os.path.join(out, "colecoes")
    os.makedirs(col_root, exist_ok=True)
    hub_cards = []

    for col in COLLECTIONS:
        slug = col["slug"]
        canon_path = f"colecoes/{slug}/"
        cards_html = []
        ld_items = []

        if col["kind"] == "apps":
            picked = _select_collection_apps(slug, apps)
            for idx, a in enumerate(picked, 1):
                c_html = _card(a).replace('href="app/', 'href="../../app/')
                cards_html.append(c_html)
                if idx <= 20 and a.get("full_name"):
                    ld_items.append({
                        "@type": "ListItem",
                        "position": idx,
                        "name": a.get("name") or a["full_name"],
                        "url": f"{site}app/{a['full_name']}/",
                    })
        else:
            target_cat = "portugues" if slug == "melhores-ias-gratis-portugues" else "apps"
            picked_ai = sorted(
                [x for x in ai_items if x.get("category") == target_cat],
                key=lambda x: -((x.get("downloads") or 0) + (x.get("stars") or 0)),
            )[:24]
            for idx, x in enumerate(picked_ai, 1):
                c_html = _ai_card(x, ai_cats).replace('href="../ia/app/', 'href="../../ia/app/')
                cards_html.append(c_html)
                if idx <= 20 and x.get("full_name"):
                    ld_items.append({
                        "@type": "ListItem",
                        "position": idx,
                        "name": x.get("name") or x["full_name"],
                        "url": f"{site}ia/app/{x['full_name']}/",
                    })
            if slug == "melhores-ias-criar-apps":
                free_pick = [x for x in FREE_PROPRIETARY_AIS if "Criar Apps" in (x.get("cat") or "")]
            else:
                free_pick = [x for x in FREE_PROPRIETARY_AIS if "Chat" in (x.get("cat") or "") or "Estudo" in (x.get("cat") or "")][:8]
            for x in free_pick:
                cards_html.append(_col_free_card(x))

        n_cards = len(cards_html)
        hub_cards.append(
            f'<a class="card col-hub-card" href="./{esc(slug)}/index.html">'
            f'<div class="col-hub-ico" aria-hidden="true">{col["ico"]}</div>'
            f'<h3>{esc(col["title"])}</h3>'
            f'<p class="desc">{esc(col["desc"])}</p>'
            f'<div class="card-foot"><span class="tag">{n_cards} destaques</span><span class="spacer"></span><span class="btn tiny tonal">Abrir guia →</span></div>'
            f'</a>'
        )

        body = f"""
<section class="store-head">
  <a class="back" href="../index.html">← Todas as coleções</a>
  <div class="store-head-top" style="margin-top:8px">
    <div>
      <h1>{col["ico"]} {esc(col["title"])}</h1>
      <p class="muted" style="margin:4px 0 0">{esc(col["desc"])}</p>
    </div>
    <div class="store-kpis">
      <span class="store-kpi"><b>{n_cards}</b> selecionados</span>
    </div>
  </div>
  <div style="margin-top:12px;display:flex;gap:8px;flex-wrap:wrap">
    <a class="btn tiny primary" href="{esc(col["cta_href"])}">{esc(col["cta_label"])}</a>
    <a class="btn tiny" href="../../index.html">Explorar catálogo completo</a>
  </div>
</section>
<section class="grid">{"".join(cards_html) or '<p class="empty">Catálogo em atualização.</p>'}</section>
"""
        ld = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": col["title"],
            "description": col["desc"],
            "url": site + canon_path,
            "numberOfItems": n_cards,
            "itemListElement": ld_items,
        }
        page_html = _base_html(
            "../../",
            f"{col['title']} · GitHub App Hub",
            body,
            page="catalog",
            banner=False,
            description=col["desc"],
            canonical_path=canon_path,
            json_ld=ld,
        )
        cdir = os.path.join(col_root, slug)
        os.makedirs(cdir, exist_ok=True)
        with open(os.path.join(cdir, "index.html"), "w", encoding="utf-8") as f:
            f.write(page_html)

    hub_body = f"""
<section class="store-head">
  <a class="back" href="../index.html">← Voltar ao catálogo</a>
  <h1 style="margin:8px 0 4px">📚 Coleções e Guias do App Hub</h1>
  <p class="muted" style="margin:0">Listas temáticas sempre atualizadas automaticamente com os melhores aplicativos e IAs open source gratuitos.</p>
</section>
<section class="grid">{"".join(hub_cards)}</section>
"""
    hub_html = _base_html(
        "../",
        "Coleções e Guias de Apps & IAs Open Source · GitHub App Hub",
        hub_body,
        page="catalog",
        banner=False,
        description="Guias e coleções atualizadas com os melhores apps Android (APK), jogos open source, programas para Microsoft/Linux/macOS e IAs grátis.",
        canonical_path="colecoes/",
    )
    with open(os.path.join(col_root, "index.html"), "w", encoding="utf-8") as f:
        f.write(hub_html)
    return len(COLLECTIONS)


def build_downloads_page(out):
    """Gera /downloads/index.html com download oficial do App Hub para Android (APK), Microsoft Windows (.exe) e PWA."""
    out = os.path.abspath(out)
    dl_dir = os.path.join(out, "downloads")
    os.makedirs(dl_dir, exist_ok=True)
    has_win_exe = os.path.isfile(os.path.join(dl_dir, "AppHub-Windows.exe"))
    win_cta = (
        '<a class="btn primary" href="./AppHub-Windows.exe" download>⬇ Baixar AppHub-Windows.exe</a>'
        if has_win_exe else
        '<a class="btn primary" href="https://github.com/leonardogomessantoslaina/gh-app-hub/actions" target="_blank" rel="noopener">⚙ Compilando .exe no GitHub Actions ↗</a>'
    )
    body = f"""
<section class="store-head">
  <a class="back" href="../index.html">← Voltar ao catálogo</a>
  <div class="store-head-top" style="margin-top:8px">
    <div>
      <h1 id="downloads-title">⬇️ Downloads — GitHub App Hub</h1>
      <p id="downloads-subtitle" class="muted" style="margin:4px 0 0">Instale o GitHub App Hub no seu celular Android, no Microsoft Windows ou como app leve (PWA) no Linux e macOS.</p>
    </div>
    <div class="store-kpis">
      <span class="store-kpi"><b>v{esc(APP_VERSION)}</b> atual</span>
      <span class="store-kpi"><b>100%</b> grátis</span>
    </div>
  </div>
</section>

<section class="grid downloads-grid" id="downloads">
  <article class="card dl-card">
    <div class="card-top">
      <span class="app-monogram" aria-hidden="true">{OS_SVGS["android"]}</span>
      <div><h3>App Hub para Android</h3><div class="muted">APK oficial · v{esc(APP_VERSION)} (build {esc(APP_VERSION_CODE)})</div></div>
    </div>
    <p class="desc">Loja completa no celular com abertura rápida no 3G/4G/5G, alertas automáticos de novos releases e <strong>limpeza automática dos APKs temporários</strong> após instalar ou atualizar para não encher seu espaço.</p>
    <div class="tags">
      <span class="tag apk-tag">{OS_SVGS["android"]} Android 8+</span>
      <span class="tag">♾️ Sem anúncios</span>
      <span class="tag">Auto-atualização</span>
    </div>
    <div class="card-foot">
      <a class="btn primary" href="./app-hub.apk" download>⬇ Baixar app-hub.apk</a>
    </div>
  </article>

  <article class="card dl-card">
    <div class="card-top">
      <span class="app-monogram" aria-hidden="true">{OS_SVGS["windows"]}</span>
      <div><h3>App Hub para Microsoft Windows</h3><div class="muted">Executável portátil (.exe) · janela própria</div></div>
    </div>
    <p class="desc">Um arquivo só, <strong>sem instalar nada</strong>: dê dois cliques e o GitHub App Hub abre em janela dedicada (sem barras do navegador), sempre atualizado com +7.100 apps, +1.690 IAs e ~2.000 Cursos de IA.</p>
    <div class="tags">
      <span class="tag win-tag">{OS_SVGS["windows"]} Windows 10 / 11</span>
      <span class="tag">Portátil (.exe)</span>
      <span class="tag">Open source</span>
    </div>
    <p class="muted" style="font-size:.82rem;margin:6px 0 0">Dica: se o Windows SmartScreen exibir aviso por ser open source independente, clique em <em>Mais informações → Executar assim mesmo</em>.</p>
    <div class="card-foot">
      {win_cta}
    </div>
  </article>

  <article class="card dl-card">
    <div class="card-top">
      <span class="app-monogram" aria-hidden="true">{OS_SVGS["linux"]}</span>
      <div><h3>Linux, macOS &amp; Navegador (PWA)</h3><div class="muted">Instalação em 1 clique pelo navegador</div></div>
    </div>
    <p class="desc">Funciona em qualquer sistema (Linux, macOS, ChromeOS, iOS) com cache offline inteligente. No Chrome, Edge ou Brave, clique no ícone de <strong>Instalar app</strong> na barra de endereço.</p>
    <div class="tags">
      <span class="tag linux-tag">{OS_SVGS["linux"]} Linux</span>
      <span class="tag mac-tag">{OS_SVGS["macos"]} macOS</span>
      <span class="tag web-tag">🌐 Web / PWA</span>
    </div>
    <div class="card-foot">
      <a class="btn tonal" href="../index.html">Abrir versão Web →</a>
    </div>
  </article>
</section>
"""
    html = _base_html(
        "../",
        "Downloads — App Hub para Android (APK) e Microsoft Windows (.exe) · GitHub App Hub",
        body,
        page="catalog",
        banner=False,
        description="Baixe o GitHub App Hub grátis para Android (.apk), Microsoft Windows (.exe portátil) ou instale como PWA no Linux e macOS.",
        canonical_path="downloads/",
    )
    with open(os.path.join(dl_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)


def build_courses_page(out, ai_items=None):
    """Gera /cursos-ia/index.html e /data/courses.json com cursos, treinamentos, provas e certificações de IA."""
    import urllib.parse
    from courses_catalog import get_all_courses, TOPIC_META

    out = os.path.abspath(out)
    if ai_items is None:
        for cand in ("ai-index.json", "ai.json"):
            p = os.path.join(out, "data", cand)
            if os.path.isfile(p):
                try:
                    with open(p, encoding="utf-8") as f:
                        ai_items = json.load(f).get("items") or []
                    break
                except Exception:
                    pass
    courses = get_all_courses(ai_items or [])
    os.makedirs(os.path.join(out, "data"), exist_ok=True)
    with open(os.path.join(out, "data", "courses.json"), "w", encoding="utf-8") as f:
        json.dump(
            {"total": len(courses), "generated_at": datetime.now(timezone.utc).isoformat(), "items": courses},
            f,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    total_n = len(courses)
    free_cert_n = sum(1 for c in courses if c.get("price_type") == "free_cert")
    free_all_n = sum(1 for c in courses if c.get("price_type") in ("free", "free_cert"))
    cert_n = sum(1 for c in courses if c.get("kind") in ("certificacao", "simulado"))
    pt_n = sum(1 for c in courses if c.get("lang") in ("pt", "multi"))

    topic_pills = '<button type="button" class="pill active" data-c-topic="all">Todas as áreas</button>' + "".join(
        f'<button type="button" class="pill" data-c-topic="{esc(k)}">{esc(v)}</button>'
        for k, v in TOPIC_META.items()
    )

    def _course_card_ssr(c):
        dom = c.get("domain") or ""
        init_ch = esc(((c.get("provider") or c.get("title") or "I")[:1]).upper())
        fav = (
            f'<img class="course-ico" src="https://www.google.com/s2/favicons?domain={urllib.parse.quote(dom)}&sz=64" '
            f'alt="" width="40" height="40" loading="lazy" decoding="async" '
            f'onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'grid\'">'
            f'<span class="app-monogram" style="display:none" aria-hidden="true">{init_ch}</span>'
            if dom else f'<span class="app-monogram" aria-hidden="true">{init_ch}</span>'
        )
        pt = c.get("price_type") or "free"
        p_cls = {
            "free_cert": "c-price-free-cert",
            "free": "c-price-free",
            "freemium": "c-price-freemium",
            "paid": "c-price-paid",
        }.get(pt, "c-price-free")
        exam_tag = (
            f'<span class="tag c-exam-tag" title="Código oficial da prova">🎯 {esc(c.get("exam_code"))}</span>'
            if c.get("exam_code") else ""
        )
        stars_html = f'<span title="Estrelas no GitHub">★ {fmt(c.get("stars"))}</span>' if c.get("stars") else ""
        dur_html = f'<span class="muted">⏱ {esc(c.get("duration"))}</span>' if c.get("duration") else ""
        return (
            f'<article class="card course-card">'
            f'<a class="card-top" href="{esc(c.get("url"))}" target="_blank" rel="noopener">{fav}'
            f'<div><h3>{esc(c.get("title"))}</h3><div class="muted">{esc(c.get("provider"))}</div></div></a>'
            f'<p class="desc">{esc(c.get("summary"))}</p>'
            f'<div class="tags">'
            f'<span class="tag {p_cls}">{esc(c.get("price_tag") or c.get("price_label"))}</span>'
            f'<span class="tag">{esc(c.get("kind_lbl") or c.get("kind"))}</span>'
            f'<span class="tag">{esc(c.get("level_lbl") or c.get("level"))}</span>'
            f'<span class="tag">{esc(c.get("lang_lbl") or c.get("lang"))}</span>'
            f'<span class="tag">{esc(c.get("topic_lbl") or c.get("topic"))}</span>'
            f'{exam_tag}</div>'
            f'<div class="course-price-note">{esc(c.get("price_label"))}</div>'
            f'<div class="card-foot">{stars_html}{dur_html}<span class="spacer"></span>'
            f'<a class="btn tiny primary" href="{esc(c.get("url"))}" target="_blank" rel="noopener">Acessar oficial ↗</a>'
            f'</div></article>'
        )

    _SCHOOL_RULES = [
        (re.compile(r"anthropic|claude academy", re.I), "Anthropic · Claude Academy", "academy.claude.com", "https://academy.claude.com/"),
        (re.compile(r"openai", re.I), "OpenAI Academy", "openai.com", "https://academy.openai.com/"),
        (re.compile(r"microsoft|azure", re.I), "Microsoft Learn & Azure AI", "learn.microsoft.com", "https://learn.microsoft.com/pt-br/training/"),
        (re.compile(r"deeplearning\.ai", re.I), "DeepLearning.AI", "deeplearning.ai", "https://www.deeplearning.ai/courses/"),
        (re.compile(r"langchain", re.I), "LangChain Academy", "academy.langchain.com", "https://academy.langchain.com/"),
        (re.compile(r"timson", re.I), "Timson AI Academy", "timsonaiacademy.com", "https://timsonaiacademy.com/academy/"),
        (re.compile(r"learn prompting", re.I), "Learn Prompting", "learnprompting.org", "https://learnprompting.org/courses"),
        (re.compile(r"hugging face", re.I), "Hugging Face Learn", "huggingface.co", "https://huggingface.co/learn"),
        (re.compile(r"bradesco", re.I), "Fundação Bradesco (EV)", "ev.org.br", "https://www.ev.org.br/areas-de-interesse/inteligencia-artificial"),
        (re.compile(r"enap|escola virtual", re.I), "ENAP · Escola Virtual.Gov", "escolavirtual.gov.br", "https://www.escolavirtual.gov.br/catalogo"),
        (re.compile(r"fiap|eu capacito", re.I), "FIAP & Eu Capacito", "fiap.com.br", "https://www.eucapacito.com.br/"),
        (re.compile(r"google|gemini", re.I), "Google AI & Cloud Skills", "skills.google", "https://www.skills.google/"),
        (re.compile(r"\baws\b|amazon web services", re.I), "AWS Skill Builder & Certifications", "aws.amazon.com", "https://skillbuilder.aws/"),
        (re.compile(r"nvidia", re.I), "NVIDIA Deep Learning Institute", "nvidia.com", "https://www.nvidia.com/en-us/training/"),
        (re.compile(r"\bibm\b|cognitive class|skillsbuild", re.I), "IBM SkillsBuild & Cognitive Class", "skillsbuild.org", "https://skillsbuild.org/students/course-catalog/artificial-intelligence"),
        (re.compile(r"neo4j", re.I), "Neo4j GraphAcademy", "graphacademy.neo4j.com", "https://graphacademy.neo4j.com/categories/llms/"),
        (re.compile(r"kaggle", re.I), "Kaggle Learn", "kaggle.com", "https://www.kaggle.com/learn"),
        (re.compile(r"stanford", re.I), "Stanford University (AI)", "stanford.edu", "https://online.stanford.edu/artificial-intelligence"),
        (re.compile(r"berkeley", re.I), "UC Berkeley (AI)", "berkeley.edu", "https://llmagents-learning.org/"),
        (re.compile(r"helsinki", re.I), "University of Helsinki (Elements of AI)", "elementsofai.com", "https://www.elementsofai.com/"),
        (re.compile(r"coursera", re.I), "Coursera (AI & ML)", "coursera.org", "https://www.coursera.org/browse/data-science/machine-learning"),
    ]
    _p_ord = {"free_cert": 0, "free": 1, "freemium": 2, "paid": 3}
    groups_map = {}
    for c in courses:
        hay = f"{c.get('provider') or ''} {c.get('domain') or ''}"
        sc = None
        for rx, nm, dm, u in _SCHOOL_RULES:
            if rx.search(hay):
                sc = (nm, dm, u)
                break
        if not sc:
            sc = (c.get("provider") or c.get("title") or "Escola", c.get("domain") or "", c.get("url") or "#")
        k = sc[0].lower()
        if k not in groups_map:
            groups_map[k] = {"name": sc[0], "domain": sc[1], "url": sc[2], "items": [], "feat": False, "stars": 0}
        g = groups_map[k]
        g["items"].append(c)
        if c.get("featured"):
            g["feat"] = True
        g["stars"] = max(g["stars"], int(c.get("stars") or 0))
    grouped = sorted(groups_map.values(), key=lambda g: (1 if g["feat"] else 0, 1 if len(g["items"]) > 1 else 0, len(g["items"]), g["stars"]), reverse=True)

    def _school_card_ssr(g):
        lst = g["items"]
        if len(lst) == 1:
            return _course_card_ssr(lst[0])
        dom = g["domain"]
        init_ch = esc((g["name"][:1] or "I").upper())
        fav = (
            f'<img class="course-ico" src="https://www.google.com/s2/favicons?domain={urllib.parse.quote(dom)}&sz=64" '
            f'alt="" width="40" height="40" loading="lazy" decoding="async" '
            f'onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'grid\'">'
            f'<span class="app-monogram" style="display:none" aria-hidden="true">{init_ch}</span>'
            if dom else f'<span class="app-monogram" aria-hidden="true">{init_ch}</span>'
        )
        best_p = min(lst, key=lambda x: _p_ord.get(x.get("price_type") or "free", 4))
        p_cls = {"free_cert": "c-price-free-cert", "free": "c-price-free", "freemium": "c-price-freemium", "paid": "c-price-paid"}.get(best_p.get("price_type") or "free", "c-price-free")
        preview = " · ".join(x.get("title") or "" for x in lst[:4])
        extra_s = f" e mais {len(lst) - 4}…" if len(lst) > 4 else "."
        summary = f"Portal unificado da {g['name']} com {len(lst)} cursos, trilhas ou simulados de IA. Inclui: {preview}{extra_s}"
        sub_li = "".join(
            f'<li><a href="{esc(x.get("url"))}" target="_blank" rel="noopener">{esc(x.get("title"))}</a>'
            f'<span class="school-sub-meta">{esc(x.get("price_tag") or "")}</span></li>'
            for x in lst[:25]
        )
        return (
            f'<article class="card course-card school-group-card">'
            f'<a class="card-top" href="{esc(g["url"])}" target="_blank" rel="noopener">{fav}'
            f'<div><h3>{esc(g["name"])}</h3><div class="muted">Portal unificado · {len(lst)} cursos / trilhas</div></div></a>'
            f'<p class="desc">{esc(summary)}</p>'
            f'<div class="tags"><span class="tag c-school-count">🏫 {len(lst)} cursos</span>'
            f'<span class="tag {p_cls}">{esc(best_p.get("price_tag") or best_p.get("price_label"))}</span></div>'
            f'<details class="school-courses-details"><summary>Ver {len(lst)} cursos desta escola</summary>'
            f'<ul class="school-course-list">{sub_li}</ul></details>'
            f'<div class="card-foot"><span class="muted">Acesso oficial</span><span class="spacer"></span>'
            f'<a class="btn tiny primary" href="{esc(g["url"])}" target="_blank" rel="noopener">Acessar escola oficial ↗</a>'
            f'</div></article>'
        )

    ssr_cards = "".join(_school_card_ssr(g) for g in grouped[:60])

    body = f"""
<section class="store-head">
  <div class="store-head-top">
    <div>
      <h1 id="courses-title">🎓 Cursos, Treinamentos &amp; Certificações de IA</h1>
      <p id="courses-subtitle" class="muted" style="margin:4px 0 0">Catálogo global e brasileiro atualizado automaticamente 2× por dia com cursos individuais de academias oficiais (Timson AI Academy, DeepLearning.AI, LangChain Academy, Learn Prompting, Claude Academy, Neo4j, Microsoft Learn PT-BR), universidades, simulados, provas de certificação e repositórios open source.</p>
    </div>
    <div class="store-kpis">
      <span class="store-kpi"><b>{total_n:,}</b> recursos</span>
      <span class="store-kpi"><b>{free_all_n:,}</b> gratuitos</span>
      <span class="store-kpi"><b>{free_cert_n:,}</b> grátis c/ cert.</span>
      <span class="store-kpi"><b>{cert_n:,}</b> provas/certs</span>
      <span class="store-kpi"><b>{pt_n:,}</b> em PT-BR/multi</span>
    </div>
  </div>
  <div class="course-controls">
    <div class="search-wrap" style="margin-top:12px">
      <input id="courses-q" type="search" placeholder="Buscar curso, prova (AI-900, AIF-C01, GH-300), provedor (Google, Microsoft, ENAP, Timson, Harvard)..." aria-label="Buscar cursos e certificações de IA">
      <button type="button" class="btn tiny" id="courses-clear" title="Limpar todos os filtros">Limpar</button>
    </div>
    <div class="pill-row" role="group" aria-label="Filtrar por preço">
      <button type="button" class="pill active" data-c-price="all">Todos</button>
      <button type="button" class="pill" data-c-price="free_all">🆓 Todos Gratuitos ({free_all_n:,})</button>
      <button type="button" class="pill" data-c-price="free_cert">📜 Grátis c/ Certificado ({free_cert_n:,})</button>
      <button type="button" class="pill" data-c-price="free">♾️ 100% Gratuito</button>
      <button type="button" class="pill" data-c-price="freemium">🔓 Grátis / Cert. Pago</button>
      <button type="button" class="pill" data-c-price="paid">💳 Pago</button>
    </div>
    <div class="pill-row" role="group" aria-label="Filtrar por formato">
      <button type="button" class="pill active" data-c-kind="all">Todos os formatos</button>
      <button type="button" class="pill" data-c-kind="curso">📚 Cursos</button>
      <button type="button" class="pill" data-c-kind="trilha">🧪 Treinamentos / Labs</button>
      <button type="button" class="pill" data-c-kind="certificacao">🏅 Certificações / Provas</button>
      <button type="button" class="pill" data-c-kind="simulado">📝 Simulados / Prep</button>
      <button type="button" class="pill" data-c-kind="opensource">💻 Open Source (GitHub)</button>
    </div>
    <div class="pill-row" role="group" aria-label="Filtrar por nível e idioma">
      <button type="button" class="pill active" data-c-level="all">Todos os níveis</button>
      <button type="button" class="pill" data-c-level="iniciante">🟢 Iniciante</button>
      <button type="button" class="pill" data-c-level="intermediario">🟡 Intermediário</button>
      <button type="button" class="pill" data-c-level="avancado">🔴 Avançado</button>
      <span class="pill-sep" aria-hidden="true">|</span>
      <button type="button" class="pill active" data-c-lang="all">🌍 Todos idiomas</button>
      <button type="button" class="pill" data-c-lang="pt">🇧🇷 Português / PT-BR</button>
      <button type="button" class="pill" data-c-lang="en">🇺🇸 Inglês</button>
    </div>
    <div class="pill-row" role="group" aria-label="Filtrar por área de IA">
      {topic_pills}
    </div>
    <div class="pill-row" role="group" aria-label="Ordenar e agrupar cursos">
      <button type="button" class="pill active" id="courses-group-toggle" aria-pressed="true" title="Agrupa cursos da mesma escola em um único cartão com link oficial">🏫 Agrupar por escola</button>
      <span class="pill-sep" aria-hidden="true">|</span>
      <span class="muted" style="font-size:.82rem;align-self:center;margin-right:4px">Ordenar:</span>
      <button type="button" class="pill active" data-c-sort="featured">⭐ Destaques</button>
      <button type="button" class="pill" data-c-sort="stars">★ Mais estrelados</button>
      <button type="button" class="pill" data-c-sort="free_first">🆓 Gratuitos primeiro</button>
      <button type="button" class="pill" data-c-sort="pt_first">🇧🇷 Português primeiro</button>
      <button type="button" class="pill" data-c-sort="az">A–Z</button>
    </div>
  </div>
</section>

<div class="results-bar">
  <span id="courses-count" class="muted">{len(grouped):,} escolas/plataformas reunindo {total_n:,} cursos de IA</span>
  <span class="muted" style="font-size:.8rem">Atualizado automaticamente 2× por dia (03:15 e 15:15 BRT)</span>
</div>

<section id="courses-grid" class="grid">{ssr_cards}</section>
<div style="text-align:center;margin:18px 0 8px">
  <button id="courses-more" type="button" class="btn tonal" hidden>Carregar mais cursos</button>
</div>
<script src="../courses_site.js?v=4" defer></script>
"""

    cfg = load_site_config()
    site = site_base_url(cfg)
    ld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": "Cursos, Treinamentos, Provas e Certificações de IA (Gratuitos e Pagos)",
        "description": f"{total_n} cursos, treinamentos práticos, simulados e certificações oficiais de Inteligência Artificial (Google, Microsoft AI-900/102/103, AWS AIF-C01, OpenAI, Anthropic, Hugging Face, NVIDIA, Harvard, ENAP, Bradesco, FIAP e mais).",
        "url": site + "cursos-ia/",
        "numberOfItems": total_n,
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": c["title"], "url": c["url"]}
            for i, c in enumerate(courses[:25])
        ],
    }
    html = _base_html(
        "../",
        "Cursos de IA, Treinamentos, Provas e Certificações (Grátis e Pagos) · GitHub App Hub",
        body,
        extra_head='<link rel="preload" as="fetch" href="../data/courses.json" crossorigin>\n',
        page="courses",
        banner=False,
        description=f"Descubra {total_n} cursos, treinamentos, simulados e certificações oficiais de Inteligência Artificial gratuitos e pagos: Google, Microsoft, AWS, OpenAI, Anthropic, Hugging Face, NVIDIA, ENAP, Bradesco, FIAP e Harvard.",
        canonical_path="cursos-ia/",
        json_ld=ld,
    )
    cdir = os.path.join(out, "cursos-ia")
    os.makedirs(cdir, exist_ok=True)
    with open(os.path.join(cdir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    print(f"cursos de IA em {out}/cursos-ia/index.html: {total_n} recursos ({free_all_n} gratuitos, {cert_n} provas/certs)")
    return total_n


def build_seo_files(out, apps, ai_items=None):
    """Gera robots.txt, sitemap.xml e CNAME (quando custom_domain estiver definido)."""
    out = os.path.abspath(out)
    cfg = load_site_config()
    site = site_base_url(cfg)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    robots = f"User-agent: *\nAllow: /\n\nSitemap: {site}sitemap.xml\n"
    with open(os.path.join(out, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(robots)

    custom_domain = (cfg.get("custom_domain") or "").strip().lower()
    if custom_domain:
        custom_domain = re.sub(r"^https?://", "", custom_domain).strip("/")
        if custom_domain:
            with open(os.path.join(out, "CNAME"), "w", encoding="utf-8") as f:
                f.write(custom_domain + "\n")

    gvf = os.path.basename((cfg.get("google_verification_file") or "").strip())
    if gvf and re.fullmatch(r"google[0-9a-fA-F]+\.html", gvf):
        with open(os.path.join(out, gvf), "w", encoding="utf-8") as f:
            f.write(f"google-site-verification: {gvf}\n")

    urls = [
        (site, today, "hourly", "1.0"),
        (site + "ia/", today, "daily", "0.9"),
        (site + "cursos-ia/", today, "daily", "0.9"),
        (site + "colecoes/", today, "daily", "0.9"),
        (site + "downloads/", today, "weekly", "0.85"),
        (site + "privacidade/", today, "monthly", "0.3"),
        (site + "termos/", today, "monthly", "0.3"),
    ]
    for col in COLLECTIONS:
        urls.append((f"{site}colecoes/{col['slug']}/", today, "daily", "0.85"))
    seen = {u[0] for u in urls}

    sorted_apps = sorted(apps or [], key=lambda a: -(a.get("stars") or 0))
    for a in sorted_apps:
        fn = (a.get("full_name") or "").strip("/")
        if not fn:
            continue
        loc = f"{site}app/{fn}/"
        if loc in seen:
            continue
        seen.add(loc)
        lm = (a.get("last_pushed") or a.get("pushed_at") or a.get("release_date") or today)[:10]
        if len(lm) != 10:
            lm = today
        urls.append((loc, lm, "weekly", "0.7"))
        if len(urls) >= 49000:
            break

    if ai_items is None and len(urls) < 49000:
        ai_path = os.path.join(out, "data", "ai-index.json")
        if not os.path.isfile(ai_path):
            ai_path = os.path.join(out, "data", "ai.json")
        if os.path.isfile(ai_path):
            try:
                with open(ai_path, encoding="utf-8") as f:
                    ai_items = json.load(f).get("items") or []
            except Exception:
                ai_items = []
    for x in (ai_items or []):
        if len(urls) >= 49000:
            break
        fn = (x.get("full_name") or "").strip("/")
        if not fn:
            continue
        loc = f"{site}ia/app/{fn}/"
        if loc in seen:
            continue
        seen.add(loc)
        lm = (x.get("pushed_at") or x.get("last_pushed") or today)[:10]
        if len(lm) != 10:
            lm = today
        urls.append((loc, lm, "weekly", "0.6"))

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for loc, lm, freq, prio in urls:
        lines.append(
            f"  <url><loc>{esc(loc)}</loc><lastmod>{esc(lm)}</lastmod>"
            f"<changefreq>{freq}</changefreq><priority>{prio}</priority></url>"
        )
    lines.append("</urlset>\n")
    with open(os.path.join(out, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return len(urls)


# ---------------------------------------------------------------- main
def build(out):
    db.init()
    out = os.path.abspath(out)
    keep_apk = os.path.join(out, "downloads", "app-hub.apk")
    keep_exe = os.path.join(out, "downloads", "AppHub-Windows.exe")
    # preserve binaries that already live in docs/downloads (e.g. committed by CI)
    apk_backup = None
    exe_backup = None
    if os.path.isfile(keep_apk):
        with open(keep_apk, "rb") as f:
            apk_backup = f.read()
    if os.path.isfile(keep_exe):
        with open(keep_exe, "rb") as f:
            exe_backup = f.read()
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(os.path.dirname(keep_apk), exist_ok=True)
    src_apk = os.path.join(BASE, "android", "app", "build", "outputs", "apk", "release", "app-release.apk")
    if os.path.isfile(src_apk):
        shutil.copyfile(src_apk, keep_apk)
    elif apk_backup:
        with open(keep_apk, "wb") as f:
            f.write(apk_backup)
    src_exe = os.path.join(BASE, "desktop", "AppHub-Windows.exe")
    if os.path.isfile(src_exe):
        shutil.copyfile(src_exe, keep_exe)
    elif exe_backup:
        with open(keep_exe, "wb") as f:
            f.write(exe_backup)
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

    growth_map = {}
    for a in apps:
        detail = db.get_app(a["full_name"])
        if not detail:
            continue
        detail.pop("status", None)
        sg = compute_star_growth(detail.get("snapshots") or [])
        if sg > 0:
            growth_map[a["full_name"]] = sg
            a["sg"] = sg
        build_detail(out, detail)
        p = os.path.join(out, "data", "apps", f"{a['full_name']}.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(detail, f, ensure_ascii=False)

    with open(os.path.join(out, "data", "apps.json"), "w", encoding="utf-8") as f:
        json.dump({"total": len(apps), "items": apps}, f, ensure_ascii=False)
    with open(os.path.join(out, "data", "stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False)

    build_compact_index(out, apps, growth_map=growth_map)
    build_index(out, stats, apps)
    build_assets(out)
    build_ai(out, apk_map={a["full_name"]: a for a in apps if a.get("apk_url") or a.get("release_tag")})
    build_feed(out, apps, generated_at=stats.get("generated_at"))
    build_collections(out, apps)
    build_downloads_page(out)
    build_courses_page(out)
    build_legal_pages(out)
    build_seo_files(out, apps)
    prerender(out)
    # Jekyll must not process the site on GitHub Pages
    open(os.path.join(out, ".nojekyll"), "w").close()
    print(f"site estático gerado em {out} ({len(apps)} apps)")
    return out


# ---------------------------------------------------------------- render sem JS + auto-recuperação de CSS
_RENDER_GRID_JS = r"""
(function(){var R=window.__APPS_TOP__||window.__APPS__;if(!R)return;var A=Array.isArray(R)?R:(R.items||[]);var g=document.getElementById("grid");
var rc=document.getElementById("result-count");if(rc&&!rc.textContent&&A.length)rc.textContent=Number(R.total||A.length).toLocaleString("pt-BR")+" aplicativos no catálogo";})();"""

_RENDER_MODEL_JS = r"""
(function(){var D=window.__AI_DATA__;if(!D||!D.items)return;var c=document.getElementById("ai-count");
if(c&&!c.textContent){var n=D.items.filter(function(x){return x.group==="llm";}).length;c.textContent=Number(n).toLocaleString("pt-BR")+" LLMs encontrados";}})();"""


def prerender(out):
    """Pré-renderiza os primeiros 60 cartões no HTML para abertura instantânea no 3G/4G/5G.

    Mantém index.html e ia/index.html abaixo de ~100 KB (sem embutir 15 MB de JSON no HTML):
    os primeiros 60 cartões já aparecem prontos no HTML e o restante vem de data/apps-index.json.
    """
    out = os.path.abspath(out)
    home_cards = ai_cards = ""
    top_compact = {"total": 0, "items": []}

    idx_path = os.path.join(out, "data", "apps-index.json")
    full_path = os.path.join(out, "data", "apps.json")
    src_path = idx_path if os.path.isfile(idx_path) else full_path
    if os.path.isfile(src_path):
        with open(src_path, encoding="utf-8") as f:
            d = json.load(f)
        items = d.get("items", []) if isinstance(d, dict) else d
        items = sorted(items, key=lambda a: -(a.get("stars") or 0))
        top60 = items[:60]
        home_cards = "".join(_card(a) for a in top60)
        if not home_cards:
            home_cards = '<p class="empty">Nenhuma aplicação ainda.</p>'
        top_compact = {
            "total": len(items),
            "items": [compact_app_entry(a) if "pl" not in a else a for a in top60],
        }

    ap = os.path.join(out, "data", "ai-index.json")
    if not os.path.isfile(ap):
        ap = os.path.join(out, "data", "ai.json")
    if os.path.isfile(ap):
        with open(ap, encoding="utf-8") as f:
            d = json.load(f)
        items = [x for x in d.get("items", []) if x.get("group") == "llm"]
        items = sorted(items, key=lambda x: -(x.get("stars") or 0))
        ai_cards = "".join(_ai_card(x, d.get("categories", {})) for x in items[:60])

    # Home: injeta os 60 cartões pré-renderizados + apenas top 60 compactos (~25 KB) para interatividade imediata
    home_fp = os.path.join(out, "index.html")
    if os.path.isfile(home_fp):
        with open(home_fp, encoding="utf-8") as f:
            h = f.read()
        if "<!--PRERENDER_GRID-->" in h:
            h = h.replace("<!--PRERENDER_GRID-->", home_cards, 1)
        payload = json.dumps(top_compact, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/").replace("<!--", "<\\!--")
        close = h.rfind("</body>")
        if close >= 0:
            snip = f"<script>window.__APPS_TOP__={payload};{_RENDER_GRID_JS}</script>"
            h = h[:close] + snip + "\n" + h[close:]
        with open(home_fp, "w", encoding="utf-8") as f:
            f.write(h)

    # IA: injeta os 60 cartões pré-renderizados sem duplicar window.__AI_DATA__ (que já vem compacto de build_ai)
    ai_fp = os.path.join(out, "ia", "index.html")
    if os.path.isfile(ai_fp):
        with open(ai_fp, encoding="utf-8") as f:
            h = f.read()
        if "<!--PRERENDER_AI-->" in h:
            h = h.replace("<!--PRERENDER_AI-->", ai_cards, 1)
        close = h.rfind("</body>")
        if close >= 0:
            snip = f"<script>{_RENDER_MODEL_JS}</script>"
            h = h[:close] + snip + "\n" + h[close:]
        with open(ai_fp, "w", encoding="utf-8") as f:
            f.write(h)


def _ai_card(x, cats):
    """Cartão da página de IA (mesmo markup do ai_site.js)."""
    colors = {"texto": "#2f81f7", "codigo": "#3fb950", "apps": "#ec4899", "vlm": "#bc8cff", "slm": "#39c5cf",
              "portugues": "#10b981", "nlp": "#60a5fa", "preditiva": "#f59e0b", "robotica": "#fb7185",
              "simbolica": "#a78bfa", "edge": "#22d3ee", "sem-censura": "#ef4444", "agi": "#c084fc",
              "imagem": "#f778ba", "visao": "#58a6ff", "audio": "#d29922",
              "video": "#ff7b72", "embeddings": "#a5d6ff", "ciencia": "#14b8a6", "rl": "#56d364",
              "agentes": "#f97316", "local": "#06b6d4"}
    lang = (f'<span class="tag lang" style="--c:{LANG_COLORS.get(x.get("language"), "#888")}">'
            f'{esc(x.get("language"))}</span>' if x.get("language") else "")
    lab = (cats.get(x.get("category")) or {}).get("label") or x.get("category") or ""
    col = colors.get(x.get("category"), "#2f81f7")
    lic_tier = x.get("lic_tier") or ""
    lic_label = x.get("lic_label") or ""
    lic_raw = x.get("license") or ""
    lic_tag = (
        f'<span class="tag lic-{esc(lic_tier)}" title="Licença: {esc(lic_raw or lic_label)}">{esc(lic_label)}</span>'
        if lic_label else ""
    )
    is_hf = x.get("source") == "huggingface" or str(x.get("full_name") or "").startswith("hf/")
    hf_tag = '<span class="tag hf-tag" title="Publicado no Hugging Face">🤗 Hugging Face</span>' if is_hf else ""
    inf_tag = '<span class="tag inf-tag" title="Roda localmente / open-weight sem cota de mensagens">♾️ Sem cota</span>' if x.get("inf") else ""
    ease_lbl = x.get("ease_lbl") or ""
    ease_tag = f'<span class="tag" title="Nível de facilidade de uso">{esc(ease_lbl)}</span>' if ease_lbl else ""
    topics = "".join(f'<span class="tag">#{esc(t)}</span>' for t in (x.get("topics") or [])[:2])
    desc = x.get("description") or ""
    dd = esc(desc[:170]) + ("…" if len(desc) > 170 else "")
    initial = esc(((x.get("name") or x.get("full_name") or "I")[:1]).upper())
    av_url = x.get("owner_avatar") or ""
    if av_url and "avatars.githubusercontent.com" in av_url and "s=" not in av_url:
        av_url += ("&s=96" if "?" in av_url else "?s=96")
    av = (f'<img src="{esc(av_url)}" alt="" width="46" height="46" loading="lazy" decoding="async">'
          if av_url else f'<span class="app-monogram" aria-hidden="true">{initial}</span>')
    fn = x.get("full_name") or ""
    detail_href = f'../ia/app/{esc(fn)}/index.html'
    if is_hf:
        metrics_html = (
            f'<span title="downloads no Hugging Face">⬇ {fmt(x.get("downloads"))}</span>'
            f'<span title="curtidas no Hugging Face">♥ {fmt(x.get("likes") or x.get("stars"))}</span>'
        )
        ext_lbl = "Hugging Face ↗"
    else:
        metrics_html = (
            f'<span title="estrelas">★ {fmt(x.get("stars"))}</span>'
            f'<span title="forks">⑂ {fmt(x.get("forks"))}</span>'
        )
        ext_lbl = "Ver no GitHub ↗"
    return (f'<article class="card" data-fn="{esc(fn)}">'
            f'<a class="card-top" href="{detail_href}" title="Abrir página de {esc(x.get("name"))} (detalhes, último release e APK)">{av}'
            f'<div><h3>{esc(x.get("name"))}</h3><div class="muted">{esc(x.get("owner"))}</div></div></a>'
            f'<p class="desc">{dd}</p><div class="tags"><span class="tag" style="color:{col};border-color:{col}">'
            f'{esc(lab)}</span>{inf_tag}{ease_tag}{lic_tag}{hf_tag}{install_mode_badge(x)}{lang}{topics}</div>'
            f'<div class="card-foot">{metrics_html}<span class="spacer"></span>'
            f'<button type="button" class="btn tiny fav-btn" data-fav="{esc(fn)}" aria-pressed="false" title="Salvar na biblioteca">☆</button>'
            f'<a class="btn tiny tonal" href="{detail_href}">Ver detalhes</a>'
            f'<a class="btn tiny" href="{esc(x.get("html_url"))}" target="_blank" rel="noopener">{ext_lbl}</a>'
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
