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

  /* Mapeamento canônico de escolas/academias para unificar cursos da mesma instituição */
  const SCHOOL_RULES = [
    {
      match: /anthropic|claude academy/i,
      name: "Anthropic · Claude Academy",
      domain: "academy.claude.com",
      url: "https://academy.claude.com/",
    },
    {
      match: /openai/i,
      name: "OpenAI Academy",
      domain: "openai.com",
      url: "https://academy.openai.com/",
    },
    {
      match: /microsoft|azure/i,
      name: "Microsoft Learn & Azure AI",
      domain: "learn.microsoft.com",
      url: "https://learn.microsoft.com/pt-br/training/",
    },
    {
      match: /deeplearning\.ai/i,
      name: "DeepLearning.AI",
      domain: "deeplearning.ai",
      url: "https://www.deeplearning.ai/courses/",
    },
    {
      match: /langchain/i,
      name: "LangChain Academy",
      domain: "academy.langchain.com",
      url: "https://academy.langchain.com/",
    },
    {
      match: /timson/i,
      name: "Timson AI Academy",
      domain: "timsonaiacademy.com",
      url: "https://timsonaiacademy.com/academy/",
    },
    {
      match: /learn prompting/i,
      name: "Learn Prompting",
      domain: "learnprompting.org",
      url: "https://learnprompting.org/courses",
    },
    {
      match: /hugging face/i,
      name: "Hugging Face Learn",
      domain: "huggingface.co",
      url: "https://huggingface.co/learn",
    },
    {
      match: /bradesco/i,
      name: "Fundação Bradesco (EV)",
      domain: "ev.org.br",
      url: "https://www.ev.org.br/areas-de-interesse/inteligencia-artificial",
    },
    {
      match: /enap|escola virtual/i,
      name: "ENAP · Escola Virtual.Gov",
      domain: "escolavirtual.gov.br",
      url: "https://www.escolavirtual.gov.br/catalogo",
    },
    {
      match: /fiap|eu capacito/i,
      name: "FIAP & Eu Capacito",
      domain: "fiap.com.br",
      url: "https://www.eucapacito.com.br/",
    },
    {
      match: /google|gemini/i,
      name: "Google AI & Cloud Skills",
      domain: "skills.google",
      url: "https://www.skills.google/",
    },
    {
      match: /\baws\b|amazon web services/i,
      name: "AWS Skill Builder & Certifications",
      domain: "aws.amazon.com",
      url: "https://skillbuilder.aws/",
    },
    {
      match: /nvidia/i,
      name: "NVIDIA Deep Learning Institute",
      domain: "nvidia.com",
      url: "https://www.nvidia.com/en-us/training/",
    },
    {
      match: /\bibm\b|cognitive class|skillsbuild/i,
      name: "IBM SkillsBuild & Cognitive Class",
      domain: "skillsbuild.org",
      url: "https://skillsbuild.org/students/course-catalog/artificial-intelligence",
    },
    {
      match: /neo4j/i,
      name: "Neo4j GraphAcademy",
      domain: "graphacademy.neo4j.com",
      url: "https://graphacademy.neo4j.com/categories/llms/",
    },
    {
      match: /kaggle/i,
      name: "Kaggle Learn",
      domain: "kaggle.com",
      url: "https://www.kaggle.com/learn",
    },
    {
      match: /stanford/i,
      name: "Stanford University (AI)",
      domain: "stanford.edu",
      url: "https://online.stanford.edu/artificial-intelligence",
    },
    {
      match: /berkeley/i,
      name: "UC Berkeley (AI)",
      domain: "berkeley.edu",
      url: "https://llmagents-learning.org/",
    },
    {
      match: /helsinki/i,
      name: "University of Helsinki (Elements of AI)",
      domain: "elementsofai.com",
      url: "https://www.elementsofai.com/",
    },
    {
      match: /coursera/i,
      name: "Coursera (AI & ML)",
      domain: "coursera.org",
      url: "https://www.coursera.org/browse/data-science/machine-learning",
    },
  ];

  function getSchoolInfo(c) {
    const prov = String(c.provider || "").trim();
    const dom = String(c.domain || "").trim();
    const hay = `${prov} ${dom}`;
    for (let i = 0; i < SCHOOL_RULES.length; i++) {
      if (SCHOOL_RULES[i].match.test(hay)) {
        return SCHOOL_RULES[i];
      }
    }
    return {
      name: prov || c.title || "Escola",
      domain: dom,
      url: c.url,
    };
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
    groupBySchool: true,
    limit: PAGE_SIZE,
  };

  function priceOrder(p) {
    return { free_cert: 0, free: 1, freemium: 2, paid: 3 }[p] ?? 4;
  }

  function priceClass(pt) {
    return pt === "free_cert"
      ? "c-price-free-cert"
      : pt === "free"
      ? "c-price-free"
      : pt === "freemium"
      ? "c-price-freemium"
      : "c-price-paid";
  }

  function favHTML(dom, fallbackName) {
    const ch = esc((fallbackName || "I").slice(0, 1).toUpperCase());
    return dom
      ? `<img class="course-ico" src="https://www.google.com/s2/favicons?domain=${encodeURIComponent(dom)}&sz=64" alt="" width="40" height="40" loading="lazy" decoding="async" onerror="this.style.display='none';this.nextElementSibling.style.display='grid'"><span class="app-monogram" style="display:none" aria-hidden="true">${ch}</span>`
      : `<span class="app-monogram" aria-hidden="true">${ch}</span>`;
  }

  function singleCardHTML(c) {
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
      `${favHTML(c.domain, c.provider || c.title)}` +
      `<div><h3>${esc(c.title)}</h3><div class="muted">${esc(c.provider)}</div></div>` +
      `</a>` +
      `<p class="desc">${esc(c.summary)}</p>` +
      `<div class="tags">` +
      `<span class="tag ${priceClass(c.price_type)}">${esc(c.price_tag || c.price_label)}</span>` +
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

  function schoolCardHTML(g) {
    const list = g.items;
    if (list.length === 1) return singleCardHTML(list[0]);

    const best = list[0];
    const bestPrice = list.reduce(
      (acc, x) => (priceOrder(x.price_type) < priceOrder(acc.price_type) ? x : acc),
      list[0]
    );
    const langs = [...new Set(list.map((x) => x.lang_lbl).filter(Boolean))].slice(0, 2);
    const kinds = [...new Set(list.map((x) => x.kind_lbl).filter(Boolean))].slice(0, 3);
    const exams = [...new Set(list.map((x) => x.exam_code).filter(Boolean))].slice(0, 4);
    const maxStars = Math.max(0, ...list.map((x) => Number(x.stars || 0)));

    const previewNames = list
      .slice(0, 4)
      .map((x) => x.title)
      .join(" · ");
    const summaryText =
      `Portal unificado da ${g.name} com ${list.length.toLocaleString("pt-BR")} cursos, trilhas ou simulados de IA. Inclui: ${previewNames}` +
      (list.length > 4 ? ` e mais ${(list.length - 4).toLocaleString("pt-BR")}…` : ".");

    const subListItems = list
      .slice(0, 40)
      .map(
        (x) =>
          `<li><a href="${esc(x.url)}" target="_blank" rel="noopener">${esc(x.title)}</a>` +
          `<span class="school-sub-meta">${esc(x.price_tag || "")}${x.exam_code ? " · 🎯 " + esc(x.exam_code) : ""}</span></li>`
      )
      .join("");
    const extraNote =
      list.length > 40
        ? `<li class="muted" style="font-size:.78rem">+ ${(list.length - 40).toLocaleString("pt-BR")} cursos disponíveis no portal oficial acima (use a busca para filtrar).</li>`
        : "";

    const openAttr = state.q ? " open" : "";

    return (
      `<article class="card course-card school-group-card">` +
      `<a class="card-top" href="${esc(g.url)}" target="_blank" rel="noopener">` +
      `${favHTML(g.domain, g.name)}` +
      `<div><h3>${esc(g.name)}</h3><div class="muted">Portal unificado · ${list.length.toLocaleString("pt-BR")} cursos / trilhas</div></div>` +
      `</a>` +
      `<p class="desc">${esc(summaryText)}</p>` +
      `<div class="tags">` +
      `<span class="tag c-school-count">🏫 ${list.length.toLocaleString("pt-BR")} cursos</span>` +
      `<span class="tag ${priceClass(bestPrice.price_type)}">${esc(bestPrice.price_tag || bestPrice.price_label)}</span>` +
      kinds.map((k) => `<span class="tag">${esc(k)}</span>`).join("") +
      langs.map((l) => `<span class="tag">${esc(l)}</span>`).join("") +
      exams.map((ex) => `<span class="tag c-exam-tag">🎯 ${esc(ex)}</span>`).join("") +
      `</div>` +
      `<details class="school-courses-details"${openAttr}>` +
      `<summary>Ver ${list.length.toLocaleString("pt-BR")} cursos desta escola</summary>` +
      `<ul class="school-course-list">${subListItems}${extraNote}</ul>` +
      `</details>` +
      `<div class="card-foot">` +
      `${maxStars ? `<span title="Maior destaque no GitHub">★ ${fmtNum(maxStars)}</span>` : `<span class="muted">${esc(best.duration || "Acesso oficial")}</span>`}` +
      `<span class="spacer"></span>` +
      `<a class="btn tiny primary" href="${esc(g.url)}" target="_blank" rel="noopener">Acessar escola oficial ↗</a>` +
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

  function sortCourses(list) {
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
      arr.sort((a, b) => (b.featured ? 1 : 0) - (a.featured ? 1 : 0) || (b.official_academy ? 1 : 0) - (a.official_academy ? 1 : 0) || (b.stars || 0) - (a.stars || 0) || priceOrder(a.price_type) - priceOrder(b.price_type));
    }
    return arr;
  }

  function groupSchools(sortedCourses) {
    const map = new Map();
    for (let i = 0; i < sortedCourses.length; i++) {
      const c = sortedCourses[i];
      const sc = getSchoolInfo(c);
      const key = sc.name.toLowerCase();
      if (!map.has(key)) {
        map.set(key, {
          name: sc.name,
          domain: sc.domain || c.domain || "",
          url: sc.url || c.url,
          items: [],
          hasFeatured: false,
          hasPt: false,
          bestPrice: 9,
          maxStars: 0,
        });
      }
      const g = map.get(key);
      g.items.push(c);
      if (c.featured) g.hasFeatured = true;
      if (c.lang === "pt" || c.lang === "multi") g.hasPt = true;
      g.bestPrice = Math.min(g.bestPrice, priceOrder(c.price_type));
      g.maxStars = Math.max(g.maxStars, Number(c.stars || 0));
    }
    const groups = Array.from(map.values());
    if (state.sort === "az") {
      groups.sort((a, b) => a.name.localeCompare(b.name, "pt-BR"));
    } else if (state.sort === "pt_first") {
      groups.sort((a, b) => (b.hasPt ? 1 : 0) - (a.hasPt ? 1 : 0) || (b.items.length > 1 ? 1 : 0) - (a.items.length > 1 ? 1 : 0) || b.items.length - a.items.length);
    } else if (state.sort === "free_first") {
      groups.sort((a, b) => a.bestPrice - b.bestPrice || (b.hasFeatured ? 1 : 0) - (a.hasFeatured ? 1 : 0) || b.items.length - a.items.length);
    } else if (state.sort === "stars") {
      groups.sort((a, b) => b.maxStars - a.maxStars || b.items.length - a.items.length);
    } else {
      groups.sort(
        (a, b) =>
          (b.hasFeatured ? 1 : 0) - (a.hasFeatured ? 1 : 0) ||
          (b.items.length > 1 ? 1 : 0) - (a.items.length > 1 ? 1 : 0) ||
          b.items.length - a.items.length ||
          b.maxStars - a.maxStars
      );
    }
    return groups;
  }

  function syncURL() {
    try {
      const p = new URLSearchParams();
      if (state.q) p.set("q", state.q);
      if (state.price !== "all") p.set("preco", state.price);
      if (state.kind !== "all") p.set("tipo", state.kind);
      if (state.level !== "all") p.set("nivel", state.level);
      if (state.lang !== "all") p.set("idioma", state.lang);
      if (state.topic !== "all") p.set("tema", state.topic);
      if (state.sort !== "featured") p.set("sort", state.sort);
      if (!state.groupBySchool) p.set("agrupar", "0");
      const qs = p.toString();
      const target = location.pathname + (qs ? "?" + qs : "");
      if (target !== location.pathname + location.search) {
        history.replaceState(null, "", target);
      }
    } catch (e) {}
  }

  function render() {
    const grid = $("#courses-grid");
    const count = $("#courses-count");
    const moreBtn = $("#courses-more");
    if (!grid) return;
    syncURL();

    const filtered = sortCourses(state.items.filter(matches));
    if (!filtered.length) {
      if (count) count.textContent = `0 de ${state.items.length.toLocaleString("pt-BR")} cursos de IA`;
      grid.innerHTML =
        '<div class="empty">Nenhum curso ou certificação encontrado com esses filtros. ' +
        '<button type="button" class="btn tiny tonal" id="courses-reset-inline" style="margin-left:8px">Limpar filtros</button></div>';
      const rb = $("#courses-reset-inline");
      if (rb) rb.addEventListener("click", resetFilters);
      if (moreBtn) moreBtn.hidden = true;
      return;
    }

    if (state.groupBySchool) {
      const groups = groupSchools(filtered);
      const shown = groups.slice(0, state.limit);
      if (count) {
        count.textContent =
          `${groups.length.toLocaleString("pt-BR")} escolas/plataformas reunindo ${filtered.length.toLocaleString("pt-BR")} cursos de IA (exibindo ${shown.length.toLocaleString("pt-BR")})`;
      }
      grid.innerHTML = shown.map(schoolCardHTML).join("");
      if (moreBtn) {
        const rem = groups.length - shown.length;
        moreBtn.hidden = rem <= 0;
        if (rem > 0) {
          moreBtn.textContent = `Carregar mais (${Math.min(PAGE_SIZE, rem)} de ${rem.toLocaleString("pt-BR")} restantes)`;
        }
      }
    } else {
      const shown = filtered.slice(0, state.limit);
      if (count) {
        count.textContent = `${filtered.length.toLocaleString("pt-BR")} de ${state.items.length.toLocaleString("pt-BR")} cursos, treinamentos e certificações de IA (exibindo ${shown.length.toLocaleString("pt-BR")})`;
      }
      grid.innerHTML = shown.map(singleCardHTML).join("");
      if (moreBtn) {
        const rem = filtered.length - shown.length;
        moreBtn.hidden = rem <= 0;
        if (rem > 0) {
          moreBtn.textContent = `Carregar mais (${Math.min(PAGE_SIZE, rem)} de ${rem.toLocaleString("pt-BR")} restantes)`;
        }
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
    const grpBtn = $("#courses-group-toggle");
    if (grpBtn) {
      grpBtn.classList.toggle("active", state.groupBySchool);
      grpBtn.setAttribute("aria-pressed", String(state.groupBySchool));
    }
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
    if (p.get("agrupar") === "0") state.groupBySchool = false;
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
    const grpBtn = $("#courses-group-toggle");
    if (grpBtn) {
      grpBtn.addEventListener("click", () => {
        state.groupBySchool = !state.groupBySchool;
        state.limit = PAGE_SIZE;
        syncButtons();
        render();
      });
    }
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
