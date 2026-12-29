/* GitHub App Hub – front-end behaviour */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

function fmt(n) { return Number(n || 0).toLocaleString("pt-BR"); }

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* ---------------- home page ---------------- */
const WEB_TOPICS = new Set(["webapp", "web-app", "pwa", "self-hosted", "selfhosted", "dashboard", "web", "website", "frontend", "nextjs", "react", "vue", "svelte"]);

function isWebApp(a) {
  const hp = (a.homepage || "").trim().toLowerCase();
  if (hp.startsWith("http") && !(hp.includes("github.com/") && !hp.includes("github.io"))) return true;
  return (a.topics || []).some((t) => WEB_TOPICS.has(String(t).toLowerCase()));
}

function installModeBadge(a) {
  if (a.apk_url) {
    const size = a.apk_size ? `${(a.apk_size / 1048576).toFixed(1).replace(".", ",")} MB` : "";
    const bits = [a.apk_version, size].filter(Boolean).join(" · ");
    const tip = `Possui instalador Android (APK) — abra a página para baixar${bits ? ` (${bits})` : ""}`;
    return `<span class="tag apk-tag" title="${esc(tip)}"><svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" fill="#3DDC84" aria-hidden="true"><path d="M17.6 9.48l1.84-3.18a.48.48 0 0 0-.17-.65.48.48 0 0 0-.65.17l-1.87 3.23A11.43 11.43 0 0 0 12 8c-1.74 0-3.36.4-4.75 1.05L5.38 5.82a.48.48 0 0 0-.65-.17.48.48 0 0 0-.17.65L6.4 9.48A10.78 10.78 0 0 0 1 18h22a10.78 10.78 0 0 0-5.4-8.52zM7 15.25a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5zm10 0a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5z"/></svg> APK</span>`;
  }
  if (isWebApp(a)) {
    return `<span class="tag web-tag" title="Acesso pelo navegador (Web / PWA) — não precisa de APK">🌐 Web (Navegador)</span>`;
  }
  return `<span class="tag cli-tag" title="Instalação e uso via linha de comando (terminal / Termux)">&gt;_ Linha de comando</span>`;
}

function cardHTML(a) {
  const lang = a.language
    ? `<span class="tag lang" style="--c:${(window.LANG_COLORS || {})[a.language] || "#888"}">${esc(a.language)}</span>` : "";
  const license = a.license ? `<span class="muted">${esc(a.license)}</span>` : "";
  const topics = (a.topics || []).slice(0, 3).map(t => `<span class="tag">#${esc(t)}</span>`).join("");
  const rawDesc = a.description || "";
  const desc = esc(rawDesc.slice(0, 160)) + (rawDesc.length > 160 ? "…" : "");
  const href = `/app/${esc(a.full_name)}`;
  return `<article class="card">
    <a class="card-top" href="${href}" title="Abrir página de ${esc(a.name)} (detalhes, último release e APK)">
      ${a.owner_avatar ? `<img src="${esc(a.owner_avatar)}" alt="" width="38" height="38" loading="lazy">` : ""}
      <div><h3>${esc(a.name)}</h3><div class="muted">${esc(a.owner)}/${esc(a.name)}</div></div>
    </a>
    <p class="desc">${desc}</p>
    <div class="tags">${installModeBadge(a)}${lang}${topics}</div>
    <div class="card-foot">
      <span title="estrelas">★ ${fmt(a.stars)}</span>
      <span title="forks">⑂ ${fmt(a.forks)}</span>
      ${license}
      <span class="spacer"></span>
      <a class="btn tiny" href="${href}">Ver detalhes</a>
      <a class="btn tiny" href="${esc(a.html_url || "#")}" target="_blank" rel="noopener">Ver no GitHub ↗</a>
    </div></article>`;
}

