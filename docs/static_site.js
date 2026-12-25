/* GitHub App Hub – static site behaviour (GitHub Pages / any static host) */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const ROOT = window.__ROOT__ || "./";

function fmt(n) { return Number(n || 0).toLocaleString("pt-BR"); }

/* ---------------- home ---------------- */
let ALL = [];
let state = { sort: "stars", q: "", lang: "", onlyApk: false };

function apkBtn(a) {
  if (!a.apk_url) return "";
  const size = a.apk_size ? ` · ${(a.apk_size / 1048576).toFixed(1).replace(".", ",")} MB` : "";
  const bits = [a.apk_version, size ? size.slice(3) : ""].filter(Boolean).join(" · ");
  const ver = bits ? ` (${bits})` : "";
  return `<a class="btn tiny apk-btn" href="${a.apk_url}" download rel="noopener" title="Baixar o APK deste programa${ver}">⬇ Instalar APK${bits ? " " + bits : ""}</a>`;
}

function cardHTML(a) {
  const lang = a.language
    ? `<span class="tag lang" style="--c:${(window.LANG_COLORS || {})[a.language] || "#888"}">${a.language}</span>` : "";
  const license = a.license ? `<span class="muted">${a.license}</span>` : "";
  const topics = (a.topics || []).slice(0, 3).map(t => `<span class="tag">#${t}</span>`).join("");
  const desc = (a.description || "").slice(0, 160) + ((a.description || "").length > 160 ? "…" : "");
  return `<article class="card">
    <a class="card-top" href="${ROOT}downloads/app-hub.apk" download title="Instalar o App Hub no Android">
      ${a.owner_avatar ? `<img src="${a.owner_avatar}" alt="" loading="lazy">` : ""}
      <div><h3>${a.name}</h3><div class="muted">${a.owner}/${a.name}</div></div>
    </a>
    <p class="desc">${desc}</p>
    <div class="tags">${lang}${topics}</div>
    <div class="card-foot">
      <span title="estrelas">★ ${fmt(a.stars)}</span>
      <span title="forks">⑂ ${fmt(a.forks)}</span>
      ${license}
      <span class="spacer"></span>
      ${apkBtn(a)}
      <a class="btn tiny" href="${ROOT}app/${a.full_name}/index.html">Ver detalhes</a>
      <a class="btn tiny" href="${a.html_url}" target="_blank" rel="noopener">Ver no GitHub ↗</a>
    </div></article>`;
}

function render() {
  const grid = $("#grid");
  if (!grid) return;
  const q = state.q.trim().toLowerCase();
  let list = ALL.filter(a => {
    if (state.onlyApk && !a.apk_url) return false;
    if (state.lang && a.language !== state.lang) return false;
    if (!q) return true;
    const hay = `${a.name} ${a.full_name} ${a.description || ""} ${(a.topics || []).join(" ")}`.toLowerCase();
    return hay.includes(q);
  });
  const sorters = {
    stars: (x, y) => (y.stars || 0) - (x.stars || 0),
    updated: (x, y) => (y.last_pushed || "").localeCompare(x.last_pushed || ""),
    new: (x, y) => (y.first_seen || "").localeCompare(x.first_seen || ""),
    name: (x, y) => (x.name || "").localeCompare(y.name || ""),
  };
  list.sort(sorters[state.sort] || sorters.stars);
  grid.innerHTML = list.length ? list.map(cardHTML).join("")
    : `<p class="empty">Nenhuma aplicação encontrada com esse termo. Tente outro nome, tópico ou linguagem.</p>`;
  const rc = $("#result-count");
  if (rc) {
    const filtro = (state.lang ? ` em ${state.lang}` : "") + (state.onlyApk ? " · só com APK" : "");
    rc.textContent = list.length === ALL.length
      ? `${fmt(ALL.length)} aplicações no catálogo${filtro}`
      : `${fmt(list.length)} de ${fmt(ALL.length)} aplicações${filtro}`;
  }
}

async function setupHome() {
  const grid = $("#grid");
  if (!grid) return;
  try {
    const r = await fetch(`${ROOT}data/apps.json`);
    const d = await r.json();
    ALL = d.items || [];
  } catch (e) { ALL = []; }

  const params = new URLSearchParams(location.search);
  state.q = params.get("q") || "";
  const qEl = $("#q");
  if (qEl) { qEl.value = state.q; qEl.addEventListener("input", e => { state.q = e.target.value; render(); }); }

  $$("#sort-seg button").forEach(b => b.addEventListener("click", () => {
    $$("#sort-seg button").forEach(x => x.classList.remove("active"));
    b.classList.add("active"); state.sort = b.dataset.sort; render();
  }));

  $$("#lang-filter .tag").forEach(t => t.addEventListener("click", () => {
    const l = t.dataset.lang;
    state.lang = state.lang === l ? "" : l;
    $$("#lang-filter .tag").forEach(x => x.classList.toggle("active", x.dataset.lang === state.lang));
    render();
  }));

  const apkEl = $("#only-apk");
  if (apkEl) {
    state.onlyApk = params.get("apk") === "1";
    apkEl.checked = state.onlyApk;
    apkEl.addEventListener("change", e => { state.onlyApk = e.target.checked; render(); });
  }

  render();
}

