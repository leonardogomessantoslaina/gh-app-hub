/* GitHub App Hub – static site behaviour (GitHub Pages / any static host) */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const ROOT = window.__ROOT__ || "./";
const FAV_KEY = "gh_hub_favs_v1";

function fmt(n) { return Number(n || 0).toLocaleString("pt-BR"); }
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmtSize(bytes) {
  let n = Number(bytes);
  if (!n || n <= 0) return "";
  for (const unit of ["B", "KB", "MB", "GB"]) {
    if (n < 1024 || unit === "GB") {
      const txt = (unit === "B" || unit === "KB") ? Math.round(n).toString() : n.toFixed(1).replace(".", ",");
      return `${txt} ${unit}`;
    }
    n /= 1024;
  }
  return "";
}
function fmtDateBR(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? "" : d.toLocaleDateString("pt-BR");
}

/* ---------------- favorites (localStorage) ---------------- */
function loadFavs() {
  try {
    const raw = JSON.parse(localStorage.getItem(FAV_KEY) || "[]");
    return new Set(Array.isArray(raw) ? raw.filter((x) => typeof x === "string") : []);
  } catch (e) {
    return new Set();
  }
}
function saveFavs(set) {
  try { localStorage.setItem(FAV_KEY, JSON.stringify([...set])); } catch (e) { /* ignore */ }
  try {
    window.dispatchEvent(new CustomEvent("hub:favs-changed", { detail: { favorites: [...set] } }));
  } catch (e) { /* ignore */ }
}
function toggleFav(fn) {
  if (!fn) return false;
  const set = loadFavs();
  const nowFav = !set.has(fn);
  if (nowFav) set.add(fn);
  else set.delete(fn);
  saveFavs(set);
  syncFavButtons(set);
  return nowFav;
}
function syncFavButtons(favs = loadFavs()) {
  $$(".fav-btn[data-fav]").forEach((btn) => {
    const on = favs.has(btn.dataset.fav);
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    if (btn.id === "detail-fav-btn") {
      btn.textContent = on ? "★ Salvo" : "☆ Salvar";
    } else {
      btn.textContent = on ? "★" : "☆";
      btn.title = on ? "Remover da biblioteca" : "Salvar na biblioteca";
    }
  });
  const fc = $("#fav-count");
  if (fc) fc.textContent = fmt(favs.size);
  for (const id of ["#nav-fav-badge", "#bnav-fav-badge"]) {
    const badge = $(id);
    if (!badge) continue;
    badge.hidden = favs.size === 0;
    badge.textContent = favs.size > 0 ? (favs.size > 99 ? "99+" : String(favs.size)) : "";
  }
  if (window.AndroidHub && typeof window.AndroidHub.syncFavorites === "function") {
    try { window.AndroidHub.syncFavorites(JSON.stringify([...favs])); } catch (e) { /* ignore */ }
  }
}
window.__HUB_FAVS__ = { load: loadFavs, toggle: toggleFav, sync: syncFavButtons };
window.addEventListener("hub:favs-synced", () => {
  if ($("#grid") && (state.mode === "fav" || state.tab === "library")) {
    render();
  }
});

/* ---------------- copy button (Invoker Commands + fallback) ---------------- */
function legacyCopy(text) {
  const previousFocus = document.activeElement;
  const field = Object.assign(document.createElement("textarea"), { value: text });
  field.setAttribute("readonly", "");
  field.style.cssText = "position:fixed;inset-block-start:0;opacity:0";
  document.body.append(field);
  field.select();
  try {
    return document.execCommand("copy");
  } finally {
    field.remove();
    if (previousFocus && typeof previousFocus.focus === "function") {
      previousFocus.focus({ preventScroll: true });
    }
  }
}

async function writeClipboard(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch (e) { /* fall through to legacyCopy */ }
  return legacyCopy(text);
}

const copyTimers = new WeakMap();
let lastCopyMessage = "";

function reportCopy(button, ok) {
  const tip = button.nextElementSibling;
  clearTimeout(copyTimers.get(button));
  button.removeAttribute("data-copied");
  button.removeAttribute("data-failed");
  let message = ok ? "Copiado!" : "Falha ao copiar";
  if (message === lastCopyMessage) message += "\u00A0";
  lastCopyMessage = message;
  if (tip) tip.textContent = "";
  void button.offsetWidth;
  button.setAttribute(ok ? "data-copied" : "data-failed", "");
  if (tip) requestAnimationFrame(() => { tip.textContent = message; });
  copyTimers.set(button, setTimeout(() => {
    button.removeAttribute("data-copied");
    button.removeAttribute("data-failed");
    if (tip) tip.textContent = "";
  }, 2200));
}

async function handleCopy(button, target) {
  const text = target.matches("input, textarea") ? target.value : (target.innerText || target.textContent || "").trim();
  if (!text) return;
  const ok = await writeClipboard(text);
  reportCopy(button, ok);
}

function setupCopyButtons() {
  if ("CommandEvent" in window) {
    document.addEventListener("command", (event) => {
      if (event.command && event.command.startsWith("--copy") && event.source && event.target) {
        handleCopy(event.source, event.target);
      }
    }, true);
  } else {
    document.addEventListener("click", (event) => {
      if (event.defaultPrevented) return;
      const button = event.target.closest('button[command^="--copy"]');
      if (!button) return;
      const target = document.getElementById(button.getAttribute("commandfor") || "");
      if (target) handleCopy(button, target);
    });
  }
}

/* ---------------- safe Markdown -> DOM (zero innerHTML) ---------------- */
function appendInlineMarkdown(parent, text) {
  const tokenRx = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*\n]+\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>()]+))/g;
  let last = 0;
  let m;
  while ((m = tokenRx.exec(text)) !== null) {
    if (m.index > last) parent.append(document.createTextNode(text.slice(last, m.index)));
    const tok = m[0];
    if (tok.startsWith("`") && tok.endsWith("`")) {
      const code = document.createElement("code");
      code.textContent = tok.slice(1, -1);
      parent.append(code);
    } else if (tok.startsWith("**") && tok.endsWith("**")) {
      const strong = document.createElement("strong");
      strong.textContent = tok.slice(2, -2);
      parent.append(strong);
    } else if (tok.startsWith("*") && tok.endsWith("*")) {
      const em = document.createElement("em");
      em.textContent = tok.slice(1, -1);
      parent.append(em);
    } else if (m[2] && m[3]) {
      const a = document.createElement("a");
      a.href = m[3];
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = m[2];
      parent.append(a);
    } else if (m[4]) {
      const cleanUrl = m[4].replace(/[.,;:!?]+$/, "");
      const trail = m[4].slice(cleanUrl.length);
      const a = document.createElement("a");
      a.href = cleanUrl;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = cleanUrl;
      parent.append(a);
      if (trail) parent.append(document.createTextNode(trail));
    }
    last = tokenRx.lastIndex;
  }
  if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
}

function renderSafeMarkdown(container, rawText) {
  if (!container) return;
  const text = String(rawText || "").replace(/\r\n/g, "\n").trim();
  container.replaceChildren();
  container.classList.add("md-body");
  if (!text) return;

  const lines = text.split("\n");
  let i = 0;
  let para = [];

  const flushPara = () => {
    if (!para.length) return;
    const p = document.createElement("p");
    para.forEach((ln, idx) => {
      if (idx > 0) p.append(document.createElement("br"));
      appendInlineMarkdown(p, ln);
    });
    container.append(p);
    para = [];
  };

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (trimmed.startsWith("```")) {
      flushPara();
      const codeLines = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      const pre = document.createElement("pre");
      pre.className = "md-code";
      pre.tabIndex = 0;
      const code = document.createElement("code");
      code.textContent = codeLines.join("\n");
      pre.append(code);
      container.append(pre);
      continue;
    }

    if (!trimmed) {
      flushPara();
      i += 1;
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      flushPara();
      container.append(document.createElement("hr"));
      i += 1;
      continue;
    }

    const head = trimmed.match(/^(#{1,6})\s+(.*)$/);
    if (head) {
      flushPara();
      const h = document.createElement(head[1].length <= 2 ? "h4" : "h5");
      appendInlineMarkdown(h, head[2]);
      container.append(h);
      i += 1;
      continue;
    }

    if (trimmed.startsWith(">")) {
      flushPara();
      const bq = document.createElement("blockquote");
      const qLines = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        qLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i += 1;
      }
      const p = document.createElement("p");
      appendInlineMarkdown(p, qLines.join(" "));
      bq.append(p);
      container.append(bq);
      continue;
    }

    if (/^[-*+]\s+/.test(trimmed)) {
      flushPara();
      const ul = document.createElement("ul");
      while (i < lines.length && /^[-*+]\s+/.test(lines[i].trim())) {
        const li = document.createElement("li");
        appendInlineMarkdown(li, lines[i].trim().replace(/^[-*+]\s+/, ""));
        ul.append(li);
        i += 1;
      }
      container.append(ul);
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      flushPara();
      const ol = document.createElement("ol");
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        const li = document.createElement("li");
        appendInlineMarkdown(li, lines[i].trim().replace(/^\d+\.\s+/, ""));
        ol.append(li);
        i += 1;
      }
      container.append(ol);
      continue;
    }

    para.push(line);
    i += 1;
  }
  flushPara();
}

/* ---------------- home (Komi Store experience) ---------------- */
let ALL = [];
const WEB_TOPICS = new Set(["webapp", "web-app", "pwa", "self-hosted", "selfhosted", "dashboard", "web", "website", "frontend", "nextjs", "react", "vue", "svelte"]);
const PAGE_SIZE = 60;
const CAT_RULES = {
  games: {
    topics: [
      "game", "games", "gaming", "open-source-game", "opensource-game", "indie-game",
      "android-game", "game-engine", "gamedev", "game-dev", "game-development",
      "retro-gaming", "retrogaming", "retroarch", "game-emulator", "console-emulator",
      "minecraft", "roblox", "steam", "game-launcher", "mod-manager", "modding",
      "godot", "bevy", "pygame", "phaser", "rpg", "roguelike", "fps", "chess",
      "arcade", "platformer", "puzzle-game", "sandbox-game", "voxel", "voxels",
      "terraria", "factorio", "palworld", "gta", "unity3d", "unreal-engine",
      "nintendo", "playstation", "xbox", "nintendo-switch", "gameboy", "snes", "nes",
      "ps2", "ps3", "psp", "gba", "nds", "rom-manager", "esports",
    ],
    excludeTopics: ["terminal", "terminal-emulator", "aws", "cloud", "docker", "devops", "kubernetes"],
    langs: [],
    rx: /\b(video ?game|open[- ]source game|indie game|game engine|game ?dev|gaming|retro ?gaming|rom manager|multi-emulator|console emulator|game emulator|minecraft|roblox|steam|game launcher|mod manager|roguelike|rpg game|platformer|arcade game|chess engine|voxel|terraria|factorio|palworld|genshin|godot|bevy|retroarch|pcsx2|rpcs3|dolphin|ppsspp|duckstation|ryujinx|yuzu|gameboy|nintendo|playstation|xbox|atari|sega|switch games)\b/i,
  },
  android: {
    topics: ["android", "android-app", "f-droid", "fdroid", "foss-android", "apk", "flutter", "react-native", "jetpack-compose", "kotlin-android"],
    langs: ["Kotlin", "Dart"],
    rx: /\b(android|apk|f-droid|fdroid)\b/i,
  },
  desktop: {
    topics: ["desktop", "desktop-app", "windows", "windows-app", "linux", "linux-app", "linux-desktop", "macos", "macos-app", "tauri", "electron", "electron-app", "qt", "gtk", "wpf", "winui"],
    langs: ["Swift", "C#"],
    rx: /\b(desktop|windows|macos|linux app|appimage|tauri|electron)\b/i,
  },
  ai: {
    topics: ["ai", "ai-agent", "llm", "llms", "chatbot", "gpt", "mcp", "rag", "ollama", "machine-learning", "deep-learning", "agent", "openai", "claude", "gemini"],
    langs: [],
    rx: /\b(llm|ai agent|chatbot|machine learning|neural|gpt|copilot|ollama|rag|mcp)\b/i,
  },
  tools: {
    topics: ["cli", "cli-app", "terminal", "automation", "utility", "utilities", "tools", "productivity", "notes", "markdown", "file-manager", "launcher"],
    langs: [],
    rx: /\b(cli|terminal|automation|utility|tool|productivity|note-taking|notes|launcher|manager)\b/i,
  },
  media: {
    topics: ["music", "video", "audio", "media", "player", "youtube", "spotify", "manga", "reader", "rss", "podcast", "gallery", "photo", "streaming", "anime", "ebook", "epub"],
    langs: [],
    rx: /\b(music|video|audio|player|youtube|spotify|manga|comic|reader|rss|podcast|stream|anime|photo|gallery)\b/i,
  },
  privacy: {
    topics: ["privacy", "security", "vpn", "password", "password-manager", "encryption", "foss", "adblock", "firewall", "proxy", "2fa", "authenticator", "tor"],
    langs: [],
    rx: /\b(privacy|security|vpn|password|encrypt|adblock|firewall|authenticator|2fa|vault|foss)\b/i,
  },
  web: {
    topics: ["self-hosted", "selfhosted", "webapp", "web-app", "pwa", "dashboard", "docker", "homelab", "cms", "wiki"],
    langs: [],
    rx: /\b(self-hosted|selfhosted|web app|webapp|pwa|dashboard|homelab)\b/i,
  },
  dev: {
    topics: ["developer-tools", "devtools", "git", "editor", "ide", "sdk", "compiler", "database", "api", "debugging", "testing", "devops"],
    langs: [],
    rx: /\b(developer|devtools|ide|code editor|git |compiler|sdk|api client|devops|database)\b/i,
  },
};

let state = {
  tab: "explore", cat: "", sort: "stars", q: "", lang: "",
  onlyApk: false, mode: "", minStars: 0, license: "", updatedDays: 0, onlyRelease: false,
  limit: PAGE_SIZE,
};

const NOISE_EXT_RX = /\.(sha256|sha512|sha1|md5|sig|asc|minisig|blockmap|yml|yaml|txt|json|zsync|pdb|map|sbom|spdx|checksum|checksums|sum|sums)$/i;

function isNoiseAsset(name) {
  const n = String(name || "").trim().toLowerCase();
  if (!n || NOISE_EXT_RX.test(n)) return true;
  return /(sha256sum|checksums|dsym|debuginfo|source-code)/.test(n);
}

function desktopArchRank(name, preferAppleSilicon = false) {
  const n = String(name || "").toLowerCase();
  if (/(universal|fat|all-arch|all_arch)/.test(n)) return 0;
  if (preferAppleSilicon) {
    if (/(arm64|aarch64|apple-silicon|apple_silicon)/.test(n)) return 1;
    if (/(x86_64|x86-64|amd64|x64|intel)/.test(n)) return 3;
    return 2;
  }
  if (/(x86_64|x86-64|amd64|x64|win64)/.test(n)) return 0;
  if (/(arm64|aarch64)/.test(n)) return 2;
  if (/(x86|ia32|i386|i686|armv7|armhf|32bit)/.test(n)) return 3;
  return 1;
}

