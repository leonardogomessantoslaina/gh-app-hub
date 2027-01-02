/* GitHub App Hub – compilado de IA (navegação direta por tipos + GitHub + Hugging Face + IAs Grátis) */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const ROOT = window.__ROOT__ || "../";
  const D = window.__AI_DATA__ || { categories: {}, items: [], free_ais: [], updated_at: null };
  let _setupDone = false;
  let _needFetch = !Array.isArray(D.items) || !D.items.length;
  const CAT_COLORS = {
    texto: "#2f81f7", codigo: "#3fb950", apps: "#ec4899", vlm: "#bc8cff", slm: "#39c5cf", portugues: "#10b981",
    nlp: "#60a5fa", preditiva: "#f59e0b", robotica: "#fb7185", simbolica: "#a78bfa",
    edge: "#22d3ee", "sem-censura": "#ef4444", agi: "#c084fc",
    imagem: "#f778ba", visao: "#58a6ff", audio: "#d29922", video: "#ff7b72",
    embeddings: "#a5d6ff", ciencia: "#14b8a6", rl: "#56d364",
    agentes: "#f97316", local: "#06b6d4",
  };

  function fmt(n) { return Number(n || 0).toLocaleString("pt-BR"); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function fold(s) {
    return String(s == null ? "" : s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  }

  const params = new URLSearchParams(location.search);
  const initTipo = params.get("tipo") || "";
  const rawGroup = params.get("grupo") || (initTipo === "free" ? "free" : (initTipo && D.categories[initTipo] ? "all" : "all"));
  const validGroups = new Set(["all", "llm", "model", "agent", "free"]);

  const state = {
    group: validGroups.has(rawGroup) ? rawGroup : "all",
    cat: initTipo && (D.categories[initTipo] || rawGroup === "free" || initTipo === "free") ? (initTipo === "free" ? "" : initTipo) : "",
    q: params.get("q") || "",
    sort: params.get("ordem") || "stars",
    lic: params.get("lic") || "",
    src: params.get("origem") || "",
    onlyInf: params.get("inf") === "1",
    mode: params.get("so") || (params.get("apk") === "1" ? "apk" : (params.get("fav") === "1" ? "fav" : "")),
    limit: 60,
  };
  if (initTipo === "free") state.group = "free";

  function getFavs() {
    if (window.__HUB_FAVS__ && typeof window.__HUB_FAVS__.load === "function") {
      return window.__HUB_FAVS__.load();
    }
    try {
      const raw = JSON.parse(localStorage.getItem("gh_hub_favs_v1") || "[]");
      return new Set(Array.isArray(raw) ? raw : []);
    } catch (e) { return new Set(); }
  }

  const items = Array.isArray(D.items) ? D.items : [];
  const freeAis = Array.isArray(D.free_ais) ? D.free_ais : [];
  const freeAppBuilders = freeAis.filter((x) => String(x.cat || "").includes("Criar Apps"));

  function groupCounts() {
    return {
      all: items.length,
      llm: items.filter((x) => x.group === "llm").length,
      model: items.filter((x) => x.group === "model").length,
      agent: items.filter((x) => x.group === "agent").length,
      free: freeAis.length,
    };
  }

  function filteredFree(sourceList) {
    const q = fold(state.q.trim());
    return (sourceList || freeAis).filter((x) => {
      if (state.group === "free" && state.cat && x.cat !== state.cat) return false;
      if (!q) return true;
      const hay = fold(`${x.name} ${x.provider} ${x.cat} ${x.desc} ${x.limits} ${x.badge}`);
      return hay.includes(q);
    });
  }

  function filtered() {
    const q = fold(state.q.trim());
    const favs = state.mode === "fav" ? getFavs() : null;
    let list = items.filter((x) => {
      if (state.cat) {
        if (x.category !== state.cat) return false;
      } else if (state.group !== "all" && state.group !== "free") {
        if (x.group !== state.group) return false;
      }
      if (state.lic && (x.lic_tier || "unknown") !== state.lic) return false;
      if (state.src && (x.source || "github") !== state.src) return false;
      if (state.onlyInf && !x.inf) return false;
      if (state.mode && !matchesMode(x, state.mode, favs)) return false;
      if (!q) return true;
      const hay = fold(`${x.name} ${x.full_name} ${x.description || ""} ${(x.topics || []).join(" ")} ${x.language || ""} ${x.license || ""} ${(D.categories[x.category] || {}).label || ""}`);
      return hay.includes(q);
    });
    const sorters = {
      stars: (a, b) => (b.stars || 0) - (a.stars || 0),
      easy: (a, b) => ((a.ease || 3) - (b.ease || 3)) || ((b.stars || 0) - (a.stars || 0)) || ((b.downloads || 0) - (a.downloads || 0)),
      downloads: (a, b) => ((b.downloads || 0) - (a.downloads || 0)) || ((b.stars || 0) - (a.stars || 0)),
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

  function hasPlatform(x, os) {
    if (!x) return false;
    if (x.pl && typeof x.pl === "object") return Boolean(x.pl[os]);
    const assets = Array.isArray(x.release_assets) ? x.release_assets : [];
    const names = assets.map((a) => String((a && a.name) || "").toLowerCase())
      .filter((n) => n && !/\.(sha256|sha512|md5|sig|asc|blockmap|yml|yaml|txt|json)$/.test(n));
    if (os === "windows") {
      return names.some((n) => !/(macos|darwin|linux|android)/.test(n) && (/\.(exe|msi|msix|appx)$/.test(n) || (/\.(zip|7z)$/.test(n) && /(windows|win64|win32|-win|_win|\.win|msvc)/.test(n))));
    }
    if (os === "linux") {
      return names.some((n) => !/(windows|win64|win32|macos|darwin|android)/.test(n) && (/\.(appimage|deb|rpm|flatpak|snap)$/.test(n) || (/\.(tar\.gz|tar\.xz|tgz|zip)$/.test(n) && /(linux|ubuntu|debian|fedora)/.test(n))));
    }
    if (os === "macos") {
      return names.some((n) => !/(windows|win64|win32|linux|android)/.test(n) && (/\.(dmg|pkg)$/.test(n) || (/\.(zip|tar\.gz|tgz)$/.test(n) && /(macos|darwin|osx|apple-darwin|-mac|_mac)/.test(n))));
    }
    return false;
  }

  function matchesMode(x, mode, favs) {
    if (!mode) return true;
    if (mode === "apk") return Boolean(x.apk_url);
    if (mode === "windows") return hasPlatform(x, "windows");
    if (mode === "linux") return hasPlatform(x, "linux");
    if (mode === "macos") return hasPlatform(x, "macos");
    if (mode === "web") return isWebApp(x);
    if (mode === "cli") {
      return x.source !== "huggingface" && !x.apk_url && !hasPlatform(x, "windows") && !hasPlatform(x, "linux") && !hasPlatform(x, "macos") && !isWebApp(x);
    }
    if (mode === "fav") return Boolean(favs && favs.has(x.full_name));
    return true;
  }

  const OS_SVGS = {
    android: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" fill="#3DDC84" aria-hidden="true"><path d="M17.6 9.48l1.84-3.18a.48.48 0 0 0-.17-.65.48.48 0 0 0-.65.17l-1.87 3.23A11.43 11.43 0 0 0 12 8c-1.74 0-3.36.4-4.75 1.05L5.38 5.82a.48.48 0 0 0-.65-.17.48.48 0 0 0-.17.65L6.4 9.48A10.78 10.78 0 0 0 1 18h22a10.78 10.78 0 0 0-5.4-8.52zM7 15.25a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5zm10 0a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5z"/></svg>',
    windows: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="2" width="9.5" height="9.5" fill="#F25022"/><rect x="12.5" y="2" width="9.5" height="9.5" fill="#7FBA00"/><rect x="2" y="12.5" width="9.5" height="9.5" fill="#00A4EF"/><rect x="12.5" y="12.5" width="9.5" height="9.5" fill="#FFB900"/></svg>',
    linux: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path fill="#1e293b" d="M12 2c-2.6 0-4.2 1.8-4.2 4.5 0 1.4.2 2.4-.5 3.6-1 1.7-2.6 3.5-2.6 6 0 2.3 1.7 4 4.1 4.4h6.4c2.4-.4 4.1-2.1 4.1-4.4 0-2.5-1.6-4.3-2.6-6-.7-1.2-.5-2.2-.5-3.6C16.2 3.8 14.6 2 12 2z"/><ellipse cx="12" cy="14.6" rx="4" ry="4.6" fill="#ffffff"/><circle cx="10.4" cy="6.2" r="1.1" fill="#ffffff"/><circle cx="13.6" cy="6.2" r="1.1" fill="#ffffff"/><circle cx="10.5" cy="6.2" r=".5" fill="#0f172a"/><circle cx="13.5" cy="6.2" r=".5" fill="#0f172a"/><path fill="#f59e0b" d="M10.2 8.2c1.1.9 2.5.9 3.6 0-.5-.7-1.1-1-1.8-1s-1.3.3-1.8 1z"/><ellipse cx="8.6" cy="20.2" rx="2.4" ry="1.2" fill="#f59e0b"/><ellipse cx="15.4" cy="20.2" rx="2.4" ry="1.2" fill="#f59e0b"/></svg>',
    macos: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M18.71 19.5c-.83 1.24-1.71 2.45-3.05 2.47-1.34.03-1.77-.79-3.29-.79-1.53 0-2 .77-3.27.82-1.31.05-2.3-1.32-3.14-2.53C4.25 17 2.94 12.45 4.7 9.39c.87-1.52 2.43-2.48 4.12-2.51 1.28-.02 2.5.87 3.29.87.78 0 2.26-1.07 3.81-.91.65.03 2.47.26 3.64 1.98-.09.06-2.17 1.28-2.15 3.81.03 3.02 2.65 4.03 2.68 4.04-.03.07-.42 1.44-1.38 2.83M15.96 6.32c.67-.81 1.12-1.94 1-3.07-.96.04-2.13.64-2.82 1.45-.62.71-1.16 1.86-1.01 2.96 1.07.08 2.16-.54 2.83-1.34z"/></svg>',
  };

  function detectDesktopBadges(x) {
    let out = "";
    if (hasPlatform(x, "windows")) out += `<span class="tag win-tag" title="Possui instalador para Microsoft — abra a página para baixar">${OS_SVGS.windows} Microsoft</span>`;
    if (hasPlatform(x, "linux")) out += `<span class="tag linux-tag" title="Possui instalador para Linux — abra a página para baixar">${OS_SVGS.linux} Linux</span>`;
    if (hasPlatform(x, "macos")) out += `<span class="tag mac-tag" title="Possui instalador para macOS — abra a página para baixar">${OS_SVGS.macos} macOS</span>`;
    return out;
  }

  function installModeBadge(x) {
    if (x.source === "huggingface") return "";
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

  function licenseBadge(x) {
    if (!x.lic_label) return "";
    const tier = x.lic_tier || "unknown";
    const tip = x.license ? `Licença: ${x.license} (${x.lic_label})` : x.lic_label;
    return `<span class="tag lic-${esc(tier)}" title="${esc(tip)}">${esc(x.lic_label)}</span>`;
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
    const isHf = x.source === "huggingface" || String(x.full_name || "").startsWith("hf/");
    const hfTag = isHf ? `<span class="tag hf-tag" title="Publicado no Hugging Face">🤗 Hugging Face</span>` : "";
    const infTag = x.inf ? `<span class="tag inf-tag" title="Roda localmente / open-weight sem cota de mensagens">♾️ Sem cota</span>` : "";
    const easeTag = x.ease_lbl ? `<span class="tag" title="Nível de facilidade de uso">${esc(x.ease_lbl)}</span>` : "";
    const metrics = isHf
      ? `<span title="downloads no Hugging Face">⬇ ${fmt(x.downloads)}</span><span title="curtidas no Hugging Face">♥ ${fmt(x.likes || x.stars)}</span>`
      : `<span title="estrelas">★ ${fmt(x.stars)}</span><span title="forks">⑂ ${fmt(x.forks)}</span>`;
    const extLbl = isHf ? "Hugging Face ↗" : "Ver no GitHub ↗";
    return `<article class="card" data-fn="${esc(x.full_name)}">
      <a class="card-top" href="${detailHref}" title="Abrir página de ${esc(x.name)} (detalhes, licença e links)">
        ${avatar}
        <div><h3>${esc(x.name)}</h3><div class="muted">${esc(x.owner)}</div></div>
      </a>
      <p class="desc">${esc(desc)}</p>
      <div class="tags">
        <span class="tag" style="color:${color};border-color:${color}">${esc(catLabel)}</span>
        ${infTag}${easeTag}${licenseBadge(x)}${hfTag}${installModeBadge(x)}${lang}${topics}
      </div>
      <div class="card-foot">
        ${metrics}
        <span class="spacer"></span>
        <button type="button" class="btn tiny fav-btn${on ? " active" : ""}" data-fav="${esc(x.full_name)}" aria-pressed="${on ? "true" : "false"}" title="${on ? "Remover da biblioteca" : "Salvar na biblioteca"}">${on ? "★" : "☆"}</button>
        <a class="btn tiny tonal" href="${detailHref}">Ver detalhes</a>
        <a class="btn tiny" href="${esc(x.html_url)}" target="_blank" rel="noopener">${extLbl}</a>
      </div></article>`;
  }

  function freeIconUrl(siteUrl) {
    try {
      const host = new URL(siteUrl).hostname;
      return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&sz=128`;
    } catch (e) {
      return "";
    }
  }

  function freeCardHTML(x) {
    const initial = esc((x.name || "A").slice(0, 1).toUpperCase());
    const icoUrl = freeIconUrl(x.url);
    const avatar = icoUrl
      ? `<span class="free-ico-wrap"><img class="free-ico" src="${esc(icoUrl)}" alt="" width="40" height="40" loading="lazy" decoding="async" onerror="this.parentNode.outerHTML='<span class=\\'app-monogram\\' aria-hidden=\\'true\\'>${initial}</span>'"></span>`
      : `<span class="app-monogram" aria-hidden="true">${initial}</span>`;
    return `<article class="card">
      <a class="card-top" href="${esc(x.url)}" target="_blank" rel="noopener" title="Abrir ${esc(x.name)} (site oficial)">
        ${avatar}
        <div><h3>${esc(x.name)}</h3><div class="muted">${esc(x.provider)}</div></div>
      </a>
      <p class="desc">${esc(x.desc)}</p>
      <p class="free-limits"><strong>Limites:</strong> ${esc(x.limits)}</p>
      <div class="tags">
        <span class="tag lic-nc" title="Serviço proprietário com plano gratuito">🔴 Proprietária · Grátis</span>
        <span class="tag">🟢 Fácil</span>
        <span class="tag">${esc(x.cat)}</span>
        <span class="tag">${esc(x.badge)}</span>
      </div>
      <div class="card-foot">
        <span class="muted">Plano gratuito oficial</span>
        <span class="spacer"></span>
        <a class="btn tiny primary" href="${esc(x.url)}" target="_blank" rel="noopener">Acessar ↗</a>
      </div></article>`;
  }

  function renderChips() {
    const box = $("#ai-cats");
    if (!box) return;
    const info = $("#ai-cat-desc");

    if (state.group === "free") {
      const catCounts = {};
      freeAis.forEach((x) => { catCounts[x.cat] = (catCounts[x.cat] || 0) + 1; });
      const allActive = !state.cat ? "active" : "";
      const parts = [`<button type="button" class="ai-chip ${allActive}" data-cat="">Todas <span class="n">${freeAis.length}</span></button>`];
      Object.entries(catCounts).forEach(([cat, n]) => {
        const act = state.cat === cat ? "active" : "";
        parts.push(`<button type="button" class="ai-chip ${act}" data-cat="${esc(cat)}">${esc(cat)} <span class="n">${n}</span></button>`);
      });
      box.innerHTML = parts.join("");
      if (info) {
        info.textContent = "IAs proprietárias com plano gratuito oficial — incluindo criadores de aplicativos em linguagem natural (Lovable, Bolt.new, v0, Firebase Studio, Replit Agent, Cursor e Windsurf).";
      }
      return;
    }

    // Todos os tipos sempre visíveis e clicáveis em 1 clique!
    const counts = {};
    items.forEach((x) => { counts[x.category] = (counts[x.category] || 0) + 1; });
    if (freeAppBuilders.length) {
      counts.apps = (counts.apps || 0) + freeAppBuilders.length;
    }

    const allCats = Object.entries(D.categories || {}).map(([k, v]) => ({ key: k, ...v }));
    const allActive = (!state.cat && state.group === "all") ? "active" : "";
    const parts = [`<button type="button" class="ai-chip ${allActive}" data-cat="__all__">✨ Todos <span class="n">${fmt(items.length)}</span></button>`];
    allCats.forEach((c) => {
      const act = state.cat === c.key ? "active" : "";
      const col = CAT_COLORS[c.key] || "#2f81f7";
      parts.push(`<button type="button" class="ai-chip ${act}" data-cat="${esc(c.key)}" style="--cc:${col}" title="${esc(c.desc || "")}">${esc(c.label)} <span class="n">${fmt(counts[c.key] || 0)}</span></button>`);
    });
    box.innerHTML = parts.join("");
    if (info) {
      if (state.cat && D.categories[state.cat]) {
        info.textContent = D.categories[state.cat].desc;
      } else {
        const groupDescs = {
          all: "Clique em qualquer tipo acima (Desenvolvimento, Criar Apps, Imagem, Vídeo, Áudio, Texto, Português, Ciência…) para ir direto à lista específica. Licenças: 🟢 livre, 🟡 com condições, 🔴 não comercial.",
          llm: "LLMs para chat, desenvolvimento, multimodal, modelos leves (SLM) e modelos em português.",
          model: "Modelos de IA para imagem, vídeo, áudio/música, visão computacional, embeddings, ciência/3D e RL.",
          agent: "IAs que criam apps em linguagem natural, agentes autônomos e ferramentas para rodar IA localmente.",
        };
        info.textContent = groupDescs[state.group] || groupDescs.all;
      }
    }
  }

  function renderTabs() {
    const gc = groupCounts();
    const tabs = [
      ["#tab-llm", "llm", `LLMs <span class="n">${fmt(gc.llm)}</span>`],
      ["#tab-model", "model", `Modelos de IA <span class="n">${fmt(gc.model)}</span>`],
      ["#tab-agent", "agent", `🤖 Agentes &amp; Apps <span class="n">${fmt(gc.agent)}</span>`],
      ["#tab-free", "free", `💎 IAs Grátis <span class="n">${fmt(gc.free)}</span>`],
    ];
    for (const [sel, key, html] of tabs) {
      const el = $(sel);
      if (!el) continue;
      const isActive = state.group === key && !state.cat;
      el.classList.toggle("active", isActive);
      el.setAttribute("aria-selected", isActive ? "true" : "false");
      el.innerHTML = html;
    }
  }

  function render() {
    renderTabs();
    renderChips();
    const grid = $("#ai-grid");
    if (!grid) return;
    const ctrl = $("#ai-controls");
    const more = $("#btn-more");
    const rc = $("#ai-count");

    if (state.group === "free") {
      if (ctrl) ctrl.hidden = true;
      const list = filteredFree(freeAis);
      grid.innerHTML = list.length
        ? list.map(freeCardHTML).join("")
        : '<p class="empty">Nenhuma IA proprietária grátis corresponde à busca.</p>';
      if (rc) rc.textContent = `${fmt(list.length)} IAs proprietárias com plano gratuito`;
      if (more) more.hidden = true;
    } else {
      if (ctrl) ctrl.hidden = false;
      const favs = getFavs();
      const list = filtered();
      const shown = list.slice(0, state.limit);
      let extraFreeHtml = "";
      let extraFreeCount = 0;
      // Em "🛠️ Criar Apps" ou "🌐 Web (Navegador)", inclui também as IAs proprietárias grátis compatíveis
      if (state.mode === "web" && !state.onlyInf && (!state.lic || state.lic === "nc") && !state.src) {
        const freeMatches = filteredFree(state.cat === "apps" ? freeAppBuilders : freeAis);
        extraFreeCount = freeMatches.length;
        extraFreeHtml = freeMatches.map(freeCardHTML).join("");
      } else if (state.cat === "apps" && !state.onlyInf && !state.mode && (!state.lic || state.lic === "nc") && !state.src) {
        const freeMatches = filteredFree(freeAppBuilders);
        extraFreeCount = freeMatches.length;
        extraFreeHtml = freeMatches.map(freeCardHTML).join("");
      }
      const openHtml = shown.map((x) => cardHTML(x, favs)).join("");
      const combined = openHtml + extraFreeHtml;
      grid.innerHTML = combined || `<p class="empty">${state.mode === "fav"
        ? "Nenhum item favoritado ainda. Toque em ☆ para salvar seus favoritos."
        : 'Nenhum item corresponde a esse filtro. Tente limpar a busca ou mudar o sistema/licença.'}</p>`;
      if (rc) {
        const label = state.cat && D.categories[state.cat] ? D.categories[state.cat].label : "itens de IA";
        const totalFound = list.length + extraFreeCount;
        const shownTotal = shown.length + extraFreeCount;
        rc.textContent = `${fmt(totalFound)} em ${label} — exibindo ${fmt(shownTotal)}${totalFound > shownTotal ? ` de ${fmt(totalFound)}` : ""}`;
      }
      const basePool = items.filter((x) => {
        if (state.cat) return x.category === state.cat;
        if (state.group !== "all" && state.group !== "free") return x.group === state.group;
        return true;
      });
      const setCnt = (sel, n) => { const el = $(sel); if (el) el.textContent = fmt(n); };
      setCnt("#ai-inf-count", basePool.filter((x) => x.inf).length);
      setCnt("#ai-mode-apk-count", basePool.filter((x) => Boolean(x.apk_url)).length);
      setCnt("#ai-mode-win-count", basePool.filter((x) => hasPlatform(x, "windows")).length);
      setCnt("#ai-mode-linux-count", basePool.filter((x) => hasPlatform(x, "linux")).length);
      setCnt("#ai-mode-mac-count", basePool.filter((x) => hasPlatform(x, "macos")).length);
      setCnt("#ai-mode-web-count", basePool.filter((x) => isWebApp(x)).length + (state.cat === "apps" ? freeAppBuilders.length : freeAis.length));
      setCnt("#ai-mode-cli-count", basePool.filter((x) => matchesMode(x, "cli", favs)).length);
      setCnt("#ai-fav-count", basePool.filter((x) => favs.has(x.full_name)).length);
      const mf = $("#ai-mode-filter");
      if (mf) $$("button[data-ai-mode]", mf).forEach((b) => b.classList.toggle("active", (b.dataset.aiMode || "") === state.mode));
      if (more) {
        more.hidden = list.length <= state.limit;
        more.textContent = `Mostrar mais ${fmt(list.length - state.limit)}`;
      }
    }

    const qs = new URLSearchParams();
    if (state.group !== "all" && !state.cat) qs.set("grupo", state.group);
    if (state.cat) qs.set("tipo", state.cat);
    if (state.q) qs.set("q", state.q);
    if (state.sort !== "stars") qs.set("ordem", state.sort);
    if (state.lic) qs.set("lic", state.lic);
    if (state.src) qs.set("origem", state.src);
    if (state.mode) qs.set("so", state.mode);
    if (state.onlyInf) qs.set("inf", "1");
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
    const mf = $("#ai-mode-filter");
    if (mf) {
      $$("button[data-ai-mode]", mf).forEach((b) => {
        b.classList.toggle("active", (b.dataset.aiMode || "") === state.mode);
        b.addEventListener("click", () => {
          state.mode = b.dataset.aiMode || "";
          state.limit = 60;
          render();
        });
      });
    }
    const licEl = $("#ai-lic-filter");
    if (licEl) {
      licEl.value = state.lic;
      licEl.addEventListener("change", (e) => { state.lic = e.target.value; state.limit = 60; render(); });
    }
    const srcEl = $("#ai-src-filter");
    if (srcEl) {
      srcEl.value = state.src;
      srcEl.addEventListener("change", (e) => { state.src = e.target.value; state.limit = 60; render(); });
    }
    const infEl = $("#ai-only-inf");
    if (infEl) {
      infEl.checked = state.onlyInf;
      infEl.addEventListener("change", (e) => { state.onlyInf = e.target.checked; state.limit = 60; render(); });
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
    const tabMap = [["#tab-llm", "llm"], ["#tab-model", "model"], ["#tab-agent", "agent"], ["#tab-free", "free"]];
    for (const [sel, key] of tabMap) {
      const el = $(sel);
      if (el) el.addEventListener("click", () => {
        state.group = (state.group === key && !state.cat && key !== "free") ? "all" : key;
        state.cat = "";
        state.limit = 60;
        render();
      });
    }

    document.addEventListener("click", (e) => {
      const chip = e.target.closest(".ai-chip");
      if (chip) {
        const cat = chip.dataset.cat || "";
        if (cat === "__all__") {
          state.group = "all";
          state.cat = "";
        } else if (state.group === "free") {
          state.cat = state.cat === cat ? "" : cat;
        } else {
          state.group = "all";
          state.cat = state.cat === cat ? "" : cat;
        }
        state.limit = 60;
        render();
        return;
      }
      const fb = e.target.closest("#ai-grid .fav-btn[data-fav]");
      if (fb) {
        setTimeout(() => {
          if (state.mode === "fav") render();
          else {
            const favCountEl = $("#ai-fav-count");
            const favs = getFavs();
            if (favCountEl) favCountEl.textContent = fmt(items.filter((x) => (!state.cat || x.category === state.cat) && favs.has(x.full_name)).length);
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
    _setupDone = true;
    if (_needFetch) {
      fetch(`${ROOT}data/ai-index.json`)
        .then((r) => (r.ok ? r.json() : fetch(`${ROOT}data/ai.json`).then((r2) => r2.json())))
        .then((d) => {
          if (!d) return;
          D.updated_at = d.updated_at || D.updated_at;
          if (d.categories) Object.assign(D.categories, d.categories);
          if (Array.isArray(d.items)) { items.length = 0; items.push(...d.items); D.items = items; }
          if (Array.isArray(d.free_ais) && !freeAis.length) {
            freeAis.push(...d.free_ais);
            D.free_ais = freeAis;
            freeAppBuilders.length = 0;
            freeAppBuilders.push(...freeAis.filter((x) => String(x.cat || "").includes("Criar Apps")));
          }
          if (initTipo && D.categories[initTipo] && !state.cat) state.cat = initTipo;
          if (upd && D.updated_at) {
            const dt = new Date(D.updated_at);
            if (!isNaN(dt)) upd.textContent = "atualizado em " + dt.toLocaleString("pt-BR");
          }
          _needFetch = false;
          render();
        })
        .catch(() => { render(); });
    } else {
      render();
    }
  }

  try {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", setup);
    else setup();
  } catch (e) {
    console.error("ai_site: falha ao inicializar", e);
  }
})();