/* ---------------- detail ---------------- */
function setupDetail() {
  const app = window.__APP__;
  if (!app) return;
  const cv = $("#stars-chart");
  if (!cv || !app.snapshots || app.snapshots.length === 0) return;

  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth || 600, h = 160;
  cv.style.width = w + "px"; cv.style.height = h + "px";
  cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const pad = 22;
  const pts = app.snapshots.map(s => s.stars);
  const min = Math.min(...pts), max = Math.max(...pts);
  const flat = max === min;
  const span = flat ? 1 : max - min;
  const x = i => pts.length === 1 ? w / 2 : pad + (i / (pts.length - 1)) * (w - pad * 2);
  const y = v => flat ? h - pad - 40 : h - pad - ((v - min) / span) * (h - pad * 2 - 8);
  const full = v => Number(v).toLocaleString("pt-BR");

  ctx.strokeStyle = "#30363d"; ctx.lineWidth = 1;
  ctx.fillStyle = "#8b949e"; ctx.font = "11px sans-serif"; ctx.textAlign = "right";
  const yTicks = flat ? [pts[0]] : [min, min + span / 2, max];
  yTicks.forEach(v => {
    const yy = y(v);
    ctx.beginPath(); ctx.moveTo(pad, yy); ctx.lineTo(w - pad, yy); ctx.stroke();
    ctx.fillText(full(Math.round(v)), pad - 6, yy + 4);
  });

  ctx.beginPath();
  pts.forEach((v, i) => i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v)));
  ctx.lineTo(x(pts.length - 1), h - pad); ctx.lineTo(x(0), h - pad); ctx.closePath();
  ctx.fillStyle = "rgba(47,129,247,.15)"; ctx.fill();
  ctx.beginPath();
  pts.forEach((v, i) => i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v)));
  ctx.strokeStyle = "#2f81f7"; ctx.lineWidth = 2; ctx.stroke();

  ctx.fillStyle = "#2f81f7";
  pts.forEach((v, i) => { ctx.beginPath(); ctx.arc(x(i), y(v), 3, 0, Math.PI * 2); ctx.fill(); });
  ctx.fillStyle = "#8b949e"; ctx.textAlign = "left"; ctx.font = "11px sans-serif";
  ctx.fillText(full(pts[0]), x(0) + 9, Math.max(12, y(pts[0]) - 10));
  const li = pts.length - 1;
  ctx.fillStyle = "#e6edf3"; ctx.textAlign = "right"; ctx.font = "bold 12px sans-serif";
  ctx.fillText(full(pts[li]), w - pad, Math.max(14, y(pts[li]) - 10));
  ctx.fillStyle = "#8b949e"; ctx.textAlign = "center"; ctx.font = "10px sans-serif";
  const stamp = t => {
    const d = new Date(t);
    return isNaN(d) ? "" : d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })
      + " " + d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  };
  const step = Math.max(1, Math.ceil(app.snapshots.length / 4));
  const shown = app.snapshots.map((s, i) => i)
    .filter(i => i % step === 0 || i === app.snapshots.length - 1);
  shown.forEach(i => {
    const label = stamp(app.snapshots[i].at);
    const prev = shown.indexOf(i) - 1;
    if (prev >= 0 && x(i) - x(shown[prev]) < 90) return;
    const isLast = i === app.snapshots.length - 1;
    ctx.textAlign = isLast ? "right" : "center";
    ctx.fillText(label, isLast ? x(i) + 6 : x(i), h - 6);
  });
  ctx.textAlign = "center";
}

/* ---------------- PWA ---------------- */
let deferredInstall = null;
function setupPWA() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register(`${ROOT}sw.js`, { scope: ROOT }).catch(() => {});
  }
  const btn = $("#btn-install");
  if (!btn) return;
  const isStandalone = window.matchMedia("(display-mode: standalone)").matches
    || window.navigator.standalone === true;
  if (isStandalone) return;
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault(); deferredInstall = e; btn.hidden = false;
  });
  btn.addEventListener("click", async () => {
    if (deferredInstall) {
      deferredInstall.prompt();
      const { outcome } = await deferredInstall.userChoice;
      deferredInstall = null; btn.hidden = true;
      if (outcome === "accepted") location.reload();
    } else {
      alert("No iPhone/iPad: toque em Compartilhar → Adicionar à Tela de Início.\n"
          + "No Android/Chrome: menu (⋮) → Instalar app / Adicionar à tela inicial.");
    }
  });
  window.addEventListener("appinstalled", () => { btn.hidden = true; });
}

/* ---------------- boot ---------------- */
window.LANG_COLORS = window.LANG_COLORS || {};
document.addEventListener("DOMContentLoaded", () => {
  setupHome(); setupDetail(); setupPWA();
  const g = $("#gen-at");
  if (g) {
    fetch(`${ROOT}data/stats.json`).then(r => r.json()).then(s => {
      if (s.generated_at) g.textContent = "atualizado em " + new Date(s.generated_at).toLocaleString("pt-BR");
    }).catch(() => {});
  }
});
