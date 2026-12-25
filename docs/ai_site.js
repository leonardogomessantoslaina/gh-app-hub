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
    fetch(`${ROOT}data/ai.json`).then((r) => r.json()).then((d) => { window.__AI_DATA__ = d; }).catch(() => {});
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
    limit: 120,
  };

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
    let list = items.filter((x) => {
      if (x.group !== state.group) return false;
      if (state.cat && x.category !== state.cat) return false;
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

  function apkBtn(x) {
    if (!x.apk_url) return "";
    const size = x.apk_size ? ` · ${(x.apk_size / 1048576).toFixed(1).replace(".", ",")} MB` : "";
    const bits = [x.apk_version, size ? size.slice(3) : ""].filter(Boolean).join(" · ");
    const ver = bits ? ` (${bits})` : "";
    return `<a class="btn tiny apk-btn" href="${esc(x.apk_url)}" download rel="noopener" title="Baixar o APK deste programa${ver}">⬇ Instalar APK${bits ? " " + bits : ""}</a>`;
  }

  function cardHTML(x) {
    const lang = x.language
      ? `<span class="tag lang" style="--c:${(window.LANG_COLORS || {})[x.language] || "#888"}">${esc(x.language)}</span>` : "";
    const catLabel = (D.categories[x.category] || {}).label || x.category;
    const color = CAT_COLORS[x.category] || "#2f81f7";
    const topics = (x.topics || []).slice(0, 3).map((t) => `<span class="tag">#${esc(t)}</span>`).join("");
    const desc = (x.description || "").slice(0, 170) + ((x.description || "").length > 170 ? "…" : "");
    return `<article class="card" data-fn="${esc(x.full_name)}">
      <a class="card-top" href="${ROOT}downloads/app-hub.apk" download title="Instalar o App Hub no Android">
        ${x.owner_avatar ? `<img src="${esc(x.owner_avatar)}" alt="" loading="lazy">` : ""}
        <div><h3>${esc(x.name)}</h3><div class="muted">${esc(x.owner)}</div></div>
      </a>
      <p class="desc">${esc(desc)}</p>
      <div class="tags">
        <span class="tag" style="color:${color};border-color:${color}">${esc(catLabel)}</span>
        ${lang}${topics}
      </div>
      <div class="card-foot">
        <span title="estrelas">★ ${fmt(x.stars)}</span>
        <span title="forks">⑂ ${fmt(x.forks)}</span>
        <span class="spacer"></span>
        ${apkBtn(x)}
        <button class="btn tiny ai-detail-btn" type="button" data-fn="${esc(x.full_name)}">Ver detalhes</button>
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
    const list = filtered();
    const shown = list.slice(0, state.limit);
    grid.innerHTML = shown.length
      ? shown.map(cardHTML).join("")
      : `<p class="empty">Nenhum modelo corresponde a esse filtro. Tente outro termo de busca ou volte para "Todos os tipos".</p>`;
    const rc = $("#ai-count");
    if (rc) {
      const groupLabel = state.group === "llm" ? "LLMs" : "modelos de IA";
      const plural = state.group === "llm" ? "LLMs" : "modelos";
      rc.textContent = `${fmt(list.length)} ${plural} encontrado${list.length === 1 ? "" : "s"} — exibindo ${fmt(shown.length)}${list.length > shown.length ? ` de ${fmt(list.length)}` : ""}`;
      void groupLabel;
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
    const url = location.pathname + (qs.toString() ? "?" + qs.toString() : "");
    try { history.replaceState(null, "", url); } catch (e) { /* ignore */ }
  }

  // ---- modal de detalhes ----
  function drawSparkline(canvas, hist) {
    const ctx = canvas.getContext("2d");
    const w = (canvas.width = canvas.clientWidth * 2);
    const h = (canvas.height = 150);
    ctx.clearRect(0, 0, w, h);
    if (!hist || hist.length < 2) {
      ctx.fillStyle = "#8b949e";
      ctx.font = "22px sans-serif";
      ctx.fillText("Histórico de estrelas sendo coletado a cada ciclo…", 20, 80);
      return;
    }
    const vals = hist.map((p) => Number(p[1]) || 0);
    const min = Math.min(...vals), max = Math.max(...vals);
    const pad = 24;
    const x = (i) => pad + (i * (w - 2 * pad)) / (vals.length - 1);
    const y = (v) => max === min ? h / 2 : h - pad - ((v - min) * (h - 2 * pad)) / (max - min);
    ctx.strokeStyle = "#30363d";
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(pad, h - pad); ctx.lineTo(w - pad, h - pad); ctx.stroke();
    ctx.strokeStyle = "#3fb950";
    ctx.lineWidth = 4;
    ctx.beginPath();
    vals.forEach((v, i) => (i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v))));
    ctx.stroke();
  }

  function openModal(fn) {
    const x = items.find((it) => it.full_name === fn);
    const modal = $("#ai-modal");
    if (!x || !modal) return;
    const catLabel = (D.categories[x.category] || {}).label || x.category;
    $("#ai-modal-body").innerHTML = `
      <div class="detail-title">
        ${x.owner_avatar ? `<img class="avatar" src="${esc(x.owner_avatar)}" alt="">` : ""}
        <div><h2>${esc(x.full_name)}</h2><div class="muted">${esc(catLabel)} · ${esc(x.language || "—")}</div></div>
      </div>
      <p class="lead">${esc(x.description || "Sem descrição.")}</p>
      <div class="metrics">
        <div class="metric"><b>★ ${fmt(x.stars)}</b><span>estrelas</span></div>
        <div class="metric"><b>⑂ ${fmt(x.forks)}</b><span>forks</span></div>
        <div class="metric"><b>${fmt(x.open_issues)}</b><span>issues abertas</span></div>
        <div class="metric"><b>${esc(x.license || "—")}</b><span>licença</span></div>
      </div>
      <div class="panel">
        <div class="panel-head"><h3>Histórico de estrelas</h3></div>
        <canvas id="ai-spark" style="width:100%;display:block"></canvas>
      </div>
      <div class="tags" style="margin:12px 0 18px">
        ${(x.topics || []).map((t) => `<span class="tag">#${esc(t)}</span>`).join("")}
      </div>
      <div class="muted" style="margin-bottom:16px">Último commit: ${esc(shortDate(x.pushed_at))} · Criado em: ${esc(shortDate(x.created_at))}</div>
      ${x.apk_url ? `<a class="btn primary apk-btn" href="${esc(x.apk_url)}" download rel="noopener">⬇ Instalar APK${(() => { const b=[x.apk_version, x.apk_size ? (x.apk_size/1048576).toFixed(1).replace(".",",")+" MB" : ""].filter(Boolean).join(" · "); return b ? " " + esc(b) : ""; })()}</a> ` : ""}
      <a class="btn${x.apk_url ? "" : " primary"}" href="${esc(x.html_url)}" target="_blank" rel="noopener">Abrir repositório no GitHub ↗</a>
    `;
    modal.hidden = false;
    requestAnimationFrame(() => drawSparkline($("#ai-spark"), x.history));
  }

  function closeModal() {
    const modal = $("#ai-modal");
    if (modal) modal.hidden = true;
  }

  function setup() {
    const qEl = $("#ai-q");
    if (qEl) {
      qEl.value = state.q;
      qEl.addEventListener("input", (e) => { state.q = e.target.value; state.limit = 120; render(); });
    }
    const seg = $("#ai-sort");
    if (seg) {
      $$("button", seg).forEach((b) => {
        b.classList.toggle("active", b.dataset.sort === state.sort);
        b.addEventListener("click", () => {
          $$("button", seg).forEach((x) => x.classList.remove("active"));
          b.classList.add("active");
          state.sort = b.dataset.sort;
          state.limit = 120;
          render();
        });
      });
    }
    const tL = $("#tab-llm"), tM = $("#tab-model");
    if (tL) tL.addEventListener("click", () => { state.group = "llm"; state.cat = ""; state.limit = 120; render(); });
    if (tM) tM.addEventListener("click", () => { state.group = "model"; state.cat = ""; state.limit = 120; render(); });

    document.addEventListener("click", (e) => {
      const chip = e.target.closest(".ai-chip");
      if (chip) {
        const cat = chip.dataset.cat || "";
        state.cat = state.cat === cat ? "" : cat;
        state.limit = 120;
        render();
        return;
      }
      const det = e.target.closest(".ai-detail-btn");
      if (det) openModal(det.dataset.fn);
    });
    const more = $("#btn-more");
    if (more) more.addEventListener("click", () => { state.limit += 120; render(); });

    const modal = $("#ai-modal");
    if (modal) {
      modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });
      const closeBtn = $("#ai-modal-close");
      if (closeBtn) closeBtn.addEventListener("click", closeModal);
    }
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });
    window.addEventListener("resize", () => {
      const m = $("#ai-modal");
      if (m && !m.hidden) {
        // redesenha o gráfico apenas se houver dados suficientes
      }
    });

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
