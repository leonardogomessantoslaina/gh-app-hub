/* GitHub App Hub – Firebase Auth (Google, GitHub, E-mail) + Firestore Library Sync */
import { initializeApp } from "https://www.gstatic.com/firebasejs/11.6.0/firebase-app.js";
import {
  getAuth,
  initializeAuth,
  indexedDBLocalPersistence,
  browserLocalPersistence,
  browserPopupRedirectResolver,
  onAuthStateChanged,
  GoogleAuthProvider,
  GithubAuthProvider,
  signInWithPopup,
  signInWithEmailAndPassword,
  createUserWithEmailAndPassword,
  sendPasswordResetEmail,
  updateProfile,
  signOut,
} from "https://www.gstatic.com/firebasejs/11.6.0/firebase-auth.js";
import {
  getFirestore,
  doc,
  getDoc,
  setDoc,
  onSnapshot,
} from "https://www.gstatic.com/firebasejs/11.6.0/firebase-firestore.js";

const $ = (s, r = document) => r.querySelector(s);
const ROOT = window.__ROOT__ || "./";
const REPO_RX = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const MAX_FAVS = 500;

let auth = null;
let db = null;
let currentUser = null;
let unsubProfile = null;
let syncingFromCloud = false;
let initPromise = null;

function sanitizeFavs(list) {
  const out = [];
  const seen = new Set();
  for (const item of (list || [])) {
    const fn = String(item || "").trim();
    if (fn && fn.length <= 160 && REPO_RX.test(fn) && !seen.has(fn)) {
      seen.add(fn);
      out.push(fn);
      if (out.length >= MAX_FAVS) break;
    }
  }
  return out;
}

function getLocalFavs() {
  if (window.__HUB_FAVS__ && typeof window.__HUB_FAVS__.load === "function") {
    return sanitizeFavs([...window.__HUB_FAVS__.load()]);
  }
  try {
    const raw = JSON.parse(localStorage.getItem("gh_hub_favs_v1") || "[]");
    return sanitizeFavs(Array.isArray(raw) ? raw : []);
  } catch (e) {
    return [];
  }
}

function applyFavsLocally(list) {
  const clean = sanitizeFavs(list);
  syncingFromCloud = true;
  try {
    localStorage.setItem("gh_hub_favs_v1", JSON.stringify(clean));
    if (window.__HUB_FAVS__ && typeof window.__HUB_FAVS__.sync === "function") {
      window.__HUB_FAVS__.sync(new Set(clean));
    }
    window.dispatchEvent(new CustomEvent("hub:favs-synced", { detail: { favorites: clean } }));
  } finally {
    syncingFromCloud = false;
  }
}

function toast(msg) {
  if (typeof window.showHubToast === "function") {
    window.showHubToast(msg);
  }
}

function handleFirestoreError(error, operationType, path) {
  const u = auth ? auth.currentUser : null;
  const errInfo = {
    error: error instanceof Error ? error.message : String(error),
    operationType,
    path,
    authInfo: {
      userId: u ? u.uid : null,
      email: u ? u.email : null,
      emailVerified: u ? u.emailVerified : null,
      isAnonymous: u ? u.isAnonymous : null,
      tenantId: u ? u.tenantId : null,
      providerInfo: u && Array.isArray(u.providerData)
        ? u.providerData.map((p) => ({ providerId: p.providerId, email: p.email }))
        : [],
    },
  };
  console.error("Firestore Error: ", JSON.stringify(errInfo));
  return errInfo;
}