function rankWindowsAsset(name) {
  const n = String(name || "").toLowerCase();
  if (isNoiseAsset(n) || /(macos|darwin|osx|linux|android|\.apk|\.dmg|\.appimage|\.deb|\.rpm)/.test(n)) return null;
  let fmtRank = null, fmt = "";
  if (n.endsWith(".msi")) { fmtRank = 0; fmt = "MSI"; }
  else if (n.endsWith(".exe")) { fmtRank = /(setup|installer|install)/.test(n) ? 0 : 1; fmt = "EXE"; }
  else if (/\.(msix|appx|msixbundle)$/.test(n)) { fmtRank = 1; fmt = "MSIX"; }
  else if (/\.(zip|7z)$/.test(n) && /(windows|win64|win32|-win|_win|\.win|msvc)/.test(n)) { fmtRank = 2; fmt = "ZIP"; }
  if (fmtRank === null) return null;
  const pen = (n.includes("debug") ? 10 : 0) + (n.includes("unsigned") ? 5 : 0);
  return [fmtRank, desktopArchRank(n) + pen, fmt];
}

function rankLinuxAsset(name) {
  const n = String(name || "").toLowerCase();
  if (isNoiseAsset(n) || /(windows|win64|win32|macos|darwin|osx|android|\.apk|\.exe|\.msi|\.dmg)/.test(n)) return null;
  let fmtRank = null, fmt = "";
  if (n.endsWith(".appimage")) { fmtRank = 0; fmt = "AppImage"; }
  else if (n.endsWith(".deb")) { fmtRank = 1; fmt = "DEB"; }
  else if (n.endsWith(".rpm")) { fmtRank = 2; fmt = "RPM"; }
  else if (n.endsWith(".flatpak")) { fmtRank = 3; fmt = "Flatpak"; }
  else if (n.endsWith(".snap")) { fmtRank = 4; fmt = "Snap"; }
  else if (/\.(tar\.gz|tar\.xz|tgz|tar\.bz2|zip)$/.test(n) && /(linux|ubuntu|debian|fedora|archlinux|unknown-linux)/.test(n)) {
    fmtRank = 5; fmt = n.endsWith(".zip") ? "ZIP" : "TAR";
  }
  if (fmtRank === null) return null;
  const pen = (n.includes("debug") ? 10 : 0) + (n.includes("musl") ? 5 : 0);
  return [fmtRank, desktopArchRank(n) + pen, fmt];
}

function rankMacosAsset(name) {
  const n = String(name || "").toLowerCase();
  if (isNoiseAsset(n) || /(windows|win64|win32|linux|android|\.apk|\.exe|\.msi|\.appimage|\.deb|\.rpm)/.test(n)) return null;
  let fmtRank = null, fmt = "";
  if (n.endsWith(".dmg")) { fmtRank = 0; fmt = "DMG"; }
  else if (n.endsWith(".pkg")) { fmtRank = 1; fmt = "PKG"; }
  else if (/\.(zip|tar\.gz|tgz)$/.test(n) && /(macos|darwin|osx|apple-darwin|-mac|_mac|\.mac)/.test(n)) {
    fmtRank = 2; fmt = n.endsWith(".zip") ? "ZIP" : "TAR";
  }
  if (fmtRank === null) return null;
  const pen = (n.includes("debug") ? 10 : 0) + (n.includes("unsigned") ? 5 : 0);
  return [fmtRank, desktopArchRank(n, true) + pen, fmt];
}

function pickPlatformAssets(assets) {
  const result = {};
  const rankers = [
    ["windows", rankWindowsAsset],
    ["linux", rankLinuxAsset],
    ["macos", rankMacosAsset],
  ];
  for (const [key, fn] of rankers) {
    const cands = [];
    for (const a of (assets || [])) {
      if (!a || !a.name) continue;
      const url = a.url || a.browser_download_url || "";
      if (!url) continue;
      const r = fn(a.name);
      if (r) cands.push({ f: r[0], ar: r[1], sz: -(a.size || 0), lo: a.name.toLowerCase(), item: { name: a.name, size: a.size || 0, url, fmt: r[2] } });
    }
    if (cands.length) {
      cands.sort((x, y) => (x.f - y.f) || (x.ar - y.ar) || (x.sz - y.sz) || x.lo.localeCompare(y.lo));
      result[key] = cands[0].item;
    }
  }
  return result;
}

function getAppPlatforms(a) {
  if (!a) return {};
  if (a.__platforms) return a.__platforms;
  let p = {};
  if (a.pl && typeof a.pl === "object") {
    for (const k of ["windows", "linux", "macos"]) {
      if (a.pl[k]) p[k] = { fmt: a.pl[k].fmt || "", size: a.pl[k].size || 0 };
    }
  } else {
    p = pickPlatformAssets(a.release_assets || []);
  }
  if (a.apk_url) p.android = { name: a.apk_name || "app.apk", size: a.apk_size || 0, url: a.apk_url, fmt: "APK" };
  a.__platforms = p;
  return p;
}

function avatarSrc(url) {
  if (!url) return "";
  if (url.includes("avatars.githubusercontent.com") && !url.includes("s=")) {
    return url + (url.includes("?") ? "&s=96" : "?s=96");
  }
  return url;
}

