/* GitHub App Hub — Página Cursos, Treinamentos, Provas e Certificações de IA */
(function () {
  "use strict";

  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  function fold(s) {
    return String(s || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .trim();
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtNum(n) {
    n = Number(n || 0);
    if (n >= 1000000) return (n / 1000000).toFixed(1).replace(/\.0$/, "") + "M";
    if (n >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
    return String(n);
  }

  const PAGE_SIZE = 60;
  const state = {
    items: [],
    q: "",
    price: "all",
    kind: "all",
    level: "all",
    lang: "all",
    topic: "all",
    sort: "featured",
    limit: PAGE_SIZE,
  };

  function priceOrder(p) {
    return { free_cert: 0, free: 1, freemium: 2, paid: 3 }[p] ?? 4;
  }

  function cardHTML(c) {
    const dom = c.domain || "";
    const fav = dom
      ? `<img class="course-ico" src="https://www.google.com/s2/favicons?domain=${encodeURIComponent(dom)}&sz=64" alt="" width="40" height="40" loading="lazy" decoding="async" onerror="this.style.display='none';this.nextElementSibling.style.display='grid'"><span class="app-monogram" style="display:none" aria-hidden="true">${esc((c.provider || c.title || "I").slice(0, 1).toUpperCase())}</span>`
      : `<span class="app-monogram" aria-hidden="true">${esc((c.provider || c.title || "I").slice(0, 1).toUpperCase())}</span>`;

    const pClass =
      c.price_type === "free_cert"
        ? "c-price-free-cert"
        : c.price_type === "free"
        ? "c-price-free"
        : c.price_type === "freemium"
        ? "c-price-freemium"
        : "c-price-paid";

    const examTag = c.exam_code
      ? `<span class="tag c-exam-tag" title="Código oficial da prova">🎯 ${esc(c.exam_code)}</span>`
      : "";
    const starsHtml = c.stars
      ? `<span title="Estrelas no GitHub">★ ${fmtNum(c.stars)}</span>`
      : "";
    const durHtml = c.duration ? `<span class="muted">⏱ ${esc(c.duration)}</span>` : "";

    return (
      `<article class="card course-card">` +
      `<a class="card-top" href="${esc(c.url)}" target="_blank" rel="noopener">` +
      `${fav}` +
      `<div><h3>${esc(c.title)}</h3><div class="muted">${esc(c.provider)}</div></div>` +
      `</a>` +
      `<p class="desc">${esc(c.summary)}</p>` +
      `<div class="tags">` +
      `<span class="tag ${pClass}">${esc(c.price_tag || c.price_label)}</span>` +
      `<span class="tag">${esc(c.kind_lbl || c.kind)}</span>` +
      `<span class="tag">${esc(c.level_lbl || c.level)}</span>` +
      `<span class="tag">${esc(c.lang_lbl || c.lang)}</span>` +
      `<span class="tag">${esc(c.topic_lbl || c.topic)}</span>` +
      `${examTag}` +
      `</div>` +
      `<div class="course-price-note">${esc(c.price_label)}</div>` +
      `<div class="card-foot">` +
      `${starsHtml}${durHtml}<span class="spacer"></span>` +
      `<a class="btn tiny primary" href="${esc(c.url)}" target="_blank" rel="noopener">Acessar oficial ↗</a>` +
      `</div></article>`
    );
  }

  function matches(c) {
    if (state.price === "free_all") {
      if (c.price_type !== "free" && c.price_type !== "free_cert") return false;
    } else if (state.price !== "all" && c.price_type !== state.price) {
      return false;
    }
    if (state.kind !== "all" && c.kind !== state.kind) return false;
    if (state.level !== "all" && c.level !== state.level) return false;
    if (state.lang !== "all") {
      if (state.lang === "pt" && c.lang !== "pt" && c.lang !== "multi") return false;
      if (state.lang !== "pt" && c.lang !== state.lang) return false;
    }
    if (state.topic !== "all" && c.topic !== state.topic) return false;
    if (state.q) {
      const hay = fold(
        [
          c.title,
          c.provider,
          c.summary,
          c.price_label,
          c.exam_code,
          c.kind_lbl,
          c.level_lbl,
          c.lang_lbl,
          c.topic_lbl,
          c.repo,
        ].join(" ")
      );
      const terms = fold(state.q).split(/\s+/).filter(Boolean);
      for (let i = 0; i < terms.length; i++) {
        if (!hay.includes(terms[i])) return false;
      }
    }
    return true;
  }

  function sortList(list) {
    const arr = list.slice();
    if (state.sort === "free_first") {
      arr.sort((a, b) => priceOrder(a.price_type) - priceOrder(b.price_type) || (b.featured ? 1 : 0) - (a.featured ? 1 : 0) || (b.stars || 0) - (a.stars || 0));
    } else if (state.sort === "pt_first") {
      const lr = (l) => (l === "pt" ? 0 : l === "multi" ? 1 : 2);
      arr.sort((a, b) => lr(a.lang) - lr(b.lang) || (b.featured ? 1 : 0) - (a.featured ? 1 : 0) || (b.stars || 0) - (a.stars || 0));
    } else if (state.sort === "stars") {
      arr.sort((a, b) => (b.stars || 0) - (a.stars || 0) || (b.featured ? 1 : 0) - (a.featured ? 1 : 0));
    } else if (state.sort === "az") {
      arr.sort((a, b) => String(a.title || "").localeCompare(String(b.title || ""), "pt-BR"));
    } else {
      arr.sort((a, b) => (b.featured ? 1 : 0) - (a.featured ? 1 : 0) || (b.stars || 0) - (a.stars || 0) || priceOrder(a.price_type) - priceOrder(b.price_type));
    }
    return arr;
  }

  function render() {
    const grid = $("#courses-grid");
    const count = $("#courses-count");
    const moreBtn = $("#courses-more");
    if (!grid) return;
    const filtered = sortList(state.items.filter(matches));
    const shown = filtered.slice(0, state.limit);
    if (count) {
      count.textContent = `${filtered.length.toLocaleString("pt-BR")} de ${state.items.length.toLocaleString("pt-BR")} cursos, treinamentos e certificações de IA (exibindo ${shown.length.toLocaleString("pt-BR")})`;
    }
    if (!filtered.length) {
      grid.innerHTML =
        '<div class="empty">Nenhum curso ou certificação encontrado com esses filtros. ' +
        '<button type="button" class="btn tiny tonal" id="courses-reset-inline" style="margin-left:8px">Limpar filtros</button></div>';
      const rb = $("#courses-reset-inline");
      if (rb) rb.addEventListener("click", resetFilters);
      if (moreBtn) moreBtn.hidden = true;
      return;
    }
    grid.innerHTML = shown.map(cardHTML).join("");
    if (moreBtn) {
      const rem = filtered.length - shown.length;
      moreBtn.hidden = rem <= 0;
      if (rem > 0) {
        moreBtn.textContent = `Carregar mais (${Math.min(PAGE_SIZE, rem)} de ${rem.toLocaleString("pt-BR")} restantes)`;
      }
    }
  }

  function syncButtons() {
    $$("[data-c-price]").forEach((b) => b.classList.toggle("active", b.dataset.cPrice === state.price));
    $$("[data-c-kind]").forEach((b) => b.classList.toggle("active", b.dataset.cKind === state.kind));
    $$("[data-c-level]").forEach((b) => b.classList.toggle("active", b.dataset.cLevel === state.level));
    $$("[data-c-lang]").forEach((b) => b.classList.toggle("active", b.dataset.cLang === state.lang));
    $$("[data-c-topic]").forEach((b) => b.classList.toggle("active", b.dataset.cTopic === state.topic));
    $$("[data-c-sort]").forEach((b) => b.classList.toggle("active", b.dataset.cSort === state.sort));
  }

  function resetFilters() {
    state.q = "";
    state.price = "all";
    state.kind = "all";
    state.level = "all";
    state.lang = "all";
    state.topic = "all";
    state.sort = "featured";
    state.limit = PAGE_SIZE;
    const inp = $("#courses-q");
    if (inp) inp.value = "";
    syncButtons();
    render();
  }

  function readURL() {
    const p = new URLSearchParams(location.search);
    if (p.get("q")) state.q = p.get("q");
    if (p.get("preco")) state.price = p.get("preco");
    if (p.get("tipo")) state.kind = p.get("tipo");
    if (p.get("nivel")) state.level = p.get("nivel");
    if (p.get("idioma")) state.lang = p.get("idioma");
    if (p.get("tema")) state.topic = p.get("tema");
    if (p.get("sort")) state.sort = p.get("sort");
    const inp = $("#courses-q");
    if (inp && state.q) inp.value = state.q;
  }

  function bind() {
    const inp = $("#courses-q");
    if (inp) {
      let t = null;
      inp.addEventListener("input", () => {
        clearTimeout(t);
        t = setTimeout(() => {
          state.q = inp.value;
          state.limit = PAGE_SIZE;
          render();
        }, 120);
      });
    }
    $$("[data-c-price]").forEach((b) =>
      b.addEventListener("click", () => {
        state.price = b.dataset.cPrice;
        state.limit = PAGE_SIZE;
        syncButtons();
        render();
      })
    );
    $$("[data-c-kind]").forEach((b) =>
      b.addEventListener("click", () => {
        state.kind = b.dataset.cKind;
        state.limit = PAGE_SIZE;
        syncButtons();
        render();
      })
    );
    $$("[data-c-level]").forEach((b) =>
      b.addEventListener("click", () => {
        state.level = b.dataset.cLevel;
        state.limit = PAGE_SIZE;
        syncButtons();
        render();
      })
    );
    $$("[data-c-lang]").forEach((b) =>
      b.addEventListener("click", () => {
        state.lang = b.dataset.cLang;
        state.limit = PAGE_SIZE;
        syncButtons();
        render();
      })
    );
    $$("[data-c-topic]").forEach((b) =>
      b.addEventListener("click", () => {
        state.topic = b.dataset.cTopic;
        state.limit = PAGE_SIZE;
        syncButtons();
        render();
      })
    );
    $$("[data-c-sort]").forEach((b) =>
      b.addEventListener("click", () => {
        state.sort = b.dataset.cSort;
        state.limit = PAGE_SIZE;
        syncButtons();
        render();
      })
    );
    const clr = $("#courses-clear");
    if (clr) clr.addEventListener("click", resetFilters);
    const moreBtn = $("#courses-more");
    if (moreBtn) {
      moreBtn.addEventListener("click", () => {
        state.limit += PAGE_SIZE;
        render();
      });
    }
  }

  async function init() {
    if (!$("#courses-grid")) return;
    readURL();
    bind();
    syncButtons();
    if (Array.isArray(window.__COURSES_DATA__)) {
      state.items = window.__COURSES_DATA__;
      render();
      return;
    }
    try {
      const r = await fetch("../data/courses.json");
      const d = await r.json();
      state.items = Array.isArray(d) ? d : d.items || [];
      render();
    } catch (e) {
      const grid = $("#courses-grid");
      if (grid && !grid.children.length) {
        grid.innerHTML = '<p class="empty">Não foi possível carregar o catálogo de cursos agora.</p>';
      }
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