function friendlyAuthError(err) {
  const code = (err && err.code) || "";
  const map = {
    "auth/invalid-email": "E-mail inválido. Confira o endereço digitado.",
    "auth/user-not-found": "Nenhuma conta encontrada com esse e-mail.",
    "auth/wrong-password": "Senha incorreta. Tente novamente ou clique em 'Esqueci minha senha'.",
    "auth/invalid-credential": "E-mail ou senha incorretos.",
    "auth/email-already-in-use": "Este e-mail já possui conta. Use 'Entrar' ou recupere sua senha.",
    "auth/weak-password": "Escolha uma senha com pelo menos 6 caracteres.",
    "auth/too-many-requests": "Muitas tentativas seguidas. Aguarde alguns instantes e tente de novo.",
    "auth/popup-closed-by-user": "Janela de login fechada antes de concluir.",
    "auth/cancelled-popup-request": "Solicitação de login cancelada.",
    "auth/popup-blocked": "O navegador bloqueou a janela de login. Permita pop-ups ou abra no navegador.",
    "auth/account-exists-with-different-credential": "Já existe uma conta com esse e-mail usando outro provedor (Google, GitHub ou E-mail).",
    "auth/operation-not-allowed": "Este provedor ainda não foi ativado no painel do Firebase Authentication.",
    "auth/unauthorized-domain": "Domínio não autorizado no Firebase Auth. Abra no navegador oficial.",
    "auth/network-request-failed": "Sem conexão com a internet para autenticar agora.",
  };
  return map[code] || (err && err.message) || "Não foi possível autenticar agora.";
}

function setAuthMessage(text, isError = false, showBrowserFallback = false) {
  const box = $("#auth-msg");
  if (!box) return;
  box.replaceChildren();
  if (!text) {
    box.hidden = true;
    return;
  }
  box.className = `auth-msg${isError ? " is-error" : " is-ok"}`;
  const span = document.createElement("span");
  span.textContent = text;
  box.append(span);
  if (showBrowserFallback) {
    const standaloneUrl = new URL(window.location.href);
    if (standaloneUrl.hostname === "127.0.0.1") standaloneUrl.hostname = "localhost";
    const a = document.createElement("a");
    a.className = "btn tiny tonal";
    a.href = standaloneUrl.toString();
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.textContent = "Abrir no navegador para entrar ↗";
    box.append(a);
  }
  box.hidden = false;
}

function buildUserDocPayload(user, favs) {
  const payload = {
    uid: user.uid,
    favorites: sanitizeFavs(favs),
    updatedAt: new Date().toISOString().slice(0, 40),
  };
  if (user.displayName) payload.displayName = String(user.displayName).slice(0, 120);
  if (user.email) payload.email = String(user.email).slice(0, 254);
  if (user.photoURL && /^https?:\/\//i.test(user.photoURL)) {
    payload.photoURL = String(user.photoURL).slice(0, 512);
  }
  return payload;
}

async function saveFavsToCloud(favs) {
  if (!db || !currentUser || syncingFromCloud) return;
  const path = `users/${currentUser.uid}`;
  try {
    await setDoc(doc(db, "users", currentUser.uid), buildUserDocPayload(currentUser, favs));
  } catch (err) {
    handleFirestoreError(err, "write", path);
  }
}

async function syncOnSignIn(user) {
  if (!db || !user) return;
  const ref = doc(db, "users", user.uid);
  const path = `users/${user.uid}`;
  const localFavs = getLocalFavs();
  try {
    const snap = await getDoc(ref);
    const cloudFavs = snap.exists() && Array.isArray(snap.data().favorites)
      ? sanitizeFavs(snap.data().favorites)
      : [];
    const merged = sanitizeFavs([...cloudFavs, ...localFavs]);
    applyFavsLocally(merged);
    if (!snap.exists() || merged.length !== cloudFavs.length) {
      await setDoc(ref, buildUserDocPayload(user, merged));
    }
  } catch (err) {
    handleFirestoreError(err, "get", path);
  }

  if (unsubProfile) { unsubProfile(); unsubProfile = null; }
  unsubProfile = onSnapshot(
    ref,
    (snap) => {
      if (!snap.exists()) return;
      const cloudFavs = sanitizeFavs(snap.data().favorites || []);
      const curLocal = getLocalFavs();
      if (JSON.stringify(cloudFavs) !== JSON.stringify(curLocal)) {
        applyFavsLocally(cloudFavs);
      }
    },
    (err) => {
      handleFirestoreError(err, "get", path);
    }
  );
}