function detectUserOS() {
  if (window.AndroidHub) return "android";
  const ua = (navigator.userAgent || "").toLowerCase();
  const plat = ((navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || "").toLowerCase();
  if (ua.includes("android")) return "android";
  if (plat.includes("win") || ua.includes("windows")) return "windows";
  if (plat.includes("mac") || ua.includes("macintosh") || ua.includes("mac os")) return "macos";
  if (plat.includes("linux") || ua.includes("linux")) return "linux";
  return "";
}

function isWebApp(a) {
  const hp = (a.homepage || "").trim().toLowerCase();
  if (hp.startsWith("http") && !(hp.includes("github.com/") && !hp.includes("github.io"))) return true;
  return (a.topics || []).some((t) => WEB_TOPICS.has(String(t).toLowerCase()));
}

function matchesCategory(a, cat) {
  if (!cat) return true;
  const rule = CAT_RULES[cat];
  if (!rule) return true;
  const plats = getAppPlatforms(a);
  if (cat === "android" && a.apk_url) return true;
  if (cat === "desktop" && (plats.windows || plats.linux || plats.macos)) return true;
  if (cat === "web" && !a.apk_url && isWebApp(a)) return true;
  const topics = (a.topics || []).map((t) => String(t).toLowerCase());
  if (rule.topics.some((k) => topics.includes(k))) return true;
  if (rule.excludeTopics && rule.excludeTopics.some((k) => topics.includes(k))) return false;
  if (rule.langs.length && rule.langs.includes(a.language)) return true;
  const text = `${a.name || ""} ${a.description || ""}`;
  return rule.rx.test(text);
}

const OS_SVGS = {
  android: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" fill="#3DDC84" aria-hidden="true"><path d="M17.6 9.48l1.84-3.18a.48.48 0 0 0-.17-.65.48.48 0 0 0-.65.17l-1.87 3.23A11.43 11.43 0 0 0 12 8c-1.74 0-3.36.4-4.75 1.05L5.38 5.82a.48.48 0 0 0-.65-.17.48.48 0 0 0-.17.65L6.4 9.48A10.78 10.78 0 0 0 1 18h22a10.78 10.78 0 0 0-5.4-8.52zM7 15.25a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5zm10 0a1.25 1.25 0 1 1 0-2.5 1.25 1.25 0 0 1 0 2.5z"/></svg>',
  windows: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="2" width="9.5" height="9.5" fill="#F25022"/><rect x="12.5" y="2" width="9.5" height="9.5" fill="#7FBA00"/><rect x="2" y="12.5" width="9.5" height="9.5" fill="#00A4EF"/><rect x="12.5" y="12.5" width="9.5" height="9.5" fill="#FFB900"/></svg>',
  linux: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path fill="#1e293b" d="M12 2c-2.6 0-4.2 1.8-4.2 4.5 0 1.4.2 2.4-.5 3.6-1 1.7-2.6 3.5-2.6 6 0 2.3 1.7 4 4.1 4.4h6.4c2.4-.4 4.1-2.1 4.1-4.4 0-2.5-1.6-4.3-2.6-6-.7-1.2-.5-2.2-.5-3.6C16.2 3.8 14.6 2 12 2z"/><ellipse cx="12" cy="14.6" rx="4" ry="4.6" fill="#ffffff"/><circle cx="10.4" cy="6.2" r="1.1" fill="#ffffff"/><circle cx="13.6" cy="6.2" r="1.1" fill="#ffffff"/><circle cx="10.5" cy="6.2" r=".5" fill="#0f172a"/><circle cx="13.5" cy="6.2" r=".5" fill="#0f172a"/><path fill="#f59e0b" d="M10.2 8.2c1.1.9 2.5.9 3.6 0-.5-.7-1.1-1-1.8-1s-1.3.3-1.8 1z"/><ellipse cx="8.6" cy="20.2" rx="2.4" ry="1.2" fill="#f59e0b"/><ellipse cx="15.4" cy="20.2" rx="2.4" ry="1.2" fill="#f59e0b"/></svg>',
  macos: '<svg class="os-ico" width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M18.71 19.5c-.83 1.24-1.71 2.45-3.05 2.47-1.34.03-1.77-.79-3.29-.79-1.53 0-2 .77-3.27.82-1.31.05-2.3-1.32-3.14-2.53C4.25 17 2.94 12.45 4.7 9.39c.87-1.52 2.43-2.48 4.12-2.51 1.28-.02 2.5.87 3.29.87.78 0 2.26-1.07 3.81-.91.65.03 2.47.26 3.64 1.98-.09.06-2.17 1.28-2.15 3.81.03 3.02 2.65 4.03 2.68 4.04-.03.07-.42 1.44-1.38 2.83M15.96 6.32c.67-.81 1.12-1.94 1-3.07-.96.04-2.13.64-2.82 1.45-.62.71-1.16 1.86-1.01 2.96 1.07.08 2.16-.54 2.83-1.34z"/></svg>',
};

function installModeBadge(a) {
  const plats = getAppPlatforms(a);
  let parts = "";
  if (a.apk_url) {
    const bits = [a.apk_version, fmtSize(a.apk_size)].filter(Boolean).join(" · ");
    const tip = `Possui instalador Android (APK) — abra a página para baixar${bits ? ` (${bits})` : ""}`;
    parts += `<span class="tag apk-tag" title="${esc(tip)}">${OS_SVGS.android} APK</span>`;
  }
  if (plats.windows) {
    const bits = [plats.windows.fmt, fmtSize(plats.windows.size)].filter(Boolean).join(" · ");
    parts += `<span class="tag win-tag" title="${esc(`Instalador Microsoft${bits ? ` (${bits})` : ""}`)}">${OS_SVGS.windows} Microsoft</span>`;
  }
  if (plats.linux) {
    const bits = [plats.linux.fmt, fmtSize(plats.linux.size)].filter(Boolean).join(" · ");
    parts += `<span class="tag linux-tag" title="${esc(`Instalador Linux${bits ? ` (${bits})` : ""}`)}">${OS_SVGS.linux} Linux</span>`;
  }
  if (plats.macos) {
    const bits = [plats.macos.fmt, fmtSize(plats.macos.size)].filter(Boolean).join(" · ");
    parts += `<span class="tag mac-tag" title="${esc(`Instalador macOS${bits ? ` (${bits})` : ""}`)}">${OS_SVGS.macos} macOS</span>`;
  }
  if (!a.apk_url && isWebApp(a)) {
    parts += `<span class="tag web-tag" title="Acesso pelo navegador (Web / PWA) — funciona em qualquer sistema">🌐 Web (Navegador)</span>`;
  }
  if (!parts) {
    parts = `<span class="tag cli-tag" title="Instalação e uso via linha de comando (terminal / PowerShell / Termux)">&gt;_ Linha de comando</span>`;
  }
  return parts;
}

function cardHTML(a, favs, rank) {
  const lang = a.language
    ? `<span class="tag lang" style="--c:${(window.LANG_COLORS || {})[a.language] || "#888"}">${esc(a.language)}</span>` : "";
  const license = a.license ? `<span class="muted">${esc(a.license)}</span>` : "";
  const topics = (a.topics || []).slice(0, 2).map((t) => `<span class="tag">#${esc(t)}</span>`).join("");
  const trendBadge = (Number(a.sg) || 0) > 0
    ? `<span class="tag trend-tag" title="Ganhou +${fmt(a.sg)} estrelas nos últimos 7 dias">🔥 +${fmt(a.sg)}</span>` : "";
  const rawDesc = a.description || "";
  const desc = esc(rawDesc.slice(0, 160)) + (rawDesc.length > 160 ? "…" : "");
  const detailHref = `${ROOT}app/${esc(a.full_name)}/index.html`;
  const on = favs.has(a.full_name);
  const initial = esc((a.name || a.full_name || "A").slice(0, 1).toUpperCase());
  const avatar = a.owner_avatar
    ? `<img src="${esc(avatarSrc(a.owner_avatar))}" alt="" width="46" height="46" loading="lazy" decoding="async">`
    : `<span class="app-monogram" aria-hidden="true">${initial}</span>`;
  const rankBadge = rank
    ? `<span class="chart-rank${rank <= 3 ? ` r${rank}` : ""}" aria-label="Posição ${rank}">#${rank}</span>` : "";
  return `<article class="card">
    <a class="card-top" href="${detailHref}" title="Abrir página de ${esc(a.name)} (detalhes, último release e downloads)">
      ${rankBadge}${avatar}
      <div><h3>${esc(a.name)}</h3><div class="muted">${esc(a.owner)}</div></div>
    </a>
    <p class="desc">${desc}</p>
    <div class="tags">${installModeBadge(a)}${trendBadge}${lang}${topics}</div>
    <div class="card-foot">
      <span title="estrelas">★ ${fmt(a.stars)}</span>
      <span title="forks">⑂ ${fmt(a.forks)}</span>
      ${license}
      <span class="spacer"></span>
      <button type="button" class="btn tiny fav-btn${on ? " active" : ""}" data-fav="${esc(a.full_name)}" aria-pressed="${on ? "true" : "false"}" title="${on ? "Remover da biblioteca" : "Salvar na biblioteca"}">${on ? "★" : "☆"}</button>
      <a class="btn tiny tonal" href="${detailHref}">Ver detalhes</a>
      <a class="btn tiny" href="${esc(a.html_url || "#")}" target="_blank" rel="noopener">Ver no GitHub ↗</a>
    </div></article>`;
}

function syncStoreHeaderUI() {
  const titles = {
    explore: ["Explorar aplicativos", "Descubra e baixe instaladores para Android, Microsoft, Linux e macOS direto do GitHub."],
    charts: ["Top Charts", "Os projetos mais populares e em destaque no momento, classificados por estrelas."],
    library: ["Minha Biblioteca", "Seus aplicativos salvos para acompanhar releases e instalar quando quiser."],
  };
  let pair = titles[state.tab] || titles.explore;
  if (state.tab === "explore" && state.cat === "games") {
    pair = ["🎮 Jogos", "Jogos open source, emuladores, launchers e ferramentas gamer — filtre abaixo pelo Sistema Operacional."];
  }
  const h1 = $("#store-title");
  if (h1) h1.textContent = pair[0];
  const sub = $("#store-subtitle");
  if (sub) sub.textContent = pair[1];

  $$("[data-tab]").forEach((el) => {
    const active = el.dataset.tab === state.tab;
    el.classList.toggle("active", active);
    if (active) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  });
  $$("#cat-rail .cat-chip").forEach((b) => {
    b.classList.toggle("active", (b.dataset.cat || "") === state.cat);
  });
  $$("#sort-seg button").forEach((b) => {
    b.classList.toggle("active", b.dataset.sort === state.sort);
  });
  const catRail = $("#cat-rail");
  if (catRail) catRail.hidden = state.tab === "library";
  const clr = $("#q-clear");
  if (clr) clr.hidden = !state.q;
}

function parseCompactNum(raw) {
  const s = String(raw || "").trim().toLowerCase().replace(/\./g, "").replace(",", ".");
  const m = s.match(/^(\d+(?:\.\d+)?)(k|m)?\+?$/);
  if (!m) return NaN;
  const n = parseFloat(m[1]);
  if (m[2] === "k") return Math.round(n * 1000);
  if (m[2] === "m") return Math.round(n * 1000000);
  return Math.round(n);
}

function parseSearchQuery(raw) {
  const out = { terms: [], minStars: 0, maxStars: Infinity, minForks: 0, os: "", cat: "", lang: "", lic: "" };
  const tokens = String(raw || "").trim().split(/\s+/).filter(Boolean);
  for (const tok of tokens) {
    const low = tok.toLowerCase();
    // stars:>1000 | estrelas:>=500 | stars:1000+ | stars:<5000
    let m = low.match(/^(?:stars?|estrelas?):(>=?|<=?)?([0-9.,]+[km]?\+?)$/);
    if (m) {
      const val = parseCompactNum(m[2]);
      if (!isNaN(val)) {
        if (m[1] === "<" || m[1] === "<=") out.maxStars = Math.min(out.maxStars, val);
        else out.minStars = Math.max(out.minStars, val);
        continue;
      }
    }
    // >1000 | >=5000 | 1000+ (atalho rápido por estrelas)
    m = low.match(/^(>=?|<=?)([0-9.,]+[km]?)$/);
    if (m) {
      const val = parseCompactNum(m[2]);
      if (!isNaN(val)) {
        if (m[1].startsWith("<")) out.maxStars = Math.min(out.maxStars, val);
        else out.minStars = Math.max(out.minStars, val);
        continue;
      }
    }
    m = low.match(/^([0-9.,]+[km]?)\+$/);
    if (m) {
      const val = parseCompactNum(m[1]);
      if (!isNaN(val)) { out.minStars = Math.max(out.minStars, val); continue; }
    }
    // forks:>100
    m = low.match(/^forks?:(>=?)?([0-9.,]+[km]?\+?)$/);
    if (m) {
      const val = parseCompactNum(m[2]);
      if (!isNaN(val)) { out.minForks = Math.max(out.minForks, val); continue; }
    }
    // os:windows | so:linux | sistema:macos
    m = low.match(/^(?:os|so|sistema):([a-z0-9_-]+)$/);
    if (m) {
      const map = {
        win: "windows", windows: "windows", microsoft: "windows",
        linux: "linux", mac: "macos", macos: "macos", osx: "macos",
        android: "apk", apk: "apk", web: "web", pwa: "web", cli: "termux", terminal: "termux",
      };
      if (map[m[1]]) { out.os = map[m[1]]; continue; }
    }
    // cat:jogos | categoria:games
    m = low.match(/^(?:cat|categoria):([a-z0-9_-]+)$/);
    if (m) {
      const cmap = {
        jogos: "games", jogo: "games", games: "games", game: "games",
        android: "android", desktop: "desktop", ia: "ai", ai: "ai",
        ferramentas: "tools", tools: "tools", midia: "media", media: "media",
        privacidade: "privacy", privacy: "privacy", web: "web", dev: "dev",
      };
      if (cmap[m[1]]) { out.cat = cmap[m[1]]; continue; }
    }
    // lang:rust | linguagem:python
    m = low.match(/^(?:lang|linguagem):(.+)$/);
    if (m) { out.lang = m[1]; continue; }
    // lic:mit | license:apache | licenca:gpl
    m = low.match(/^(?:lic|license|licen[cç]a):(.+)$/);
    if (m) { out.lic = m[1]; continue; }

    out.terms.push(foldText(low));
  }
  return out;
}

function foldText(s) {
  return String(s == null ? "" : s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

function getSearchHay(a) {
  if (a.__searchHay) return a.__searchHay;
  const plats = getAppPlatforms(a);
  const osWords = [];
  if (a.apk_url) osWords.push("android apk");
  if (plats.windows) osWords.push("windows microsoft " + (plats.windows.fmt || ""));
  if (plats.linux) osWords.push("linux " + (plats.linux.fmt || ""));
  if (plats.macos) osWords.push("macos mac apple " + (plats.macos.fmt || ""));
  if (!a.apk_url && isWebApp(a)) osWords.push("web navegador pwa");
  const assetNames = (a.release_assets || []).map((x) => (x && x.name) || "").join(" ");
  a.__searchHay = foldText([
    a.name, a.full_name, a.owner, a.description,
    (a.topics || []).join(" "),
    a.language, a.license,
    a.release_tag, a.release_name, a.apk_version, a.apk_name,
    assetNames, osWords.join(" "),
  ].filter(Boolean).join(" "));
  return a.__searchHay;
}

function syncModeUI() {
  $$("#mode-filter .q-chip").forEach((b) => {
    const active = (b.dataset.mode || "") === state.mode;
    b.classList.toggle("active", active);
  });
  const apkEl = $("#only-apk");
  if (apkEl) apkEl.checked = state.onlyApk;

  const starsEl = $("#min-stars");
  if (starsEl) {
    starsEl.value = String(state.minStars || 0);
    starsEl.classList.toggle("active", state.minStars > 0);
  }
  const licEl = $("#license-filter");
  if (licEl) {
    licEl.value = state.license || "";
    licEl.classList.toggle("active", Boolean(state.license));
  }
  const updEl = $("#updated-filter");
  if (updEl) {
    updEl.value = String(state.updatedDays || 0);
    updEl.classList.toggle("active", state.updatedDays > 0);
  }
  const relEl = $("#only-release");
  if (relEl) relEl.checked = state.onlyRelease;

  const hasFilters = Boolean(
    state.q || state.cat || state.lang || state.mode || state.onlyApk
    || state.minStars > 0 || state.license || state.updatedDays > 0 || state.onlyRelease
  );
  const clrAll = $("#btn-clear-filters");
  if (clrAll) clrAll.hidden = !hasFilters;

  syncStoreHeaderUI();
}

function updateDynamicModeCounts(pool) {
  let apkN = 0, winN = 0, linN = 0, macN = 0, webN = 0, cliN = 0;
  for (const a of pool) {
    const plats = getAppPlatforms(a);
    if (a.apk_url) apkN += 1;
    if (plats.windows) winN += 1;
    if (plats.linux) linN += 1;
    if (plats.macos) macN += 1;
    if (!a.apk_url) {
      if (isWebApp(a)) webN += 1;
      else cliN += 1;
    }
  }
  const pairs = [
    ["#mode-apk-count", apkN],
    ["#mode-win-count", winN],
    ["#mode-linux-count", linN],
    ["#mode-mac-count", macN],
    ["#mode-web-count", webN],
    ["#mode-cli-count", cliN],
  ];
  for (const [id, val] of pairs) {
    const el = $(id);
    if (el) el.textContent = fmt(val);
  }
}

function render() {
  const grid = $("#grid");
  if (!grid) return;
  const favs = loadFavs();
  const parsedQ = parseSearchQuery(state.q);
  const effMinStars = Math.max(state.minStars || 0, parsedQ.minStars || 0);
  const effMaxStars = parsedQ.maxStars;
  const effMode = parsedQ.os || state.mode;
  const effCat = parsedQ.cat || state.cat;
  const inLibrary = state.tab === "library" || effMode === "fav";
  const cutoffIso = state.updatedDays > 0
    ? new Date(Date.now() - state.updatedDays * 86400000).toISOString()
    : "";

  // Base da categoria ativa (para atualizar contadores de SO dinamicamente dentro de Jogos etc.)
  const catPool = (!inLibrary && effCat) ? ALL.filter((a) => matchesCategory(a, effCat)) : ALL;
  updateDynamicModeCounts(catPool);

  const list = catPool.filter((a) => {
    const plats = getAppPlatforms(a);
    if (inLibrary && !favs.has(a.full_name)) return false;
    if (state.onlyApk && !a.apk_url) return false;
    if (effMode === "apk" && !a.apk_url) return false;
    if (effMode === "windows" && !plats.windows) return false;
    if (effMode === "linux" && !plats.linux) return false;
    if (effMode === "macos" && !plats.macos) return false;
    if (effMode === "web" && (a.apk_url || !isWebApp(a))) return false;
    if (effMode === "termux" && (a.apk_url || isWebApp(a))) return false;
    if (state.lang && a.language !== state.lang) return false;
    if (parsedQ.lang && String(a.language || "").toLowerCase() !== parsedQ.lang) return false;
    if (effMinStars > 0 && Number(a.stars || 0) < effMinStars) return false;
    if (effMaxStars < Infinity && Number(a.stars || 0) > effMaxStars) return false;
    if (parsedQ.minForks > 0 && Number(a.forks || 0) < parsedQ.minForks) return false;
    if (state.license && String(a.license || "") !== state.license) return false;
    if (parsedQ.lic && !String(a.license || "").toLowerCase().includes(parsedQ.lic)) return false;
    if (cutoffIso && String(a.last_pushed || a.updated_at || "") < cutoffIso) return false;
    if (state.onlyRelease && !(a.release_tag || a.apk_version)) return false;
    if (!parsedQ.terms.length) return true;
    const hay = getSearchHay(a);
    return parsedQ.terms.every((t) => hay.includes(t));
  });
  const sorters = {
    stars: (x, y) => (y.stars || 0) - (x.stars || 0),
    trending: (x, y) => ((Number(y.sg) || 0) - (Number(x.sg) || 0))
      || (y.last_pushed || "").localeCompare(x.last_pushed || "")
      || ((y.stars || 0) - (x.stars || 0)),
    updated: (x, y) => (y.last_pushed || "").localeCompare(x.last_pushed || ""),
    new: (x, y) => (y.first_seen || "").localeCompare(x.first_seen || ""),
    forks: (x, y) => (y.forks || 0) - (x.forks || 0),
    name: (x, y) => (x.name || "").localeCompare(y.name || ""),
  };
  list.sort(sorters[state.sort] || sorters.stars);
  const shown = list.slice(0, state.limit);
  const isCharts = state.tab === "charts";
  grid.innerHTML = shown.length
    ? shown.map((a, idx) => cardHTML(a, favs, isCharts ? idx + 1 : 0)).join("")
    : `<p class="empty">${inLibrary
      ? "Sua Biblioteca ainda está vazia. Toque em ☆ em qualquer aplicativo para salvá-lo aqui."
      : "Nenhum aplicativo encontrado com essa combinação de filtros. Tente reduzir o mínimo de estrelas ou limpar os filtros."}</p>`;

  const libTools = $("#library-tools");
  if (libTools) libTools.hidden = !inLibrary;

  const rc = $("#result-count");
  if (rc) {
    const modeNames = {
      apk: "Android (APK)",
      windows: "Microsoft",
      linux: "Linux",
      macos: "macOS",
      web: "Web (Navegador)",
      termux: "Linha de comando",
      fav: "Biblioteca",
    };
    const catNames = {
      games: "🎮 Jogos",
      android: "Android",
      desktop: "🖥️ Desktop",
      ai: "🤖 IA & Agentes",
      tools: "🛠️ Ferramentas",
      media: "🎵 Mídia & Leitura",
      privacy: "🔒 Privacidade",
      web: "🌐 Web & Self-hosted",
      dev: "💻 Dev",
    };
    const bits = [];
    if (!inLibrary && effCat) bits.push(catNames[effCat] || effCat);
    if (effMode) bits.push(modeNames[effMode] || effMode);
    else if (state.onlyApk) bits.push("só com APK");
    if (effMinStars > 0) bits.push(`★ ${fmt(effMinStars)}+`);
    if (state.license) bits.push(state.license);
    if (state.updatedDays > 0) bits.push(`últimos ${state.updatedDays}d`);
    if (state.onlyRelease) bits.push("com release");
    if (state.lang) bits.push(state.lang);
    const filtro = bits.length ? ` · ${bits.join(" · ")}` : "";
    const extra = list.length > shown.length ? ` — exibindo ${fmt(shown.length)}` : "";
    rc.textContent = list.length === ALL.length
      ? `${fmt(ALL.length)} aplicativos no catálogo${filtro}${extra}`
      : `${fmt(list.length)} de ${fmt(ALL.length)} aplicativos${filtro}${extra}`;
  }

  const more = $("#btn-more-home");
  if (more) {
    const rem = list.length - shown.length;
    more.hidden = rem <= 0;
    if (rem > 0) more.textContent = `Mostrar mais (${fmt(Math.min(rem, PAGE_SIZE))} de ${fmt(rem)} restantes)`;
  }

  syncFavButtons(favs);
  syncModeUI();
}

function setStoreTab(tab) {
  state.tab = ["explore", "charts", "library"].includes(tab) ? tab : "explore";
  state.limit = PAGE_SIZE;
  if (state.tab === "library") {
    state.mode = "fav";
    state.onlyApk = false;
  } else {
    if (state.mode === "fav") state.mode = "";
    if (state.tab === "charts") state.sort = "stars";
  }
  render();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function mergeImportedFavs(rawList) {
  const favs = loadFavs();
  let added = 0;
  for (const entry of (rawList || [])) {
    const fn = String(entry || "").trim();
    if (/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(fn) && fn.length <= 160) {
      if (!favs.has(fn)) {
        favs.add(fn);
        added += 1;
      }
    }
  }
  saveFavs(favs);
  syncFavButtons(favs);
  return { added, total: favs.size };
}

function setupLibraryTools() {
  const exportBtn = $("#btn-fav-export");
  const importBtn = $("#btn-fav-import");
  const fileInput = $("#fav-import-file");
  const shareBtn = $("#btn-fav-share");

  if (exportBtn) {
    exportBtn.addEventListener("click", () => {
      const favs = [...loadFavs()].sort();
      const payload = {
        app: "GitHub App Hub",
        exported_at: new Date().toISOString(),
        favorites: favs,
      };
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `gh-app-hub-biblioteca-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      showHubToast(`Backup exportado com ${fmt(favs.length)} app(s) salvos.`);
    });
  }

  if (importBtn && fileInput) {
    importBtn.addEventListener("click", () => {
      fileInput.value = "";
      fileInput.click();
    });
    fileInput.addEventListener("change", async () => {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      try {
        const text = await file.text();
        const parsed = JSON.parse(text);
        const list = Array.isArray(parsed) ? parsed
          : (parsed && Array.isArray(parsed.favorites) ? parsed.favorites : null);
        if (!list) throw new Error("invalid");
        const { added, total } = mergeImportedFavs(list);
        render();
        showHubToast(added > 0
          ? `Biblioteca sincronizada: +${fmt(added)} app(s) importados (${fmt(total)} no total).`
          : `Todos os apps do arquivo já estavam na sua Biblioteca (${fmt(total)} no total).`);
      } catch (e) {
        showHubToast("Arquivo inválido. Selecione um backup .json exportado pelo GitHub App Hub.");
      }
    });
  }

  if (shareBtn) {
    shareBtn.addEventListener("click", async () => {
      const favs = [...loadFavs()];
      if (!favs.length) {
        showHubToast("Salve pelo menos um app (☆) antes de compartilhar sua Biblioteca.");
        return;
      }
      const shareUrl = `${location.origin}${location.pathname}?tab=library&import=${encodeURIComponent(favs.slice(0, 80).join(","))}`;
      const title = "Minha Biblioteca · GitHub App Hub";
      const text = `Confira minha lista com ${favs.length} app(s) no GitHub App Hub:`;
      if (window.AndroidHub && typeof window.AndroidHub.share === "function") {
        try { window.AndroidHub.share(title, text, shareUrl); return; } catch (e) { /* fall through */ }
      }
      if (navigator.share) {
        try { await navigator.share({ title, text, url: shareUrl }); return; } catch (e) {
          if (e && e.name === "AbortError") return;
        }
      }
      const ok = await writeClipboard(shareUrl);
      showHubToast(ok
        ? `Link da Biblioteca copiado (${fmt(Math.min(favs.length, 80))} apps)! Abra no outro aparelho para sincronizar.`
        : "Não foi possível copiar o link da Biblioteca.");
    });
  }
}

function refreshHomeMetadata() {
  let apkCount = 0, winCount = 0, linuxCount = 0, macCount = 0, desktopCount = 0, webCount = 0, cliCount = 0;
  const licCounts = {};
  for (const a of ALL) {
    const plats = getAppPlatforms(a);
    if (a.apk_url) apkCount += 1;
    if (plats.windows) winCount += 1;
    if (plats.linux) linuxCount += 1;
    if (plats.macos) macCount += 1;
    if (plats.windows || plats.linux || plats.macos) desktopCount += 1;
    if (!a.apk_url) {
      if (isWebApp(a)) webCount += 1;
      else cliCount += 1;
    }
    if (a.license) licCounts[a.license] = (licCounts[a.license] || 0) + 1;
  }
  for (const id of ["#apk-count", "#mode-apk-count", "#st-apk"]) {
    const el = $(id);
    if (el) el.textContent = fmt(apkCount);
  }
  const countsMap = [
    ["#mode-win-count", winCount],
    ["#mode-linux-count", linuxCount],
    ["#mode-mac-count", macCount],
    ["#st-desktop", desktopCount],
    ["#mode-web-count", webCount],
    ["#mode-cli-count", cliCount],
  ];
  for (const [id, val] of countsMap) {
    const el = $(id);
    if (el) el.textContent = fmt(val);
  }

  const licEl = $("#license-filter");
  if (licEl) {
    const curVal = state.license || licEl.value || "";
    const firstOpt = licEl.querySelector("option");
    licEl.replaceChildren();
    if (firstOpt) licEl.append(firstOpt);
    const topLics = Object.entries(licCounts).sort((a, b) => b[1] - a[1]).slice(0, 18);
    for (const [lic, cnt] of topLics) {
      const opt = document.createElement("option");
      opt.value = lic;
      opt.textContent = `⚖️ ${lic} (${fmt(cnt)})`;
      licEl.append(opt);
    }
    licEl.value = curVal;
  }

  $$("#cat-rail .cat-chip[data-cat]").forEach((chip) => {
    const cat = chip.dataset.cat || "";
    if (!cat) return;
    const count = ALL.filter((a) => matchesCategory(a, cat)).length;
    let span = chip.querySelector("span.n");
    if (!span) {
      span = document.createElement("span");
      span.className = "n";
      chip.append(" ", span);
    }
    span.textContent = fmt(count);
  });
}

async function setupHome() {
  const grid = $("#grid");
  if (!grid) return;

  // Boot instantâneo para 3G/4G/5G: usa o top 60 embutido enquanto o índice compacto carrega
  const pre = window.__APPS_TOP__ || window.__APPS__;
  const preItems = Array.isArray(pre) ? pre : (pre && Array.isArray(pre.items) ? pre.items : []);
  if (preItems.length) {
    ALL = preItems;
  }

  const params = new URLSearchParams(location.search);
  const rawImport = params.get("import") || "";
  if (rawImport) {
    const list = rawImport.split(",").map((s) => s.trim()).filter(Boolean);
    const { added, total } = mergeImportedFavs(list);
    state.tab = "library";
    state.mode = "fav";
    showHubToast(added > 0
      ? `Lista importada: +${fmt(added)} app(s) adicionados à sua Biblioteca (${fmt(total)} no total).`
      : `Todos os apps do link já estavam na sua Biblioteca (${fmt(total)} no total).`);
    params.delete("import");
    const nextUrl = location.pathname + (params.toString() ? `?${params.toString()}` : "");
    try { history.replaceState(null, "", nextUrl); } catch (e) { /* ignore */ }
  }

  state.q = params.get("q") || "";
  const initTab = params.get("tab") || "";
  if (["explore", "charts", "library"].includes(initTab)) {
    state.tab = initTab;
    if (initTab === "library") state.mode = "fav";
  }
  if (params.get("cat") && CAT_RULES[params.get("cat")]) {
    state.cat = params.get("cat");
  }
  const initSort = params.get("sort") || "";
  if (["stars", "trending", "updated", "new", "forks", "name"].includes(initSort)) {
    state.sort = initSort;
  }
  if (params.get("apk") === "1") {
    state.onlyApk = true;
    state.mode = "apk";
  } else if (["apk", "windows", "linux", "macos", "web", "termux", "fav"].includes(params.get("modo") || "")) {
    state.mode = params.get("modo");
    state.onlyApk = state.mode === "apk";
    if (state.mode === "fav") state.tab = "library";
  }
  const initStars = Number(params.get("stars") || 0);
  if (initStars > 0) state.minStars = initStars;
  if (params.get("lic")) state.license = params.get("lic");
  const initRec = Number(params.get("rec") || 0);
  if (initRec > 0) state.updatedDays = initRec;
  if (params.get("lang")) state.lang = params.get("lang");
  if (params.get("rel") === "1") state.onlyRelease = true;

  const qEl = $("#q");
  const qClear = $("#q-clear");
  if (qEl) {
    qEl.value = state.q;
    let qTimer = null;
    qEl.addEventListener("input", (e) => {
      state.q = e.target.value;
      state.limit = PAGE_SIZE;
      if (qClear) qClear.hidden = !state.q;
      clearTimeout(qTimer);
      qTimer = setTimeout(render, 150);
    });
  }
  if (qClear && qEl) {
    qClear.addEventListener("click", () => {
      state.q = "";
      qEl.value = "";
      qClear.hidden = true;
      state.limit = PAGE_SIZE;
      render();
      qEl.focus();
    });
  }

  const starsEl = $("#min-stars");
  if (starsEl) {
    starsEl.addEventListener("change", (e) => {
      state.minStars = Number(e.target.value) || 0;
      state.limit = PAGE_SIZE;
      render();
    });
  }
  const licEl = $("#license-filter");
  if (licEl) {
    licEl.addEventListener("change", (e) => {
      state.license = e.target.value || "";
      state.limit = PAGE_SIZE;
      render();
    });
  }
  const updEl = $("#updated-filter");
  if (updEl) {
    updEl.addEventListener("change", (e) => {
      state.updatedDays = Number(e.target.value) || 0;
      state.limit = PAGE_SIZE;
      render();
    });
  }
  const relEl = $("#only-release");
  if (relEl) {
    relEl.addEventListener("change", (e) => {
      state.onlyRelease = e.target.checked;
      state.limit = PAGE_SIZE;
      render();
    });
  }
  const clrAll = $("#btn-clear-filters");
  if (clrAll) {
    clrAll.addEventListener("click", () => {
      state.q = "";
      state.cat = "";
      state.lang = "";
      state.mode = "";
      state.onlyApk = false;
      state.minStars = 0;
      state.license = "";
      state.updatedDays = 0;
      state.onlyRelease = false;
      if (state.tab === "library") state.tab = "explore";
      state.limit = PAGE_SIZE;
      if (qEl) qEl.value = "";
      $$("#lang-filter .tag").forEach((x) => x.classList.remove("active"));
      render();
    });
  }

  $$("[data-tab]").forEach((btn) => btn.addEventListener("click", () => setStoreTab(btn.dataset.tab)));

  $$("#cat-rail .cat-chip").forEach((chip) => chip.addEventListener("click", () => {
    const c = chip.dataset.cat || "";
    state.cat = state.cat === c ? "" : c;
    state.limit = PAGE_SIZE;
    render();
  }));

  $$("#sort-seg button").forEach((b) => b.addEventListener("click", () => {
    state.sort = b.dataset.sort;
    state.limit = PAGE_SIZE;
    render();
  }));

  $$("#lang-filter .tag").forEach((t) => t.addEventListener("click", () => {
    const l = t.dataset.lang;
    state.lang = state.lang === l ? "" : l;
    state.limit = PAGE_SIZE;
    $$("#lang-filter .tag").forEach((x) => x.classList.toggle("active", x.dataset.lang === state.lang));
    render();
  }));

  $$("#mode-filter .q-chip").forEach((b) => b.addEventListener("click", () => {
    state.mode = b.dataset.mode || "";
    state.onlyApk = state.mode === "apk";
    if (state.mode === "fav") state.tab = "library";
    else if (state.tab === "library") state.tab = "explore";
    state.limit = PAGE_SIZE;
    render();
  }));

  const apkEl = $("#only-apk");
  if (apkEl) {
    apkEl.checked = state.onlyApk;
    apkEl.addEventListener("change", (e) => {
      state.onlyApk = e.target.checked;
      state.mode = state.onlyApk ? "apk" : (state.mode === "apk" ? "" : state.mode);
      if (state.tab === "library" && state.onlyApk) state.tab = "explore";
      state.limit = PAGE_SIZE;
      render();
    });
  }

  const more = $("#btn-more-home");
  if (more) more.addEventListener("click", () => { state.limit += PAGE_SIZE; render(); });

  setupLibraryTools();

  if (ALL.length) {
    render();
  }

  // Carrega o índice leve (~85% menor que apps.json) em segundo plano sem travar o 3G
  try {
    let r = await fetch(`${ROOT}data/apps-index.json`);
    if (!r.ok) r = await fetch(`${ROOT}data/apps.json`);
    if (r.ok) {
      const d = await r.json();
      if (d && Array.isArray(d.items) && d.items.length) {
        ALL = d.items;
      }
    }
  } catch (e) { /* mantém __APPS_TOP__ em modo offline */ }

  refreshHomeMetadata();
  render();
}

/* ---------------- detail: live release / APK / README ---------------- */
const ARCH_RANK = [
  [0, ["universal", "noarch", "all-arch", "fat"]],
  [1, ["arm64-v8a", "arm64", "aarch64"]],
  [3, ["armeabi-v7a", "armeabi", "arm-v7", "armv7"]],
  [4, ["x86_64", "x86-64", "amd64"]],
  [5, ["x86", "i386", "i686"]],
];

function apkRank(name) {
  const n = String(name || "").toLowerCase();
  let rank = 2;
  for (const [r, markers] of ARCH_RANK) {
    if (markers.some((m) => n.includes(m))) { rank = r; break; }
  }
  if (n.includes("debug")) rank += 10;
  if (n.includes("unsigned")) rank += 5;
  return rank;
}

function pickApkAsset(assets) {
  const apks = (assets || []).filter((a) =>
    String(a.name || "").toLowerCase().endsWith(".apk") && a.browser_download_url
  );
  if (!apks.length) return null;
  apks.sort((a, b) => {
    const dr = apkRank(a.name) - apkRank(b.name);
    if (dr !== 0) return dr;
    const ds = (b.size || 0) - (a.size || 0);
    if (ds !== 0) return ds;
    return String(a.name || "").toLowerCase().localeCompare(String(b.name || "").toLowerCase());
  });
  return apks[0];
}

const STORE_PATTERNS = [
  ["fdroid", "F-Droid", /https:\/\/(?:www\.)?f-droid\.org\/(?:[a-z_-]+\/)?packages\/[A-Za-z0-9._-]+\/?/i],
  ["izzy", "IzzyOnDroid", /https:\/\/apt\.izzysoft\.de\/fdroid\/index\/apk\/[A-Za-z0-9._-]+\/?/i],
  ["play", "Google Play", /https:\/\/play\.google\.com\/store\/apps\/details\?id=[A-Za-z0-9._-]+/i],
];

function findStoreLinks(...texts) {
  const blob = texts.filter(Boolean).join("\n");
  if (!blob) return [];
  const found = [];
  for (const [key, label, rx] of STORE_PATTERNS) {
    const m = blob.match(rx);
    if (m) found.push({ key, label, url: m[0] });
  }
  return found;
}

function appendStoreLinks(links) {
  const box = $("#android-store-links");
  if (!box || !links || !links.length) return;
  const existing = new Set([...box.querySelectorAll("a")].map((a) => a.href));
  let added = 0;
  for (const s of links) {
    if (!s.url || existing.has(s.url)) continue;
    const a = document.createElement("a");
    a.className = "btn primary apk-btn";
    a.href = s.url;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = `⬇ Baixar no ${s.label} ↗`;
    box.prepend(a);
    existing.add(s.url);
    added += 1;
  }
  if (added > 0) box.hidden = false;
}

function renderReleaseAssets(assets) {
  const wrap = $("#release-assets");
  if (!wrap || !assets || !assets.length) return;
  wrap.replaceChildren();
  const h3 = document.createElement("h3");
  h3.textContent = "Arquivos disponíveis para download neste release";
  const ul = document.createElement("ul");
  ul.className = "asset-list";
  for (const item of assets.slice(0, 10)) {
    const li = document.createElement("li");
    li.className = "asset-item";
    const link = document.createElement("a");
    link.href = item.url;
    link.download = "";
    link.rel = "noopener";
    link.textContent = `⬇ ${item.name}`;
    const sz = document.createElement("span");
    sz.className = "muted";
    sz.textContent = fmtSize(item.size) || "download";
    li.append(link, sz);
    ul.append(li);
  }
  wrap.append(h3, ul);
  wrap.hidden = false;
}

function extractReleaseAndApk(releases) {
  const rels = (releases || []).filter((r) => !r.draft);
  const stable = rels.filter((r) => !r.prerelease);
  const pre = rels.filter((r) => r.prerelease);
  const latest = stable[0] || pre[0] || null;

  let apk = null;
  for (const pool of [stable, pre]) {
    for (const rel of pool) {
      const asset = pickApkAsset(rel.assets);
      if (asset) {
        apk = {
          apk_url: asset.browser_download_url,
          apk_name: asset.name || "",
          apk_size: asset.size || 0,
          apk_version: rel.tag_name || rel.name || "",
        };
        break;
      }
    }
    if (apk) break;
  }

  const rawAssets = (latest && Array.isArray(latest.assets)) ? latest.assets : [];
  const assets = rawAssets
    .filter((a) => a && a.name && a.browser_download_url)
    .map((a) => ({ name: a.name, size: a.size || 0, url: a.browser_download_url }))
    .sort((a, b) => {
      const score = (n) => {
        const l = n.toLowerCase();
        if (l.endsWith(".apk")) return 0;
        if (l.endsWith(".aab")) return 1;
        if (l.endsWith(".appimage") || l.endsWith(".deb") || l.endsWith(".exe") || l.endsWith(".dmg")) return 2;
        return 3;
      };
      return score(a.name) - score(b.name);
    });

  return {
    release: latest ? {
      tag: latest.tag_name || "",
      name: latest.name || latest.tag_name || "",
      body: String(latest.body || "").trim().slice(0, 4000),
      date: latest.published_at || latest.created_at || "",
      url: latest.html_url || "",
      prerelease: Boolean(latest.prerelease),
    } : null,
    apk,
    assets,
  };
}

function upgradeGuideForApk(app) {
  const old = $("#android-guide");
  if (!old || old.tagName === "DETAILS") return;
  const name = app.name || app.full_name || "este programa";
  const details = document.createElement("details");
  details.id = "android-guide";
  details.className = "install-help";
  const sum = document.createElement("summary");
  sum.textContent = `Como instalar o APK de ${name} no Android`;
  const ol = document.createElement("ol");
  for (const txt of [
    `Toque em Baixar APK de ${name} acima e aguarde o download concluir.`,
    "Abra o arquivo .apk pela notificação de download ou no app Arquivos / Downloads.",
    "Se o Android pedir permissão de segurança, toque em Configurações → Permitir desta fonte e volte para confirmar a instalação.",
    `Pronto! O ícone de ${name} ficará disponível na tela inicial do seu Android.`,
  ]) {
    const li = document.createElement("li");
    li.textContent = txt;
    ol.append(li);
  }
  details.append(sum, ol);
  old.replaceWith(details);
}

function renderApkDownloadBox(app, apk, releasesUrl) {
  const box = $("#apk-download-box");
  if (!box) return;
  box.hidden = false;
  box.replaceChildren();
  if (apk && apk.apk_url) {
    box.className = "apk-download-box";
    const info = document.createElement("div");
    const strong = document.createElement("strong");
    strong.textContent = `Baixar ${app.name || app.full_name} para Android (.apk)`;
    const meta = document.createElement("div");
    meta.className = "muted";
    const parts = [apk.apk_name, apk.apk_version, fmtSize(apk.apk_size)].filter(Boolean);
    meta.textContent = parts.length ? parts.join(" · ") : "Instalador Android oficial publicado no GitHub";
    info.append(strong, meta);

    const cta = document.createElement("a");
    cta.className = "btn primary apk-btn apk-cta";
    cta.href = apk.apk_url;
    cta.download = "";
    cta.rel = "noopener";
    cta.textContent = `⬇ Baixar APK de ${app.name || "este programa"}`;
    box.append(info, cta);
    upgradeGuideForApk(app);

    const actions = $("#detail-actions");
    if (actions && !$("#detail-apk-top")) {
      const topBtn = document.createElement("a");
      topBtn.id = "detail-apk-top";
      topBtn.className = "btn primary apk-btn";
      topBtn.href = apk.apk_url;
      topBtn.download = "";
      topBtn.rel = "noopener";
      const bits = [apk.apk_version, fmtSize(apk.apk_size)].filter(Boolean).join(" · ");
      topBtn.textContent = `⬇ Baixar APK${bits ? ` (${bits})` : ""}`;
      actions.prepend(topBtn);
      const ghBtn = $("#detail-gh-btn");
      if (ghBtn) ghBtn.classList.remove("primary");
    }
    const dockCta = $("#dock-apk-cta");
    if (dockCta) {
      dockCta.className = "btn primary apk-btn dock-cta";
      dockCta.href = apk.apk_url;
      dockCta.setAttribute("download", "");
      dockCta.removeAttribute("target");
      dockCta.rel = "noopener";
      dockCta.textContent = `⬇ Baixar APK${apk.apk_version ? ` (${apk.apk_version})` : ""}`;
    }
  } else {
    box.className = "apk-unavailable";
    const msg = document.createElement("span");
    msg.textContent = "Este projeto não disponibilizou um arquivo .apk nas releases do GitHub. Veja abaixo como baixar ou usar no Android.";
    const link = document.createElement("a");
    link.className = "btn tiny";
    link.href = releasesUrl;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = "Ver releases no GitHub ↗";
    box.append(msg, link);
  }
}

function renderReleaseContent(rel, releasesUrl) {
  const container = $("#release-content");
  if (!container) return;
  container.replaceChildren();
  const metaEl = $("#release-meta");

  if (!rel) {
    if (metaEl) metaEl.textContent = "";
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "Este projeto ainda não publicou releases no GitHub.";
    const link = document.createElement("a");
    link.className = "btn tiny";
    link.href = releasesUrl;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = "Ver página de releases no GitHub ↗";
    container.append(p, link);
    return;
  }

  if (metaEl && rel.tag) metaEl.textContent = `Versão ${rel.tag}`;

  const top = document.createElement("div");
  top.className = "release-top";
  const badges = document.createElement("div");
  badges.className = "release-badges";

  if (rel.tag) {
    const tag = document.createElement("span");
    tag.className = "release-tag";
    tag.textContent = rel.tag;
    badges.append(tag);
  }
  if (rel.prerelease) {
    const pre = document.createElement("span");
    pre.className = "release-pre";
    pre.textContent = "Pré-lançamento";
    badges.append(pre);
  }
  const d = fmtDateBR(rel.date);
  if (d) {
    const dt = document.createElement("span");
    dt.className = "muted";
    dt.textContent = `Publicado em ${d}`;
    badges.append(dt);
  }

  const rlink = document.createElement("a");
  rlink.className = "btn tiny";
  rlink.href = rel.url && rel.url.startsWith("https://") ? rel.url : releasesUrl;
  rlink.target = "_blank";
  rlink.rel = "noopener";
  rlink.textContent = "Ver release no GitHub ↗";
  top.append(badges, rlink);
  container.append(top);

  if (rel.name && rel.name !== rel.tag) {
    const h3 = document.createElement("h3");
    h3.className = "release-title";
    h3.textContent = rel.name;
    container.append(h3);
  }

  if (rel.body) {
    const notes = document.createElement("div");
    notes.className = "release-notes";
    notes.id = "release-notes";
    notes.setAttribute("role", "region");
    notes.setAttribute("aria-label", "Notas do último release");
    notes.tabIndex = 0;
    renderSafeMarkdown(notes, rel.body);
    container.append(notes);
  } else {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "Sem notas detalhadas publicadas neste release.";
    container.append(empty);
  }
}

const OS_CARD_META = [
  ["windows", "Microsoft", "Microsoft", "win-card"],
  ["linux", "Linux", "Linux", "linux-card"],
  ["macos", "macOS", "macOS", "mac-card"],
];

function appendOsSvg(parent, key) {
  const markup = OS_SVGS[key];
  if (!markup) return;
  const tpl = document.createElement("template");
  tpl.innerHTML = markup;
  if (tpl.content.firstChild) parent.append(tpl.content.firstChild);
}

function highlightUserOS(app, desktopPlatforms) {
  const userOs = detectUserOS();
  if (!userOs) return;
  const grid = $("#desktop-downloads");
  if (grid && (userOs === "windows" || userOs === "linux" || userOs === "macos")) {
    const card = grid.querySelector(`.os-card[data-os="${userOs}"]`);
    if (card) {
      card.classList.add("os-current");
      if (!card.querySelector(".os-you-badge")) {
        const head = card.querySelector(".os-card-head");
        if (head) {
          const badge = document.createElement("span");
          badge.className = "os-you-badge";
          badge.textContent = "Seu sistema";
          head.append(badge);
        }
      }
      grid.prepend(card);
    }
    const chosen = (desktopPlatforms && desktopPlatforms[userOs]) || (app && getAppPlatforms(app)[userOs]);
    const actions = $("#detail-actions");
    if (chosen && chosen.url && actions && !$("#detail-os-top") && !$("#detail-apk-top")) {
      const meta = OS_CARD_META.find((m) => m[0] === userOs);
      const topBtn = document.createElement("a");
      topBtn.id = "detail-os-top";
      topBtn.className = "btn primary";
      topBtn.href = chosen.url;
      topBtn.download = "";
      topBtn.rel = "noopener";
      const bits = [chosen.fmt, fmtSize(chosen.size)].filter(Boolean).join(" · ");
      appendOsSvg(topBtn, userOs);
      topBtn.append(document.createTextNode(` Baixar para ${meta ? meta[2] : userOs}${bits ? ` (${bits})` : ""}`));
      actions.prepend(topBtn);
      const ghBtn = $("#detail-gh-btn");
      if (ghBtn) ghBtn.classList.remove("primary");
    }
  }
  if (userOs === "android") {
    const apkBox = $("#apk-download-box[data-os='android']");
    if (apkBox) apkBox.classList.add("os-current");
  }
}

function renderDesktopDownloads(app, platforms, versionTag) {
  const grid = $("#desktop-downloads");
  if (!grid) return;
  const keys = OS_CARD_META.filter(([k]) => platforms && platforms[k] && platforms[k].url);
  if (!keys.length) return;
  grid.replaceChildren();
  for (const [key, fullLabel, shortLabel, cls] of keys) {
    const item = platforms[key];
    const card = document.createElement("div");
    card.className = `os-card ${cls}`;
    card.dataset.os = key;

    const head = document.createElement("div");
    head.className = "os-card-head";
    const title = document.createElement("span");
    title.className = "os-card-title";
    appendOsSvg(title, key);
    const strong = document.createElement("strong");
    strong.textContent = fullLabel;
    title.append(strong);
    head.append(title);
    if (item.fmt) {
      const fmtTag = document.createElement("span");
      fmtTag.className = "tag";
      fmtTag.textContent = item.fmt;
      head.append(fmtTag);
    }

    const meta = document.createElement("div");
    meta.className = "muted os-card-meta";
    meta.textContent = [item.name, versionTag || item.version, fmtSize(item.size)].filter(Boolean).join(" · ");

    const btn = document.createElement("a");
    btn.className = "btn primary tiny os-dl-btn";
    btn.href = item.url;
    btn.download = "";
    btn.rel = "noopener";
    btn.textContent = `⬇ Baixar para ${shortLabel}`;

    card.append(head, meta, btn);
    grid.append(card);
  }
  grid.hidden = false;
  highlightUserOS(app, platforms);
}

async function hydrateDetail(app) {
  if (!app || !app.full_name) return;
  const ghUrl = (app.html_url || `https://github.com/${app.full_name}`).replace(/\/+$/, "");
  const releasesUrl = `${ghUrl}/releases`;

  // Destaca imediatamente o instalador compatível com o sistema operacional do usuário
  highlightUserOS(app, getAppPlatforms(app));

  // formata notas pré-renderizadas em Markdown seguro imediatamente
  const existingNotes = $("#release-notes");
  if (existingNotes && existingNotes.textContent.trim()) {
    renderSafeMarkdown(existingNotes, existingNotes.textContent);
  }

  if ($("#release-section")) {
    try {
      const res = await fetch(`https://api.github.com/repos/${app.full_name}/releases?per_page=8`, {
        headers: { Accept: "application/vnd.github+json" },
      });
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data)) {
          const { release, apk, assets } = extractReleaseAndApk(data);
          const effectiveApk = apk || (app.apk_url ? {
            apk_url: app.apk_url, apk_name: app.apk_name,
            apk_size: app.apk_size, apk_version: app.apk_version,
          } : null);
          const desktopPlats = pickPlatformAssets(assets);
          if (Object.keys(desktopPlats).length) {
            renderDesktopDownloads(app, desktopPlats, release ? release.tag : app.release_tag);
          }
          renderApkDownloadBox(app, effectiveApk, releasesUrl);
          if (release || !app.release_tag) {
            renderReleaseContent(release, releasesUrl);
          }
          if (assets && assets.length) {
            renderReleaseAssets(assets);
          }
          if (release && release.body) {
            appendStoreLinks(findStoreLinks(release.body));
          }
        }
      } else {
        const st = $("#release-status");
        if (st) st.textContent = "Não foi possível consultar o último release agora — abra no GitHub para conferir.";
      }
    } catch (e) {
      const st = $("#release-status");
      if (st) st.textContent = "Sem conexão para consultar o último release agora — abra no GitHub quando estiver online.";
    }
  }

  const readmeBox = $("#readme-box");
  const readmeCode = $("#readme-code");
  const readmeMd = $("#readme-md");
  const readmePre = $("#readme-pre");
  if (readmeBox && readmeCode && !readmeCode.textContent.trim()) {
    try {
      const res = await fetch(`https://api.github.com/repos/${app.full_name}/readme`, {
        headers: { Accept: "application/vnd.github.raw+json" },
      });
      if (res.ok) {
        const txt = (await res.text()).trim();
        if (txt) {
          const clipped = txt.length > 8000 ? txt.slice(0, 8000) + "\n\n… (veja o README completo no GitHub)" : txt;
          if (readmeMd) {
            renderSafeMarkdown(readmeMd, clipped);
            readmeMd.hidden = false;
            if (readmePre) readmePre.hidden = true;
          } else {
            readmeCode.textContent = clipped;
          }
          readmeBox.hidden = false;
          appendStoreLinks(findStoreLinks(txt));
        }
      }
    } catch (e) { /* offline ou sem README */ }
  }
}

function setupShareButton(app) {
  const btns = $$("#btn-share, [data-share='1']");
  if (!btns.length || !app) return;
  const doShare = async (btn) => {
    const title = `${app.name || app.full_name} · GitHub App Hub`;
    const text = app.description || `Confira ${app.full_name} no GitHub App Hub`;
    const url = location.href;
    if (window.AndroidHub && typeof window.AndroidHub.share === "function") {
      try {
        window.AndroidHub.share(title, text, url);
        return;
      } catch (e) { /* fall through */ }
    }
    if (navigator.share) {
      try {
        await navigator.share({ title, text, url });
        return;
      } catch (e) {
        if (e && e.name === "AbortError") return;
      }
    }
    const ok = await writeClipboard(url);
    showHubToast(ok ? "Link copiado para a área de transferência!" : "Não foi possível copiar o link.");
    if (btn.id === "btn-share") {
      const prev = btn.textContent;
      btn.textContent = ok ? "Link copiado!" : "Falha ao copiar";
      setTimeout(() => { btn.textContent = prev; }, 2000);
    }
  };
  btns.forEach((btn) => btn.addEventListener("click", () => doShare(btn)));
}

/* ---------------- detail ---------------- */
function drawStarsChart(app) {
  const cv = $("#stars-chart");
  if (!cv || !app || !app.snapshots || app.snapshots.length === 0) return;

  const dpr = window.devicePixelRatio || 1;
  const parentW = cv.parentElement ? cv.parentElement.clientWidth : 0;
  const w = Math.max(240, parentW || cv.clientWidth || 600);
  const h = w < 420 ? 140 : 160;
  cv.style.width = w + "px"; cv.style.height = h + "px";
  cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const pad = w < 420 ? 18 : 22;
  const pts = app.snapshots.map((s) => s.stars);
  const min = Math.min(...pts), max = Math.max(...pts);
  const flat = max === min;
  const span = flat ? 1 : max - min;
  const x = (i) => pts.length === 1 ? w / 2 : pad + (i / (pts.length - 1)) * (w - pad * 2);
  const y = (v) => flat ? h - pad - 40 : h - pad - ((v - min) / span) * (h - pad * 2 - 8);
  const full = (v) => Number(v).toLocaleString("pt-BR");

  ctx.strokeStyle = "#30363d"; ctx.lineWidth = 1;
  ctx.fillStyle = "#8b949e"; ctx.font = "11px sans-serif"; ctx.textAlign = "right";
  const yTicks = flat ? [pts[0]] : [min, min + span / 2, max];
  yTicks.forEach((v) => {
    const yy = y(v);
    ctx.beginPath(); ctx.moveTo(pad, yy); ctx.lineTo(w - pad, yy); ctx.stroke();
    ctx.fillText(full(Math.round(v)), pad - 6, yy + 4);
  });

  ctx.beginPath();
  pts.forEach((v, i) => i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v)));
  ctx.lineTo(x(pts.length - 1), h - pad); ctx.lineTo(x(0), h - pad); ctx.closePath();
  ctx.fillStyle = "rgba(56,189,248,.16)"; ctx.fill();
  ctx.beginPath();
  pts.forEach((v, i) => i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v)));
  ctx.strokeStyle = "#38bdf8"; ctx.lineWidth = 2; ctx.stroke();

  ctx.fillStyle = "#38bdf8";
  pts.forEach((v, i) => { ctx.beginPath(); ctx.arc(x(i), y(v), 3, 0, Math.PI * 2); ctx.fill(); });
  ctx.fillStyle = "#8b949e"; ctx.textAlign = "left"; ctx.font = "11px sans-serif";
  ctx.fillText(full(pts[0]), x(0) + 9, Math.max(12, y(pts[0]) - 10));
  const li = pts.length - 1;
  ctx.fillStyle = "#94a3b8"; ctx.textAlign = "right"; ctx.font = "bold 12px sans-serif";
  ctx.fillText(full(pts[li]), w - pad, Math.max(14, y(pts[li]) - 10));
  ctx.fillStyle = "#8b949e"; ctx.textAlign = "center"; ctx.font = "10px sans-serif";
  const stamp = (t) => {
    const d = new Date(t);
    return isNaN(d) ? "" : d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })
      + " " + d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  };
  const step = Math.max(1, Math.ceil(app.snapshots.length / (w < 420 ? 3 : 4)));
  const shown = app.snapshots.map((s, i) => i)
    .filter((i) => i % step === 0 || i === app.snapshots.length - 1);
  shown.forEach((i) => {
    const label = stamp(app.snapshots[i].at);
    const prev = shown.indexOf(i) - 1;
    if (prev >= 0 && x(i) - x(shown[prev]) < 84) return;
    const isLast = i === app.snapshots.length - 1;
    ctx.textAlign = isLast ? "right" : "center";
    ctx.fillText(label, isLast ? x(i) + 6 : x(i), h - 6);
  });
  ctx.textAlign = "center";
}