function setupHome() {
  const grid = $("#grid");
  if (!grid) return;
  let sort = "stars", q = $("#q")?.value || "", timer = null, onlyApk = false;

  async function load() {
    const r = await fetch(`/api/apps?sort=${sort}&q=${encodeURIComponent(q)}&limit=60${onlyApk ? "&apk=1" : ""}`);
    const d = await r.json();
    grid.innerHTML = d.items.length
      ? d.items.map(cardHTML).join("")
      : `<p class="empty">Nenhuma aplicação encontrada.</p>`;
  }

  $("#q")?.addEventListener("input", e => { q = e.target.value; clearTimeout(timer); timer = setTimeout(load, 250); });
  $("#only-apk")?.addEventListener("change", e => { onlyApk = e.target.checked; load(); });
  $$("#sort-seg button").forEach(b => b.addEventListener("click", () => {
    $$("#sort-seg button").forEach(x => x.classList.remove("active"));
    b.classList.add("active"); sort = b.dataset.sort; load();
  }));

  /* watch sources */
  $("#form-watch")?.addEventListener("submit", async e => {
    e.preventDefault();
    const kind = $("#watch-kind").value, value = $("#watch-value").value.trim();
    if (!value) return;
    await fetch("/api/watch", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, value }) });
    location.reload();
  });
  $$("#watch-list .chip").forEach(chip => {
    chip.querySelector(".x")?.addEventListener("click", async () => {
      await fetch(`/api/watch/${chip.dataset.id}`, { method: "DELETE" });
      chip.remove();
    });
  });
  $("#btn-interval")?.addEventListener("click", async () => {
    const minutes = parseInt($("#interval-input").value, 10);
    const r = await fetch("/api/interval", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ minutes }) });
    const d = await r.json();
    if (d.ok) { $("#interval-label").textContent = d.minutes; $("#st-interval").textContent = d.minutes; }
  });

  /* sync + status */
  $("#btn-sync")?.addEventListener("click", async () => {
    const btn = $("#btn-sync"); btn.disabled = true; btn.textContent = "Sincronizando…";
    const ind = $("#sync-indicator"); ind.className = "pill busy"; ind.textContent = "● sincronizando";
    try {
      const r = await fetch("/api/sync", { method: "POST" });
      const d = await r.json();
      if (d.ok) location.reload();
      else { ind.className = "pill err"; ind.textContent = "● " + (d.message || "ocupado"); }
    } catch (e) {
      ind.className = "pill err"; ind.textContent = "● erro";
    } finally { btn.disabled = false; btn.textContent = "Sincronizar agora"; }
  });

  async function pollStatus() {
    try {
      const d = await (await fetch("/api/status")).json();
      const ind = $("#sync-indicator");
      if (d.running) { ind.className = "pill busy"; ind.textContent = "● coletando"; }
      else if (d.error) { ind.className = "pill err"; ind.textContent = "● " + d.error; }
      else { ind.className = "pill"; ind.textContent = "● pronto"; }
      $("#st-apps").textContent = fmt(d.stats.apps);
      $("#st-stars").textContent = fmt(d.stats.stars);
      $("#st-new").textContent = fmt(d.stats.new_7d);
    } catch (e) { /* ignore */ }
  }
  setInterval(pollStatus, 15000);
  pollStatus();
}

/* ---------------- detail page ---------------- */
function setupDetail() {
  const app = window.__APP__;
  if (!app) return;

  $("#btn-refresh")?.addEventListener("click", async () => {
    const btn = $("#btn-refresh"); btn.disabled = true; btn.textContent = "Atualizando…";
    await fetch(`/api/apps/${app.full_name}/refresh`, { method: "POST" });
    location.reload();
  });
  $("#btn-remove")?.addEventListener("click", async () => {
    if (!confirm(`Remover ${app.full_name} do hub?`)) return;
    await fetch(`/api/apps/${app.full_name}`, { method: "DELETE" });
    location.href = "/";
  });

  /* tiny sparkline for stars */
  const cv = $("#stars-chart");
  if (cv && app.snapshots && app.snapshots.length > 0) {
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
    const label = v => v >= 1000000 ? (v / 1000000).toFixed(1) + "M"
                     : v >= 1000 ? (v / 1000).toFixed(1) + "k" : String(v);
    const full = v => Number(v).toLocaleString("pt-BR");

    // grid + axis labels
    ctx.strokeStyle = "#30363d"; ctx.lineWidth = 1;
    ctx.fillStyle = "#8b949e"; ctx.font = "11px sans-serif"; ctx.textAlign = "right";
    [min, max].forEach(v => {
      const yy = y(v);
      ctx.beginPath(); ctx.moveTo(pad, yy); ctx.lineTo(w - pad, yy); ctx.stroke();
      ctx.fillText(full(v), pad - 6, yy + 4);
    });

    // area + line
    ctx.beginPath();
    pts.forEach((v, i) => i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v)));
    ctx.lineTo(x(pts.length - 1), flat ? y(pts[0]) : h - pad);
    ctx.lineTo(x(0), flat ? y(pts[0]) : h - pad);
    ctx.closePath();
    ctx.fillStyle = "rgba(47,129,247,.15)"; ctx.fill();
    ctx.beginPath();
    pts.forEach((v, i) => i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v)));
    ctx.strokeStyle = "#2f81f7"; ctx.lineWidth = 2; ctx.stroke();

    // points + date labels
    ctx.fillStyle = "#2f81f7";
    pts.forEach((v, i) => {
      ctx.beginPath(); ctx.arc(x(i), y(v), 3, 0, Math.PI * 2); ctx.fill();
    });
    // first point label on the left
    ctx.fillStyle = "#8b949e"; ctx.textAlign = "left"; ctx.font = "11px sans-serif";
    ctx.fillText(full(pts[0]), x(0) + 9, Math.max(12, y(pts[0]) - 10));
    // highlight the latest reading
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
      if (prev >= 0 && x(i) - x(shown[prev]) < 90) return;  // avoid overlap
      const isLast = i === app.snapshots.length - 1;
      ctx.textAlign = isLast ? "right" : "center";
      ctx.fillText(label, isLast ? x(i) + 6 : x(i), h - 6);
    });
    ctx.textAlign = "center";
  }
}