function updateAuthUI(user) {
  const trigger = $("#btn-auth");
  const signedOutView = $("#auth-signed-out");
  const signedInView = $("#auth-signed-in");
  const profileName = $("#auth-profile-name");
  const profileEmail = $("#auth-profile-email");
  const profileAvatar = $("#auth-profile-avatar");
  const profileProvider = $("#auth-profile-provider");
  const syncStatus = $("#library-sync-status");

  if (trigger) {
    trigger.replaceChildren();
    if (user) {
      trigger.classList.add("is-signed-in");
      const label = user.displayName || (user.email ? user.email.split("@")[0] : "Conta");
      trigger.title = `Conta conectada: ${user.email || label}`;
      trigger.setAttribute("aria-label", `Minha conta (${label})`);
      if (user.photoURL && /^https?:\/\//i.test(user.photoURL)) {
        const img = document.createElement("img");
        img.src = user.photoURL;
        img.alt = "";
        img.width = 22;
        img.height = 22;
        img.className = "auth-avatar-xs";
        img.decoding = "async";
        trigger.append(img);
      } else {
        const dot = document.createElement("span");
        dot.className = "auth-avatar-init";
        dot.textContent = label.slice(0, 1).toUpperCase();
        trigger.append(dot);
      }
      const txt = document.createElement("span");
      txt.className = "auth-btn-label";
      txt.textContent = label.split(" ")[0].slice(0, 14);
      trigger.append(txt);
    } else {
      trigger.classList.remove("is-signed-in");
      trigger.title = "Entrar com Google, GitHub ou E-mail";
      trigger.setAttribute("aria-label", "Entrar na sua conta");
      const ico = document.createElement("span");
      ico.setAttribute("aria-hidden", "true");
      ico.textContent = "👤";
      const txt = document.createElement("span");
      txt.className = "auth-btn-label";
      txt.textContent = "Entrar";
      trigger.append(ico, txt);
    }
  }

  if (signedOutView) signedOutView.hidden = Boolean(user);
  if (signedInView) signedInView.hidden = !user;

  if (user) {
    const label = user.displayName || (user.email ? user.email.split("@")[0] : "Usuário");
    if (profileName) profileName.textContent = label;
    if (profileEmail) profileEmail.textContent = user.email || "Conta conectada";
    if (profileAvatar) {
      profileAvatar.replaceChildren();
      if (user.photoURL && /^https?:\/\//i.test(user.photoURL)) {
        const img = document.createElement("img");
        img.src = user.photoURL;
        img.alt = "";
        img.width = 48;
        img.height = 48;
        img.decoding = "async";
        profileAvatar.append(img);
      } else {
        profileAvatar.textContent = label.slice(0, 1).toUpperCase();
      }
    }
    if (profileProvider) {
      const pids = (user.providerData || []).map((p) => p.providerId);
      const names = [];
      if (pids.includes("google.com")) names.push("Google");
      if (pids.includes("github.com")) names.push("GitHub");
      if (pids.includes("password")) names.push("E-mail");
      profileProvider.textContent = names.length ? `Conectado via ${names.join(" + ")}` : "Conectado na nuvem";
    }
  }

  if (syncStatus) {
    syncStatus.textContent = user
      ? `☁️ Biblioteca sincronizada na nuvem (${user.email || user.displayName || "conta ativa"})`
      : "Sincronize sua Biblioteca entre PC e Android (faça login ou use backup .json):";
  }
}

async function ensureFirebase() {
  if (initPromise) return initPromise;
  initPromise = (async () => {
    const res = await fetch(`${ROOT}data/firebase-config.json`);
    if (!res.ok) throw new Error("Firebase config not found");
    const cfg = await res.json();
    if (!cfg || !cfg.apiKey || !cfg.projectId) {
      throw new Error("Incomplete Firebase config");
    }
    const app = initializeApp(cfg);
    try {
      auth = initializeAuth(app, {
        persistence: [indexedDBLocalPersistence, browserLocalPersistence],
        popupRedirectResolver: browserPopupRedirectResolver,
      });
    } catch (e) {
      auth = getAuth(app);
    }
    db = cfg.firestoreDatabaseId
      ? getFirestore(app, cfg.firestoreDatabaseId)
      : getFirestore(app);

    onAuthStateChanged(auth, async (user) => {
      if (unsubProfile) { unsubProfile(); unsubProfile = null; }
      currentUser = user || null;
      updateAuthUI(currentUser);
      if (currentUser) {
        await syncOnSignIn(currentUser);
      }
    });
    return { auth, db };
  })().catch((err) => {
    initPromise = null;
    console.warn("Firebase init skipped:", err && err.message ? err.message : err);
    return null;
  });
  return initPromise;
}