async function setupSimilarApps(app) {
  const sec = $("#similar-section");
  const grid = $("#similar-grid");
  if (!sec || !grid || !app || !app.full_name) return;

  let pool = [];
  try {
    let r = await fetch(`${ROOT}data/apps-index.json`);
    if (!r.ok) r = await fetch(`${ROOT}data/apps.json`);
    if (!r.ok) return;
    const d = await r.json();
    pool = Array.isArray(d && d.items) ? d.items : [];
  } catch (e) {
    return;
  }
  if (!pool.length) return;

  const baseFn = String(app.full_name || "").toLowerCase();
  const baseTopics = new Set((app.topics || []).map((t) => String(t).toLowerCase()));
  const baseLang = String(app.language || "").toLowerCase();
  const basePlats = getAppPlatforms(app);

  const scored = [];
  for (const cand of pool) {
    if (!cand || !cand.full_name) continue;
    if (String(cand.full_name).toLowerCase() === baseFn) continue;
    let score = 0;
    const cTopics = (cand.topics || []).map((t) => String(t).toLowerCase());
    let sharedTopics = 0;
    for (const t of cTopics) {
      if (baseTopics.has(t)) sharedTopics += 1;
    }
    score += sharedTopics * 5;
    if (baseLang && String(cand.language || "").toLowerCase() === baseLang) {
      score += 3;
    }
    const cPlats = getAppPlatforms(cand);
    if (app.apk_url && cand.apk_url) score += 2;
    if (basePlats.windows && cPlats.windows) score += 1.5;
    if (basePlats.linux && cPlats.linux) score += 1.5;
    if (basePlats.macos && cPlats.macos) score += 1.5;
    if (score >= 4) {
      scored.push({ cand, score });
    }
  }

  scored.sort((a, b) => (b.score - a.score) || ((b.cand.stars || 0) - (a.cand.stars || 0)));
  const picks = scored.slice(0, 6).map((x) => x.cand);
  if (!picks.length) return;

  grid.replaceChildren();
  for (const item of picks) {
    const a = document.createElement("a");
    a.className = "similar-card";
    a.href = `${ROOT}app/${item.full_name}/index.html`;

    const top = document.createElement("div");
    top.className = "similar-card-top";
    if (item.owner_avatar) {
      const img = document.createElement("img");
      img.src = avatarSrc(item.owner_avatar);
      img.alt = "";
      img.width = 38;
      img.height = 38;
      img.loading = "lazy";
      img.decoding = "async";
      top.append(img);
    } else {
      const mono = document.createElement("span");
      mono.className = "app-monogram";
      mono.setAttribute("aria-hidden", "true");
      mono.textContent = (item.name || item.full_name || "A").slice(0, 1).toUpperCase();
      top.append(mono);
    }

    const headTxt = document.createElement("div");
    headTxt.style.minInlineSize = "0";
    const title = document.createElement("div");
    title.className = "similar-card-title";
    title.textContent = item.name || item.full_name;
    const owner = document.createElement("div");
    owner.className = "similar-card-owner";
    owner.textContent = item.owner || "";
    headTxt.append(title, owner);
    top.append(headTxt);

    const desc = document.createElement("p");
    desc.className = "similar-card-desc";
    desc.textContent = item.description || "Projeto open source no GitHub.";

    const foot = document.createElement("div");
    foot.className = "similar-card-foot";
    const st = document.createElement("span");
    st.textContent = `★ ${fmt(item.stars)}`;
    foot.append(st);

    const cPlats = getAppPlatforms(item);
    const osKeys = [];
    if (item.apk_url) osKeys.push("android");
    if (cPlats.windows) osKeys.push("windows");
    if (cPlats.linux) osKeys.push("linux");
    if (cPlats.macos) osKeys.push("macos");
    if (osKeys.length) {
      const osSpan = document.createElement("span");
      osSpan.style.display = "inline-flex";
      osSpan.style.alignItems = "center";
      osSpan.style.gap = "5px";
      for (const k of osKeys) appendOsSvg(osSpan, k);
      foot.append(osSpan);
    }
    if (item.language) {
      const lg = document.createElement("span");
      lg.textContent = item.language;
      foot.append(lg);
    }

    a.append(top, desc, foot);
    grid.append(a);
  }

  const sub = $("#similar-sub");
  if (sub) sub.textContent = `${picks.length} sugestões parecidas`;
  sec.hidden = false;
}

