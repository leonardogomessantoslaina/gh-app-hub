/* GitHub App Hub – compilado de IA (LLMs × Modelos de IA) */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const ROOT = window.__ROOT__ || "../";
  // No JS o __AI_DATA__ já vem embutido no HTML. Sem JS (ou se o runtime falhar),
  // os cartões pré-renderizados permanecem na página.
  const D = window.__AI_DATA__ || { categories: {}, items: [], updated_at: null };
  if (!window.__AI_DATA__) {
    fetch(`${ROOT}data/ai-index.json`)
      .then((r) => (r.ok ? r.json() : fetch(`${ROOT}data/ai.json`).then((r2) => r2.json())))
      .then((d) => { window.__AI_DATA__ = d; })
      .catch(() => {});
  }
  const CAT_COLORS = {
    texto: "#2f81f7", codigo: "#3fb950", vlm: "#bc8cff", slm: "#39c5cf",
    imagem: "#f778ba", visao: "#58a6ff", audio: "#d29922", video: "#ff7b72",
    embeddings: "#a5d6ff", rl: "#56d364",
  };

  function fmt(n) { return Number(n || 0).toLocaleString("pt-BR"); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function shortDate(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleDateString("pt-BR");
  }

  const params = new URLSearchParams(location.search);
  const initTipo = params.get("tipo") || "";
  const initGroup = params.get("grupo") || (initTipo && D.categories[initTipo]
    ? D.categories[initTipo].group : "llm");

  const state = {
    group: initGroup === "model" ? "model" : "llm",
    cat: initTipo && D.categories[initTipo] ? initTipo : "",
    q: params.get("q") || "",
    sort: params.get("ordem") || "stars",
    onlyApk: params.get("apk") === "1",
    onlyFav: params.get("fav") === "1",
    limit: 60,
  };

  function getFavs() {
    if (window.__HUB_FAVS__ && typeof window.__HUB_FAVS__.load === "function") {
      return window.__HUB_FAVS__.load();
    }
    try {
      const raw = JSON.parse(localStorage.getItem("gh_hub_favs_v1") || "[]");
      return new Set(Array.isArray(raw) ? raw : []);
    } catch (e) { return new Set(); }
  }

  // itens fora do catálogo do grupo/categoria atual
  const items = Array.isArray(D.items) ? D.items : [];

  function catsOfGroup(g) {
    return Object.entries(D.categories || {})
      .filter(([, v]) => v.group === g)
      .map(([k, v]) => ({ key: k, ...v }));
  }

  function groupCounts() {
    return {
      llm: items.filter((x) => x.group === "llm").length,
      model: items.filter((x) => x.group === "model").length,
    };
  }

  function filtered() {
    const q = state.q.trim().toLowerCase();
    const favs = state.onlyFav ? getFavs() : null;
    let list = items.filter((x) => {
      if (x.group !== state.group) return false;
      if (state.cat && x.category !== state.cat) return false;
      if (state.onlyApk && !x.apk_url) return false;
      if (favs && !favs.has(x.full_name)) return false;
      if (!q) return true;
      const hay = `${x.name} ${x.full_name} ${x.description || ""} ${(x.topics || []).join(" ")} ${x.language || ""}`.toLowerCase();
      return hay.includes(q);
    });
    const sorters = {
      stars: (a, b) => (b.stars || 0) - (a.stars || 0),
      updated: (a, b) => String(b.pushed_at || "").localeCompare(String(a.pushed_at || "")),
      new: (a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")),
      name: (a, b) => String(a.name || "").localeCompare(String(b.name || ""), "pt-BR"),
    };
    list.sort(sorters[state.sort] || sorters.stars);
    return list;
  }

  const WEB_TOPICS = new Set(["webapp", "web-app", "pwa", "self-hosted", "selfhosted", "dashboard", "web", "website", "frontend", "nextjs", "react", "vue", "svelte"]);

  function isWebApp(x) {
    const hp = (x.homepage || "").trim().toLowerCase();
    if (hp.startsWith("http") && !(hp.includes("github.com/") && !hp.includes("github.io"))) return true;
    return (x.topics || []).some((t) => WEB_TOPICS.has(String(t).toLowerCase()));
  }

  const OS_SVGS = {
    android: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" fill="#3DDC84" aria-hidden="true"><path d="M17.6 9.48l1.84-3.18a.48.48 0 0 0-.17-.65.48.48 0 0 0-.65.17l-1.87 3.23A11.43 11.43 0 0 0 12 8c-1.74 0-3.36.4-4.75 1.05L5.38 5.82a.48.48 0 0 0-.65-.17.48.48 0 0 0-.17.65L6.4 9.48A10.78 10.78 0 0 0 1 18h22a10.78 10.78 0 0 0-5.4-8.52zM7 15.25a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5zm10 0a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5z"/></svg>',
    windows: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="2" width="9.5" height="9.5" fill="#F25022"/><rect x="12.5" y="2" width="9.5" height="9.5" fill="#7FBA00"/><rect x="2" y="12.5" width="9.5" height="9.5" fill="#00A4EF"/><rect x="12.5" y="12.5" width="9.5" height="9.5" fill="#FFB900"/></svg>',
    linux: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path fill="#1e293b" d="M12 2c-2.6 0-4.2 1.8-4.2 4.5 0 1.4.2 2.4-.5 3.6-1 1.7-2.6 3.5-2.6 6 0 2.3 1.7 4 4.1 4.4h6.4c2.4-.4 4.1-2.1 4.1-4.4 0-2.5-1.6-4.3-2.6-6-.7-1.2-.5-2.2-.5-3.6C16.2 3.8 14.6 2 12 2z"/><ellipse cx="12" cy="14.6" rx="4" ry="4.6" fill="#ffffff"/><circle cx="10.4" cy="6.2" r="1.1" fill="#ffffff"/><circle cx="13.6" cy="6.2" r="1.1" fill="#ffffff"/><circle cx="10.5" cy="6.2" r=".5" fill="#0f172a"/><circle cx="13.5" cy="6.2" r=".5" fill="#0f172a"/><path fill="#f59e0b" d="M10.2 8.2c1.1.9 2.5.9 3.6 0-.5-.7-1.1-1-1.8-1s-1.3.3-1.8 1z"/><ellipse cx="8.6" cy="20.2" rx="2.4" ry="1.2" fill="#f59e0b"/><ellipse cx="15.4" cy="20.2" rx="2.4" ry="1.2" fill="#f59e0b"/></svg>',
    macos: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M18.71 19.5c-.83 1.24-1.71 2.45-3.05 2.47-1.34.03-1.77-.79-3.29-.79-1.53 0-2 .77-3.27.82-1.31.05-2.3-1.32-3.14-2.53C4.25 17 2.94 12.45 4.7 9.39c.87-1.52 2.43-2.48 4.12-2.51 1.28-.02 2.5.87 3.29.87.78 0 2.26-1.07 3.81-.91.65.03 2.47.26 3.64 1.98-.09.06-2.17 1.28-2.15 3.81.03 3.02 2.65 4.03 2.68 4.04-.03.07-.42 1.44-1.38 2.83M15.96 6.32c.67-.81 1.12-1.94 1-3.07-.96.04-2.13.64-2.82 1.45-.62.71-1.16 1.86-1.01 2.96 1.07.08 2.16-.54 2.83-1.34z"/></svg>',
  };

  function detectDesktopBadges(x) {
    let out = "";
    if (x && x.pl && typeof x.pl === "object") {
      if (x.pl.windows) out += `<span class="tag win-tag" title="Possui instalador para Microsoft Windows — abra a página para baixar">${OS_SVGS.windows} Microsoft</span>`;
      if (x.pl.linux) out += `<span class="tag linux-tag" title="Possui instalador para Linux — abra a página para baixar">${OS_SVGS.linux} Linux</span>`;
      if (x.pl.macos) out += `<span class="tag mac-tag" title="Possui instalador para macOS — abra a página para baixar">${OS_SVGS.macos} macOS</span>`;
      return out;
    }
    const assets = Array.isArray(x.release_assets) ? x.release_assets : [];
    const names = assets.map((a) => String((a && a.name) || "").toLowerCase())
      .filter((n) => n && !/\.(sha256|sha512|md5|sig|asc|blockmap|yml|yaml|txt|json)$/.test(n));
    if (names.some((n) => !/(macos|darwin|linux|android)/.test(n) && (/\.(exe|msi|msix|appx)$/.test(n) || (/\.(zip|7z)$/.test(n) && /(windows|win64|win32|-win|_win|\.win|msvc)/.test(n))))) {
      out += `<span class="tag win-tag" title="Possui instalador para Microsoft Windows — abra a página para baixar">${OS_SVGS.windows} Microsoft</span>`;
    }
    if (names.some((n) => !/(windows|win64|win32|macos|darwin|android)/.test(n) && (/\.(appimage|deb|rpm|flatpak|snap)$/.test(n) || (/\.(tar\.gz|tar\.xz|tgz|zip)$/.test(n) && /(linux|ubuntu|debian|fedora)/.test(n))))) {
      out += `<span class="tag linux-tag" title="Possui instalador para Linux — abra a página para baixar">${OS_SVGS.linux} Linux</span>`;
    }
    if (names.some((n) => !/(windows|win64|win32|linux|android)/.test(n) && (/\.(dmg|pkg)$/.test(n) || (/\.(zip|tar\.gz|tgz)$/.test(n) && /(macos|darwin|osx|apple-darwin|-mac|_mac)/.test(n))))) {
      out += `<span class="tag mac-tag" title="Possui instalador para macOS — abra a página para baixar">${OS_SVGS.macos} macOS</span>`;
    }
    return out;
  }

  function installModeBadge(x) {
    let parts = "";
    if (x.apk_url) {
      const size = x.apk_size ? `${(x.apk_size / 1048576).toFixed(1).replace(".", ",")} MB` : "";
      const bits = [x.apk_version, size].filter(Boolean).join(" · ");
      const tip = `Possui instalador Android (APK) — abra a página para baixar${bits ? ` (${bits})` : ""}`;
      parts += `<span class="tag apk-tag" title="${esc(tip)}">${OS_SVGS.android} APK</span>`;
    }
    parts += detectDesktopBadges(x);
    if (!x.apk_url && isWebApp(x)) {
      parts += `<span class="tag web-tag" title="Acesso pelo navegador (Web / PWA) — funciona em qualquer sistema">🌐 Web (Navegador)</span>`;
    }
    if (!parts) {
      parts = `<span class="tag cli-tag" title="Instalação e uso via linha de comando (terminal / PowerShell / Termux)">&gt;_ Linha de comando</span>`;
    }
    return parts;
  }

  function avatarSrc(url) {
    if (!url) return "";
    if (url.includes("avatars.githubusercontent.com") && !url.includes("s=")) {
      return url + (url.includes("?") ? "&s=96" : "?s=96");
    }
    return url;
  }

  function cardHTML(x, favs) {
    const lang = x.language
      ? `<span class="tag lang" style="--c:${(window.LANG_COLORS || {})[x.language] || "#888"}">${esc(x.language)}</span>` : "";
    const catLabel = (D.categories[x.category] || {}).label || x.category;
    const color = CAT_COLORS[x.category] || "#2f81f7";
    const topics = (x.topics || []).slice(0, 2).map((t) => `<span class="tag">#${esc(t)}</span>`).join("");
    const desc = (x.description || "").slice(0, 170) + ((x.description || "").length > 170 ? "…" : "");
    const detailHref = `${ROOT}ia/app/${esc(x.full_name)}/index.html`;
    const on = favs.has(x.full_name);
    const initial = esc((x.name || x.full_name || "I").slice(0, 1).toUpperCase());
    const avatar = x.owner_avatar
      ? `<img src="${esc(avatarSrc(x.owner_avatar))}" alt="" width="46" height="46" loading="lazy" decoding="async">`
      : `<span class="app-monogram" aria-hidden="true">${initial}</span>`;
    return `<article class="card" data-fn="${esc(x.full_name)}">
      <a class="card-top" href="${detailHref}" title="Abrir página de ${esc(x.name)} (detalhes, último release e APK)">
        ${avatar}
        <div><h3>${esc(x.name)}</h3><div class="muted">${esc(x.owner)}</div></div>
      </a>
      <p class="desc">${esc(desc)}</p>
      <div class="tags">
        <span class="tag" style="color:${color};border-color:${color}">${esc(catLabel)}</span>
        ${installModeBadge(x)}${lang}${topics}
      </div>
      <div class="card-foot">
        <span title="estrelas">★ ${fmt(x.stars)}</span>
        <span title="forks">⑂ ${fmt(x.forks)}</span>
        <span class="spacer"></span>
        <button type="button" class="btn tiny fav-btn${on ? " active" : ""}" data-fav="${esc(x.full_name)}" aria-pressed="${on ? "true" : "false"}" title="${on ? "Remover da biblioteca" : "Salvar na biblioteca"}">${on ? "★" : "☆"}</button>
        <a class="btn tiny tonal" href="${detailHref}">Ver detalhes</a>
        <a class="btn tiny" href="${esc(x.html_url)}" target="_blank" rel="noopener">Ver no GitHub ↗</a>
      </div></article>`;
  }

  function renderChips() {
    const box = $("#ai-cats");
    if (!box) return;
    const cats = catsOfGroup(state.group);
    const counts = {};
    items.forEach((x) => {
      if (x.group === state.group) counts[x.category] = (counts[x.category] || 0) + 1;
    });
    const allActive = !state.cat ? "active" : "";
    const parts = [`<button type="button" class="ai-chip ${allActive}" data-cat="">Todos os tipos <span class="n">${counts_total(state.group)}</span></button>`];
    cats.forEach((c) => {
      const act = state.cat === c.key ? "active" : "";
      const col = CAT_COLORS[c.key] || "#2f81f7";
      parts.push(`<button type="button" class="ai-chip ${act}" data-cat="${esc(c.key)}" style="--cc:${col}" title="${esc(c.desc || "")}">${esc(c.label)} <span class="n">${counts[c.key] || 0}</span></button>`);
    });
    box.innerHTML = parts.join("");
    const info = $("#ai-cat-desc");
    if (info) {
      info.textContent = state.cat && D.categories[state.cat]
        ? D.categories[state.cat].desc
        : (state.group === "llm"
            ? "LLMs são modelos de linguagem: recebem um texto (ou imagem) e devolvem texto — cobrindo chat, raciocínio, programação e visão."
            : "Os demais modelos de IA recebem e devolvem outros tipos de dado: imagem, áudio, vídeo, vetores ou recompensas.");
    }
  }

  function counts_total(g) {
    return items.filter((x) => x.group === g).length;
  }

  function renderTabs() {
    const gc = groupCounts();
    const bLlm = $("#tab-llm"), bMod = $("#tab-model");
    if (bLlm) {
      bLlm.classList.toggle("active", state.group === "llm");
      bLlm.setAttribute("aria-selected", state.group === "llm" ? "true" : "false");
      bLlm.innerHTML = `LLMs <span class="n">${fmt(gc.llm)}</span>`;
    }
    if (bMod) {
      bMod.classList.toggle("active", state.group === "model");
      bMod.setAttribute("aria-selected", state.group === "model" ? "true" : "false");
      bMod.innerHTML = `Modelos de IA <span class="n">${fmt(gc.model)}</span>`;
    }
  }

  function render() {
    renderTabs();
    renderChips();
    const grid = $("#ai-grid");
    if (!grid) return;
    const favs = getFavs();
    const list = filtered();
    const shown = list.slice(0, state.limit);
    grid.innerHTML = shown.length
      ? shown.map((x) => cardHTML(x, favs)).join("")
      : `<p class="empty">${state.onlyFav
        ? "Nenhum modelo favoritado neste grupo ainda. Toque em ☆ para salvar seus favoritos."
        : 'Nenhum modelo corresponde a esse filtro. Tente outro termo de busca ou volte para "Todos os tipos".'}</p>`;
    const rc = $("#ai-count");
    if (rc) {
      const plural = state.group === "llm" ? "LLMs" : "modelos";
      rc.textContent = `${fmt(list.length)} ${plural} encontrado${list.length === 1 ? "" : "s"} — exibindo ${fmt(shown.length)}${list.length > shown.length ? ` de ${fmt(list.length)}` : ""}`;
    }
    const apkCountEl = $("#ai-apk-count");
    if (apkCountEl) {
      apkCountEl.textContent = fmt(items.filter((x) => x.group === state.group && x.apk_url).length);
    }
    const favCountEl = $("#ai-fav-count");
    if (favCountEl) {
      favCountEl.textContent = fmt(items.filter((x) => x.group === state.group && favs.has(x.full_name)).length);
    }
    const more = $("#btn-more");
    if (more) {
      more.hidden = list.length <= state.limit;
      more.textContent = `Mostrar mais ${fmt(list.length - state.limit)} ${state.group === "llm" ? "LLMs" : "modelos"}`;
    }
    // URL compartilhável (sem recarregar)
    const qs = new URLSearchParams();
    if (state.group !== "llm") qs.set("grupo", state.group);
    if (state.cat) qs.set("tipo", state.cat);
    if (state.q) qs.set("q", state.q);
    if (state.sort !== "stars") qs.set("ordem", state.sort);
    if (state.onlyApk) qs.set("apk", "1");
    if (state.onlyFav) qs.set("fav", "1");
    const url = location.pathname + (qs.toString() ? "?" + qs.toString() : "");
    try { history.replaceState(null, "", url); } catch (e) { /* ignore */ }
  }

  function setup() {
    const qEl = $("#ai-q");
    if (qEl) {
      qEl.value = state.q;
      let qTimer = null;
      qEl.addEventListener("input", (e) => {
        state.q = e.target.value;
        state.limit = 60;
        clearTimeout(qTimer);
        qTimer = setTimeout(render, 150);
      });
    }
    const apkEl = $("#ai-only-apk");
    if (apkEl) {
      apkEl.checked = state.onlyApk;
      apkEl.addEventListener("change", (e) => { state.onlyApk = e.target.checked; state.limit = 60; render(); });
    }
    const favEl = $("#ai-only-fav");
    if (favEl) {
      favEl.checked = state.onlyFav;
      favEl.addEventListener("change", (e) => { state.onlyFav = e.target.checked; state.limit = 60; render(); });
    }
    const seg = $("#ai-sort");
    if (seg) {
      $$("button", seg).forEach((b) => {
        b.classList.toggle("active", b.dataset.sort === state.sort);
        b.addEventListener("click", () => {
          $$("button", seg).forEach((x) => x.classList.remove("active"));
          b.classList.add("active");
          state.sort = b.dataset.sort;
          state.limit = 60;
          render();
        });
      });
    }
    const tL = $("#tab-llm"), tM = $("#tab-model");
    if (tL) tL.addEventListener("click", () => { state.group = "llm"; state.cat = ""; state.limit = 60; render(); });
    if (tM) tM.addEventListener("click", () => { state.group = "model"; state.cat = ""; state.limit = 60; render(); });

    document.addEventListener("click", (e) => {
      const chip = e.target.closest(".ai-chip");
      if (chip) {
        const cat = chip.dataset.cat || "";
        state.cat = state.cat === cat ? "" : cat;
        state.limit = 60;
        render();
        return;
      }
      const fb = e.target.closest("#ai-grid .fav-btn[data-fav]");
      if (fb) {
        setTimeout(() => {
          if (state.onlyFav) render();
          else {
            const favCountEl = $("#ai-fav-count");
            const favs = getFavs();
            if (favCountEl) favCountEl.textContent = fmt(items.filter((x) => x.group === state.group && favs.has(x.full_name)).length);
          }
        }, 0);
      }
    });
    const more = $("#btn-more");
    if (more) more.addEventListener("click", () => { state.limit += 60; render(); });

    const upd = $("#ai-updated");
    if (upd && D.updated_at) {
      const d = new Date(D.updated_at);
      if (!isNaN(d)) upd.textContent = "atualizado em " + d.toLocaleString("pt-BR");
    }
    render();
  }

  try {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", setup);
    else setup();
  } catch (e) {
    console.error("ai_site: falha ao inicializar", e);
  }
})();