function normalizeLocalhostForOAuth() {
  const u = new URL(window.location.href);
  if (u.hostname === "127.0.0.1") {
    u.hostname = "localhost";
    window.location.replace(u.toString());
    return true;
  }
  return false;
}

function isEmbeddedWebView() {
  const ua = navigator.userAgent || "";
  return Boolean(window.AndroidHub) || /;\s*wv\)|GitHubAppHub\/|FBAN|FBAV|Instagram|Line\//i.test(ua);
}

function signInWithOAuth(providerName) {
  if (normalizeLocalhostForOAuth()) return;
  if (isEmbeddedWebView()) {
    setAuthMessage(
      "O Google/GitHub bloqueia login por pop-up dentro de WebView do app. Use E-mail e senha logo abaixo (funciona direto no app) ou abra no navegador:",
      true,
      true
    );
    $("#auth-email")?.focus();
    return;
  }
  const provider = providerName === "github"
    ? new GithubAuthProvider()
    : new GoogleAuthProvider();
  if (providerName === "google") {
    provider.setCustomParameters({ prompt: "select_account" });
  }
  setAuthMessage("");

  const runPopup = () => {
    // Chama signInWithPopup de forma síncrona no gesto do clique (evita bloqueio de pop-up e perda de sessionStorage)
    signInWithPopup(auth, provider, browserPopupRedirectResolver)
      .then((cred) => {
        const dlg = $("#auth-dialog");
        if (dlg && dlg.open) dlg.close();
        const who = (cred.user && (cred.user.displayName || cred.user.email)) || "sua conta";
        toast(`Bem-vindo(a), ${who}! Biblioteca sincronizada na nuvem.`);
      })
      .catch((err) => {
        const code = (err && err.code) || "";
        const msg = String((err && err.message) || "");
        const isStorageErr = /missing initial state|sessionStorage|storage-partitioned/i.test(msg);
        if (isStorageErr) {
          setAuthMessage(
            "Seu navegador bloqueou o armazenamento temporário do pop-up. Permita cookies de terceiros para este site ou entre usando E-mail e senha abaixo.",
            true,
            true
          );
          return;
        }
        const needsBrowser = window.self !== window.top
          || ["auth/popup-blocked", "auth/popup-closed-by-user", "auth/cancelled-popup-request", "auth/unauthorized-domain"].includes(code);
        setAuthMessage(friendlyAuthError(err), true, needsBrowser);
      });
  };

  if (auth) {
    runPopup();
  } else {
    ensureFirebase().then((ready) => {
      if (!ready || !auth) {
        setAuthMessage("Serviço de login indisponível no momento.", true);
        return;
      }
      runPopup();
    });
  }
}