function setupDetail() {
  const app = window.__APP__;
  if (!app) return;
  syncFavButtons();
  setupShareButton(app);
  hydrateDetail(app);
  setupSimilarApps(app);
  drawStarsChart(app);
  let resizeTimer = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => drawStarsChart(app), 150);
  });
}

/* ---------------- toast & APK execution helper ---------------- */
let toastTimer = null;
function showHubToast(msg) {
  let el = $("#hub-toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "hub-toast";
    el.className = "hub-toast";
    el.setAttribute("role", "status");
    el.setAttribute("aria-live", "polite");
    document.body.append(el);
  }
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 4500);
}
window.showHubToast = showHubToast;

function isApkHref(href) {
  if (!href) return false;
  try {
    const u = new URL(href, location.href);
    return u.pathname.toLowerCase().endsWith(".apk");
  } catch (e) {
    return String(href).toLowerCase().split("?")[0].endsWith(".apk");
  }
}

function setupApkClickHandler() {
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a[href]");
    if (!a) return;
    const href = a.href;
    if (!isApkHref(href)) return;
    const fileName = (a.getAttribute("download") || "").trim()
      || (href.split("?")[0].split("/").pop() || "app.apk");
    // Dentro do app Android: aciona o downloader nativo que baixa e abre o instalador automaticamente
    if (window.AndroidHub && typeof window.AndroidHub.installApk === "function") {
      e.preventDefault();
      try {
        window.AndroidHub.installApk(href, fileName);
      } catch (err) {
        location.href = href;
      }
      return;
    }
    // No navegador Android/mobile: orienta o usuário a tocar em Abrir para executar o APK
    if (/android/i.test(navigator.userAgent || "")) {
      showHubToast("Download do APK iniciado — toque em \"Abrir\" na barra do navegador para instalar no aparelho.");
    }
  });
}