function setupCopyAndShare(app) {
  const copyText = async (text) => {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (e) { /* fallback */ }
    const ta = Object.assign(document.createElement("textarea"), { value: text });
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;inset-block-start:0;opacity:0";
    document.body.append(ta);
    ta.select();
    try { return document.execCommand("copy"); } finally { ta.remove(); }
  };

  const runCopy = async (btn, target) => {
    const txt = (target.innerText || target.textContent || "").trim();
    if (!txt) return;
    const ok = await copyText(txt);
    const tip = btn.nextElementSibling;
    btn.setAttribute(ok ? "data-copied" : "data-failed", "");
    if (tip) tip.textContent = ok ? "Copiado!" : "Falha ao copiar";
    setTimeout(() => {
      btn.removeAttribute("data-copied");
      btn.removeAttribute("data-failed");
      if (tip) tip.textContent = "";
    }, 2200);
  };

  if ("CommandEvent" in window) {
    document.addEventListener("command", (e) => {
      if (e.command && e.command.startsWith("--copy") && e.source && e.target) runCopy(e.source, e.target);
    }, true);
  } else {
    document.addEventListener("click", (e) => {
      const btn = e.target.closest('button[command^="--copy"]');
      if (!btn) return;
      const target = document.getElementById(btn.getAttribute("commandfor") || "");
      if (target) runCopy(btn, target);
    });
  }

  const shareBtn = $("#btn-share");
  if (shareBtn && app) {
    shareBtn.addEventListener("click", async () => {
      const title = `${app.name || app.full_name} · GitHub App Hub`;
      const text = app.description || `Confira ${app.full_name}`;
      const url = location.href;
      if (navigator.share) {
        try { await navigator.share({ title, text, url }); return; } catch (e) { if (e && e.name === "AbortError") return; }
      }
      const ok = await copyText(url);
      const prev = shareBtn.textContent;
      shareBtn.textContent = ok ? "Link copiado!" : "Falha ao copiar";
      setTimeout(() => { shareBtn.textContent = prev; }, 2000);
    });
  }

  const FAV_KEY = "gh_hub_favs_v1";
  const loadFavs = () => {
    try { return new Set(JSON.parse(localStorage.getItem(FAV_KEY) || "[]")); } catch (e) { return new Set(); }
  };
  const syncFav = () => {
    const favs = loadFavs();
    $$(".fav-btn[data-fav]").forEach((b) => {
      const on = favs.has(b.dataset.fav);
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
      if (b.id === "detail-fav-btn") b.textContent = on ? "★ Favoritado" : "☆ Favoritar";
    });
  };
  syncFav();
  document.addEventListener("click", (e) => {
    const fb = e.target.closest(".fav-btn[data-fav]");
    if (!fb) return;
    const favs = loadFavs();
    if (favs.has(fb.dataset.fav)) favs.delete(fb.dataset.fav);
    else favs.add(fb.dataset.fav);
    try { localStorage.setItem(FAV_KEY, JSON.stringify([...favs])); } catch (err) { /* ignore */ }
    syncFav();
  });
}

window.LANG_COLORS = window.LANG_COLORS || {};
document.addEventListener("DOMContentLoaded", () => {
  setupHome(); setupDetail(); setupPWA(); setupCopyAndShare(window.__APP__);
});

/* ---------------- PWA: service worker + instalar app ---------------- */
let deferredInstall = null;

function setupPWA() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
  }
  const btn = $("#btn-install");
  if (!btn) return;

  const isStandalone = window.matchMedia("(display-mode: standalone)").matches
    || window.navigator.standalone === true;
  if (isStandalone) return; // já rodando como app instalado

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredInstall = e;
    btn.hidden = false;
  });

  btn.addEventListener("click", async () => {
    if (deferredInstall) {
      deferredInstall.prompt();
      const { outcome } = await deferredInstall.userChoice;
      deferredInstall = null;
      btn.hidden = true;
      if (outcome === "accepted") location.reload();
    } else {
      // iOS/Safari não dispara beforeinstallprompt: mostra instrução
      alert("No iPhone/iPad: toque em Compartilhar → Adicionar à Tela de Início.\n"
          + "No Android/Chrome: menu (⋮) → Instalar app / Adicionar à tela inicial.");
    }
  });

  window.addEventListener("appinstalled", () => { btn.hidden = true; });
}