function setupAuthDialog() {
  const dialog = $("#auth-dialog");
  if (!dialog) return;

  // Fallback para navegadores sem Invoker Commands (command/commandfor)
  if (!("commandForElement" in HTMLButtonElement.prototype)) {
    document.addEventListener("click", (e) => {
      const btn = e.target.closest('button[commandfor="auth-dialog"]');
      if (!btn) return;
      const cmd = btn.getAttribute("command");
      if (cmd === "show-modal" && typeof dialog.showModal === "function" && !dialog.open) {
        dialog.showModal();
      } else if (cmd === "close" && dialog.open) {
        dialog.close();
      }
    });
  }

  // Fallback para navegadores sem <dialog closedby="any">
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

  const btnGoogle = $("#btn-auth-google");
  const btnGithub = $("#btn-auth-github");
  const form = $("#auth-email-form");
  const modeTabs = [...dialog.querySelectorAll(".auth-mode-tab")];
  const nameRow = $("#auth-name-row");
  const submitBtn = $("#auth-email-submit");
  const resetBtn = $("#btn-auth-reset");
  const signOutBtn = $("#btn-auth-signout");
  const togglePassBtn = $("#btn-auth-toggle-pass");
  const passInput = $("#auth-password");

  if (togglePassBtn && passInput) {
    togglePassBtn.addEventListener("click", () => {
      const show = passInput.type === "password";
      passInput.type = show ? "text" : "password";
      togglePassBtn.setAttribute("aria-pressed", show ? "true" : "false");
      togglePassBtn.title = show ? "Ocultar senha" : "Mostrar senha";
    });
  }

  let emailMode = "signin"; // "signin" | "signup"

  const setEmailMode = (m) => {
    emailMode = m === "signup" ? "signup" : "signin";
    modeTabs.forEach((b) => b.classList.toggle("active", b.dataset.authMode === emailMode));
    if (nameRow) nameRow.hidden = emailMode !== "signup";
    if (submitBtn) submitBtn.textContent = emailMode === "signup" ? "Criar conta com E-mail" : "Entrar com E-mail";
    if (resetBtn) resetBtn.hidden = emailMode === "signup";
    setAuthMessage("");
  };

  modeTabs.forEach((b) => b.addEventListener("click", () => setEmailMode(b.dataset.authMode)));
  setEmailMode("signin");

  if (btnGoogle) btnGoogle.addEventListener("click", () => signInWithOAuth("google"));
  if (btnGithub) btnGithub.addEventListener("click", () => signInWithOAuth("github"));

  if (form) {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const email = ($("#auth-email")?.value || "").trim();
      const password = $("#auth-password")?.value || "";
      const displayName = ($("#auth-name")?.value || "").trim();
      if (!email || !password) {
        setAuthMessage("Informe e-mail e senha para continuar.", true);
        return;
      }
      const ready = await ensureFirebase();
      if (!ready || !auth) {
        setAuthMessage("Serviço de login indisponível no momento.", true);
        return;
      }
      if (submitBtn) submitBtn.disabled = true;
      setAuthMessage("");
      try {
        if (emailMode === "signup") {
          const cred = await createUserWithEmailAndPassword(auth, email, password);
          if (displayName && cred.user) {
            await updateProfile(cred.user, { displayName: displayName.slice(0, 120) });
            updateAuthUI(cred.user);
          }
          if (dialog.open) dialog.close();
          toast("Conta criada com sucesso! Sua Biblioteca agora sincroniza na nuvem.");
        } else {
          await signInWithEmailAndPassword(auth, email, password);
          if (dialog.open) dialog.close();
          toast("Login realizado! Biblioteca sincronizada na nuvem.");
        }
        form.reset();
      } catch (err) {
        setAuthMessage(friendlyAuthError(err), true);
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }

  if (resetBtn) {
    resetBtn.addEventListener("click", async () => {
      const email = ($("#auth-email")?.value || "").trim();
      if (!email) {
        setAuthMessage("Digite seu e-mail acima e clique novamente para receber o link de redefinição.", true);
        $("#auth-email")?.focus();
        return;
      }
      const ready = await ensureFirebase();
      if (!ready || !auth) {
        setAuthMessage("Serviço de login indisponível no momento.", true);
        return;
      }
      try {
        await sendPasswordResetEmail(auth, email);
        setAuthMessage("Enviamos um link de redefinição de senha para o seu e-mail.", false);
      } catch (err) {
        setAuthMessage(friendlyAuthError(err), true);
      }
    });
  }

  if (signOutBtn) {
    signOutBtn.addEventListener("click", async () => {
      if (!auth) return;
      try {
        await signOut(auth);
        if (dialog.open) dialog.close();
        toast("Você saiu da sua conta. Seus favoritos continuam salvos neste aparelho.");
      } catch (err) {
        setAuthMessage(friendlyAuthError(err), true);
      }
    });
  }

  // Abre a inicialização do Firebase ao clicar em Entrar (se ainda não inicializou em idle)
  document.addEventListener("click", (e) => {
    if (e.target.closest('button[commandfor="auth-dialog"]')) {
      ensureFirebase();
    }
  });
}

// Escuta mudanças locais nos favoritos para sincronizar automaticamente na nuvem
window.addEventListener("hub:favs-changed", (e) => {
  if (!currentUser || syncingFromCloud) return;
  const favs = (e && e.detail && Array.isArray(e.detail.favorites))
    ? e.detail.favorites
    : getLocalFavs();
  saveFavsToCloud(favs);
});

function bootAuth() {
  setupAuthDialog();
  updateAuthUI(null);
  // Inicializa Firebase imediatamente para manter auth pronto de forma síncrona no clique do pop-up OAuth
  ensureFirebase();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", bootAuth);
} else {
  bootAuth();
}