/* ---------------- Theme Toggle (Modern Web Guidance: color-scheme) ---------------- */
function setupThemeToggle() {
  const meta = $('meta[name="color-scheme"]');
  const themeMeta = $('meta[name="theme-color"]');
  const btn = $("#btn-theme");
  const getSystem = () => (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const applyScheme = (val) => {
    const content = (val === "light" || val === "dark") ? val : "light dark";
    if (meta) meta.setAttribute("content", content);
    const effective = (val === "light" || val === "dark") ? val : getSystem();
    if (themeMeta) themeMeta.setAttribute("content", effective === "dark" ? "#0c0f14" : "#f5f7fb");
  };
  let stored = null;
  try { stored = localStorage.getItem("color-scheme"); } catch (e) { /* ignore */ }
  applyScheme(stored);

  if (btn) {
    btn.addEventListener("click", () => {
      const sys = getSystem();
      let cur = null;
      try { cur = localStorage.getItem("color-scheme"); } catch (e) { /* ignore */ }
      const rendered = (cur === "light" || cur === "dark") ? cur : sys;
      const target = rendered === "dark" ? "light" : "dark";
      if (target === sys) {
        try { localStorage.removeItem("color-scheme"); } catch (e) { /* ignore */ }
        applyScheme(null);
      } else {
        try { localStorage.setItem("color-scheme", target); } catch (e) { /* ignore */ }
        applyScheme(target);
      }
    });
  }
  window.addEventListener("storage", (e) => {
    if (e.key === "color-scheme") applyScheme(e.newValue);
  });
}

/* ---------------- List / Grid Layout Switcher (Komi Store style) ---------------- */
function setupLayoutToggle() {
  const btn = $("#btn-layout");
  const targetGrid = $("#grid") || $("#ai-grid");
  if (!targetGrid) return;
  const KEY = "gh_hub_layout_v1";
  let saved = "";
  try { saved = localStorage.getItem(KEY) || ""; } catch (e) { /* ignore */ }
  let mode = (saved === "list" || saved === "grid")
    ? saved
    : (window.innerWidth < 680 ? "list" : "grid");

  const apply = () => {
    const isList = mode === "list";
    targetGrid.classList.toggle("list-view", isList);
    if (btn) {
      btn.textContent = isList ? "▦" : "☰";
      btn.title = isList ? "Mudar para visualização em Grade" : "Mudar para visualização em Lista";
      btn.setAttribute("aria-pressed", isList ? "true" : "false");
    }
  };
  apply();
  if (btn) {
    btn.addEventListener("click", () => {
      mode = mode === "list" ? "grid" : "list";
      try { localStorage.setItem(KEY, mode); } catch (e) { /* ignore */ }
      apply();
    });
  }
}

/* ---------------- PWA ---------------- */
let deferredInstall = null;
function setupPWA() {
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register(`${ROOT}sw.js`, { scope: ROOT }).catch(() => {});
  }
  const btn = $("#btn-install");
  if (!btn) return;
  if (window.AndroidHub) return;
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

/* ---------------- Notifications Bell & Android Background Settings ---------------- */
const NOTIF_KEY = "gh_hub_notif_v1";

function loadNotifState() {
  try {
    const raw = JSON.parse(localStorage.getItem(NOTIF_KEY) || "null");
    if (raw && typeof raw === "object") {
      return {
        seeded: Boolean(raw.seeded),
        seenApks: Array.isArray(raw.seenApks) ? raw.seenApks.filter((x) => typeof x === "string") : [],
        seenVersions: (raw.seenVersions && typeof raw.seenVersions === "object") ? raw.seenVersions : {},
      };
    }
  } catch (e) { /* ignore */ }
  return { seeded: false, seenApks: [], seenVersions: {} };
}

function saveNotifState(st) {
  try { localStorage.setItem(NOTIF_KEY, JSON.stringify(st)); } catch (e) { /* ignore */ }
}

function readAndroidNotifySettings() {
  if (!window.AndroidHub || typeof window.AndroidHub.getNotifySettings !== "function") return null;
  try {
    const parsed = JSON.parse(window.AndroidHub.getNotifySettings() || "{}");
    return {
      enabled: parsed.enabled !== false,
      intervalMin: Number(parsed.intervalMin) || 60,
      permissionGranted: parsed.permissionGranted !== false,
      lastCheckAt: Number(parsed.lastCheckAt) || 0,
      lastResult: String(parsed.lastResult || ""),
      trackedCount: Number(parsed.trackedCount) || 0,
    };
  } catch (e) {
    return null;
  }
}

function setupNotifications() {
  const btn = $("#btn-notif");
  const panel = $("#notif-panel");
  const body = $("#notif-body");
  const badge = $("#notif-badge");
  const markBtn = $("#notif-mark-read");
  const closeBtn = $("#notif-close");
  if (!btn || !panel || !body) return;

  let currentFeed = null;

  const hasNativePopover = typeof panel.showPopover === "function";
  const setOpenFallback = (open) => {
    if (open) panel.setAttribute("data-open", "true");
    else panel.removeAttribute("data-open");
    btn.setAttribute("aria-expanded", open ? "true" : "false");
    if (open && currentFeed) renderPanel();
  };

  if (hasNativePopover) {
    panel.addEventListener("toggle", (e) => {
      const open = e.newState === "open";
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      if (open && currentFeed) renderPanel();
    });
  } else {
    btn.removeAttribute("popovertarget");
    if (closeBtn) closeBtn.removeAttribute("popovertarget");
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      setOpenFallback(panel.getAttribute("data-open") !== "true");
    });
    if (closeBtn) closeBtn.addEventListener("click", () => setOpenFallback(false));
    document.addEventListener("click", (e) => {
      if (panel.getAttribute("data-open") === "true" && !panel.contains(e.target) && e.target !== btn) {
        setOpenFallback(false);
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && panel.getAttribute("data-open") === "true") setOpenFallback(false);
    });
  }

  function detailUrlFor(fn, aiOnlySet) {
    return `${ROOT}${aiOnlySet.has(fn) ? "ia/app" : "app"}/${fn}/index.html`;
  }

  function makeNotifRow(title, sub, pillText, href, isUnread, isNewPill) {
    const li = document.createElement("li");
    const a = document.createElement("a");
    a.className = `notif-item${isUnread ? " unread" : ""}`;
    a.href = href;
    const main = document.createElement("span");
    main.className = "notif-item-main";
    const t = document.createElement("span");
    t.className = "notif-item-title";
    t.textContent = title;
    const s = document.createElement("span");
    s.className = "notif-item-sub";
    s.textContent = sub;
    main.append(t, s);
    a.append(main);
    if (pillText) {
      const pill = document.createElement("span");
      pill.className = `notif-pill${isNewPill ? " new" : ""}`;
      pill.textContent = pillText;
      a.append(pill);
    }
    li.append(a);
    return li;
  }

  function computeDiff(feed) {
    const st = loadNotifState();
    const apkApps = Array.isArray(feed.apk_apps) ? feed.apk_apps : [];
    const versions = (feed.versions && typeof feed.versions === "object") ? feed.versions : {};
    const aiOnlySet = new Set(Array.isArray(feed.ai_only) ? feed.ai_only : []);

    // Primeira visita: cria linha de base para não disparar centenas de avisos antigos
    if (!st.seeded) {
      saveNotifState({
        seeded: true,
        seenApks: apkApps.map((x) => x.fn).filter(Boolean),
        seenVersions: versions,
      });
      return { releaseUpdates: [], newApks: [], apkApps, aiOnlySet };
    }

    const seenApkSet = new Set(st.seenApks);
    const favs = loadFavs();
    const releaseUpdates = [];
    for (const fn of favs) {
      const latest = String(versions[fn] || "").trim();
      const prev = String(st.seenVersions[fn] || "").trim();
      if (latest && prev && latest !== prev) {
        const shortName = fn.includes("/") ? fn.split("/").pop() : fn;
        releaseUpdates.push({
          fn,
          name: shortName,
          oldVer: prev,
          newVer: latest,
          href: detailUrlFor(fn, aiOnlySet),
        });
      }
    }

    const newApks = [];
    for (const item of apkApps) {
      if (item && item.fn && !seenApkSet.has(item.fn)) {
        newApks.push({
          fn: item.fn,
          name: item.n || item.fn.split("/").pop(),
          ver: item.v || "",
          href: detailUrlFor(item.fn, aiOnlySet),
        });
      }
    }
    return { releaseUpdates, newApks, apkApps, aiOnlySet };
  }

  function buildSettingsBlock() {
    const box = document.createElement("div");
    box.className = "notif-settings";
    const androidCfg = readAndroidNotifySettings();

    if (androidCfg) {
      const head = document.createElement("div");
      head.className = "notif-sec-title";
      head.textContent = "Alertas automáticos no Android";
      box.append(head);

      if (!androidCfg.permissionGranted) {
        const warn = document.createElement("div");
        warn.className = "notif-warn";
        const msg = document.createElement("span");
        msg.textContent = "Permita notificações no Android para receber avisos com o app fechado.";
        const permBtn = document.createElement("button");
        permBtn.type = "button";
        permBtn.className = "btn tiny primary";
        permBtn.textContent = "Permitir";
        permBtn.addEventListener("click", () => {
          try { window.AndroidHub.requestNotificationPermission(); } catch (e) { /* ignore */ }
        });
        warn.append(msg, permBtn);
        box.append(warn);
      }

      const row1 = document.createElement("div");
      row1.className = "notif-row";
      const lbl = document.createElement("label");
      lbl.className = "notif-toggle";
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.id = "notif-android-enabled";
      chk.checked = androidCfg.enabled;
      const lblTxt = document.createElement("span");
      lblTxt.textContent = "Notificar em segundo plano";
      lbl.append(chk, lblTxt);
      row1.append(lbl);
      box.append(row1);

      const row2 = document.createElement("div");
      row2.className = "notif-row";
      const sel = document.createElement("select");
      sel.className = "notif-select";
      sel.id = "notif-android-interval";
      sel.setAttribute("aria-label", "Frequência de verificação");
      const opts = [
        [30, "Verificar a cada 30 min"],
        [60, "Verificar a cada 1 hora"],
        [120, "Verificar a cada 2 horas"],
        [360, "Verificar a cada 6 horas"],
      ];
      for (const [val, label] of opts) {
        const o = document.createElement("option");
        o.value = String(val);
        o.textContent = label;
        if (androidCfg.intervalMin === val) o.selected = true;
        sel.append(o);
      }
      sel.disabled = !androidCfg.enabled;

      const checkNowBtn = document.createElement("button");
      checkNowBtn.type = "button";
      checkNowBtn.className = "btn tiny tonal";
      checkNowBtn.id = "notif-check-now";
      checkNowBtn.textContent = "Verificar agora";
      checkNowBtn.addEventListener("click", () => {
        try { window.AndroidHub.checkUpdatesNow(); } catch (e) { /* ignore */ }
      });

      const saveAndroid = () => {
        sel.disabled = !chk.checked;
        try {
          window.AndroidHub.setNotifySettings(chk.checked, Number(sel.value) || 60);
          renderPanel();
        } catch (e) { /* ignore */ }
      };
      chk.addEventListener("change", saveAndroid);
      sel.addEventListener("change", saveAndroid);

      row2.append(sel, checkNowBtn);
      box.append(row2);

      const meta = document.createElement("p");
      meta.className = "notif-meta";
      const bits = [];
      bits.push(`${fmt(androidCfg.trackedCount)} app(s) monitorados na Biblioteca/downloads`);
      if (androidCfg.lastCheckAt > 0) {
        const dt = new Date(androidCfg.lastCheckAt);
        if (!isNaN(dt)) bits.push(`Última checagem: ${dt.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`);
      }
      if (androidCfg.lastResult) bits.push(androidCfg.lastResult);
      meta.textContent = bits.join(" · ");
      box.append(meta);
    } else {
      const tip = document.createElement("p");
      tip.className = "notif-meta";
      tip.textContent = "No app Android, o App Hub verifica automaticamente em segundo plano (padrão: a cada 1 hora) e avisa na barra de notificações quando sair novo release ou novo APK.";
      const dl = document.createElement("a");
      dl.className = "btn tiny tonal";
      dl.href = `${ROOT}downloads/app-hub.apk`;
      dl.setAttribute("download", "");
      dl.textContent = "⬇ Instalar App Android (APK)";
      box.append(tip, dl);
    }
    return box;
  }

  function renderPanel() {
    if (!currentFeed) return;
    const { releaseUpdates, newApks, apkApps, aiOnlySet } = computeDiff(currentFeed);
    const unreadTotal = releaseUpdates.length + newApks.length;

    if (badge) {
      badge.hidden = unreadTotal === 0;
      badge.textContent = unreadTotal > 0 ? (unreadTotal > 99 ? "99+" : String(unreadTotal)) : "";
    }
    btn.title = unreadTotal > 0
      ? `${unreadTotal} novidade(s) no App Hub`
      : "Notificações e novidades";
    btn.setAttribute("aria-label", btn.title);
    if (markBtn) markBtn.hidden = unreadTotal === 0;

    body.replaceChildren();

    if (releaseUpdates.length > 0) {
      const sec = document.createElement("div");
      sec.className = "notif-section";
      const h = document.createElement("div");
      h.className = "notif-sec-title";
      h.textContent = `Atualizações da sua Biblioteca (${releaseUpdates.length})`;
      const ul = document.createElement("ul");
      ul.className = "notif-list";
      for (const u of releaseUpdates.slice(0, 8)) {
        ul.append(makeNotifRow(u.name, `${u.oldVer} → ${u.newVer}`, u.newVer, u.href, true, false));
      }
      sec.append(h, ul);
      body.append(sec);
    }

    const apkSec = document.createElement("div");
    apkSec.className = "notif-section";
    const apkHead = document.createElement("div");
    apkHead.className = "notif-sec-title";
    const apkList = document.createElement("ul");
    apkList.className = "notif-list";

    if (newApks.length > 0) {
      apkHead.textContent = `Novos apps com APK (${newApks.length})`;
      for (const item of newApks.slice(0, 6)) {
        apkList.append(makeNotifRow(
          item.name,
          item.ver ? `Versão ${item.ver} · pronto para instalar` : "Novo aplicativo com instalador APK",
          "Novo",
          item.href,
          true,
          true
        ));
      }
    } else {
      apkHead.textContent = "Recém-chegados com APK";
      for (const item of apkApps.slice(0, 5)) {
        if (!item || !item.fn) continue;
        apkList.append(makeNotifRow(
          item.n || item.fn.split("/").pop(),
          item.v ? `Release ${item.v}` : "Instalador Android (.apk)",
          "APK",
          detailUrlFor(item.fn, aiOnlySet),
          false,
          false
        ));
      }
    }
    apkSec.append(apkHead, apkList);

    const moreLink = document.createElement("a");
    moreLink.className = "notif-foot-link";
    moreLink.href = `${ROOT}index.html?modo=apk&sort=new`;
    moreLink.textContent = "Ver todos os novos apps com APK →";
    apkSec.append(moreLink);
    body.append(apkSec);

    if (currentFeed.generated_at) {
      const gen = document.createElement("p");
      gen.className = "notif-meta";
      const dt = new Date(currentFeed.generated_at);
      gen.textContent = isNaN(dt)
        ? `Catálogo: ${fmt(currentFeed.total_apps)} apps · ${fmt(currentFeed.total_apk)} com APK`
        : `Catálogo sincronizado em ${dt.toLocaleString("pt-BR")} (atualização a cada 30 min)`;
      body.append(gen);
    }

    body.append(buildSettingsBlock());
  }

  if (markBtn) {
    markBtn.addEventListener("click", () => {
      if (!currentFeed) return;
      const apkApps = Array.isArray(currentFeed.apk_apps) ? currentFeed.apk_apps : [];
      const versions = (currentFeed.versions && typeof currentFeed.versions === "object") ? currentFeed.versions : {};
      saveNotifState({
        seeded: true,
        seenApks: apkApps.map((x) => x.fn).filter(Boolean),
        seenVersions: versions,
      });
      renderPanel();
    });
  }

  fetch(`${ROOT}data/feed.json`, { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((feed) => {
      if (!feed) throw new Error("feed unavailable");
      currentFeed = feed;
      renderPanel();
      updateAboutCatalogStats(feed);
      checkAppHubSelfUpdate(feed);
    })
    .catch(() => {
      body.replaceChildren();
      const p = document.createElement("p");
      p.className = "muted notif-loading";
      p.textContent = "Conecte-se à internet para verificar novos releases e novos APKs.";
      body.append(p, buildSettingsBlock());
    });
}

function checkAppHubSelfUpdate(feed) {
  const banner = $("#app-update-banner");
  if (!banner || !feed || !feed.app_hub || !window.AndroidHub) return;
  const remote = feed.app_hub;
  const remoteCode = Number(remote.code || 0);
  const remoteVer = String(remote.version || "").trim();
  const apkUrl = String(remote.apk_url || `${ROOT}downloads/app-hub.apk`).trim();
  if (!remoteCode || !apkUrl) return;

  let localCode = 0;
  let localVer = "";
  if (typeof window.AndroidHub.getAppVersionInfo === "function") {
    try {
      const info = JSON.parse(window.AndroidHub.getAppVersionInfo() || "{}");
      localCode = Number(info.code || 0);
      localVer = String(info.version || "").trim();
    } catch (e) { /* ignore */ }
  } else {
    // Versões anteriores do APK (v1.3 ou menor) ainda não expõem getAppVersionInfo()
    localCode = 1;
  }

  if (localCode <= 0 || remoteCode <= localCode) return;

  const dismissKey = `gh_hub_dismiss_upd_${remoteCode}`;
  const forceShow = new URLSearchParams(location.search).get("update_app") === "1";
  try {
    if (!forceShow && sessionStorage.getItem(dismissKey) === "1") return;
  } catch (e) { /* ignore */ }

  banner.replaceChildren();
  const textWrap = document.createElement("div");
  textWrap.className = "app-update-banner-text";
  const strong = document.createElement("strong");
  strong.textContent = remoteVer
    ? `✨ Nova versão do App Hub disponível (v${remoteVer})`
    : "✨ Nova versão do App Hub disponível";
  const sub = document.createElement("span");
  sub.className = "muted";
  sub.textContent = localVer
    ? `Você está na v${localVer}. Atualize com 1 toque.`
    : "Atualize o aplicativo com 1 toque para receber as melhorias.";
  textWrap.append(strong, sub);

  const actions = document.createElement("div");
  actions.className = "app-update-banner-actions";

  const updBtn = document.createElement("button");
  updBtn.type = "button";
  updBtn.className = "btn primary tiny apk-btn";
  updBtn.id = "btn-self-update";
  updBtn.textContent = "⬇ Atualizar App Hub agora";
  updBtn.addEventListener("click", () => {
    const absUrl = new URL(apkUrl, location.href).href;
    if (typeof window.AndroidHub.installApk === "function") {
      try { window.AndroidHub.installApk(absUrl, "app-hub.apk"); return; } catch (e) { /* fall through */ }
    }
    location.href = absUrl;
  });

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "btn tiny";
  closeBtn.textContent = "Depois";
  closeBtn.addEventListener("click", () => {
    banner.hidden = true;
    try { sessionStorage.setItem(dismissKey, "1"); } catch (e) { /* ignore */ }
  });

  actions.append(updBtn, closeBtn);
  banner.append(textWrap, actions);
  banner.hidden = false;
}

/* ---------------- About Dialog (<dialog> + fallbacks) ---------------- */
function updateAboutCatalogStats(feed) {
  const el = $("#about-catalog-stats");
  if (!el || !feed) return;
  const parts = [];
  if (feed.total_apps != null) parts.push(`${fmt(feed.total_apps)} apps`);
  if (feed.total_apk != null) parts.push(`${fmt(feed.total_apk)} APKs`);
  if (feed.total_windows != null) parts.push(`${fmt(feed.total_windows)} Microsoft`);
  if (feed.total_linux != null) parts.push(`${fmt(feed.total_linux)} Linux`);
  if (feed.total_macos != null) parts.push(`${fmt(feed.total_macos)} macOS`);
  if (parts.length) el.textContent = parts.join(" · ");
  const dtEl = $("#about-gen-at");
  if (dtEl && feed.generated_at) {
    const dt = new Date(feed.generated_at);
    if (!isNaN(dt)) dtEl.textContent = dt.toLocaleString("pt-BR");
  }
}

function setupModalFallbacks(id) {
  const dialog = document.getElementById(id);
  if (!dialog) return;

  // Fallback para navegadores sem Invoker Commands (command/commandfor)
  if (!("commandForElement" in HTMLButtonElement.prototype)) {
    document.addEventListener("click", (e) => {
      const btn = e.target.closest(`button[commandfor="${id}"]`);
      if (!btn) return;
      const cmd = btn.getAttribute("command");
      if (cmd === "show-modal" && typeof dialog.showModal === "function" && !dialog.open) {
        dialog.showModal();
      } else if (cmd === "close" && dialog.open) {
        dialog.close();
      }
    });
  }

  // Fallback para navegadores sem <dialog closedby="any"> (clique fora fecha sem atrapalhar seleção de texto)
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    dialog.addEventListener("pointerdown", (e) => { pressedOutside = outside(e); });
    dialog.addEventListener("pointerup", (e) => {
      if (pressedOutside && outside(e) && dialog.open) dialog.close();
      pressedOutside = false;
    });
  }
}

function setupAboutDialog() {
  setupModalFallbacks("about-dialog");
  setupModalFallbacks("support-dialog");
  setupModalFallbacks("finder-dialog");
}

function setupFinder() {
  const dlg = document.getElementById("finder-dialog");
  const resBox = document.getElementById("finder-results");
  if (!dlg || !resBox) return;

  let goal = "create-app";
  let dev = "any";
  let aiCache = null;
  let aiLoading = false;

  function loadAiData() {
    if (aiCache || aiLoading) return;
    aiLoading = true;
    fetch(`${ROOT}data/ai-index.json`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d) { aiCache = d; renderFinder(); }
      })
      .catch(() => {})
      .finally(() => { aiLoading = false; });
  }

  function matchesDevice(a, d) {
    if (d === "any") return true;
    const plats = getAppPlatforms(a);
    if (d === "android") return Boolean(a.apk_url);
    if (d === "windows") return Boolean(plats.windows);
    if (d === "linux") return Boolean(plats.linux);
    if (d === "macos") return Boolean(plats.macos);
    if (d === "web") return isWebApp(a);
    return true;
  }

  function renderFinder() {
    const picks = [];
    const seen = new Set();
    const pushItem = (it) => {
      if (!it || seen.has(it.key)) return;
      seen.add(it.key);
      picks.push(it);
    };

    const aiItems = (aiCache && Array.isArray(aiCache.items)) ? aiCache.items : [];
    const freeAis = (aiCache && Array.isArray(aiCache.free_ais)) ? aiCache.free_ais : [];

    // 1) Recomendações de IA conforme o objetivo
    if (goal === "create-app") {
      if (dev === "any" || dev === "web" || dev === "windows" || dev === "linux" || dev === "macos") {
        for (const f of freeAis.filter((x) => String(x.cat || "").includes("Criar Apps")).slice(0, 4)) {
          pushItem({
            key: "free:" + f.name,
            name: f.name,
            sub: `${f.provider} · Plano grátis`,
            desc: f.desc,
            href: f.url,
            ext: true,
            tag: "🛠️ Criar Apps · Grátis",
          });
        }
      }
      for (const x of aiItems.filter((x) => x.category === "apps").sort((a, b) => (b.stars || 0) - (a.stars || 0)).slice(0, 4)) {
        pushItem({
          key: "ai:" + x.full_name,
          name: x.name,
          sub: `${x.owner} · ★ ${fmt(x.stars)}`,
          desc: x.description || "Criador de aplicativos open source em linguagem natural.",
          href: `${ROOT}ia/app/${x.full_name}/index.html`,
          ext: false,
          tag: "🛠️ Open Source",
        });
      }
    } else if (goal === "ai-chat") {
      for (const f of freeAis.filter((x) => /Chat|Pesquisa|Estudo/.test(x.cat || "")).slice(0, 4)) {
        pushItem({
          key: "free:" + f.name,
          name: f.name,
          sub: `${f.provider} · Plano grátis`,
          desc: f.desc,
          href: f.url,
          ext: true,
          tag: `💎 ${f.cat}`,
        });
      }
      for (const x of aiItems.filter((x) => x.category === "portugues" || x.category === "texto").sort((a, b) => ((b.downloads || 0) + (b.stars || 0)) - ((a.downloads || 0) + (a.stars || 0))).slice(0, 4)) {
        pushItem({
          key: "ai:" + x.full_name,
          name: x.name,
          sub: `${x.owner} · ${x.source === "huggingface" ? `⬇ ${fmt(x.downloads)}` : `★ ${fmt(x.stars)}`}`,
          desc: x.description || "LLM open source.",
          href: `${ROOT}ia/app/${x.full_name}/index.html`,
          ext: false,
          tag: x.category === "portugues" ? "🇧🇷 Português" : "💬 LLM Open Source",
        });
      }
    } else if (goal === "local-ai") {
      for (const x of aiItems.filter((x) => x.category === "local").sort((a, b) => (b.stars || 0) - (a.stars || 0)).slice(0, 6)) {
        pushItem({
          key: "ai:" + x.full_name,
          name: x.name,
          sub: `${x.owner} · ★ ${fmt(x.stars)}`,
          desc: x.description || "Execute modelos de IA localmente.",
          href: `${ROOT}ia/app/${x.full_name}/index.html`,
          ext: false,
          tag: "🖥️ Rodar Local",
        });
      }
    }

    // 2) Recomendações de aplicativos do catálogo principal (7.100+ apps)
    const goalCatMap = {
      media: "media",
      games: "games",
      privacy: "privacy",
      dev: "dev",
      "local-ai": "ai",
      "create-app": "ai",
      "ai-chat": "ai",
    };
    const cat = goalCatMap[goal] || "";
    const matchedApps = ALL
      .filter((a) => (!cat || matchesCategory(a, cat)) && matchesDevice(a, dev))
      .sort((a, b) => (b.stars || 0) - (a.stars || 0))
      .slice(0, 8);
    for (const a of matchedApps) {
      if (picks.length >= 6) break;
      const badge = a.apk_url ? "📱 Android APK"
        : (getAppPlatforms(a).windows ? "🪟 Microsoft"
          : (getAppPlatforms(a).linux ? "🐧 Linux"
            : (getAppPlatforms(a).macos ? "🍎 macOS" : "🌐 Web/CLI")));
      pushItem({
        key: "app:" + a.full_name,
        name: a.name || a.full_name,
        sub: `${a.owner || ""} · ★ ${fmt(a.stars)}`,
        desc: a.description || "Aplicativo open source no GitHub App Hub.",
        href: `${ROOT}app/${a.full_name}/index.html`,
        ext: false,
        tag: badge,
      });
    }

    const top6 = picks.slice(0, 6);
    if (!top6.length) {
      resBox.innerHTML = '<p class="muted">Nenhuma recomendação exata para essa combinação — tente selecionar "✨ Qualquer" aparelho.</p>';
      return;
    }
    resBox.innerHTML = top6.map((it) => `
      <a class="finder-item" href="${esc(it.href)}"${it.ext ? ' target="_blank" rel="noopener"' : ""}>
        <div class="finder-item-head">
          <strong>${esc(it.name)}</strong>
          <span class="tag">${esc(it.tag)}</span>
        </div>
        <div class="muted finder-item-sub">${esc(it.sub)}</div>
        <p class="finder-item-desc">${esc(String(it.desc || "").slice(0, 120))}${String(it.desc || "").length > 120 ? "…" : ""}</p>
      </a>
    `).join("");
  }

  $("#finder-goals")?.addEventListener("click", (e) => {
    const b = e.target.closest(".finder-chip[data-goal]");
    if (!b) return;
    $$("#finder-goals .finder-chip").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    goal = b.dataset.goal || "create-app";
    renderFinder();
  });
  $("#finder-devices")?.addEventListener("click", (e) => {
    const b = e.target.closest(".finder-chip[data-dev]");
    if (!b) return;
    $$("#finder-devices .finder-chip").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    dev = b.dataset.dev || "any";
    renderFinder();
  });
  $("#btn-finder")?.addEventListener("click", () => {
    loadAiData();
    renderFinder();
  });
  dlg.addEventListener("toggle", () => {
    if (dlg.open) { loadAiData(); renderFinder(); }
  });
  renderFinder();
}

/* ---------------- Seletor de idioma (PT / EN / ES) ---------------- */
function setupLanguage() {
  const sel = document.getElementById("lang-switch");
  if (!sel) return;
  const DICT = {
    pt: {
      htmlLang: "pt-BR",
      "#store-title": "Explorar aplicativos",
      "#store-subtitle": "Descubra e baixe instaladores para Android, Microsoft, Linux e macOS direto do GitHub.",
      "#ai-title": "Compilado de IA",
      "#ai-subtitle": "LLMs (incl. Português), modelos de imagem/vídeo/áudio, agentes open source, Hugging Face e IAs proprietárias grátis.",
      "#courses-title": "🎓 Cursos, Treinamentos & Certificações de IA",
      "#courses-subtitle": "Catálogo global e brasileiro atualizado automaticamente 2× por dia com cursos de academias oficiais, universidades, simulados, provas de certificação e repositórios open source.",
      "#downloads-title": "⬇️ Downloads — GitHub App Hub",
      "#downloads-subtitle": "Instale o GitHub App Hub no seu celular Android, no Microsoft Windows ou como app leve (PWA) no Linux e macOS.",
      "#btn-finder": "🎯 Qual app ou IA usar?",
      "#finder-title": "Qual app ou IA usar?",
      "#btn-support": "❤️ Apoiar",
      "#btn-about": "ℹ️ Sobre",
      "#q@placeholder": "Buscar por nome, linguagem, licença, .exe/.dmg/.apk ou estrelas:>1000…",
      "#ai-q@placeholder": "Buscar LLMs, agentes, Hugging Face, áudio, vídeo ou IAs grátis…",
      "#courses-q@placeholder": "Buscar curso, prova (AI-900, AIF-C01), provedor (Google, Microsoft, ENAP, Harvard)…",
      ".auth-btn-label": "Entrar",
      _nav: ["Explorar", "Top Charts", "IA", "Cursos IA", "Biblioteca"],
    },
    en: {
      htmlLang: "en",
      "#store-title": "Explore open source apps",
      "#store-subtitle": "Discover and download official installers for Android, Microsoft, Linux, and macOS straight from GitHub.",
      "#ai-title": "AI Hub & Models",
      "#ai-subtitle": "Open-source LLMs, image/video/audio models, AI agents, Hugging Face models, and free proprietary AI tools.",
      "#courses-title": "🎓 AI Courses, Training & Certifications",
      "#courses-subtitle": "Global catalog auto-updated twice daily with official AI academies, universities, practice exams, certifications, and open-source learning labs.",
      "#downloads-title": "⬇️ Downloads — GitHub App Hub",
      "#downloads-subtitle": "Install GitHub App Hub on Android (APK), Microsoft Windows (.exe portable), or as a lightweight PWA on Linux and macOS.",
      "#btn-finder": "🎯 Which app or AI to use?",
      "#finder-title": "Which app or AI to use?",
      "#btn-support": "❤️ Support",
      "#btn-about": "ℹ️ About",
      "#q@placeholder": "Search by name, language, license, .exe/.dmg/.apk or stars:>1000…",
      "#ai-q@placeholder": "Search LLMs, agents, Hugging Face, audio, video or free AIs…",
      "#courses-q@placeholder": "Search AI courses, exams (AI-900, AIF-C01), providers (Google, Microsoft, Harvard)…",
      ".auth-btn-label": "Sign in",
      _nav: ["Explore", "Top Charts", "AI", "AI Courses", "Library"],
    },
    es: {
      htmlLang: "es",
      "#store-title": "Explorar aplicaciones",
      "#store-subtitle": "Descubre y descarga instaladores oficiales para Android, Microsoft, Linux y macOS directo de GitHub.",
      "#ai-title": "Catálogo de IA",
      "#ai-subtitle": "LLMs, modelos de imagen/video/audio, agentes open source, Hugging Face e IAs propietarias gratis.",
      "#courses-title": "🎓 Cursos, Entrenamientos y Certificaciones de IA",
      "#courses-subtitle": "Catálogo global actualizado 2 veces al día con academias oficiales de IA, universidades, simuladores, certificaciones y repositorios abiertos.",
      "#downloads-title": "⬇️ Descargas — GitHub App Hub",
      "#downloads-subtitle": "Instala GitHub App Hub en Android (APK), Microsoft Windows (.exe portátil) o como PWA ligera en Linux y macOS.",
      "#btn-finder": "🎯 ¿Qué app o IA usar?",
      "#finder-title": "¿Qué app o IA usar?",
      "#btn-support": "❤️ Apoyar",
      "#btn-about": "ℹ️ Acerca de",
      "#q@placeholder": "Buscar por nombre, lenguaje, licencia, .exe/.dmg/.apk o stars:>1000…",
      "#ai-q@placeholder": "Buscar LLMs, agentes, Hugging Face, audio, video o IAs gratis…",
      "#courses-q@placeholder": "Buscar cursos de IA, exámenes (AI-900, AIF-C01), proveedores (Google, Microsoft, Harvard)…",
      ".auth-btn-label": "Entrar",
      _nav: ["Explorar", "Top Charts", "IA", "Cursos IA", "Biblioteca"],
    },
  };

  function applyLang(lang) {
    const t = DICT[lang] || DICT.pt;
    document.documentElement.lang = t.htmlLang;
    for (const [key, val] of Object.entries(t)) {
      if (key === "htmlLang" || key === "_nav") continue;
      if (key.includes("@")) {
        const [selector, attr] = key.split("@");
        const el = document.querySelector(selector);
        if (el) el.setAttribute(attr, val);
      } else {
        const el = document.querySelector(key);
        if (el) {
          if (key === ".auth-btn-label" && el.closest("#btn-auth")?.classList.contains("is-signed-in")) continue;
          el.textContent = val;
        }
      }
    }
    if (Array.isArray(t._nav)) {
      const bLbls = document.querySelectorAll(".bottom-nav .bnav-lbl");
      bLbls.forEach((el, idx) => { if (t._nav[idx]) el.textContent = t._nav[idx]; });
    }
  }

  let saved = "pt";
  try {
    const v = localStorage.getItem("gh_hub_lang");
    if (v && DICT[v]) saved = v;
  } catch (e) { /* ignore */ }
  sel.value = saved;
  if (saved !== "pt") applyLang(saved);

  sel.addEventListener("change", () => {
    const lang = DICT[sel.value] ? sel.value : "pt";
    try { localStorage.setItem("gh_hub_lang", lang); } catch (e) { /* ignore */ }
    applyLang(lang);
  });
}

/* ---------------- boot ---------------- */
window.LANG_COLORS = window.LANG_COLORS || {};
if (window.AndroidHub) {
  document.documentElement.classList.add("in-android-app");
}
document.addEventListener("DOMContentLoaded", () => {
  if (window.AndroidHub) {
    document.documentElement.classList.add("in-android-app");
  }
  setupThemeToggle();
  setupLanguage();
  setupLayoutToggle();
  setupCopyButtons();
  setupApkClickHandler();
  syncFavButtons();
  setupNotifications();
  setupAboutDialog();
  document.addEventListener("click", (e) => {
    const fb = e.target.closest(".fav-btn[data-fav]");
    if (!fb) return;
    e.preventDefault();
    toggleFav(fb.dataset.fav);
    if ($("#grid") && (state.mode === "fav" || state.tab === "library")) render();
  });
  setupHome(); setupDetail(); setupPWA(); setupFinder();
  const g = $("#gen-at");
  const aboutGen = $("#about-gen-at");
  if (g || aboutGen) {
    fetch(`${ROOT}data/stats.json`).then((r) => r.json()).then((s) => {
      if (s.generated_at) {
        const formatted = new Date(s.generated_at).toLocaleString("pt-BR");
        if (g) g.textContent = "atualizado em " + formatted;
        if (aboutGen) aboutGen.textContent = formatted;
      }
    }).catch(() => {});
  }
});
