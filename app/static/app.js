/* HAFIZTECH SPA — vanilla JS. All data comes from the live API (see API_CONTRACT.md). */
"use strict";

/* ---------------- helpers ---------------- */
const $ = (s, el) => (el || document).querySelector(s);
const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));
const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmtDate = (v) => { if (!v) return "—"; const d = new Date(v); return isNaN(d) ? esc(v) : d.toLocaleString("id-ID", {day:"2-digit",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit"}); };
const fmtDateOnly = (v) => { if (!v) return "—"; const d = new Date(v); return isNaN(d) ? esc(v) : d.toLocaleDateString("id-ID", {day:"2-digit",month:"short",year:"numeric"}); };
const fmtSize = (n) => { n = Number(n) || 0; if (n < 1024) return n + " B"; if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB"; return (n / (1024 * 1024)).toFixed(1) + " MB"; };
const initials = (email) => (email || "?").trim().slice(0, 2).toUpperCase();
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

const state = {
  token: localStorage.getItem("hafiztech_token") || "",
  user: null,
  route: { page: "owner", id: null },
  projects: [],
  unread: 0,
  promptsUnread: 0,
  pendingPopup: [],
  authConfig: null,
};

/* ---------------- API ---------------- */
async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { "Content-Type": "application/json", ...(state.token ? { Authorization: "Bearer " + state.token } : {}), ...(opts.headers || {}) },
  });
  if (res.status === 401) { logout(true); throw new Error("Unauthorized"); }
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (!res.ok) {
    const msg = data.detail || data.message || ("Request failed (" + res.status + ")");
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.status = res.status; err.data = data; throw err;
  }
  return data;
}
const apiGet = (p) => api(p);
const apiPost = (p, body) => api(p, { method: "POST", body: JSON.stringify(body || {}) });
/* POST multipart (attachment chatroom): JANGAN set Content-Type — browser
   yang mengisi boundary-nya. */
const apiPostForm = async (p, formData) => {
  const res = await fetch(p, {
    method: "POST",
    body: formData,
    headers: { ...(state.token ? { Authorization: "Bearer " + state.token } : {}) },
  });
  if (res.status === 401) { logout(true); throw new Error("Unauthorized"); }
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (!res.ok) {
    const msg = data.detail || data.message || ("Request failed (" + res.status + ")");
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.status = res.status; err.data = data; throw err;
  }
  return data;
};
const apiPut = (p, body) => api(p, { method: "PUT", body: JSON.stringify(body || {}) });
const apiDel = (p) => api(p, { method: "DELETE" });

function toast(msg, kind) {
  const root = $("#toast-root"); if (!root) return;
  const el = document.createElement("div");
  el.className = "toast" + (kind === "error" ? " err" : kind === "ok" ? " ok" : "");
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => el.remove(), 5200);
}
function apiErrorToast(err) { toast(err && err.message ? err.message : "Terjadi kesalahan", "error"); }

function openModal(html) {
  const root = $("#modal-root");
  root.innerHTML = '<div class="modal-backdrop" id="modal-backdrop"><div class="modal">' + html + "</div></div>";
  $("#modal-backdrop").addEventListener("click", (e) => { if (e.target.id === "modal-backdrop") closeModal(); });
}
function closeModal() { $("#modal-root").innerHTML = ""; }

/* confirm modal returning a Promise<boolean> */
function confirmDialog(title, body, okLabel) {
  return new Promise((resolve) => {
    openModal('<h3>' + esc(title) + '</h3><p class="muted mt8">' + body + '</p>' +
      '<div class="row mt16" style="justify-content:flex-end">' +
      '<button class="btn secondary" id="cf-no">Cancel</button>' +
      '<button class="btn danger" id="cf-yes">' + esc(okLabel || "Yes, proceed") + '</button></div>');
    $("#cf-no").onclick = () => { closeModal(); resolve(false); };
    $("#cf-yes").onclick = () => { closeModal(); resolve(true); };
  });
}

/* ---------------- icons (inline SVG) ---------------- */
const I = {
  home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/></svg>',
  plug: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 7V3M15 7V3M7 7h10v4a5 5 0 0 1-10 0V7zM12 16v5"/></svg>',
  template: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/></svg>',
  book: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5v14zM4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/></svg>',
  chat: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12a8 8 0 0 1-8 8H4l2-3a8 8 0 1 1 15-5z"/></svg>',
  cloud: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17.5 19a4.5 4.5 0 0 0 .4-9A7 7 0 0 0 4.3 12 3.5 3.5 0 0 0 6 19h11.5z"/></svg>',
  tool: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14.7 6.3a4.5 4.5 0 0 0-6 6L3 18l3 3 5.7-5.7a4.5 4.5 0 0 0 6-6L14 13l-3-3 3.7-3.7z"/></svg>',
  folder: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/></svg>',
  plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="M12 5v14M5 12h14"/></svg>',
  mail: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="m2 7 10 6L22 7"/></svg>',
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/></svg>',
  bell: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0"/></svg>',
  logo: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="2.4" fill="currentColor" stroke="none"/><circle cx="12" cy="4" r="1.8"/><circle cx="19" cy="16" r="1.8"/><circle cx="5" cy="16" r="1.8"/><path d="M12 6.5v3M12 14.4v0M10.6 10.8 6.6 14.6M13.4 10.8l4 3.8M7 16.5h10"/></svg>',
  robot: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="8" width="14" height="11" rx="2"/><path d="M12 8V4M8 4h8"/><circle cx="9" cy="13" r="1" fill="currentColor"/><circle cx="15" cy="13" r="1" fill="currentColor"/><path d="M9 17h6"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="m8.5 12.5 2.5 2.5 4.5-5"/></svg>',
  clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
};
const logoSvg = I.logo;

/* ---------------- auth / session ---------------- */
function logout(silent) {
  state.token = ""; state.user = null;
  localStorage.removeItem("hafiztech_token");
  if (!silent) apiPost("/api/auth/logout", {}).catch(() => {});
  render();
}
async function loadMe() {
  try { state.user = await apiGet("/api/auth/me"); } catch (e) { state.user = null; }
}
async function loadProjects() {
  try { const d = await apiGet("/api/projects"); state.projects = d.projects || []; }
  catch (e) { state.projects = []; }
}
async function loadUnread() {
  try { const d = await apiGet("/api/inbox"); state.unread = d.unread_count || 0; }
  catch (e) { state.unread = 0; }
}
async function loadPromptsUnread() {
  try { const d = await apiGet("/api/chatrooms"); state.promptsUnread = d.unread_total || 0; }
  catch (e) { state.promptsUnread = 0; }
}

/* Perbarui badge nav (Prompts/Messages) + titik bell TANPA me-render
   ulang halaman — dipakai setelah aksi baca/kirim supaya angka notif
   langsung sesuai jumlah sebenarnya. */
function refreshNavBadges() {
  const setBadge = (page, n) => {
    document.querySelectorAll(".nav-item").forEach(btn => {
      if ((btn.getAttribute("onclick") || "") !== "go('" + page + "')") return;
      let b = btn.querySelector(".badge");
      if (n > 0) {
        if (!b) { b = document.createElement("span"); b.className = "badge"; btn.appendChild(b); }
        b.textContent = n;
      } else if (b) b.remove();
    });
  };
  setBadge("prompts", state.promptsUnread || 0);
  setBadge("messages", state.unread || 0);
  document.querySelectorAll(".icon-btn").forEach(btn => {
    if ((btn.getAttribute("onclick") || "") !== "go('messages')") return;
    let d = btn.querySelector(".dot");
    if (state.unread > 0) {
      if (!d) { d = document.createElement("span"); d.className = "dot"; btn.appendChild(d); }
      d.textContent = state.unread;
    } else if (d) d.remove();
  });
}

/* ---------------- routing ---------------- */
function go(page, id) { document.body.classList.remove("nav-open"); state.route = { page, id: id || null }; render(); window.scrollTo(0, 0); }
window.go = go;

/* Toggle sidebar mobile (3 Des 2026): class di <body> supaya tetap
   berlaku walau renderShell() me-render ulang shell. */
function toggleNav(force) {
  if (force === true) document.body.classList.add("nav-open");
  else if (force === false) document.body.classList.remove("nav-open");
  else document.body.classList.toggle("nav-open");
}
window.toggleNav = toggleNav;

async function render() {
  const app = $("#app");
  if (!state.token) { renderLogin(app); return; }
  if (!state.user) { await loadMe(); if (!state.user) { renderLogin(app); return; } }
  // YouTube OAuth callback: ?youtube=connected / ?youtube=error (redirect dari Google)
  const ytParams = new URLSearchParams(location.search);
  const yt = ytParams.get("youtube");
  if (yt && !state._ytDone) {
    state._ytDone = true;
    history.replaceState({}, "", location.pathname);
    if (yt === "connected") toast("YouTube terhubung.", "ok");
    else toast("Gagal menghubungkan YouTube: " + (ytParams.get("reason") || "unknown") + ".", "error");
    state.route = { page: "connection", id: null };
  }
  // OAuth generik (Google gdrive/calendar/email, GitHub): ?connection=
  // connected|error&platform=<platform> (redirect dari Google/GitHub).
  const connState = ytParams.get("connection");
  if (connState && !state._connDone) {
    state._connDone = true;
    history.replaceState({}, "", location.pathname);
    const plat = ytParams.get("platform") || "Platform";
    if (connState === "connected") toast(plat + " terhubung.", "ok");
    else toast("Gagal menghubungkan " + plat + ": " + (ytParams.get("reason") || "unknown") + ".", "error");
    state.route = { page: "connection", id: null };
  }
  await Promise.all([loadProjects(), loadUnread(), loadPromptsUnread()]);
  renderShell(app);
  await renderPage();
  maybeShowOwnerPopup();
}

function renderShell(app) {
  const u = state.user || {};
  const r = state.route;
  const navItem = (page, icon, label, badge) =>
    '<button class="nav-item' + (r.page === page && (page !== "project" || true) ? (r.page === page ? " active" : "") : "") +
    '" onclick="go(\'' + page + '\')"><span class="ic">' + icon + '</span>' + esc(label) +
    (badge ? '<span class="badge">' + badge + '</span>' : "") + "</button>";
  const projItems = state.projects.map(p =>
    '<button class="nav-item' + (r.page === "project" && r.id === p.id ? " active" : "") +
    '" onclick="go(\'project\',\'' + esc(p.id) + '\')"><span class="ic">' + I.folder + '</span>' + esc(p.name) + "</button>").join("");
  app.innerHTML =
    '<div class="layout">' +
    '<div class="nav-overlay" onclick="toggleNav(false)"></div>' +
    '<aside class="sidebar">' +
      '<div class="logo"><span class="mark">' + logoSvg + '</span>HAFIZTECH</div>' +
      '<nav class="nav">' +
        navItem("owner", I.home, "Owner Space") +
        navItem("connection", I.plug, "Connection") +
        navItem("templates", I.template, "Project Templates") +
        navItem("bible", I.book, "Bible") +
        navItem("prompts", I.chat, "Prompts", state.promptsUnread > 0 ? state.promptsUnread : null) +
        navItem("provider", I.cloud, "Provider") +
        navItem("skills", I.tool, "Skill and Tool") +
        '<div class="nav-sep">Projects</div>' + projItems +
        '<button class="nav-item nav-add" onclick="go(\'add-project\')"><span class="ic">' + I.plus + '</span>Add New Project</button>' +
        navItem("messages", I.mail, "Messages", state.unread > 0 ? state.unread : null) +
      '</nav>' +
      '<div class="sidebar-user"><span class="avatar">' + esc(initials(u.email)) + '</span>' +
        '<div style="min-width:0;flex:1"><div style="font-weight:700;font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">' + esc(u.email || "") + '</div>' +
        '<div style="font-size:12px;color:#8b91ad">' + (u.is_owner ? "Owner" : "User") + '</div></div>' +
        '<button class="btn ghost" style="color:#c7cbe0" onclick="logout()" title="Logout">Logout</button>' +
      '</div>' +
    '</aside>' +
    '<main class="main">' +
      '<div class="topbar"><button class="icon-btn nav-toggle" onclick="toggleNav()" title="Menu">&#9776;</button><div class="spacer"></div>' +
        '<button class="icon-btn" onclick="openSearch()" title="Search">' + I.search + '</button>' +
        '<button class="icon-btn" onclick="go(\'messages\')" title="Menu Pesan">' + I.bell + (state.unread > 0 ? '<span class="dot">' + state.unread + '</span>' : "") + '</button>' +
        '<button class="user-chip" onclick="go(\'owner\')"><span class="avatar sm">' + esc(initials(u.email)) + '</span>' + esc(initials(u.email)) + '</button>' +
      '</div>' +
      '<div id="page"></div>' +
    '</main></div>';
}
window.logout = logout;

/* ---------------- global search ---------------- */
function openSearch() {
  const root = document.createElement("div");
  root.id = "search-overlay";
  root.innerHTML = '<div class="search-overlay" id="search-ov"><div class="search-panel">' +
    '<input id="global-search-input" placeholder="Search projects, bibles, chatrooms, logs..." autocomplete="off">' +
    '<div id="search-results" class="mt12"><p class="muted small">Ketik untuk mencari di seluruh sistem.</p></div></div></div>';
  document.body.appendChild(root);
  const input = $("#global-search-input");
  input.focus();
  const run = debounce(async () => {
    const q = input.value.trim();
    const box = $("#search-results");
    if (q.length < 2) { box.innerHTML = '<p class="muted small">Ketik minimal 2 karakter.</p>'; return; }
    box.innerHTML = '<p class="muted small">Mencari...</p>';
    try {
      const d = await apiGet("/api/search?q=" + encodeURIComponent(q));
      const res = d.results || [];
      if (!res.length) { box.innerHTML = '<p class="empty">Tidak ada hasil untuk "' + esc(q) + '".</p>'; return; }
      box.innerHTML = res.map(r => '<div class="search-result" data-type="' + esc(r.type) + '" data-id="' + esc(r.id) + '">' +
        '<span><b>' + esc(r.name) + '</b></span><span class="kbd-tag">' + esc(r.type) + '</span></div>').join("");
      $$(".search-result", box).forEach(el => el.onclick = () => {
        closeSearch();
        const t = el.dataset.type, id = el.dataset.id;
        if (t === "project") go("project", id);
        else if (t === "bible") go("bible", id);
        else if (t === "chatroom") go("prompts", id);
        else go("owner");
      });
    } catch (e) { box.innerHTML = '<p class="empty">Pencarian gagal: ' + esc(e.message) + '</p>'; }
  }, 350);
  input.addEventListener("input", run);
  $("#search-ov").addEventListener("click", (e) => { if (e.target.id === "search-ov") closeSearch(); });
  document.addEventListener("keydown", function escClose(e) { if (e.key === "Escape") { closeSearch(); document.removeEventListener("keydown", escClose); } });
}
function closeSearch() { const el = $("#search-overlay"); if (el) el.remove(); }
window.openSearch = openSearch;

/* ---------------- owner-message popup ---------------- */
async function maybeShowOwnerPopup() {
  if (state.pendingPopupShown) return;
  try {
    const d = await apiGet("/api/inbox/owner-messages");
    const pending = (d.messages || []).filter(m => !m.acked && (d.pending_popup || []).includes(m.id));
    if (!pending.length) return;
    state.pendingPopupShown = true;
    const m = pending[0];
    openModal('<h3>Pesan dari Owner</h3><p class="mt12">' + esc(m.body || "") + '</p>' +
      (m.link_url ? '<p class="mt8"><a href="' + esc(m.link_url) + '" target="_blank" rel="noopener">' + esc(m.button_label || m.link_url) + '</a></p>' : "") +
      '<button class="btn btn-block mt16" id="popup-ack">Sudah</button>');
    $("#popup-ack").onclick = async () => {
      try { await apiPost("/api/inbox/owner-messages/" + m.id + "/ack", {}); } catch (e) { apiErrorToast(e); }
      closeModal();
    };
  } catch (e) { /* non-fatal */ }
}

/* ---------------- login ---------------- */
function renderLogin(app) {
  const cfg = state.authConfig;
  app.innerHTML =
    '<div class="login-wrap"><div class="login-card">' +
    '<div class="login-logo"><span class="mark">' + logoSvg + '</span>HAFIZTECH</div>' +
    '<p class="muted">Masuk ke Owner Space Anda</p>' +
    '<div id="login-body" class="mt16">' +
      '<div class="field"><label>Email</label><input id="login-email" type="email" placeholder="nama@email.com" autocomplete="email"></div>' +
      '<div id="login-code-wrap" style="display:none" class="field"><label>Kode verifikasi</label><input id="login-code" type="text" inputmode="numeric" placeholder="6 digit kode" autocomplete="one-time-code"></div>' +
      '<div id="login-msg"></div>' +
      '<button class="btn btn-block" id="login-btn">Request Code</button>' +
      '<div id="login-oauth" class="mt16"></div>' +
      '<div id="login-direct" class="mt16"></div>' +
      (cfg && cfg.registration_contact ? '<p class="muted small mt16">Belum terdaftar? Hubungi: ' + esc(cfg.registration_contact) + '</p>' : "") +
    '</div></div></div>';
  const emailEl = $("#login-email"), codeEl = $("#login-code"), btn = $("#login-btn"), msg = $("#login-msg");
  const setMsg = (html, kind) => { msg.innerHTML = html ? '<div class="alert ' + (kind || "blue") + '">' + html + "</div>" : ""; };
  const renderOAuth = () => {
    const wrap = $("#login-oauth"); if (!wrap) return;
    const c = state.authConfig;
    if (!c) return;
    if (c.oauth_configured) {
      wrap.innerHTML = '<div class="divider">atau</div><button class="oauth-btn" id="oauth-btn"><img src="https://www.google.com/favicon.ico" alt="">Continue with Google</button>';
      $("#oauth-btn").onclick = async () => {
        try { const d = await apiGet("/api/auth/oauth/google"); if (d.auth_url) window.location.href = d.auth_url; }
        catch (e) { apiErrorToast(e); }
      };
    } else {
      wrap.innerHTML = '<div class="divider">atau</div><button class="oauth-btn" disabled title="Google OAuth belum dikonfigurasi">Continue with Google</button>' +
        '<p class="muted small mt8" style="text-align:center">Login Google belum tersedia — OAuth belum dikonfigurasi di server.</p>';
    }
  };
  const renderDirectLogin = () => {
    const wrap = $("#login-direct"); if (!wrap) return;
    const c = state.authConfig;
    if (!c || !c.direct_login_available) { wrap.innerHTML = ""; return; }
    wrap.innerHTML = '<div class="divider">atau</div><button class="btn btn-block ghost" id="direct-login-btn">Masuk langsung (sementara)</button>' +
      '<p class="muted small mt8" style="text-align:center">Sementara — tanpa kode email, hanya untuk owner, sampai SMTP aktif.</p>';
    $("#direct-login-btn").onclick = async () => {
      const email = emailEl.value.trim();
      if (!email) { setMsg("Masukkan alamat email Anda.", "amber"); return; }
      setMsg("Masuk langsung...", "blue");
      try {
        const d = await apiPost("/api/auth/direct-login", { email });
        state.token = d.token; localStorage.setItem("hafiztech_token", d.token);
        state.user = d.account || null;
        render();
      } catch (e) { setMsg("Gagal: " + esc(e.message), "red"); }
    };
  };
  if (!cfg) {
    apiGet("/api/auth/config").then(c => { state.authConfig = c; renderOAuth(); renderDirectLogin(); }).catch(() => { state.authConfig = { smtp_configured: false, oauth_configured: false }; renderOAuth(); renderDirectLogin(); });
  } else { renderOAuth(); renderDirectLogin(); }
  // OAuth callback: ?code= in URL
  const params = new URLSearchParams(location.search);
  const oauthCode = params.get("code");
  if (oauthCode && !state._oauthDone) {
    state._oauthDone = true;
    setMsg("Memverifikasi login Google...", "blue");
    apiGet("/api/auth/oauth/google/callback?code=" + encodeURIComponent(oauthCode)).then(d => {
      state.token = d.token; localStorage.setItem("hafiztech_token", d.token);
      history.replaceState({}, "", location.pathname);
      render();
    }).catch(e => setMsg("Login Google gagal: " + esc(e.message), "red"));
  }
  let codeRequested = false;
  btn.onclick = async () => {
    const email = emailEl.value.trim();
    if (!email) { setMsg("Masukkan alamat email Anda.", "amber"); return; }
    btn.disabled = true;
    try {
      if (!codeRequested) {
        const d = await apiPost("/api/auth/request-code", { email });
        if (d.smtp_configured === false) {
          setMsg("SMTP belum dikonfigurasi di server, jadi kode tidak bisa dikirim lewat email. " + esc(d.message || "Minta owner untuk mengkonfigurasi SMTP, atau gunakan login Google bila tersedia."), "amber");
        } else if (d.sent) {
          setMsg("Kode verifikasi telah dikirim ke <b>" + esc(email) + "</b>. " + esc(d.message || ""), "green");
        } else {
          setMsg(esc(d.message || "Kode tidak terkirim."), "amber");
        }
        if (d.dev_code) setMsg(msg.innerHTML + '<br><span class="mono">Dev code: ' + esc(d.dev_code) + "</span>", "blue");
        $("#login-code-wrap").style.display = "block";
        btn.textContent = "Verify Code";
        codeRequested = true;
      } else {
        const code = codeEl.value.trim();
        if (!code) { setMsg("Masukkan kode verifikasi.", "amber"); return; }
        const d = await apiPost("/api/auth/verify-code", { email, code });
        state.token = d.token; localStorage.setItem("hafiztech_token", d.token);
        state.user = d.account || null;
        render();
      }
    } catch (e) {
      setMsg("Gagal: " + esc(e.message), "red");
    } finally { btn.disabled = false; }
  };
  codeEl.addEventListener("keydown", (e) => { if (e.key === "Enter") btn.click(); });
  emailEl.addEventListener("keydown", (e) => { if (e.key === "Enter") btn.click(); });
}

/* ---------------- page router ---------------- */
async function renderPage() {
  const page = $("#page"); if (!page) return;
  const r = state.route;
  page.innerHTML = '<p class="muted">Loading...</p>';
  try {
    if (r.page === "owner") await pageOwner(page);
    else if (r.page === "connection") await pageConnection(page);
    else if (r.page === "templates") await pageTemplates(page);
    else if (r.page === "bible") await pageBible(page, r.id);
    else if (r.page === "prompts") await pagePrompts(page, r.id);
    else if (r.page === "provider") await pageProvider(page);
    else if (r.page === "skills") await pageSkills(page);
    else if (r.page === "project") await pageProject(page, r.id);
    else if (r.page === "add-project") await pageAddProject(page);
    else if (r.page === "messages") await pageMessages(page);
    else await pageOwner(page);
  } catch (e) {
    if (e && e.message === "Unauthorized") return;
    page.innerHTML = '<div class="alert red">Gagal memuat halaman: ' + esc(e.message) + '</div><button class="btn" onclick="renderPage()">Retry</button>';
  }
}
window.renderPage = renderPage;

const pageHead = (title, sub, extra) =>
  '<div class="page-head"><div class="space-between"><div><h1>' + esc(title) + '</h1><p class="subtitle">' + esc(sub || "") + '</p></div>' +
  (extra || "") + "</div></div>";

/* ================= OWNER SPACE ================= */
async function pageOwner(page) {
  const [ov, ac, onb, gt, users, actLog, loginLog, notif] = await Promise.all([
    apiGet("/api/owner/overview").catch(e => { throw e; }),
    apiGet("/api/owner/action-center").catch(() => ({ items: [] })),
    apiGet("/api/owner/onboarding").catch(() => ({ steps: [], done: 0, total: 0 })),
    apiGet("/api/owner/global-toggle").catch(() => ({ automation_global: false })),
    apiGet("/api/owner/users").catch(() => ({ users: [], invites: [] })),
    apiGet("/api/owner/activity-log").catch(() => ({ activity_log: [] })),
    apiGet("/api/owner/login-log").catch(() => ({ login_log: [] })),
    apiGet("/api/owner/notifications").catch(() => ({})),
  ]);
  const projects = ov.projects || [];
  const statCard = (icon, label, num, sub) =>
    '<div class="stat-card"><div class="stat-ic">' + icon + '</div><div class="stat-label">' + esc(label) + '</div>' +
    '<div class="stat-num">' + esc(num) + '</div><div class="stat-sub">' + esc(sub || "") + "</div></div>";
  const rows = projects.map(p => {
    const pct = Math.round((p.progress || 0) * 100) / 100;
    const prog = typeof p.progress === "number" ? (p.progress <= 1 ? Math.round(p.progress * 100) : Math.round(p.progress)) : 0;
    const missing = (p.missing || []).join(", ");
    const cls = p.status === "active" ? "green" : p.status === "archived" ? "gray" : "amber";
    return "<tr><td><b>" + esc(p.name) + "</b></td><td><span class=\"pill " + cls + "\">" + esc(p.status || "—") + "</span></td>" +
      "<td>" + fmtDate(p.updated_at) + "</td><td><div class=\"row\"><div class=\"progress\"><i style=\"width:" + prog + "%\"></i></div><b>" + prog + "%</b></div></td>" +
      "<td>" + (typeof p.readiness_score === "number" ? '<span class="pill ' + (p.ready ? "green" : "amber") + '">' + esc(p.readiness_score) + "</span>" : "—") + "</td>" +
      "<td class=\"muted\">" + (missing ? esc(missing) : "—") + "</td>" +
      "<td><button class=\"btn ghost sm\" onclick=\"go('project','" + esc(p.id) + "')\">Open</button></td></tr>";
  }).join("");
  const items = ac.items || [];
  const verifiedItems = ac.verified || [];
  const actionRow = (it, showComplete) =>
    '<div class="list-item"><div class="space-between"><div><b>' + esc(it.title) + '</b>' +
    (it.risk ? ' <span class="pill ' + (it.risk === "high" ? "red" : it.risk === "medium" ? "amber" : "blue") + '">' + esc(it.risk) + "</span>" : "") +
    (it.source ? ' <span class="kbd-tag">' + esc(it.source) + "</span>" : "") +
    '<div class="muted small">' + esc(it.why || "") + (it.deadline ? " · Deadline: " + esc(it.deadline) : "") + '</div>' +
    (it.steps ? '<div class="small mt8"><b>Yang harus dilakukan:</b> ' + esc(Array.isArray(it.steps) ? it.steps.join(" → ") : it.steps) + "</div>" : "") +
    (it.status === "needs_attention" ? '<div class="small" style="color:var(--red)">Needs attention — verifikasi gagal, masih terbuka.</div>' : "") +
    '</div><div class="row">' +
    (it.target ? '<button class="btn secondary sm" data-ac-open="' + encodeURIComponent(JSON.stringify(it.target)) + '">Open</button>' : "") +
    (showComplete ? '<button class="btn sm" data-ac="' + esc(it.id) + '">Complete</button>' : '<span class="pill green">VERIFIED</span>') +
    (it.source === "stored" && showComplete ? '<button class="btn ghost sm" style="color:var(--red)" data-ac-cancel="' + esc(it.id) + '">Batalkan</button>' : "") +
    "</div></div></div>";
  const actionHtml = items.length ? items.map(it => actionRow(it, true)).join("")
    : '<p class="empty">Tidak ada aksi tertunda. Semua sistem berjalan baik.</p>';
  const verifiedHtml = verifiedItems.length ? verifiedItems.map(it => actionRow(it, false)).join("") : "";
  const steps = onb.steps || [];
  const stepsHtml = steps.map(s =>
    '<div class="check"><span class="box ' + (s.done ? "done" : "todo") + '">' + (s.done ? "✓" : "") + "</span>" +
    '<div><b>' + esc(s.label) + '</b><div class="muted small">' + esc(s.done ? "Completed ✓" : (s.hint || "Pending")) + "</div></div>" +
    (s.done ? "" : '<button class="btn ghost sm" style="margin-left:auto" data-onb="' + esc(s.step) + '">Mark done</button>') + "</div>").join("");
  const usersHtml = (users.users || []).map(u =>
    '<tr><td>' + esc(u.email) + '</td><td>' + (u.is_owner ? '<span class="pill green">Owner</span>' : '<span class="pill gray">User</span>') + "</td>" +
    "<td>" + fmtDate(u.created_at) + "</td><td>" + fmtDate(u.last_login_at) + "</td>" +
    '<td><button class="btn ghost sm" data-login-hist="' + esc(u.id) + '">Login history</button> ' +
    '<button class="btn ghost sm" data-msg-user="' + esc(u.id) + '" data-msg-email="' + esc(u.email) + '">Send message</button></td></tr>').join("");
  const logRows = (arr, cols) => (arr || []).slice(0, 15).map(x => {
    if (typeof x !== "object" || x === null) return "<tr><td>" + esc(String(x)) + "</td></tr>";
    return "<tr>" + cols.map(c => "<td>" + esc(x[c] == null ? "—" : (typeof x[c] === "object" ? JSON.stringify(x[c]) : String(x[c]))) + "</td>").join("") + "</tr>";
  }).join("");
  page.innerHTML =
    pageHead("Owner Space", "Rangkuman semua project", '<button class="btn" onclick="go(\'add-project\')">+ New Project</button>') +
    '<div class="grid grid4">' +
    statCard(I.folder, "Total Projects", ov.total_projects ?? projects.length, "") +
    statCard(I.robot, "Active Agents", ov.active_agents ?? "—", "") +
    statCard(I.check, "Tasks Completed", ov.tasks_completed ?? "—", "") +
    statCard(I.clock, "Scheduled Jobs", ov.scheduled_jobs ?? "—", "") +
    "</div>" +
    '<div class="grid grid4 mt16">' +
    statCard(I.mail, "Unread Messages", ov.unread_messages ?? state.unread, "") +
    statCard(I.search, "Total Views", ov.total_views ?? "—", "") +
    statCard(I.check, "Total Likes", ov.total_likes ?? "—", "") +
    statCard(I.plus, "Total Posts", ov.total_posts ?? "—", "") +
    "</div>" +
    '<div class="two-col mt16"><div class="card"><div class="space-between"><h2>Project Summary</h2></div>' +
    '<div style="overflow-x:auto"><table><thead><tr><th>Project Name</th><th>Status</th><th>Last Updated</th><th>Progress</th><th>Readiness</th><th>Missing</th><th></th></tr></thead><tbody>' +
    (rows || '<tr><td colspan="7"><p class="empty">Belum ada project.</p></td></tr>') + "</tbody></table></div></div>" +
    '<div><div class="card"><h3>Action Center</h3><p class="muted small mb8">Hal yang perlu perhatian Anda — muncul otomatis dari kondisi sistem & project.</p>' + actionHtml +
    (verifiedHtml ? '<h3 class="mt16 mb8">Terverifikasi</h3>' + verifiedHtml : "") +
    '</div>' +
    '<div class="card mt16"><div id="oc-onb"></div>' +
    '<h3 class="mt16 mb8">Project Checklists</h3><p class="muted small">Checklist tiap project (dihitung dari state nyata — klik project untuk melihat rinciannya).</p><div id="oc-projects"></div>' +
    '<button class="btn secondary btn-block mt12" onclick="go(\'add-project\')">Continue Setup →</button></div></div></div>' +
    '<div class="grid grid2 mt16">' +
    '<div class="card"><h3>Global Automation</h3><p class="muted small">Mengaktifkan atau menonaktifkan semua otomasi di semua project.</p>' +
    '<div class="row mt12"><button class="toggle' + (gt.automation_global ? " on" : "") + '" id="global-toggle" aria-label="Global automation toggle"></button>' +
    "<span><b>" + (gt.automation_global ? "ON" : "OFF") + "</b></span></div>" +
    '<p class="muted small mt8">Klik sekali untuk meminta konfirmasi, klik lagi untuk mengonfirmasi perubahan.</p>' +
    '<div id="global-toggle-msg" class="mt8"></div></div>' +
    '<div class="card"><h3>User Management</h3><p class="muted small">Undang pengguna baru dan kirim pesan ke pengguna.</p>' +
    '<div class="row mt12"><input id="invite-email" type="email" placeholder="email@contoh.com"><button class="btn" id="invite-btn">Invite</button></div>' +
    '<div id="invite-msg" class="mt8"></div>' +
    '<div style="overflow-x:auto" class="mt8"><table><thead><tr><th>Email</th><th>Role</th><th>Created</th><th>Last Login</th><th></th></tr></thead><tbody>' +
    (usersHtml || '<tr><td colspan="5"><p class="empty">Belum ada pengguna.</p></td></tr>') + "</tbody></table></div>" +
    ((users.invites && users.invites.length) ? '<p class="muted small mt8">Pending invites: ' + esc(users.invites.map(i => i.email || i).join(", ")) + "</p>" : "") +
    '<div id="user-detail" class="mt12"></div></div></div>' +
    '<div class="card mt16"><h3>Notifications</h3><p class="muted small">Pesan leader level urgent diteruskan ke WhatsApp dan/atau email, supaya tidak terlewat saat Anda tidak membuka dashboard. Pesan biasa (info) tetap hanya di Menu Pesan. Satu pesan yang sama hanya diteruskan sekali per 24 jam per kanal.</p>' +
    '<div class="grid grid2 mt12">' +
    '<div><div class="row"><button class="toggle' + (notif.forward_whatsapp ? " on" : "") + '" id="notif-wa-toggle" aria-label="WhatsApp notifications toggle"></button><span><b>WhatsApp</b></span></div>' +
    '<p class="muted small mt8">Kirim lewat GoWA ke nomor di bawah.</p></div>' +
    '<div><div class="row"><button class="toggle' + (notif.forward_email ? " on" : "") + '" id="notif-email-toggle" aria-label="Email notifications toggle"></button><span><b>Email</b></span></div>' +
    '<p class="muted small mt8">Kirim ke email akun owner.</p></div></div>' +
    '<div class="form-grid mt12">' +
    '<div class="field"><label>WhatsApp Number</label><input id="notif-number" placeholder="6289655455661" value="' + esc(notif.notify_whatsapp_number || "") + '"></div>' +
    '<div class="field"><label>GoWA Base URL</label><input id="notif-gowa-url" placeholder="https://whatsapp.masyamin.biz.id" value="' + esc(notif.gowa_base_url || "") + '"></div>' +
    '<div class="field"><label>GoWA Device ID</label><input id="notif-gowa-device" placeholder="6285291916565@s.whatsapp.net" value="' + esc(notif.gowa_device_id || "") + '"></div>' +
    '<div class="field"><label>GoWA Username</label><input id="notif-gowa-user" placeholder="" value="' + esc(notif.gowa_username || "") + '"></div>' +
    '<div class="field"><label>GoWA Password</label><input id="notif-gowa-pass" type="password" placeholder="' + (notif.gowa_password_set ? "Sudah terisi — kosongkan bila tidak diubah" : "Belum diisi") + '"></div>' +
    '</div>' +
    '<div class="row mt12"><button class="btn" id="notif-save">Save</button><button class="btn secondary" id="notif-test-wa">Test WhatsApp</button><button class="btn secondary" id="notif-test-email">Test Email</button></div>' +
    '<div id="notif-msg" class="mt8"></div></div>' +
    '<div class="grid grid2 mt16">' +
    '<div class="card"><h3>Activity Log</h3><div style="overflow-x:auto;max-height:320px;overflow-y:auto"><table><tbody>' +
    (logRows(actLog.activity_log, Object.keys((actLog.activity_log || [{}])[0] || {}).slice(0, 4)) || '<tr><td><p class="empty">Tidak ada aktivitas.</p></td></tr>') +
    "</tbody></table></div></div>" +
    '<div class="card"><h3>Login Log</h3><div style="overflow-x:auto;max-height:320px;overflow-y:auto"><table><tbody>' +
    (logRows(loginLog.login_log, Object.keys((loginLog.login_log || [{}])[0] || {}).slice(0, 4)) || '<tr><td><p class="empty">Tidak ada login tercatat.</p></td></tr>') +
    "</tbody></table></div></div></div>";

  // Action Center complete — SEMUA id terhitung (conn-, sched-,
  // conflict-, prov-, appr-, task-, ready-) ke /resolve; hanya id
  // numerik (stored) ke /complete. Tidak ada pembuatan manual.
  $$("[data-ac]", page).forEach(b => b.onclick = async () => {
    const id = b.dataset.ac;
    b.disabled = true;
    try {
      const isComputed = /^(conn|sched|conflict|prov|appr|task|ready)-/.test(String(id));
      const d = isComputed
        ? await apiPost("/api/owner/action-center/" + encodeURIComponent(id) + "/resolve", {})
        : await apiPost("/api/owner/action-center/" + encodeURIComponent(id) + "/complete", {});
      toast(d.message || ("Item " + (d.status || "selesai") + "."), "ok");
      renderPage();
    } catch (e) { apiErrorToast(e); b.disabled = false; }
  });
  // Action Center "Open" — tombol ke halaman penyelesaian (10 Des 2026):
  // target = {page, id?, tab?} dari API; tab project disetel dulu supaya
  // langsung membuka tab Tasks/Scheduler/Overview yang tepat.
  $$("[data-ac-open]", page).forEach(b => b.onclick = () => {
    try {
      const t = JSON.parse(decodeURIComponent(b.dataset.acOpen));
      if (t.tab) state.projectTab = t.tab;
      go(t.page, t.id || null);
    } catch (e) { toast("Tujuan tidak valid.", "error"); }
  });
  // Action Center cancel — hanya item stored; item terhitung tidak bisa
  // dihapus (cara menghilangkannya: perbaiki kondisi penyebabnya).
  $$("[data-ac-cancel]", page).forEach(b => b.onclick = async () => {
    try { await apiDel("/api/owner/action-center/" + encodeURIComponent(b.dataset.acCancel)); toast("Aksi dibatalkan.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  // Onboarding checklist — expand/collapse seperti Project Checklists
  // (3 Des 2026): default tertutup, klik baris untuk membuka, tombol
  // "Show less" untuk menutup. State di `state` supaya tidak hilang saat
  // renderPage() me-render ulang. Binding "Mark done" ikut di sini supaya
  // tetap terikat tiap re-render section.
  if (state.ownerOnbExpanded === undefined) state.ownerOnbExpanded = false;
  const renderOnbSection = () => {
    const el = $("#oc-onb", page);
    if (!el) return;
    const open = !!state.ownerOnbExpanded;
    const count = (onb.done || 0) + " of " + (onb.total || steps.length) + " selesai";
    el.innerHTML =
      '<div class="list-item" data-onb-toggle style="cursor:pointer"><div class="space-between"><div><b>Checklist — Onboarding Wizard Progress</b> <span class="muted small">' + count + "</span></div>" +
      "<span>" + (open ? "▾" : "▸") + "</span></div></div>" +
      (open ? '<div class="mt8">' + stepsHtml +
        '<div class="row mt8"><button class="btn ghost sm" data-onb-less>Show less</button></div></div>' : "");
    $$("[data-onb-toggle]", el).forEach(b => b.onclick = () => { state.ownerOnbExpanded = !state.ownerOnbExpanded; renderOnbSection(); });
    $$("[data-onb-less]", el).forEach(b => b.onclick = () => { state.ownerOnbExpanded = false; renderOnbSection(); });
    $$("[data-onb]", el).forEach(b => b.onclick = async () => {
      try { await apiPost("/api/owner/onboarding/" + encodeURIComponent(b.dataset.onb) + "/done", {}); toast("Step selesai.", "ok"); renderPage(); }
      catch (e) { apiErrorToast(e); }
    });
  };
  renderOnbSection();
  // Project Checklists (tambahan 12): daftar project yang bisa di-expand.
  // State expand + cache checklist disimpan di `state` (module-level)
  // supaya tidak hilang saat renderPage() me-render ulang halaman.
  // Checklist diambil LAZY saat expand (GET /api/projects/{id}/checklist
  // yang sudah ada) dan di-cache selama halaman ini — expand kedua tidak
  // fetch ulang. Tampilan read-only: item jadi done otomatis dari state
  // nyata, tidak ada Mark done di sini.
  if (!state.ownerChecklists) state.ownerChecklists = {};
  if (!state.ownerExpanded) state.ownerExpanded = {};
  const ocDetailHtml = (pid) => {
    const cached = state.ownerChecklists[pid];
    if (!cached) return '<p class="muted small">Memuat…</p>';
    if (cached.error) return '<p class="small" style="color:var(--red)">Gagal memuat checklist: ' + esc(cached.error) + "</p>" +
      '<div class="row"><button class="btn ghost sm" data-oc-less="' + esc(pid) + '">Show less</button></div>';
    const items = (cached.checklist || []).map(c =>
      '<div class="check"><span class="box ' + (c.done ? "done" : "todo") + '">' + (c.done ? "✓" : "") + "</span>" +
      "<div><b>" + esc(c.label) + "</b></div></div>").join("");
    return (items || '<p class="empty">Checklist kosong.</p>') +
      '<p class="muted small">' + (cached.done || 0) + " of " + (cached.total || (cached.checklist || []).length) + " selesai</p>" +
      '<div class="row"><button class="btn sm" onclick="go(\'project\',\'' + esc(pid) + '\')">Open project</button>' +
      '<button class="btn ghost sm" data-oc-less="' + esc(pid) + '">Show less</button></div>';
  };
  const ocSectionHtml = () => {
    if (!projects.length) return '<p class="empty">Belum ada project.</p>';
    return projects.map(p => {
      const prog = typeof p.progress === "number" ? (p.progress <= 1 ? Math.round(p.progress * 100) : Math.round(p.progress)) : 0;
      const cached = state.ownerChecklists[p.id];
      const txt = cached && !cached.error ? cached.done + " of " + cached.total + " selesai" : prog + "%";
      const open = !!state.ownerExpanded[p.id];
      return '<div class="list-item" data-oc-toggle="' + esc(p.id) + '" style="cursor:pointer"><div class="space-between"><div><b>' + esc(p.name) + "</b> " +
        '<span class="muted small">' + txt + '</span><div class="row"><div class="progress"><i style="width:' + prog + '%"></i></div></div></div>' +
        "<span>" + (open ? "▾" : "▸") + "</span></div></div>" +
        (open ? '<div class="mt8">' + ocDetailHtml(p.id) + "</div>" : "");
    }).join("");
  };
  const renderOcSection = () => {
    const el = $("#oc-projects", page);
    if (!el) return;
    el.innerHTML = ocSectionHtml();
    $$("[data-oc-toggle]", el).forEach(b => b.onclick = async () => {
      const pid = Number(b.dataset.ocToggle);
      const willOpen = !state.ownerExpanded[pid];
      state.ownerExpanded[pid] = willOpen;
      if (willOpen && !state.ownerChecklists[pid]) {
        renderOcSection();
        try {
          const d = await apiGet("/api/projects/" + encodeURIComponent(pid) + "/checklist");
          state.ownerChecklists[pid] = d;
        } catch (e) {
          state.ownerChecklists[pid] = { error: (e && e.detail) || "tidak bisa memuat" };
        }
      }
      renderOcSection();
    });
    $$("[data-oc-less]", el).forEach(b => b.onclick = () => {
      state.ownerExpanded[Number(b.dataset.ocLess)] = false;
      renderOcSection();
    });
  };
  renderOcSection();
  // Global toggle double-confirm
  let gtArmed = false, gtTimer = null;
  const gtBtn = $("#global-toggle", page);
  if (gtBtn) gtBtn.onclick = async () => {
    const target = !gt.automation_global;
    const msgEl = $("#global-toggle-msg", page);
    if (!gtArmed) {
      gtArmed = true;
      msgEl.innerHTML = '<div class="alert amber">Klik sekali lagi untuk mengonfirmasi: ubah Global Automation menjadi <b>' + (target ? "ON" : "OFF") + "</b>.</div>";
      gtTimer = setTimeout(() => { gtArmed = false; msgEl.innerHTML = ""; }, 10000);
      return;
    }
    clearTimeout(gtTimer); gtArmed = false;
    try {
      const d = await apiPost("/api/owner/global-toggle", { enabled: target, confirm: true });
      if (d.requires_double_confirm) { msgEl.innerHTML = '<div class="alert amber">Konfirmasi ganda diperlukan dari server. Klik lagi.</div>'; gtArmed = true; return; }
      gt.automation_global = d.automation_global;
      toast("Global Automation " + (d.automation_global ? "ON" : "OFF") + ".", "ok");
      renderPage();
    } catch (e) { apiErrorToast(e); }
  };
  // Invite
  $("#invite-btn", page).onclick = async () => {
    const email = $("#invite-email", page).value.trim();
    if (!email) { toast("Masukkan email.", "error"); return; }
    try { const d = await apiPost("/api/owner/users/invite", { email }); $("#invite-msg", page).innerHTML = '<div class="alert green">Undangan dikirim: ' + esc(d.invited || email) + "</div>"; renderPage(); }
    catch (e) { apiErrorToast(e); }
  };
  // Notifications (6 Des 2026) — toggle lokal, tersimpan saat Save.
  let notifWa = !!notif.forward_whatsapp, notifEmail = !!notif.forward_email;
  const syncNotifToggles = () => {
    const w = $("#notif-wa-toggle", page), e = $("#notif-email-toggle", page);
    if (w) w.classList.toggle("on", notifWa);
    if (e) e.classList.toggle("on", notifEmail);
  };
  const nwt = $("#notif-wa-toggle", page);
  if (nwt) nwt.onclick = () => { notifWa = !notifWa; syncNotifToggles(); };
  const net = $("#notif-email-toggle", page);
  if (net) net.onclick = () => { notifEmail = !notifEmail; syncNotifToggles(); };
  const nSave = $("#notif-save", page);
  if (nSave) nSave.onclick = async () => {
    const msgEl = $("#notif-msg", page);
    const pass = $("#notif-gowa-pass", page).value;
    const body = {
      forward_whatsapp: notifWa, forward_email: notifEmail,
      notify_whatsapp_number: $("#notif-number", page).value.trim(),
      gowa_base_url: $("#notif-gowa-url", page).value.trim(),
      gowa_device_id: $("#notif-gowa-device", page).value.trim(),
      gowa_username: $("#notif-gowa-user", page).value.trim(),
    };
    if (pass) body.gowa_password = pass;
    try {
      const d = await apiPut("/api/owner/notifications", body);
      $("#notif-gowa-pass", page).value = "";
      $("#notif-gowa-pass", page).placeholder = d.gowa_password_set ? "Sudah terisi — kosongkan bila tidak diubah" : "Belum diisi";
      msgEl.innerHTML = '<div class="alert green">Pengaturan notifikasi disimpan.</div>';
    } catch (e) { apiErrorToast(e); }
  };
  const notifTest = async (channel, btnLabel) => {
    const msgEl = $("#notif-msg", page);
    msgEl.innerHTML = '<div class="alert">Mengirim pesan test ' + esc(btnLabel) + '…</div>';
    try {
      const d = await apiPost("/api/owner/notifications/test", { channel });
      msgEl.innerHTML = '<div class="alert green">Test ' + esc(btnLabel) + ' terkirim' + (d.detail ? ": " + esc(d.detail) : ".") + "</div>";
    } catch (e) {
      msgEl.innerHTML = '<div class="alert red">Test ' + esc(btnLabel) + ' gagal: ' + esc((e && e.detail) || "tidak diketahui") + "</div>";
    }
  };
  const nTestWa = $("#notif-test-wa", page);
  if (nTestWa) nTestWa.onclick = () => notifTest("whatsapp", "WhatsApp");
  const nTestEmail = $("#notif-test-email", page);
  if (nTestEmail) nTestEmail.onclick = () => notifTest("email", "Email");
  // Login history + send message
  $$("[data-login-hist]", page).forEach(b => b.onclick = async () => {
    try {
      const d = await apiGet("/api/owner/users/" + encodeURIComponent(b.dataset.loginHist) + "/login-history");
      const h = d.login_history || [];
      $("#user-detail", page).innerHTML = '<h3 class="mt8">Login History</h3>' + (h.length
        ? "<ul class=\"mt8\">" + h.slice(0, 10).map(x => "<li class=\"small\">" + esc(typeof x === "object" ? JSON.stringify(x) : String(x)) + "</li>").join("") + "</ul>"
        : '<p class="muted small">Tidak ada riwayat login.</p>');
    } catch (e) { apiErrorToast(e); }
  });
  $$("[data-msg-user]", page).forEach(b => b.onclick = () => {
    openModal('<h3>Send Message</h3><p class="muted small">Kepada: ' + esc(b.dataset.msgEmail) + '</p>' +
      '<div class="field mt12"><label>Pesan</label><textarea id="um-body" rows="4" placeholder="Tulis pesan..."></textarea></div>' +
      '<div class="form-grid"><div class="field"><label>Link URL (opsional)</label><input id="um-link" placeholder="https://..."></div>' +
      '<div class="field"><label>Button Label (opsional)</label><input id="um-label" placeholder="Buka"></div></div>' +
      '<div class="row" style="justify-content:flex-end"><button class="btn secondary" onclick="closeModal()">Cancel</button><button class="btn" id="um-send">Send</button></div>');
    $("#um-send").onclick = async () => {
      const body = $("#um-body").value.trim();
      if (!body) { toast("Pesan tidak boleh kosong.", "error"); return; }
      try {
        await apiPost("/api/owner/users/" + encodeURIComponent(b.dataset.msgUser) + "/message",
          { body, link_url: $("#um-link").value.trim() || undefined, button_label: $("#um-label").value.trim() || undefined });
        closeModal(); toast("Pesan terkirim.", "ok");
      } catch (e) { apiErrorToast(e); }
    };
  });
}

/* ================= CONNECTION ================= */
/* Panduan koneksi YouTube (3 Des 2026): dipakai modal + Add New
   Connection (langkah Cookie), bukan lagi kartu YouTube. */
const YT_GUIDE_HTML =
  '<div class="mt12"><b>Cara mendapatkan API Key</b><ol class="small mt8" style="padding-left:20px">' +
  '<li>Buka <b>console.cloud.google.com</b> → buat/pilih project.</li>' +
  '<li>APIs &amp; Services → Library → cari <b>YouTube Data API v3</b> → Enable.</li>' +
  '<li>Credentials → Create Credentials → <b>API key</b> → salin.</li>' +
  '<li>(Disarankan) batasi key: API restrictions → YouTube Data API v3 saja.</li>' +
  '<li>Tempel di atas → Simpan &amp; Verifikasi.</li></ol>' +
  '<p class="muted small">Key hanya melihat video <b>Publik/Tidak publik</b>; video <b>Pribadi</b> butuh Cookie. Kuota gratis 10.000 unit/hari.</p>' +
  '<b>Cara mendapatkan Cookie</b><ol class="small mt8" style="padding-left:20px">' +
  '<li>Di browser yang sudah login YouTube (akun pemilik channel), buka <b>youtube.com</b>.</li>' +
  '<li>Pasang ekstensi <b>Get cookies.txt LOCALLY</b> → klik ekstensi → Export → salin seluruh isi file.<br>' +
  '<span class="muted">— atau lewat DevTools: F12 → Network → refresh → klik request youtube.com → Headers → salin seluruh isi "Cookie".</span></li>' +
  '<li>Tempel di atas → Simpan &amp; Verifikasi.</li></ol>' +
  '<p class="muted small">Cookie = kunci akun penuh, jangan dibagikan. Bila logout/ganti password, cookie mati — tempel ulang dan verifikasi lagi.</p></div>';

/* Panduan Cookie GENERIK (3 Des 2026): dipakai semua platform selain
   YouTube — panduan khusus YouTube tetap di YT_GUIDE_HTML. */
const COOKIE_GUIDE_HTML =
  '<div class="mt12"><b>Cara mendapatkan Cookie</b><ol class="small mt8" style="padding-left:20px">' +
  '<li>Di browser yang sudah login ke platform ini, buka halaman platform.</li>' +
  '<li>Pasang ekstensi <b>Get cookies.txt LOCALLY</b> → klik ekstensi → Export → salin seluruh isi file.<br>' +
  '<span class="muted">— atau lewat DevTools: F12 → Network → refresh → klik request ke domain platform → Headers → salin seluruh isi "Cookie".</span></li>' +
  '<li>Tempel di atas → Simpan &amp; Verifikasi.</li></ol>' +
  '<p class="muted small">Cookie = kunci akun penuh, jangan dibagikan. Bila logout/ganti password, cookie mati — tempel ulang dan verifikasi lagi.</p></div>';

/* Alur + Add New Connection (3 Des 2026): LANGKAH 1 pilih platform
   (dari GET /api/connections/platforms, lengkap dengan methods),
   LANGKAH 2 pilih metode yang berlaku untuk platform itu. Hanya metode
   yang ada di `methods` yang ditampilkan — platform tanpa metode
   mendapat catatan jujur, bukan metode yang tidak bekerja. */
function openAddConnectionModal(plats) {
  const list = (plats.platforms || []);
  openModal('<h3>Add New Connection</h3><p class="muted small mt8">Pilih platform:</p>' +
    '<div class="mt12">' + list.map(p =>
      '<div class="list-item"><div class="space-between"><div><b>' + esc(p.label) + '</b> <span class="pill ' + (p.connected > 0 ? "green" : "gray") + '">' + (p.connected || 0) + ' connected</span>' +
      '<div class="muted small">' + ((p.methods || []).length ? "Metode: " + esc(p.methods.join(", ")) : "Belum ada metode koneksi yang terverifikasi.") + '</div></div>' +
      '<button class="btn sm" data-pick-platform="' + esc(p.key) + '">Pilih</button></div></div>').join("") + "</div>" +
    '<div class="row mt16" style="justify-content:flex-end"><button class="btn secondary" onclick="closeModal()">Batal</button></div>');
  $$("[data-pick-platform]").forEach(b => b.onclick = () => {
    const p = list.find(x => x.key === b.dataset.pickPlatform);
    if (p) openAddConnectionStep2(p);
  });
}

function openAddConnectionStep2(p) {
  const methods = p.methods || [];
  let body = '<h3>Add New Connection — ' + esc(p.label) + '</h3>';
  if (!methods.length) {
    body += '<p class="muted mt12">Belum ada metode koneksi yang terverifikasi untuk ' + esc(p.label) + '.</p>' +
      '<div class="row mt16" style="justify-content:flex-end"><button class="btn secondary" onclick="closeModal()">Tutup</button></div>';
    openModal(body);
    return;
  }
  // Label + URL per platform (3 Des 2026): OAuth Google untuk youtube
  // (alur lama, dipertahankan) + gdrive/calendar/email (alur generik);
  // OAuth GitHub untuk github. Blok kunci: email memakai App Password
  // SMTP (Gmail API tidak menerima API key), platform lain API Key.
  const oauthUrl = p.key === "youtube" ? "/api/connections/youtube/oauth/start"
    : p.key === "github" ? "/api/connections/github/oauth/start"
    : "/api/connections/google/oauth/start?platform=" + encodeURIComponent(p.key);
  const oauthLabel = p.key === "github" ? "Hubungkan dengan GitHub" : "Hubungkan dengan Google";
  const oauthDesc = p.key === "github" ? "Login dengan GitHub — membaca profil akun. Butuh GitHub OAuth App yang sudah dikonfigurasi di server."
    : p.key === "email" ? "Login dengan Google — membaca Gmail (hanya baca; kirim email belum termasuk). Butuh client OAuth yang sudah dikonfigurasi di server."
    : p.key === "gdrive" ? "Login dengan Google — membaca Drive (hanya baca). Butuh client OAuth yang sudah dikonfigurasi di server."
    : p.key === "calendar" ? "Login dengan Google — membaca Kalender (hanya baca). Butuh client OAuth yang sudah dikonfigurasi di server."
    : "Login dengan Google — bisa baca channel + upload. Butuh client OAuth yang sudah dikonfigurasi di server.";
  const apiTitle = p.key === "email" ? "App Password (SMTP)" : "API Key";
  const apiLabel = p.key === "email" ? "App Password" : "API Key";
  const apiPlaceholder = p.key === "email" ? "App password Gmail (16 karakter)" : "API key";
  const apiHint = p.key === "email" ? '<p class="muted small mt8">App password dibuat di myaccount.google.com/apppasswords — bukan password utama Gmail. Dipakai untuk login SMTP.</p>' : "";
  const namePlaceholder = p.key === "email" ? "alamat@gmail.com" : "Nama akun";
  body += '<p class="muted small mt8">Pilih metode koneksi:</p>';
  if (methods.includes("cookie")) {
    body += '<div class="card mt12"><h3>Cookie</h3>' +
      '<div class="field mt8"><label>Nama akun</label><input id="ac2-name-cookie" placeholder="' + esc(namePlaceholder) + '"></div>' +
      '<div class="field"><label>Cookie (cookies.txt / header Cookie)</label><textarea id="ac2-cookie" rows="3" placeholder="Tempel isi cookies.txt atau header Cookie"></textarea></div>' +
      '<div class="mb8"><button class="btn ghost sm" id="ac2-guide-toggle">Panduan koneksi Cookie</button><div id="ac2-guide" style="display:none">' + (p.key === "youtube" ? YT_GUIDE_HTML : COOKIE_GUIDE_HTML) + '</div></div>' +
      '<button class="btn" id="ac2-save-cookie">Simpan &amp; Verifikasi</button><div id="ac2-msg-cookie" class="mt8"></div></div>';
  }
  if (methods.includes("oauth")) {
    body += '<div class="card mt12"><h3>OAuth</h3><p class="muted small">' + oauthDesc + '</p>' +
      '<div class="row mt8"><button class="btn" id="ac2-oauth">' + oauthLabel + '</button></div><div id="ac2-msg-oauth" class="mt8"></div></div>';
  }
  if (methods.includes("api")) {
    body += '<div class="card mt12"><h3>' + apiTitle + '</h3>' + apiHint +
      '<div class="field mt8"><label>Nama akun</label><input id="ac2-name-api" placeholder="' + esc(namePlaceholder) + '"></div>' +
      '<div class="field"><label>' + apiLabel + '</label><input id="ac2-key" type="password" placeholder="' + esc(apiPlaceholder) + '"></div>' +
      '<button class="btn" id="ac2-save-api">Simpan &amp; Verifikasi</button><div id="ac2-msg-api" class="mt8"></div></div>';
  }
  body += '<div class="row mt16" style="justify-content:flex-end"><button class="btn secondary" onclick="closeModal()">Batal</button></div>';
  openModal(body);
  const saveVerify = async (method, name, extra, msgEl) => {
    if (!name) { toast("Isi Nama akun.", "error"); return; }
    try {
      const c = await apiPost("/api/connections", { platform: p.key, account_name: name, ...extra, auth_method: method });
      const v = await apiPost("/api/connections/" + encodeURIComponent(c.id) + "/verify", {});
      if (v.verified) { closeModal(); toast(v.detail || "Terhubung — terverifikasi.", "ok"); renderPage(); }
      else msgEl.innerHTML = '<div class="alert amber">' + esc(v.detail || "Disimpan, belum terverifikasi.") + "</div>";
    } catch (e) { msgEl.innerHTML = '<div class="alert red">' + esc(e.message) + "</div>"; }
  };
  const guideToggle = $("#ac2-guide-toggle");
  if (guideToggle) guideToggle.onclick = () => {
    const g = $("#ac2-guide");
    g.style.display = g.style.display === "none" ? "block" : "none";
  };
  const saveCookie = $("#ac2-save-cookie");
  if (saveCookie) saveCookie.onclick = async () => {
    const cookie = $("#ac2-cookie").value.trim();
    if (!cookie) { toast("Tempel cookie.", "error"); return; }
    await saveVerify("cookie", $("#ac2-name-cookie").value.trim(), { cookie }, $("#ac2-msg-cookie"));
  };
  const oauthBtn = $("#ac2-oauth");
  if (oauthBtn) oauthBtn.onclick = async () => {
    try { const d = await apiGet(oauthUrl); if (d.auth_url) window.location.href = d.auth_url; }
    catch (e) { const m = $("#ac2-msg-oauth"); if (m) m.innerHTML = '<div class="alert red">' + esc(e.message) + "</div>"; }
  };
  const saveApi = $("#ac2-save-api");
  if (saveApi) saveApi.onclick = async () => {
    const key = $("#ac2-key").value.trim();
    if (!key) { toast("Isi " + apiLabel + ".", "error"); return; }
    await saveVerify("api", $("#ac2-name-api").value.trim(), { api_key: key }, $("#ac2-msg-api"));
  };
}

async function pageConnection(page) {
  const [plats, conns] = await Promise.all([apiGet("/api/connections/platforms"), apiGet("/api/connections")]);
  const list = conns.connections || [];
  const grid = (plats.platforms || []).map(p =>
    '<div class="stat-card"><div class="space-between"><b>' + esc(p.label) + '</b>' +
    '<span class="pill ' + (p.connected > 0 ? "green" : "gray") + '">' + (p.connected || 0) + ' connected</span></div>' +
    '<p class="muted small mt8">Platform: ' + esc(p.key) + (p.methods && p.methods.length ? ' · Metode: ' + esc(p.methods.join(", ")) : ' · Belum ada metode terverifikasi') + '</p></div>').join("");
  const rows = list.map(c => {
    const healthCls = (c.health === "ok" || c.health === "healthy") ? "green" : (c.health === "unverified" || c.health === "expiring" || c.health === "warning") ? "amber" : "red";
    const stCls = c.status === "connected" ? "green" : c.status === "expired" || c.status === "error" ? "red" : "amber";
    const stLabel = c.status === "unverified" ? "belum terverifikasi" : esc(c.status || "—");
    return "<tr><td><b>" + esc(c.platform) + "</b></td><td>" + esc(c.account_name) + "</td><td class=\"mono\">" + esc(c.api_key_masked || "—") + "</td>" +
      "<td>" + esc(c.auth_method || "—") + "</td><td><span class=\"pill " + stCls + "\">" + stLabel + "</span></td>" +
      "<td>" + (c.days_left == null ? "—" : esc(c.days_left) + " hari") + "</td>" +
      "<td><span class=\"pill " + healthCls + "\">" + esc(c.health || "—") + "</span></td>" +
      "<td>" + fmtDate(c.expires_at) + "</td><td class=\"row\">" +
      '<button class="btn ghost sm" data-verify-conn="' + esc(c.id) + '">Verify</button>' +
      '<button class="btn ghost sm" data-reauth="' + esc(c.id) + '">Reauth</button>' +
      '<button class="btn ghost sm" data-open-conn="' + esc(c.id) + '">Open Account</button>' +
      '<button class="btn ghost sm" style="color:var(--red)" data-del-conn="' + esc(c.id) + '">Delete</button></td></tr>';
  }).join("");
  // Kartu YouTube: hanya state terhubung yang dipertahankan (info channel,
  // Cek channel, Cek video, Verify/Reauth, Hapus). State belum-terhubung
  // dihapus 3 Des 2026 — penambahan kini lewat modal + Add New Connection.
  const yt = list.find(c => c.platform === "youtube");
  const ytMethodLabel = yt ? (yt.auth_method === "oauth" ? "OAuth" : yt.auth_method === "cookie" ? "Cookie" : "API Key") : "";
  const ytPill = yt && yt.status === "connected"
    ? '<span class="pill green">connected</span>'
    : yt ? '<span class="pill ' + (yt.status === "error" ? "red" : "amber") + '">' + esc(yt.status === "unverified" ? "belum terverifikasi" : yt.status || "—") + '</span>'
    : '<span class="pill gray">belum terhubung</span>';
  const ytBtns = yt ? (
    (yt.auth_method === "oauth"
      ? '<button class="btn sm" id="yt-channel">Cek channel</button><button class="btn secondary sm" id="yt-refresh">Reauth</button>'
      : '<button class="btn sm" id="yt-verify">Verify</button>')
    + '<button class="btn ghost sm" style="color:var(--red)" id="yt-delete">Hapus</button>'
  ) : "";
  const ytCard = yt ?
    '<div class="card mb16"><div class="space-between"><h2>YouTube</h2>' + ytPill + '</div>' +
    '<p class="mt8"><b>' + esc(yt.external_name || yt.account_name) + '</b>' +
    ' · <span class="muted small">metode ' + esc(ytMethodLabel) +
    (yt.auth_method === "oauth" ? ' · token berlaku s.d. ' + esc(fmtDate(yt.expires_at)) : "") + '</span></p>' +
    '<div class="row mt12" style="flex-wrap:wrap;gap:8px">' + ytBtns + '</div>' +
    '<div class="row mt12" style="flex-wrap:wrap;gap:8px"><input id="yt-video" placeholder="ID atau URL video YouTube (mis. S1E1)" style="flex:1;min-width:220px" autocomplete="off">' +
    '<button class="btn sm" id="yt-check-video">Cek video</button></div>' +
    '<div id="yt-result" class="mt8"></div></div>'
    :
    '<div class="card mb16"><div class="space-between"><h2>YouTube</h2><span class="pill gray">belum terhubung</span></div>' +
    '<p class="muted small mt8">Belum ada koneksi YouTube. Tambahkan lewat tombol <b>+ Add New Connection</b> di bawah.</p></div>';
  page.innerHTML =
    pageHead("Connection", "Kelola semua koneksi platform Anda di satu tempat") +
    '<div class="row mb16"><button class="btn" id="add-conn">+ Add New Connection</button></div>' +
    ytCard +
    '<div class="grid grid4">' + (grid || '<p class="empty">Tidak ada platform.</p>') + "</div>" +
    '<div class="card mt16"><div class="space-between"><h2>Connections</h2></div>' +
    '<div style="overflow-x:auto"><table><thead><tr><th>Platform</th><th>Account</th><th>API Key</th><th>Auth Method</th><th>Status</th><th>Days Left</th><th>Health</th><th>Expires</th><th>Actions</th></tr></thead><tbody>' +
    (rows || '<tr><td colspan="9"><p class="empty">Belum ada koneksi. Tambahkan lewat tombol + Add New Connection.</p></td></tr>') + "</tbody></table></div></div>";

  $("#add-conn", page).onclick = () => openAddConnectionModal(plats);

  $$("[data-verify-conn]", page).forEach(b => b.onclick = async () => {
    try {
      const d = await apiPost("/api/connections/" + encodeURIComponent(b.dataset.verifyConn) + "/verify", {});
      toast(d.detail || (d.verified ? "Terverifikasi — connected." : "Belum terverifikasi."), d.verified ? "ok" : "amber");
      renderPage();
    } catch (e) { apiErrorToast(e); }
  });
  $$("[data-reauth]", page).forEach(b => b.onclick = async () => {
    try { const d = await apiPost("/api/connections/" + encodeURIComponent(b.dataset.reauth) + "/reauth", {}); toast("Reauth berhasil — status: " + (d.status || "connected") + ".", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $$("[data-open-conn]", page).forEach(b => b.onclick = async () => {
    try {
      const d = await apiGet("/api/connections/" + encodeURIComponent(b.dataset.openConn) + "/open");
      if (d.open_url) window.open(d.open_url, "_blank", "noopener");
      else toast("Tidak ada URL untuk akun ini (" + (d.browser || "internal") + ").");
    } catch (e) { apiErrorToast(e); }
  });
  $$("[data-del-conn]", page).forEach(b => b.onclick = async () => {
    const ok = await confirmDialog("Delete Connection", "Hapus koneksi ini? Aksi ini tidak bisa dibatalkan.", "Yes, delete");
    if (!ok) return;
    try {
      const d = await apiDel("/api/connections/" + encodeURIComponent(b.dataset.delConn) + "?confirm=true");
      if (d.requires_double_confirm) { toast("Konfirmasi ganda diperlukan.", "error"); return; }
      toast("Koneksi dihapus.", "ok"); renderPage();
    } catch (e) { apiErrorToast(e); }
  });
  // YouTube handlers — hanya state terhubung (Verify/Reauth/Cek channel/
  // Cek video/Hapus). Penambahan YouTube kini lewat modal + Add New
  // Connection (openAddConnectionModal).
  const ytVerify = $("#yt-verify", page);
  if (ytVerify) ytVerify.onclick = async () => {
    try {
      const d = await apiPost("/api/connections/" + encodeURIComponent(yt.id) + "/verify", {});
      toast(d.detail || (d.verified ? "Terverifikasi — connected." : "Belum terverifikasi."), d.verified ? "ok" : "amber");
      renderPage();
    } catch (e) { apiErrorToast(e); }
  };
  const ytRefresh = $("#yt-refresh", page);
  if (ytRefresh) ytRefresh.onclick = async () => {
    try { await apiPost("/api/connections/" + encodeURIComponent(yt.id) + "/youtube/refresh", {}); toast("Token YouTube diperbarui.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  };
  const ytChannel = $("#yt-channel", page);
  if (ytChannel) ytChannel.onclick = async () => {
    try {
      const d = await apiGet("/api/connections/" + encodeURIComponent(yt.id) + "/youtube/channel");
      $("#yt-result", page).innerHTML = '<div class="alert blue">Channel: <b>' + esc(d.title || "—") + '</b> · Subscriber: ' + esc(d.subscribers || "—") + ' · Video: ' + esc(d.videos || "—") + '</div>';
    } catch (e) { apiErrorToast(e); }
  };
  const ytDelete = $("#yt-delete", page);
  if (ytDelete) ytDelete.onclick = async () => {
    const ok = await confirmDialog("Delete Connection", "Hapus koneksi YouTube ini? Aksi ini tidak bisa dibatalkan.", "Yes, delete");
    if (!ok) return;
    try { await apiDel("/api/connections/" + encodeURIComponent(yt.id) + "?confirm=true"); toast("Koneksi YouTube dihapus.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  };
  const ytCheck = $("#yt-check-video", page);
  if (ytCheck) ytCheck.onclick = async () => {
    const v = $("#yt-video", page).value.trim();
    if (!v) { toast("Isi ID atau URL video.", "error"); return; }
    try {
      const d = await apiGet("/api/connections/youtube/check-video?video=" + encodeURIComponent(v));
      if (!d.found) { $("#yt-result", page).innerHTML = '<div class="alert amber">Video tidak ditemukan (ID: ' + esc(d.video_id) + ')' + (d.reason ? ' — ' + esc(d.reason) : '') + (d.note ? '<br>' + esc(d.note) : '') + '.</div>'; return; }
      const priv = d.privacy_status === "public" ? "Publik" : d.privacy_status === "unlisted" ? "Tidak publik" : d.privacy_status === "private" ? "Pribadi" : (d.privacy_status || "—");
      $("#yt-result", page).innerHTML = '<div class="alert blue">Video: <b>' + esc(d.title || "—") + '</b><br>Status: <b>' + esc(priv) + '</b> · Channel: ' + esc(d.channel_title || "—") + (d.published_at ? ' · Publish: ' + esc(d.published_at) : '') + '</div>';
    } catch (e) { apiErrorToast(e); }
  };
}

/* ================= PROJECT TEMPLATES ================= */
async function pageTemplates(page) {
  const d = await apiGet("/api/templates");
  const list = d.templates || [];
  const cards = list.map(t =>
    '<div class="card"><div class="space-between"><span class="pill blue">' + esc(t.category || "—") + '</span>' +
    (t.source ? '<span class="kbd-tag">' + esc(t.source) + '</span>' : "") + "</div>" +
    '<h3 class="mt8">' + esc(t.name) + '</h3><p class="muted small">' + esc(t.description || "") + "</p>" +
    (t.structure ? '<p class="small mt8 muted">' + esc(typeof t.structure === "string" ? t.structure : JSON.stringify(t.structure)) + "</p>" : "") +
    '<div class="row mt12"><button class="btn sm" data-use-tpl="' + esc(t.id) + '" data-tpl-name="' + esc(t.name) + '">Use Template</button>' +
    (t.source === "learned" ? '<button class="btn ghost sm" style="color:var(--red)" data-del-tpl="' + esc(t.id) + '">Delete</button>' : "") + "</div></div>").join("");
  const projOptions = state.projects.map(p => '<option value="' + esc(p.id) + '">' + esc(p.name) + "</option>").join("");
  page.innerHTML =
    pageHead("Project Templates", "Mulai cepat dari template siap pakai, atau pelajari dari project yang sudah jadi") +
    '<div class="grid grid3">' + (cards || '<p class="empty">Belum ada template.</p>') + "</div>" +
    '<div class="card mt16"><h3>Learn from Project</h3><p class="muted small">Buat template baru dengan mempelajari project yang sudah automation-ready.</p>' +
    '<div class="form-grid mt12"><div class="field"><label>Project</label><select id="lf-project">' + projOptions + '</select></div>' +
    '<div class="field"><label>Template Name</label><input id="lf-name" placeholder="Nama template baru"></div>' +
    '<div class="field"><label>Category</label><input id="lf-cat" placeholder="mis. Content, Automation"></div>' +
    '<div class="field"><label>Notes (opsional)</label><input id="lf-notes" placeholder="Catatan pembelajaran"></div></div>' +
    '<button class="btn" id="lf-btn">Learn from Project</button><div id="lf-msg" class="mt8"></div></div>';

  $$("[data-use-tpl]", page).forEach(b => b.onclick = () => {
    openModal('<h3>Use Template: ' + esc(b.dataset.tplName) + '</h3>' +
      '<div class="field mt12"><label>Project Name</label><input id="ut-name" placeholder="Nama project baru"></div>' +
      '<div class="field"><label>Description (opsional)</label><input id="ut-desc" placeholder="Deskripsi singkat"></div>' +
      '<div class="row" style="justify-content:flex-end"><button class="btn secondary" onclick="closeModal()">Cancel</button>' +
      '<button class="btn" id="ut-create">Create Project</button></div>');
    $("#ut-create").onclick = async () => {
      const name = $("#ut-name").value.trim();
      if (!name) { toast("Isi nama project.", "error"); return; }
      try {
        const p = await apiPost("/api/templates/" + encodeURIComponent(b.dataset.useTpl) + "/create-project", { name, description: $("#ut-desc").value.trim() || undefined });
        closeModal(); toast("Project dibuat.", "ok");
        go("project", p.id || p.project_id);
      } catch (e) { apiErrorToast(e); }
    };
  });
  $$("[data-del-tpl]", page).forEach(b => b.onclick = async () => {
    const ok = await confirmDialog("Delete Template", "Hapus template yang dipelajari ini?", "Yes, delete");
    if (!ok) return;
    try { await apiDel("/api/templates/" + encodeURIComponent(b.dataset.delTpl)); toast("Template dihapus.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $("#lf-btn", page).onclick = async () => {
    const project_id = $("#lf-project", page).value, name = $("#lf-name", page).value.trim(), category = $("#lf-cat", page).value.trim();
    if (!name || !category) { toast("Isi nama template dan kategori.", "error"); return; }
    try {
      const d = await apiPost("/api/templates/learn-from-project", { project_id, name, category, notes: $("#lf-notes", page).value.trim() || undefined });
      $("#lf-msg", page).innerHTML = '<div class="alert green">Template "' + esc(d.name) + '" dibuat dari project. Checklist: ' + esc(JSON.stringify(d.checklist || [])) + "</div>";
      renderPage();
    } catch (e) { $("#lf-msg", page).innerHTML = '<div class="alert red">' + esc(e.message) + "</div>"; }
  };
}

/* ================= BIBLE ================= */
async function pageBible(page, bibleId) {
  if (bibleId) return pageBibleDetail(page, bibleId);
  const d = await apiGet("/api/bibles");
  const list = d.bibles || [];
  const cards = list.map(b =>
    '<div class="card"><div class="space-between"><span class="pill ' + (b.kind === "character" ? "green" : "blue") + '">' + esc(b.kind || "—") + '</span>' +
    '<span class="small muted">v' + esc(b.version ?? "—") + "</span></div>" +
    '<h3 class="mt8">' + esc(b.name) + '</h3><p class="muted small">' + esc(b.description || "") + "</p>" +
    '<p class="small mt8">Rules: <b>' + esc(b.rules ?? "—") + '</b> · Conflicts: <b>' + esc(b.conflicts ?? 0) + '</b> · Projects: <b>' + esc(Array.isArray(b.projects) ? b.projects.length : (b.projects ?? "—")) + "</b></p>" +
    '<button class="btn sm mt12" onclick="go(\'bible\',\'' + esc(b.id) + '\')">Open Bible</button></div>').join("");
  page.innerHTML =
    pageHead("Bible", "Aturan dunia dan karakter — sumber kebenaran untuk semua konten") +
    '<div class="grid grid3">' + (cards || '<p class="empty">Belum ada bible. Buat yang pertama di bawah.</p>') + "</div>" +
    '<div class="card mt16"><h3>Create Bible</h3><div class="form-grid mt12">' +
    '<div class="field"><label>Name</label><input id="nb-name" placeholder="Nama bible"></div>' +
    '<div class="field"><label>Kind</label><select id="nb-kind"><option value="character">Character</option><option value="world">World</option></select></div></div>' +
    '<div class="field"><label>Description (opsional)</label><textarea id="nb-desc" rows="2" placeholder="Deskripsi bible..."></textarea></div>' +
    '<button class="btn" id="nb-create">Create Bible</button></div>';

  $("#nb-create", page).onclick = async () => {
    const name = $("#nb-name", page).value.trim(), kind = $("#nb-kind", page).value;
    if (!name) { toast("Isi nama bible.", "error"); return; }
    try { const b = await apiPost("/api/bibles", { name, kind, description: $("#nb-desc", page).value.trim() || undefined }); toast("Bible dibuat.", "ok"); go("bible", b.id); }
    catch (e) { apiErrorToast(e); }
  };
}

async function pageBibleDetail(page, id) {
  const [b, vers, tl] = await Promise.all([
    apiGet("/api/bibles/" + encodeURIComponent(id)),
    apiGet("/api/bibles/" + encodeURIComponent(id) + "/versions").catch(() => ({ versions: [] })),
    apiGet("/api/bibles/" + encodeURIComponent(id) + "/timeline").catch(() => ({ timeline: [] })),
  ]);
  const rules = b.rules || [];
  const rulesHtml = rules.length ? rules.map(r =>
    '<div class="list-item"><div class="space-between"><div><b>' + esc(r.text || r.rule || "") + "</b>" +
    '<div class="muted small">Status: ' + esc(r.status || "active") + (r.conflict_with ? " · Konflik dengan: " + esc(r.conflict_with) : "") +
    (r.source ? " · Source: " + esc(r.source) : "") + "</div></div>" +
    '<div class="row">' +
    (r.status === "conflicted" ? '<button class="btn sm" data-resolve="' + esc(r.id || r.rule_id) + '" data-keep="new">Keep New</button><button class="btn secondary sm" data-resolve="' + esc(r.id || r.rule_id) + '" data-keep="old">Keep Old</button>' : "") +
    '<button class="btn ghost sm" style="color:var(--red)" data-del-rule="' + esc(r.id || r.rule_id) + '">Delete</button></div></div></div>').join("")
    : '<p class="empty">Belum ada rule.</p>';
  const timeline = tl.timeline || b.timeline || [];
  const versions = vers.versions || [];
  const projOptions = state.projects.map(p => '<option value="' + esc(p.id) + '">' + esc(p.name) + "</option>").join("");
  page.innerHTML =
    pageHead(b.name || "Bible", (b.kind || "") + " · v" + (b.version ?? "—") + " · " + (b.description || ""), '<button class="btn secondary" onclick="go(\'bible\')">← Back to Bible</button>') +
    '<div class="grid grid2">' +
    '<div class="card"><h3>Rules</h3>' + rulesHtml +
    '<div class="mt16"><h3 class="mb8">Add Rule</h3><div class="field"><label>Rule Text</label><textarea id="ar-text" rows="2" placeholder="Tulis aturan..."></textarea></div>' +
    '<div class="form-grid"><div class="field"><label>Source (opsional)</label><input id="ar-source" placeholder="Sumber aturan"></div>' +
    '<div class="field"><label>Must Contain (opsional)</label><input id="ar-must" placeholder="Kata yang wajib ada"></div>' +
    '<div class="field"><label>Must Not Contain (opsional)</label><input id="ar-mustnot" placeholder="Kata yang dilarang"></div></div>' +
    '<button class="btn" id="ar-add">Add Rule</button><div id="ar-msg" class="mt8"></div></div></div>' +
    '<div><div class="card"><h3>Versions</h3><p class="muted small">Snapshot versi bible saat ini.</p>' +
    '<button class="btn mt8" id="snap-btn">Snapshot Version</button><div id="snap-msg" class="mt8"></div>' +
    '<div class="mt12">' + (versions.length ? versions.map(v => '<div class="list-item"><b>v' + esc(v.version ?? v) + "</b> <span class=\"muted small\">" + esc(v.created_at || v.at || "") + "</span></div>").join("") : '<p class="muted small">Belum ada snapshot.</p>') + "</div></div>" +
    '<div class="card mt16"><h3>Assign to Project</h3><div class="row mt8"><select id="as-proj">' + projOptions + '</select><button class="btn" id="as-btn">Assign</button></div>' +
    '<p class="muted small mt8">Assigned: ' + esc(Array.isArray(b.projects) ? b.projects.join(", ") : (b.projects || "—")) + "</p></div>" +
    '<div class="card mt16"><h3>Duplicate Bible</h3><div class="field mt8"><label>New Name</label><input id="dup-name" placeholder="Nama salinan"></div>' +
    '<div class="field"><label>Tweaks (opsional)</label><input id="dup-tweaks" placeholder="Perubahan singkat"></div>' +
    '<button class="btn secondary" id="dup-btn">Duplicate</button></div>' +
    '<div class="card mt16"><h3>Timeline</h3><div style="max-height:280px;overflow-y:auto">' +
    (timeline.length ? timeline.map(t => '<div class="list-item small">' + esc(typeof t === "object" ? (t.at || t.created_at || "") + " — " + (t.event || t.text || JSON.stringify(t)) : String(t)) + "</div>").join("") : '<p class="muted small">Tidak ada riwayat.</p>') +
    '</div></div></div></div>' +
    '<div class="card mt16"><div class="space-between"><h3>Danger Zone</h3><button class="btn danger sm" id="bible-del">Delete Bible</button></div>' +
    '<p class="muted small">Menghapus bible akan menghapus semua rule dan versinya.</p></div>';

  $("#ar-add", page).onclick = async () => {
    const text = $("#ar-text", page).value.trim();
    if (!text) { toast("Isi teks rule.", "error"); return; }
    try {
      const d = await apiPost("/api/bibles/" + encodeURIComponent(id) + "/rules", { text, source: $("#ar-source", page).value.trim() || undefined, must_contain: $("#ar-must", page).value.trim() || undefined, must_not_contain: $("#ar-mustnot", page).value.trim() || undefined });
      $("#ar-msg", page).innerHTML = '<div class="alert ' + (d.status === "conflicted" ? "amber" : "green") + '">Rule ditambahkan — status: ' + esc(d.status || "active") + (d.conflict_with ? " (konflik dengan " + esc(d.conflict_with) + ")" : "") + "</div>";
      renderPage();
    } catch (e) { apiErrorToast(e); }
  };
  $$("[data-resolve]", page).forEach(btn => btn.onclick = async () => {
    try { const d = await apiPost("/api/bibles/" + encodeURIComponent(id) + "/rules/" + encodeURIComponent(btn.dataset.resolve) + "/resolve", { keep: btn.dataset.keep }); toast("Konflik diselesaikan — keep: " + (d.keep || btn.dataset.keep) + ".", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $$("[data-del-rule]", page).forEach(btn => btn.onclick = async () => {
    const ok = await confirmDialog("Delete Rule", "Hapus rule ini?", "Yes, delete");
    if (!ok) return;
    try { await apiDel("/api/bibles/" + encodeURIComponent(id) + "/rules/" + encodeURIComponent(btn.dataset.delRule)); toast("Rule dihapus.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $("#snap-btn", page).onclick = async () => {
    try { const d = await apiPost("/api/bibles/" + encodeURIComponent(id) + "/versions", {}); $("#snap-msg", page).innerHTML = '<div class="alert green">Snapshot v' + esc(d.version) + " dibuat.</div>"; renderPage(); }
    catch (e) { apiErrorToast(e); }
  };
  $("#as-btn", page).onclick = async () => {
    try { await apiPost("/api/bibles/" + encodeURIComponent(id) + "/assign", { project_id: $("#as-proj", page).value }); toast("Bible di-assign ke project.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  };
  $("#dup-btn", page).onclick = async () => {
    const name = $("#dup-name", page).value.trim();
    if (!name) { toast("Isi nama salinan.", "error"); return; }
    try { const d = await apiPost("/api/bibles/" + encodeURIComponent(id) + "/duplicate", { name, tweaks: $("#dup-tweaks", page).value.trim() || undefined }); toast("Duplikat dibuat.", "ok"); go("bible", d.id); }
    catch (e) { apiErrorToast(e); }
  };
  $("#bible-del", page).onclick = async () => {
    const ok = await confirmDialog("Delete Bible", "Hapus bible \"" + (b.name || "") + "\" beserta semua rule-nya?", "Yes, delete");
    if (!ok) return;
    try { await apiDel("/api/bibles/" + encodeURIComponent(id)); toast("Bible dihapus.", "ok"); go("bible"); }
    catch (e) { apiErrorToast(e); }
  };
}

/* ================= PROMPTS / CHATROOMS ================= */
async function pagePrompts(page, chatId) {
  if (chatId) return pageChatroom(page, chatId);
  const [d, approvals] = await Promise.all([
    apiGet("/api/chatrooms"),
    apiGet("/api/approvals?status=pending").catch(() => ({ approvals: [] })),
  ]);
  const rooms = d.chatrooms || [];
  state.promptsUnread = d.unread_total || 0;
  refreshNavBadges();
  const listHtml = rooms.length ? rooms.map(r =>
    '<div class="list-item"><div class="space-between"><div><b>' + esc(r.name) + "</b> " +
    (r.unread_leader > 0 ? '<span class="badge">' + esc(r.unread_leader) + '</span> ' : "") +
    '<span class="kbd-tag">' + esc(r.kind || "general") + "</span> " + (r.pinned ? '<span class="pill green">Pinned</span>' : "") + (r.archived ? '<span class="pill gray">Archived</span>' : "") +
    (r.project_id ? '<span class="muted small"> · project: ' + esc(r.project_id) + "</span>" : "") + "</div>" +
    '<div class="row"><button class="btn sm" onclick="go(\'prompts\',\'' + esc(r.id) + '\')">Open Chat</button>' +
    '<button class="btn ghost sm" data-pin="' + esc(r.id) + '" data-pinned="' + (r.pinned ? "false" : "true") + '">' + (r.pinned ? "Unpin" : "Pin") + "</button>" +
    '<button class="btn ghost sm" data-arch="' + esc(r.id) + '" data-archived="' + (r.archived ? "false" : "true") + '">' + (r.archived ? "Unarchive" : "Archive") + "</button></div></div></div>").join("")
    : '<p class="empty">Belum ada chatroom.</p>';
  const appr = approvals.approvals || [];
  const apprHtml = appr.length ? appr.map(a =>
    '<div class="list-item"><div class="space-between"><div><b>' + esc(a.action || a.title || a.id) + '</b><div class="muted small">' + esc(a.detail || a.reason || "") + '</div></div>' +
    '<div class="row"><button class="btn sm" data-appr="' + esc(a.id) + '" data-decide="true">Approve</button>' +
    '<button class="btn danger sm" data-appr="' + esc(a.id) + '" data-decide="false">Reject</button></div></div></div>').join("")
    : '<p class="empty">Tidak ada approval menunggu.</p>';
  const projOptions = '<option value="">— General —</option>' + state.projects.map(p => '<option value="' + esc(p.id) + '">' + esc(p.name) + "</option>").join("");
  page.innerHTML =
    pageHead("Prompts", "Chatroom untuk berinteraksi dengan agent dan meminta persetujuan") +
    (appr.length ? '<div class="card mb16"><h3>Pending Approvals</h3>' + apprHtml + "</div>" : "") +
    '<div class="grid grid2"><div class="card"><h3>Chatrooms</h3>' + listHtml + "</div>" +
    '<div><div class="card"><h3>Create Chatroom</h3><div class="field mt12"><label>Name</label><input id="cr-name" placeholder="Nama chatroom"></div>' +
    '<div class="field"><label>Kind</label><select id="cr-kind"><option value="general">General</option><option value="project">Project</option><option value="root">Root (owner only)</option></select></div>' +
    '<div class="field"><label>Project (untuk kind Project)</label><select id="cr-project">' + projOptions + "</select></div>" +
    '<button class="btn" id="cr-create">Create Chatroom</button></div>' +
    '<div class="card mt16"><h3>Root Chatroom</h3><p class="muted small">Root chatroom hanya bisa dibuat oleh owner, dan hanya boleh ada satu. Perintah <span class="mono">/change &lt;teks&gt;</span> di root chatroom mencatat system change.</p>' +
    '<button class="btn secondary mt8" id="cr-root">Create Root Chatroom</button></div></div></div>';

  $("#cr-create", page).onclick = async () => {
    const name = $("#cr-name", page).value.trim(), kind = $("#cr-kind", page).value;
    if (!name) { toast("Isi nama chatroom.", "error"); return; }
    try {
      const r = await apiPost("/api/chatrooms", { name, kind, project_id: $("#cr-project", page).value || undefined });
      toast("Chatroom dibuat.", "ok"); go("prompts", r.id);
    } catch (e) { apiErrorToast(e); }
  };
  $("#cr-root", page).onclick = async () => {
    try { const r = await apiPost("/api/chatrooms", { name: "Root", kind: "root" }); toast("Root chatroom dibuat.", "ok"); go("prompts", r.id); }
    catch (e) { apiErrorToast(e); }
  };
  $$("[data-pin]", page).forEach(b => b.onclick = async () => {
    try { await apiPost("/api/chatrooms/" + encodeURIComponent(b.dataset.pin) + "/pin", { pinned: b.dataset.pinned === "true" }); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $$("[data-arch]", page).forEach(b => b.onclick = async () => {
    try { await apiPost("/api/chatrooms/" + encodeURIComponent(b.dataset.arch) + "/archive", { archived: b.dataset.archived === "true" }); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $$("[data-appr]", page).forEach(b => b.onclick = async () => {
    try { const d = await apiPost("/api/approvals/" + encodeURIComponent(b.dataset.appr) + "/decide", { approve: b.dataset.decide === "true" }); toast("Approval " + (d.status || "diputuskan") + ".", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
}

async function pageChatroom(page, id) {
  const room = await apiGet("/api/chatrooms/" + encodeURIComponent(id));
  const msgs = room.messages || [];
  // Render attachment pesan (3 Des 2026): gambar inline (klik -> buka
  // penuh), video/audio dengan controls, file lain tautan unduh.
  // data-auth: endpoint lampiran butuh Authorization — <img src> /
  // <video src> biasa tidak mengirim token sehingga selalu 401 dan
  // gambar rusak (bug yang sama dengan screenshot browser lokal,
  // 4 Des 2026). authMedia() di bawah mengambilnya lewat fetch
  // bertoken lalu mengganti src/href dengan blob URL.
  const attHtml = (atts, msgId) => (atts || []).map(a => {
    const url = "/api/chatrooms/" + encodeURIComponent(id) + "/messages/" + encodeURIComponent(msgId) + "/attachment/" + encodeURIComponent(a.stored_name);
    const label = esc(a.original_name || a.stored_name) + " (" + fmtSize(a.size) + ")";
    if (a.kind === "image") return '<div class="mt8"><a data-auth="' + url + '" href="' + url + '" target="_blank" rel="noopener"><img data-auth="' + url + '" src="' + url + '" alt="' + esc(a.original_name || "") + '" style="max-width:100%;max-height:320px;border-radius:8px"></a><div class="muted small">' + label + '</div></div>';
    if (a.kind === "video") return '<div class="mt8"><video data-auth="' + url + '" src="' + url + '" controls style="max-width:100%;max-height:320px;border-radius:8px"></video><div class="muted small">' + label + '</div></div>';
    if (a.kind === "audio") return '<div class="mt8"><audio data-auth="' + url + '" src="' + url + '" controls style="max-width:100%"></audio><div class="muted small">' + label + '</div></div>';
    return '<div class="mt8"><a data-auth="' + url + '" href="' + url + '" target="_blank" rel="noopener">' + label + '</a></div>';
  }).join("");
  // Ambil semua elemen [data-auth] lewat fetch bertoken, ganti src/href
  // dengan blob URL. Dipanggil setiap kali pesan di-render ulang.
  let authBlobs = [];
  const revokeAuthBlobs = () => { authBlobs.forEach(u => { try { URL.revokeObjectURL(u); } catch (e) {} }); authBlobs = []; };
  const authMedia = async (root) => {
    const els = $$("[data-auth]", root || document);
    for (const el of els) {
      if (el.dataset.authDone) continue;
      el.dataset.authDone = "1";
      try {
        const res = await fetch(el.dataset.auth, { headers: state.token ? { Authorization: "Bearer " + state.token } : {} });
        if (!res.ok) continue;
        const obj = URL.createObjectURL(await res.blob());
        authBlobs.push(obj);
        if (el.tagName === "A") el.href = obj; else el.src = obj;
      } catch (e) { /* biarkan URL asli — halaman tetap jalan */ }
    }
  };
  const msgsHtml = msgs.length ? msgs.map(m => {
    const isUser = m.role === "user" || m.sender === "user";
    let html = '<div class="msg ' + (isUser ? "user" : "assistant") + '">' + esc(m.body || m.text || m.content || "") + attHtml(m.attachments || [], m.id) +
      (m.created_at ? '<div class="meta">' + fmtDate(m.created_at) + "</div>" : "") + "</div>";
    if (m.approval) {
      html += '<div class="approval"><b>Approval Request</b><p class="small mt8">' + esc(m.approval.action || m.approval.detail || JSON.stringify(m.approval)) + '</p>' +
        '<div class="row mt8"><button class="btn sm" data-appr2="' + esc(m.approval.id) + '" data-decide="true">Approve</button>' +
        '<button class="btn danger sm" data-appr2="' + esc(m.approval.id) + '" data-decide="false">Reject</button></div></div>';
    }
    return html;
  }).join("") : '<p class="empty">Belum ada pesan. Mulai percakapan di bawah.</p>';
  page.innerHTML =
    pageHead(room.name || "Chatroom", "Kind: " + (room.kind || "general") + (room.project_id ? " · Project: " + room.project_id : ""), '<button class="btn secondary" onclick="go(\'prompts\')">← Back to Prompts</button>') +
    (room.kind === "root" ? '<div class="notice mb16">Root chatroom (owner only). Perintah <span class="mono">/change &lt;teks&gt;</span> akan dicatat sebagai system change.</div>' : "") +
    // Panel Browser Lokal (3 Des 2026): Chromium (Playwright) di dalam
    // container HAFIZTECH — terhubung ke sistem, profil per akun.
    // Menggantikan iframe Firefox eksternal (tidak terhubung ke sistem).
    '<div class="card mb16"><div class="row" style="justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">' +
    '<b>Browser Lokal</b><div class="row" style="flex-wrap:wrap;gap:8px"><input id="lb-url" style="width:280px" placeholder="https://..." autocomplete="off">' +
    '<button class="btn secondary sm" id="lb-go">Go</button>' +
    '<button class="btn ghost sm" id="lb-back" title="Kembali">←</button>' +
    '<button class="btn ghost sm" id="lb-fwd" title="Maju">→</button>' +
    '<button class="btn ghost sm" id="lb-reload" title="Muat ulang">Reload</button>' +
    '<button class="btn ghost sm" id="lb-close" title="Tutup browser">Tutup</button></div></div>' +
    '<p class="muted small mt8">Browser Chromium di dalam server HAFIZTECH — terhubung ke sistem; login tersimpan di profil akun ini. Klik pada gambar untuk mengklik halaman; ketik di bawah lalu tekan Enter. Browser tidak akan login, membayar, atau mengirim pesan sendiri tanpa perintah eksplisit kamu di chat. Perintah chat: “browser: buka &lt;url&gt;”.</p>' +
    '<div id="lb-status" class="muted small mt8">Memeriksa browser lokal…</div>' +
    '<div id="lb-view" style="display:none" class="mt12"><img id="lb-shot" style="width:100%;border:1px solid var(--border);border-radius:8px;cursor:pointer" alt="Tampilan browser lokal">' +
    '<div class="row mt8"><input id="lb-type" style="flex:1" placeholder="Ketik teks ke halaman… (Enter = ketik + tekan Enter)" autocomplete="off"><button class="btn secondary sm" id="lb-send-type">Ketik + Enter</button></div>' +
    '<p class="muted small mt8" id="lb-title"></p></div>' +
    '<div class="row mt12" style="flex-wrap:wrap;gap:8px"><select id="lb-platform" style="min-width:160px"></select>' +
    '<button class="btn secondary sm" id="lb-save-session">Simpan sesi ke Connection</button></div>' +
    '<p class="muted small mt8" id="lb-save-result">Login dulu di browser lokal, lalu pilih platform dan simpan sesinya — cookie hanya diambil untuk platform yang dipilih, nilainya tidak pernah ditampilkan.</p></div>' +
    '<div class="card"><div id="chat-video-indicator" class="alert amber mt8" style="display:' + ((room.media_jobs || []).length ? "block" : "none") + '">Membuat video… video akan dikirim di sini bila selesai.</div>' +
    '<div class="chat-box" id="chat-box" style="max-height:56vh;overflow-y:auto">' + msgsHtml + '</div>' +
    '<div class="row mt16"><button class="btn secondary" id="chat-attach" title="Lampirkan file" aria-label="Lampirkan file" style="padding:8px 10px;line-height:0"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/></svg></button>' +
    '<textarea id="chat-input" rows="2" style="flex:1;resize:vertical" placeholder="Tulis pesan... (mis. “buatkan project X”, “semua accept dan otomatis”)" autocomplete="off"></textarea>' +
    '<button class="btn" id="chat-send">Send</button></div>' +
    '<input type="file" id="chat-files" multiple style="display:none">' +
    '<div id="chat-chips" class="mt8"></div>' +
    '<p class="muted small mt8">Lampirkan gambar/video/audio/dokumen (maks 20 MB per file, maks 5 file). Kata berisiko akan memicu approval request. Jawaban di chatroom project disimpan sebagai project memory. Enter = baris baru; kirim pakai tombol Send.</p></div>';

  const box = $("#chat-box", page);
  box.scrollTop = box.scrollHeight;
  // Panel Browser Lokal (3 Des 2026): screenshot polling tiap 2 detik
  // selama panel terbuka — tampilan live berupa gambar (bukan video).
  // Klik pada gambar = klik di browser (koordinat relatif 0..1).
  const lbStatus = $("#lb-status", page);
  const lbView = $("#lb-view", page);
  const lbShot = $("#lb-shot", page);
  const lbTitle = $("#lb-title", page);
  const lbUrl = $("#lb-url", page);
  let lbPoll = null;
  let lbSeq = -1;
  let lbAvailable = false;
  const lbStop = () => { if (lbPoll) { clearInterval(lbPoll); lbPoll = null; } };
  const lbRefresh = async () => {
    if (!document.contains(box)) { lbStop(); return; }
    try {
      const st = await apiGet("/api/browser/state");
      if (st.open) {
        lbView.style.display = "block";
        // Jangan timpa kolom URL saat pengguna sedang mengetik di sana —
        // poll 2 detik yang menimpa ketikan adalah penyebab error
        // "https://https://..." di lapangan 3 Des 2026.
        if (st.url && document.activeElement !== lbUrl) lbUrl.value = st.url;
        lbTitle.textContent = (st.title ? st.title + " — " : "") + (st.url || "");
        if (st.shot_seq !== lbSeq) {
          lbSeq = st.shot_seq;
          // Screenshot butuh token: <img src> biasa tidak mengirim
          // Authorization sehingga selalu 401 dan gambar rusak
          // (4 Des 2026 — browser "tidak terbuka" padahal sesinya jalan).
          // Ambil lewat fetch bertoken, tampilkan sebagai blob URL.
          try {
            const res = await fetch("/api/browser/screenshot?t=" + st.shot_seq, { headers: state.token ? { Authorization: "Bearer " + state.token } : {} });
            if (!res.ok) throw new Error("screenshot " + res.status);
            const obj = URL.createObjectURL(await res.blob());
            if (lbShot._blob) URL.revokeObjectURL(lbShot._blob);
            lbShot._blob = obj;
            lbShot.src = obj;
          } catch (e) { /* biarkan gambar lama; coba lagi saat shot_seq berubah */ }
        }
      } else {
        lbView.style.display = "none";
        lbSeq = -1;
        lbStop();
      }
    } catch (e) { /* poll gagal diam-diam — coba lagi 2 detik berikutnya */ }
  };
  const lbStart = () => { lbStop(); lbPoll = setInterval(lbRefresh, 2000); lbRefresh(); };
  const lbAct = async (body) => {
    try { await apiPost("/api/browser/act", body); lbRefresh(); }
    catch (e) { apiErrorToast(e); }
  };
  apiGet("/api/browser/health").then(h => {
    lbAvailable = !!h.available;
    if (h.available) {
      lbStatus.textContent = "Browser lokal tersedia (Playwright " + (h.playwright_version || "?") + ").";
      lbRefresh();
    } else {
      lbStatus.textContent = "Browser lokal belum tersedia: " + (h.reason || "tidak diketahui") + ".";
    }
  }).catch(() => { lbStatus.textContent = "Browser lokal belum tersedia: tidak bisa memeriksa status."; });
  $("#lb-go", page).onclick = async () => {
    const u = (lbUrl.value || "").trim();
    if (!u) { toast("Isi URL dulu.", "error"); return; }
    if (!lbAvailable) { toast("Browser lokal belum tersedia.", "error"); return; }
    try {
      lbStatus.textContent = "Membuka " + u + "…";
      await apiPost("/api/browser/open", { url: u });
      lbStatus.textContent = "Browser lokal tersedia.";
      lbStart();
    } catch (e) { apiErrorToast(e); }
  };
  $("#lb-back", page).onclick = () => lbAct({ action: "back" });
  $("#lb-fwd", page).onclick = () => lbAct({ action: "forward" });
  $("#lb-reload", page).onclick = () => lbAct({ action: "reload" });
  $("#lb-close", page).onclick = async () => {
    try { await apiPost("/api/browser/close", {}); lbStop(); lbView.style.display = "none"; lbSeq = -1; }
    catch (e) { apiErrorToast(e); }
  };
  lbShot.onclick = (ev) => {
    const r = lbShot.getBoundingClientRect();
    if (!r.width || !r.height) return;
    lbAct({ action: "click", x: (ev.clientX - r.left) / r.width, y: (ev.clientY - r.top) / r.height });
  };
  const lbTypeSend = async () => {
    const inp = $("#lb-type", page);
    const t = (inp.value || "").trim();
    if (!t) return;
    inp.value = "";
    try {
      await apiPost("/api/browser/act", { action: "type", text: t });
      await apiPost("/api/browser/act", { action: "key", key: "Enter" });
      lbRefresh();
    } catch (e) { apiErrorToast(e); }
  };
  $("#lb-send-type", page).onclick = lbTypeSend;
  $("#lb-type", page).addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); lbTypeSend(); } });
  // Simpan sesi ke Connection (3 Des 2026): daftar platform dari
  // /api/connections/platforms — hanya yang metodenya memuat "cookie".
  // Hanya jalan bila user mengklik tombol ini (perintah eksplisit).
  const lbPlatform = $("#lb-platform", page);
  const lbSaveResult = $("#lb-save-result", page);
  apiGet("/api/connections/platforms").then(d => {
    const opts = (d.platforms || []).filter(p => (p.methods || []).includes("cookie"));
    lbPlatform.innerHTML = opts.map(p => '<option value="' + esc(p.key) + '">' + esc(p.label || p.key) + "</option>").join("");
  }).catch(() => { lbPlatform.innerHTML = ""; });
  $("#lb-save-session", page).onclick = async () => {
    const platform = lbPlatform.value;
    if (!platform) { toast("Pilih platform dulu.", "error"); return; }
    try {
      const s = await apiPost("/api/browser/cookies/save", { platform });
      lbSaveResult.textContent = "Sesi " + (s.label || platform) + " disimpan (" + s.cookies_count + " cookie) — " + s.status + ": " + (s.detail || "");
      toast("Sesi " + (s.label || platform) + " disimpan: " + s.status + ".", "ok");
    } catch (e) { apiErrorToast(e); }
  };
  // Attachment (3 Des 2026): pilih file -> chip preview (nama + ukuran
  // + hapus) sebelum kirim; pesan boleh file-saja (teks kosong).
  let pickedFiles = [];
  const chipsEl = $("#chat-chips", page);
  const renderChips = () => {
    chipsEl.innerHTML = pickedFiles.map((f, i) =>
      '<span class="pill">' + esc(f.name) + " (" + fmtSize(f.size) + ') <button class="btn ghost sm" data-unpick="' + i + '" style="padding:0 4px">✕</button></span>').join(" ");
    $$("[data-unpick]", chipsEl).forEach(b => b.onclick = () => { pickedFiles.splice(Number(b.dataset.unpick), 1); renderChips(); });
  };
  const fileInput = $("#chat-files", page);
  $("#chat-attach", page).onclick = () => fileInput.click();
  fileInput.addEventListener("change", () => {
    const added = Array.from(fileInput.files || []);
    if (pickedFiles.length + added.length > 5) { toast("Maks 5 file per pesan.", "error"); fileInput.value = ""; return; }
    const tooBig = added.find(f => f.size > 20 * 1024 * 1024);
    if (tooBig) { toast("File '" + tooBig.name + "' melebihi 20 MB.", "error"); fileInput.value = ""; return; }
    pickedFiles = pickedFiles.concat(added);
    fileInput.value = "";
    renderChips();
  });
  const send = async () => {
    const input = $("#chat-input", page);
    const body = input.value.trim();
    if (!body && !pickedFiles.length) return;
    input.value = "";
    const filesToSend = pickedFiles; pickedFiles = []; renderChips();
    box.innerHTML += '<div class="msg user">' + esc(body) + (filesToSend.length ? '<div class="muted small mt8">' + filesToSend.map(f => esc(f.name)).join(", ") + "</div>" : "") + "</div>";
    box.scrollTop = box.scrollHeight;
    try {
      let d;
      if (filesToSend.length) {
        const fd = new FormData();
        fd.append("body", body);
        filesToSend.forEach(f => fd.append("files", f));
        d = await apiPostForm("/api/chatrooms/" + encodeURIComponent(id) + "/messages", fd);
      } else {
        d = await apiPost("/api/chatrooms/" + encodeURIComponent(id) + "/messages", { body });
      }
      if (d.reply) { box.innerHTML += '<div class="msg assistant">' + esc(d.reply) + attHtml(d.attachments || [], d.message_id) + "</div>"; authMedia(box); }
      if (d.approval) {
        box.innerHTML += '<div class="approval"><b>Approval Request</b><p class="small mt8">' + esc(d.approval.action || d.approval.detail || JSON.stringify(d.approval)) + '</p>' +
          '<div class="row mt8"><button class="btn sm" data-appr2="' + esc(d.approval.id) + '" data-decide="true">Approve</button>' +
          '<button class="btn danger sm" data-appr2="' + esc(d.approval.id) + '" data-decide="false">Reject</button></div></div>';
        bindApprovals();
      }
      if (d.risk_note) box.innerHTML += '<div class="alert amber mt8">' + esc(d.risk_note) + "</div>";
      box.scrollTop = box.scrollHeight;
      // Jawaban owner menghapus badge lama, balasan leader yang baru
      // menjadi unread baru — refresh angka nav supaya langsung sesuai.
      await loadPromptsUnread();
      refreshNavBadges();
    } catch (e) { apiErrorToast(e); }
  };
  // Poll pesan baru tiap 5 detik selama halaman terbuka (3 Des 2026):
  // video yang selesai + balasan leader muncul tanpa refresh manual.
  // Berhenti sendiri bila chat box sudah tidak ada di dokumen.
  let lastMsgId = msgs.length ? msgs[msgs.length - 1].id : 0;
  let lastJobsCount = (room.media_jobs || []).length;
  const renderMsgs = (list, jobs) => {
    revokeAuthBlobs();
    box.innerHTML = list.length ? list.map(m => {
      const isUser = m.role === "user" || m.sender === "user";
      return '<div class="msg ' + (isUser ? "user" : "assistant") + '">' + esc(m.body || m.text || m.content || "") + attHtml(m.attachments || [], m.id) +
        (m.created_at ? '<div class="meta">' + fmtDate(m.created_at) + "</div>" : "") + "</div>";
    }).join("") : '<p class="empty">Belum ada pesan. Mulai percakapan di bawah.</p>';
    authMedia(box);
    const ind = $("#chat-video-indicator", page);
    if (ind) ind.style.display = (jobs && jobs.length) ? "block" : "none";
    bindApprovals();
  };
  const pollTimer = setInterval(async () => {
    if (!document.contains(box)) { clearInterval(pollTimer); revokeAuthBlobs(); return; }
    try {
      const r = await apiGet("/api/chatrooms/" + encodeURIComponent(id));
      const list = r.messages || [];
      const jobs = r.media_jobs || [];
      const last = list.length ? list[list.length - 1].id : 0;
      if (last !== lastMsgId || jobs.length !== lastJobsCount) {
        lastMsgId = last;
        lastJobsCount = jobs.length;
        const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 120;
        renderMsgs(list, jobs);
        if (nearBottom) box.scrollTop = box.scrollHeight;
      }
    } catch (e) { /* poll gagal diam-diam — coba lagi 5 detik berikutnya */ }
  }, 5000);
  const bindApprovals = () => $$("[data-appr2]", page).forEach(b => b.onclick = async () => {
    try { const d = await apiPost("/api/approvals/" + encodeURIComponent(b.dataset.appr2) + "/decide", { approve: b.dataset.decide === "true" }); toast("Approval " + (d.status || "diputuskan") + ".", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  bindApprovals();
  authMedia(page);
  $("#chat-send", page).onclick = send;
  // Enter di kotak chat = baris baru (3 Des 2026, perintah owner); kirim
  // HANYA lewat tombol Send. Textarea secara bawaan sudah memasukkan
  // newline saat Enter, jadi tidak ada handler keydown di sini.
}

/* ================= PROVIDER ================= */
async function pageProvider(page) {
  const [types, provs, router] = await Promise.all([
    apiGet("/api/providers/types"),
    apiGet("/api/providers"),
    apiGet("/api/providers/router/settings").catch(() => ({ auto: false })),
  ]);
  const typeCards = (types.types || []).map(t =>
    '<div class="stat-card"><b>' + esc(t.label || t.type) + '</b><p class="muted small mt8">Base URL: <span class="mono">' + esc(t.base_url || "—") + "</span></p>" +
    '<p class="small mt8">Models: ' + esc((t.models || []).map(m => m.model + " (" + (m.modality || "?") + ")").join(", ") || "—") + "</p></div>").join("");
  const list = provs.providers || [];
  const rows = list.map(p =>
    "<tr><td><b>" + esc(p.name) + "</b></td><td>" + esc(p.type) + "</td><td class=\"mono\">" + esc(p.base_url || "—") + "</td>" +
    "<td class=\"mono\">" + esc(p.api_key_masked || "—") + "</td><td>" + esc(p.auth_type || "—") + "</td>" +
    "<td>" + esc((p.models || []).map(m => typeof m === "string" ? m : m.model).join(", ") || "—") + "</td>" +
    '<td class="row"><button class="btn ghost sm" data-models="' + esc(p.id) + '" data-pname="' + esc(p.name) + '">Models</button>' +
    '<button class="btn ghost sm" data-edit-prov="' + esc(p.id) + '" data-pname="' + esc(p.name) + '" data-ptype="' + esc(p.type) + '" data-purl="' + esc(p.base_url || "") + '" data-pauth="' + esc(p.auth_type || "") + '">Edit</button>' +
    '<button class="btn ghost sm" style="color:var(--red)" data-del-prov="' + esc(p.id) + '">Delete</button></td></tr>').join("");
  const typeOptions = (types.types || []).map(t => '<option value="' + esc(t.type) + '">' + esc(t.label || t.type) + "</option>").join("");
  const allModels = [];
  list.forEach(p => (p.models || []).forEach(m => {
    if (m && typeof m === "object") allModels.push({ id: m.id, model: m.model, modality: m.modality || "chat", provider: p.name });
  }));
  function modelOptions(modality, selectedId) {
    const opts = allModels.filter(m => m.modality === modality);
    let html = '<option value="">— Otomatis —</option>';
    opts.forEach(m => { html += '<option value="' + esc(m.id) + '"' + (String(m.id) === String(selectedId) ? " selected" : "") + '>' + esc(m.model) + ' (' + esc(m.provider) + ')</option>'; });
    if (selectedId != null && selectedId !== "" && !opts.some(m => String(m.id) === String(selectedId))) {
      html += '<option value="' + esc(selectedId) + '" selected>' + esc(selectedId) + ' (tidak ditemukan)</option>';
    }
    return html;
  }
  page.innerHTML =
    pageHead("Provider", "Kelola provider AI dan router model") +
    '<div class="grid grid4">' + (typeCards || '<p class="empty">Tidak ada tipe provider.</p>') + "</div>" +
    '<div class="card mt16"><h2>Providers</h2><div style="overflow-x:auto"><table><thead><tr><th>Name</th><th>Type</th><th>Base URL</th><th>API Key</th><th>Auth Type</th><th>Models</th><th>Actions</th></tr></thead><tbody>' +
    (rows || '<tr><td colspan="7"><p class="empty">Belum ada provider.</p></td></tr>') + "</tbody></table></div></div>" +
    '<div class="card mt16"><h3>Add Provider</h3><p class="muted small">Untuk endpoint yang OpenAI-compatible: pilih tipe <b>OpenAI</b> lalu isi Base URL kustom Anda.</p>' +
    '<div class="form-grid mt12"><div class="field"><label>Type</label><select id="pv-type">' + typeOptions + '</select></div>' +
    '<div class="field"><label>Name</label><input id="pv-name" placeholder="mis. OpenAI"></div>' +
    '<div class="field"><label>Base URL (opsional)</label><input id="pv-url" placeholder="https://..."></div>' +
    '<div class="field"><label>API Key (opsional)</label><input id="pv-key" type="password" placeholder="sk-..."></div>' +
    '<div class="field"><label>Auth Type (opsional)</label><input id="pv-auth" placeholder="mis. bearer"></div>' +
    '<div class="field"><label>Models (opsional)</label><input id="pv-models" placeholder="gpt-4o, gpt-4o-mini"></div>' +
    '<div class="field"><label>Modality model di atas</label><select id="pv-models-mod"><option value="chat">chat</option><option value="image">image</option><option value="video">video</option></select></div></div>' +
    '<button class="btn" id="pv-add">Add Provider</button><div id="pv-msg" class="mt8"></div></div>' +
    '<div class="card mt16"><h3>Router Settings</h3><p class="muted small">Pilih model default per modality, atau biarkan router memilih otomatis.</p>' +
    '<div class="form-grid mt12"><div class="field"><label>Auto Router</label><div class="row"><button class="toggle' + (router.auto ? " on" : "") + '" id="rt-auto"></button><span><b>' + (router.auto ? "ON" : "OFF") + "</b></span></div></div>" +
    '<div class="field"><label>Chat Model</label><select id="rt-chat">' + modelOptions("chat", router.chat_model_id) + '</select></div>' +
    '<div class="field"><label>Image Model</label><select id="rt-image">' + modelOptions("image", router.image_model_id) + '</select></div>' +
    '<div class="field"><label>Video Model</label><select id="rt-video">' + modelOptions("video", router.video_model_id) + '</select></div></div>' +
    '<button class="btn" id="rt-save">Save Router Settings</button></div>' +
    '<div id="prov-models" class="mt16"></div>';

  $("#pv-add", page).onclick = async () => {
    const type = $("#pv-type", page).value, name = $("#pv-name", page).value.trim();
    if (!name) { toast("Isi nama provider.", "error"); return; }
    try {
      const d = await apiPost("/api/providers", { type, name, base_url: $("#pv-url", page).value.trim() || undefined, api_key: $("#pv-key", page).value.trim() || undefined, auth_type: $("#pv-auth", page).value.trim() || undefined, models: $("#pv-models", page).value.trim() || undefined, models_modality: $("#pv-models-mod", page).value });
      toast("Provider ditambahkan." + (d.models_added ? " (" + d.models_added + " model)" : ""), "ok"); renderPage();
    } catch (e) { apiErrorToast(e); }
  };
  $("#rt-save", page).onclick = async () => {
    try {
      await apiPost("/api/providers/router/settings", { auto: $("#rt-auto", page).classList.contains("on"), chat_model_id: $("#rt-chat", page).value.trim() || undefined, image_model_id: $("#rt-image", page).value.trim() || undefined, video_model_id: $("#rt-video", page).value.trim() || undefined });
      toast("Router settings disimpan.", "ok");
    } catch (e) { apiErrorToast(e); }
  };
  $("#rt-auto", page).onclick = (e) => e.currentTarget.classList.toggle("on");
  $$("[data-edit-prov]", page).forEach(b => b.onclick = () => {
    const box = $("#prov-models", page);
    box.innerHTML = '<h3>Edit Provider — ' + esc(b.dataset.pname) + '</h3>' +
      '<div class="form-grid"><div class="field"><label>Name</label><input id="ep-name" value="' + esc(b.dataset.pname) + '"></div>' +
      '<div class="field"><label>Base URL</label><input id="ep-url" value="' + esc(b.dataset.purl) + '"></div></div>' +
      '<div class="form-grid"><div class="field"><label>API Key</label><input id="ep-key" type="password" placeholder="kosongkan bila tidak berubah"></div>' +
      '<div class="field"><label>Auth Type</label><input id="ep-auth" value="' + esc(b.dataset.pauth || "api_key") + '"></div></div>' +
      '<div class="row mt12"><button class="btn" id="ep-save">Save</button><button class="btn ghost" id="ep-cancel">Cancel</button></div><div id="ep-msg" class="mt8"></div>';
    $("#ep-cancel", box).onclick = () => { box.innerHTML = ""; };
    $("#ep-save", box).onclick = async () => {
      const name = $("#ep-name", box).value.trim();
      if (!name) { $("#ep-msg", box).textContent = "Isi nama provider."; return; }
      const body = { type: b.dataset.ptype, name: name, base_url: $("#ep-url", box).value.trim(), auth_type: $("#ep-auth", box).value.trim() || "api_key" };
      const key = $("#ep-key", box).value.trim();
      if (key) body.api_key = key;
      try { await apiPut("/api/providers/" + encodeURIComponent(b.dataset.editProv), body); toast("Provider diperbarui.", "ok"); renderPage(); }
      catch (e) { $("#ep-msg", box).textContent = e.message; }
    };
  });
  $$("[data-del-prov]", page).forEach(b => b.onclick = async () => {
    const ok = await confirmDialog("Delete Provider", "Hapus provider ini?", "Yes, delete");
    if (!ok) return;
    try { await apiDel("/api/providers/" + encodeURIComponent(b.dataset.delProv)); toast("Provider dihapus.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $$("[data-models]", page).forEach(b => b.onclick = async () => {
    const box = $("#prov-models", page);
    box.innerHTML = '<div class="card"><p class="muted">Loading models...</p></div>';
    try {
      const d = await apiGet("/api/providers/" + encodeURIComponent(b.dataset.models) + "/models");
      const models = d.models || [];
      box.innerHTML = '<div class="card"><h3>Models — ' + esc(b.dataset.pname) + '</h3>' +
        (models.length ? models.map(m => '<div class="list-item"><div class="space-between"><div><b>' + esc(m.model) + '</b> <span class="kbd-tag">' + esc(m.modality || "?") + "</span></div><div class=\"row\">" +
          '<button class="btn sm" data-test-model="' + esc(b.dataset.models) + '" data-model="' + esc(m.model) + '" data-modality="' + esc(m.modality || "chat") + '">Test</button>' +
          '<button class="btn ghost sm" style="color:var(--red)" data-del-model="' + esc(m.id) + '" data-model-name="' + esc(m.model) + '">Delete</button></div></div></div>').join("") : '<p class="empty">Belum ada model.</p>') +
        '<div class="form-grid mt12"><div class="field"><label>Model</label><input id="nm-model" placeholder="nama model"></div>' +
        '<div class="field"><label>Modality</label><select id="nm-mod"><option value="chat">chat</option><option value="image">image</option><option value="video">video</option></select></div></div>' +
        '<button class="btn" id="nm-add">Add Model</button><div id="nm-msg" class="mt8"></div></div>';
      $$("[data-test-model]", box).forEach(tb => tb.onclick = async () => {
        try {
          const r = await apiPost("/api/providers/" + encodeURIComponent(tb.dataset.testModel) + "/test-model", { model: tb.dataset.model, modality: tb.dataset.modality });
          toast("Model " + r.model + ": " + (r.usable ? "usable" : "not usable") + (r.reason ? " — " + r.reason : "") + (r.detail ? " (" + r.detail + ")" : "") + (r.message ? ". " + r.message : ""), r.usable ? "ok" : "error");
        } catch (e) { apiErrorToast(e); }
      });
      $$("[data-del-model]", box).forEach(db => db.onclick = async () => {
        if (!await confirmDialog("Delete Model", "Hapus model " + db.dataset.modelName + "?", "Yes, delete")) return;
        try { await apiDel("/api/providers/" + encodeURIComponent(b.dataset.models) + "/models/" + encodeURIComponent(db.dataset.delModel)); toast("Model dihapus.", "ok"); b.click(); }
        catch (e) { apiErrorToast(e); }
      });
      $("#nm-add", box).onclick = async () => {
        const model = $("#nm-model", box).value.trim();
        if (!model) { toast("Isi nama model.", "error"); return; }
        try { await apiPost("/api/providers/" + encodeURIComponent(b.dataset.models) + "/models", { model, modality: $("#nm-mod", box).value }); toast("Model ditambahkan.", "ok"); b.click(); }
        catch (e) { apiErrorToast(e); }
      };
    } catch (e) { box.innerHTML = '<div class="card"><div class="alert red">' + esc(e.message) + "</div></div>"; }
  });
}

/* ================= SKILL AND TOOL ================= */
async function pageSkills(page) {
  const [sk, tl, inst] = await Promise.all([
    apiGet("/api/skills"),
    apiGet("/api/tools"),
    apiGet("/api/skills/installs").catch(() => ({ installs: [] })),
  ]);
  const skills = sk.skills || [], tools = tl.tools || [], installs = inst.installs || [];
  page.innerHTML =
    pageHead("Skill and Tool", "Skill dan tool yang bisa dipakai agent") +
    '<div class="grid grid2">' +
    '<div class="card"><h3>Skills</h3>' +
    (skills.length ? skills.map(s => '<div class="list-item"><div class="space-between"><div><b>' + esc(s.name) + '</b><div class="muted small">' + esc(s.description || "") + "</div>" +
      (s.steps ? '<div class="small muted">Steps: ' + esc(Array.isArray(s.steps) ? s.steps.join(" → ") : s.steps) + "</div>" : "") +
      (s.source_url ? '<div class="small"><a href="' + esc(s.source_url) + '" target="_blank" rel="noopener">' + esc(s.source_url) + "</a></div>" : "") + "</div>" +
      '<button class="btn ghost sm" style="color:var(--red)" data-del-skill="' + esc(s.id) + '">Delete</button></div></div>').join("") : '<p class="empty">Belum ada skill.</p>') +
    '<h3 class="mt16 mb8">Create Skill</h3><div class="field"><label>Name</label><input id="sk-name" placeholder="Nama skill"></div>' +
    '<div class="field"><label>Description (opsional)</label><input id="sk-desc" placeholder="Deskripsi skill"></div>' +
    '<div class="field"><label>Steps (opsional, pisahkan dengan koma)</label><input id="sk-steps" placeholder="langkah 1, langkah 2"></div>' +
    '<button class="btn" id="sk-add">Create Skill</button></div>' +
    '<div class="card"><h3>Tools</h3>' +
    (tools.length ? tools.map(t => '<div class="list-item"><div class="space-between"><div><b>' + esc(t.name) + "</b>" +
      (t.kind ? ' <span class="kbd-tag">' + esc(t.kind) + "</span>" : "") +
      (t.detail ? '<div class="muted small">' + esc(typeof t.detail === "string" ? t.detail : JSON.stringify(t.detail)) + "</div>" : "") + "</div>" +
      '<button class="btn ghost sm" style="color:var(--red)" data-del-tool="' + esc(t.id) + '">Delete</button></div></div>').join("") : '<p class="empty">Belum ada tool.</p>') +
    '<h3 class="mt16 mb8">Register Tool</h3><div class="field"><label>Name</label><input id="tl-name" placeholder="Nama tool"></div>' +
    '<div class="form-grid"><div class="field"><label>Kind (opsional)</label><input id="tl-kind" placeholder="mis. api, cli"></div>' +
    '<div class="field"><label>Detail (opsional)</label><input id="tl-detail" placeholder="Detail tool"></div></div>' +
    '<button class="btn" id="tl-add">Register Tool</button></div></div>' +
    '<div class="card mt16"><h3>Install Skill / Tool</h3><p class="muted small">Install dari sumber eksternal. API akan mengembalikan risk disclosure — keputusan tetap di tangan Anda, client tidak pernah menolak.</p>' +
    '<div class="form-grid mt12"><div class="field"><label>Name</label><input id="in-name" placeholder="Nama skill/tool"></div>' +
    '<div class="field"><label>Source URL</label><input id="in-url" placeholder="https://..."></div></div>' +
    '<button class="btn" id="in-check">Check Install</button><div id="in-result" class="mt12"></div></div>' +
    (installs.length ? '<div class="card mt16"><h3>Install History</h3>' + installs.map(x => '<div class="list-item small">' + esc(typeof x === "object" ? JSON.stringify(x) : String(x)) + "</div>").join("") + "</div>" : "");

  $("#sk-add", page).onclick = async () => {
    const name = $("#sk-name", page).value.trim();
    if (!name) { toast("Isi nama skill.", "error"); return; }
    try {
      await apiPost("/api/skills", { name, description: $("#sk-desc", page).value.trim() || undefined, steps: $("#sk-steps", page).value.trim() ? $("#sk-steps", page).value.split(",").map(s => s.trim()).filter(Boolean) : undefined });
      toast("Skill dibuat.", "ok"); renderPage();
    } catch (e) { apiErrorToast(e); }
  };
  $$("[data-del-skill]", page).forEach(b => b.onclick = async () => {
    const ok = await confirmDialog("Delete Skill", "Hapus skill ini?", "Yes, delete");
    if (!ok) return;
    try { await apiDel("/api/skills/" + encodeURIComponent(b.dataset.delSkill)); toast("Skill dihapus.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $("#tl-add", page).onclick = async () => {
    const name = $("#tl-name", page).value.trim();
    if (!name) { toast("Isi nama tool.", "error"); return; }
    try {
      await apiPost("/api/tools", { name, kind: $("#tl-kind", page).value.trim() || undefined, detail: $("#tl-detail", page).value.trim() || undefined });
      toast("Tool terdaftar.", "ok"); renderPage();
    } catch (e) { apiErrorToast(e); }
  };
  $$("[data-del-tool]", page).forEach(b => b.onclick = async () => {
    const ok = await confirmDialog("Delete Tool", "Hapus tool ini?", "Yes, delete");
    if (!ok) return;
    try { await apiDel("/api/tools/" + encodeURIComponent(b.dataset.delTool)); toast("Tool dihapus.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $("#in-check", page).onclick = async () => {
    const name = $("#in-name", page).value.trim(), source_url = $("#in-url", page).value.trim();
    if (!name || !source_url) { toast("Isi nama dan source URL.", "error"); return; }
    const box = $("#in-result", page);
    box.innerHTML = '<p class="muted small">Memeriksa sumber...</p>';
    try {
      const d = await apiPost("/api/skills/install", { name, source_url });
      box.innerHTML = '<div class="alert ' + (d.status === "installed" ? "green" : "amber") + '"><b>Status: ' + esc(d.status) + '</b><br>' +
        (d.risk_note ? "Risk: " + esc(d.risk_note) + "<br>" : "") +
        (d.problem ? "Problem: " + esc(d.problem) + "<br>" : "") +
        (d.reachable != null ? "Reachable: " + (d.reachable ? "yes" : "no") + "<br>" : "") +
        esc(d.message || "") + "</div>" +
        (d.status !== "installed" ? '<button class="btn mt8" id="in-proceed">Install (proceed)</button>' : "");
      const proceed = $("#in-proceed", box);
      if (proceed) proceed.onclick = async () => {
        try {
          const r2 = await apiPost("/api/skills/install", { name, source_url, proceed: true });
          box.innerHTML = '<div class="alert ' + (r2.status === "installed" ? "green" : "amber") + '"><b>Status: ' + esc(r2.status) + '</b><br>' + esc(r2.message || r2.risk_note || "") + "</div>";
          if (r2.status === "installed") { toast("Install selesai.", "ok"); renderPage(); }
        } catch (e) { apiErrorToast(e); }
      };
    } catch (e) { box.innerHTML = '<div class="alert red">' + esc(e.message) + "</div>"; }
  };
}

/* ================= MESSAGES ================= */
async function pageMessages(page) {
  const [inbox, ownerMsgs] = await Promise.all([
    apiGet("/api/inbox"),
    apiGet("/api/inbox/owner-messages").catch(() => ({ messages: [], pending_popup: [] })),
  ]);
  const msgs = inbox.messages || [];
  const om = ownerMsgs.messages || [];
  const levelPill = (l) => l === "urgent" ? '<span class="pill red">urgent</span>' : '<span class="pill blue">info</span>';
  page.innerHTML =
    pageHead("Messages", "Menu Pesan — " + (inbox.unread_count || 0) + " belum dibaca", "") +
    '<div class="card mb16"><div class="space-between"><h3>Owner Messages</h3>' + (om.some(m => !m.read_at) ? '<button class="btn sm" id="om-read-all">Mark All as Read</button>' : "") + '</div><p class="muted small">Pesan dari owner — yang belum dibaca akan muncul sebagai popup saat login sampai Anda klik “Sudah”.</p>' +
    (om.length ? om.map(m => '<div class="list-item" style="' + (m.read_at ? "" : "background:#fffbeb;border-radius:8px") + '"><div class="space-between"><div><b>' + esc(m.body || "") + "</b>" +
      '<div class="muted small">' + fmtDate(m.created_at) + (m.link_url ? ' · <a href="' + esc(m.link_url) + '" target="_blank" rel="noopener">' + esc(m.button_label || "Open link") + "</a>" : "") + "</div></div>" +
      '<div style="display:flex;gap:6px;align-items:center">' +
      (m.read_at ? '<span class="pill gray">Read</span><button class="btn ghost sm" data-unread-om="' + esc(m.id) + '">Mark as Unread</button>' : '<button class="btn sm" data-read-om="' + esc(m.id) + '">Mark as Read</button>') +
      (m.acked ? '<span class="pill green">Sudah dibaca</span>' : '<button class="btn sm" data-ack-om="' + esc(m.id) + '">Sudah</button>') + "</div></div></div>").join("") : '<p class="empty">Tidak ada pesan owner.</p>') + "</div>" +
    '<div class="card"><div class="space-between"><h3>Inbox</h3>' + ((inbox.unread_count || 0) > 0 ? '<button class="btn sm" id="inbox-read-all">Mark All as Read</button>' : "") + '</div><p class="muted small">Unread: ' + (inbox.unread_count || 0) + (inbox.unread_by_project ? " · " + esc(JSON.stringify(inbox.unread_by_project)) : "") + "</p>" +
    (msgs.length ? msgs.map(m => '<div class="list-item"' + (m.read_at ? "" : ' style="background:#fffbeb;border-radius:8px"') + '><div class="space-between"><div><b>' + esc(m.title || m.body || m.id) + "</b> " + levelPill(m.level) +
      (m.project_id ? ' <span class="kbd-tag">' + esc(m.project_id) + "</span>" : "") +
      (m.body && m.title ? '<div class="muted small">' + esc(m.body) + "</div>" : "") +
      '<div class="muted small">' + fmtDate(m.created_at) + "</div></div>" +
      (m.read_at ? '<span class="pill gray">Read</span><button class="btn ghost sm" data-unread-msg="' + esc(m.id) + '">Mark Unread</button>' : '<button class="btn sm" data-read-msg="' + esc(m.id) + '">Mark Read</button>') + "</div></div>").join("") : '<p class="empty">Inbox kosong.</p>') + "</div>";

  $$("[data-read-msg]", page).forEach(b => b.onclick = async () => {
    try { await apiPost("/api/inbox/" + encodeURIComponent(b.dataset.readMsg) + "/read", {}); toast("Ditandai sudah dibaca.", "ok"); await loadUnread(); refreshNavBadges(); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $$("[data-unread-msg]", page).forEach(b => b.onclick = async () => {
    try { await apiPost("/api/inbox/" + encodeURIComponent(b.dataset.unreadMsg) + "/unread", {}); toast("Ditandai belum dibaca.", "ok"); await loadUnread(); refreshNavBadges(); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $$("[data-read-om]", page).forEach(b => b.onclick = async () => {
    try { await apiPost("/api/inbox/owner-messages/" + encodeURIComponent(b.dataset.readOm) + "/read", {}); toast("Ditandai sudah dibaca.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $$("[data-unread-om]", page).forEach(b => b.onclick = async () => {
    try { await apiPost("/api/inbox/owner-messages/" + encodeURIComponent(b.dataset.unreadOm) + "/unread", {}); toast("Ditandai belum dibaca.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  $$("[data-ack-om]", page).forEach(b => b.onclick = async () => {
    try { await apiPost("/api/inbox/owner-messages/" + encodeURIComponent(b.dataset.ackOm) + "/ack", {}); toast("Pesan owner dikonfirmasi.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  });
  // Mark All as Read (3 Des 2026, perintah owner) — satu klik menandai
  // semua pesan di daftar itu sudah dibaca; badge angka ikut hilang.
  const bAll = $("#inbox-read-all", page);
  if (bAll) bAll.onclick = async () => {
    try { await apiPost("/api/inbox/read-all", {}); toast("Semua pesan ditandai sudah dibaca.", "ok"); await loadUnread(); refreshNavBadges(); renderPage(); }
    catch (e) { apiErrorToast(e); }
  };
  const bOmAll = $("#om-read-all", page);
  if (bOmAll) bOmAll.onclick = async () => {
    try { await apiPost("/api/inbox/owner-messages/read-all", {}); toast("Semua pesan owner ditandai sudah dibaca.", "ok"); renderPage(); }
    catch (e) { apiErrorToast(e); }
  };
}

/* ================= ADD NEW PROJECT ================= */
async function pageAddProject(page) {
  const tpls = await apiGet("/api/templates").catch(() => ({ templates: [] }));
  const tplOptions = '<option value="">— None —</option>' + (tpls.templates || []).map(t => '<option value="' + esc(t.id) + '">' + esc(t.name) + " (" + esc(t.category || "") + ")</option>").join("");
  page.innerHTML =
    pageHead("Add New Project", "Buat project baru — leader dan agent akan dibuat otomatis") +
    '<div class="card" style="max-width:640px"><div class="field"><label>Project Name</label><input id="np-name" placeholder="Nama project"></div>' +
    '<div class="field"><label>Description</label><textarea id="np-desc" rows="3" placeholder="Deskripsi project..."></textarea></div>' +
    '<div class="form-grid"><div class="field"><label>Template</label><select id="np-tpl">' + tplOptions + '</select></div>' +
    '<div class="field"><label>Niche</label><input id="np-niche" placeholder="mis. edukasi, kuliner"></div>' +
    '<div class="field"><label>Timezone</label><select id="np-tz"><option value="Asia/Jakarta">Asia/Jakarta (WIB)</option><option value="Asia/Makassar">Asia/Makassar (WITA)</option><option value="Asia/Jayapura">Asia/Jayapura (WIT)</option><option value="UTC">UTC</option><option value="America/New_York">America/New_York (ET)</option></select></div></div>' +
    '<button class="btn" id="np-create">Create Project</button><div id="np-msg" class="mt8"></div></div>';

  $("#np-create", page).onclick = async () => {
    const name = $("#np-name", page).value.trim();
    if (!name) { toast("Isi nama project.", "error"); return; }
    try {
      const p = await apiPost("/api/projects", { name, description: $("#np-desc", page).value.trim() || undefined, template_id: $("#np-tpl", page).value || undefined, niche: $("#np-niche", page).value.trim() || undefined, timezone: $("#np-tz", page).value });
      toast("Project dibuat.", "ok");
      go("project", p.id);
    } catch (e) { $("#np-msg", page).innerHTML = '<div class="alert red">' + esc(e.message) + "</div>"; }
  };
}

/* ================= PROJECT PAGE ================= */
async function pageProject(page, id) {
  if (!id) { page.innerHTML = '<div class="alert amber">Project tidak ditemukan.</div>'; return; }
  const p = await apiGet("/api/projects/" + encodeURIComponent(id));
  const [checklist, agents, leader, tasks, schedules, bibles, leaderRules, projConns] = await Promise.all([
    apiGet("/api/projects/" + encodeURIComponent(id) + "/checklist").catch(() => ({ checklist: [], done: 0, total: 0 })),
    apiGet("/api/projects/" + encodeURIComponent(id) + "/agents").catch(() => ({ agents: [] })),
    apiGet("/api/projects/" + encodeURIComponent(id) + "/leader").catch(() => null),
    apiGet("/api/projects/" + encodeURIComponent(id) + "/tasks").catch(() => ({ tasks: [] })),
    apiGet("/api/projects/" + encodeURIComponent(id) + "/schedules").catch(() => ({ schedules: [] })),
    apiGet("/api/bibles").catch(() => ({ bibles: [] })),
    apiGet("/api/projects/" + encodeURIComponent(id) + "/leader/rules").catch(() => ({ rules: [] })),
    apiGet("/api/projects/" + encodeURIComponent(id) + "/connections").catch(() => ({ connections: [] })),
  ]);
  const cl = checklist.checklist || [];
  const assignedBibles = (bibles.bibles || []).filter(b => Array.isArray(b.projects) && b.projects.includes(id));
  // Tab 'holidays' dihapus (tambahan 11): isinya pindah ke dalam tab calendar.
  const tab = (state.projectTab === "holidays" ? "calendar" : state.projectTab) || "overview";
  const tabBtn = (key, label) => '<button class="tab' + (tab === key ? " active" : "") + '" data-ptab="' + key + '">' + label + "</button>";
  page.innerHTML =
    pageHead(p.name || "Project", p.description || "Tidak ada deskripsi", '<span class="pill ' + (p.status === "active" ? "green" : "gray") + '">' + esc(p.status || "—") + "</span>") +
    '<div class="tabs">' + tabBtn("overview", "Overview") + tabBtn("tasks", "Tasks") + tabBtn("scheduler", "Scheduler") + tabBtn("log", "Log") + tabBtn("other", "Other") + tabBtn("gallery", "Gallery") + tabBtn("stats", "Stats") + tabBtn("calendar", "Content Calendar") + tabBtn("ab", "A/B Tests") + "</div>" +
    '<div id="proj-tab"></div>';
  $$("[data-ptab]", page).forEach(b => b.onclick = () => { state.projectTab = b.dataset.ptab; renderPage(); });

  const box = $("#proj-tab", page);
  const refresh = () => renderPage();

  if (tab === "overview") {
    const agentRows = (agents.agents || []).map(a =>
      "<tr><td><b>" + esc(a.name) + "</b></td><td>" + esc(a.role || "—") + "</td><td>" + esc(a.jobdesk || "—") + "</td><td>" + esc(a.status || "—") + "</td><td>" + fmtDate(a.last_worked_at) + "</td>" +
      '<td><button class="btn ghost sm" data-edit-job="' + esc(a.id) + '" data-job="' + esc(a.jobdesk || "") + '">Edit Jobdesk</button></td></tr>').join("");
    // Koneksi Platform — daftar HANYA yang tertaut ke project ini (3 Des
    // 2026: yang belum tertaut jangan di-show di list, cukup di dropdown
    // Tambah); + Lepas/Edit/Hapus per baris tertaut + form Tambah via
    // dropdown koneksi 'connected' yang BELUM tertaut.
    const _conns = projConns.connections || [];
    const _linkedConns = _conns.filter(c => c.linked);
    const _addCandidates = _conns.filter(c => c.status === "connected" && !c.linked);
    const _connRows = _linkedConns.length
      ? _linkedConns.map(c => '<div class="list-item"><div class="space-between"><div><b>' + esc(c.platform) + '</b> — ' + esc(c.account_name || "—") + ' <span class="pill ' + (c.status === "connected" ? "green" : c.status === "error" ? "red" : "gray") + '">' + esc(c.status || "—") + "</span>" + ' <span class="pill blue">Tertaut</span>' + "</div>" +
      '<div class="row"><button class="btn ghost sm" data-conn-link="' + esc(c.id) + '" data-linked="true" title="Lepas tautan dari project ini saja — koneksi tetap ada di akun">Lepas</button>' +
      '<button class="btn ghost sm" data-conn-edit="' + esc(c.id) + '" data-platform="' + esc(c.platform) + '">Edit</button>' +
      '<button class="btn ghost sm" style="color:var(--red)" data-conn-del="' + esc(c.id) + '" data-platform="' + esc(c.platform) + '" data-name="' + esc(c.account_name || "—") + '" title="Hapus koneksi ini dari AKUN — bukan hanya lepas dari project ini">Hapus</button></div></div></div>').join("")
      : '<p class="muted small">Belum ada koneksi yang tertaut ke project ini — tambah dari dropdown di bawah.</p>';
    const _connAdd = !_conns.length
      ? '<p class="muted small">Belum ada koneksi di akun ini — tambah di menu Connection.</p>'
      : !_conns.some(c => c.status === "connected")
        ? '<p class="muted small">Belum ada platform yang terkoneksi — hubungkan dulu di menu Connection.</p>'
        : !_addCandidates.length
          ? '<p class="muted small">Semua koneksi yang terkoneksi sudah tertaut ke project ini.</p>'
          : '<div class="form-grid mt12"><div class="field"><label>Tambah koneksi</label><select id="pc-add-select">' +
          _addCandidates.map(c => '<option value="' + esc(c.id) + '">' + esc(c.platform) + " — " + esc(c.account_name || "—") + "</option>").join("") +
          '</select></div></div><div class="row"><button class="btn" id="pc-add">Tambah</button></div><div id="pc-add-msg" class="mt8"></div>';
    box.innerHTML =
      '<div class="grid grid2">' +
      '<div class="card"><h3>Description</h3><p class="muted small">' + esc(p.description || "Tidak ada deskripsi.") + '</p>' +
      '<div class="row mt8"><span class="kbd-tag">Niche: ' + esc(p.niche || "—") + '</span><span class="kbd-tag">Timezone: ' + esc(p.timezone || "—") + '</span></div>' +
      '<div class="row mt12"><button class="btn" id="pd-edit">Edit</button></div><div id="pd-msg" class="mt8"></div></div>' +
      '<div class="card"><h3>Checklist</h3><p class="muted small">' + (checklist.done || 0) + " of " + (checklist.total || cl.length) + ' selesai</p>' +
      cl.map(c => '<div class="check"><span class="box ' + (c.done ? "done" : "todo") + '">' + (c.done ? "✓" : "") + "</span><div><b>" + esc(c.label || c.key) + "</b></div></div>").join("") +
      '<h3 class="mt16 mb8">Automation</h3><div class="row"><button class="toggle' + (p.automation_enabled ? " on" : "") + '" id="pa-toggle"></button><span><b>' + (p.automation_enabled ? "ON" : "OFF") + "</b></span></div>" +
      '<div id="pa-msg" class="mt8"></div></div></div>' +
      '<div class="card mt16"><h3>Bible Assignments</h3>' +
      (assignedBibles.length ? assignedBibles.map(b => '<div class="list-item"><div class="space-between"><div><b>' + esc(b.name) + '</b> <span class="kbd-tag">' + esc(b.kind) + "</span></div>" +
        '<button class="btn ghost sm" style="color:var(--red)" data-unassign="' + esc(b.id) + '">Unassign</button></div></div>').join("") : '<p class="muted small">Belum ada bible yang di-assign ke project ini.</p>') +
      '<div class="row mt12"><select id="ab-select">' + (bibles.bibles || []).map(b => '<option value="' + esc(b.id) + '">' + esc(b.name) + "</option>").join("") + '</select><button class="btn" id="ab-assign">Assign Bible</button></div></div>' +
      '<div class="card mt16"><h3>Leader</h3>' + (leader
        ? '<div class="space-between"><div><b>' + esc(leader.name || "Leader") + "</b> " + (leader.working ? '<span class="pill green">Working</span>' : '<span class="pill gray">Idle</span>') +
          (leader.task ? '<div class="muted small">Task: ' + esc(leader.task) + "</div>" : "") +
          (leader.role ? '<div class="muted small">Role: ' + esc(leader.role) + "</div>" : "") + "</div>" +
          '<div class="row"><button class="btn sm" id="leader-check">Check</button><button class="btn secondary sm" id="leader-summary">Daily Summary</button></div></div>' +
          '<div id="leader-result" class="mt12"></div>' +
          '<div class="field mt12"><label>Aturan Leader (satu per baris)</label><textarea id="leader-rules" rows="4" placeholder="Aturan leader project ini...">' + esc((leaderRules.rules || []).join("\n")) + '</textarea></div>' +
          '<div class="row"><button class="btn sm" id="leader-rules-save">Save Aturan</button><button class="btn sm" id="leader-tick">Jalankan Leader Tick</button></div><div id="leader-rules-msg" class="mt8"></div>'
        : '<p class="muted small">Belum ada leader untuk project ini.</p>') + "</div>" +
      '<div class="card mt16"><h3>Agents</h3><div style="overflow-x:auto"><table><thead><tr><th>Name</th><th>Role</th><th>Jobdesk</th><th>Status</th><th>Last Worked</th><th></th></tr></thead><tbody>' +
      (agentRows || '<tr><td colspan="6"><p class="empty">Belum ada agent.</p></td></tr>') + "</tbody></table></div>" +
      (leader ? '<button class="btn secondary mt12" id="decide-agents">Decide Agents (Leader)</button>' : "") + "</div>" +
      '<div class="card mt16"><h3>Koneksi Platform</h3><p class="muted small">Koneksi tanpa project = bisa dipakai semua project; bila project ini sudah punya koneksi tertaut untuk satu platform, hanya koneksi tertaut itu yang dipakai.</p>' +
      _connRows + _connAdd + "</div>";

    // Edit project lewat modal (3 Des 2026): semua field (name,
    // description, niche, timezone) diedit di sini; kartu hanya read-only.
    // Field yang dikosongkan owner dikirim dengan nilai lamanya (kecuali
    // description yang memang boleh kosong) — jangan sampai PUT menimpa
    // data dengan string kosong diam-diam.
    $("#pd-edit", box).onclick = () => {
      openModal('<h3>Edit Project</h3>' +
        '<div class="field mt12"><label>Name</label><input id="ep-name" value="' + esc(p.name || "") + '"></div>' +
        '<div class="field"><label>Description</label><textarea id="ep-desc" rows="3">' + esc(p.description || "") + '</textarea></div>' +
        '<div class="field"><label>Niche</label><input id="ep-niche" value="' + esc(p.niche || "") + '"></div>' +
        '<div class="field"><label>Timezone</label><input id="ep-tz" value="' + esc(p.timezone || "") + '" placeholder="Asia/Jakarta"><p class="muted small">Contoh: Asia/Jakarta, America/New_York</p></div>' +
        '<div class="row" style="justify-content:flex-end"><button class="btn secondary" id="ep-cancel">Batal</button><button class="btn" id="ep-save">Simpan</button></div>');
      $("#ep-cancel").onclick = () => closeModal();
      $("#ep-save").onclick = async () => {
        const name = $("#ep-name").value.trim() || p.name;
        const description = $("#ep-desc").value.trim();
        const niche = $("#ep-niche").value.trim() || p.niche || "";
        const timezone = $("#ep-tz").value.trim() || p.timezone || "Asia/Jakarta";
        try {
          await apiPut("/api/projects/" + encodeURIComponent(id), { name, description, niche, timezone });
          closeModal(); toast("Project disimpan.", "ok"); refresh();
        } catch (e) { apiErrorToast(e); }
      };
    };
    $("#pa-toggle", box).onclick = async () => {
      const target = !p.automation_enabled;
      try {
        const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/automation", { enabled: target });
        let msg = '<div class="alert green">' + esc(d.message || ("Automation " + (d.automation_enabled ? "ON" : "OFF") + ".")) + "</div>";
        if (d.warnings && d.warnings.length) {
          msg += '<div class="alert amber mt8"><b>Warnings:</b><ul>' + d.warnings.map(w => "<li>" + esc(w.missing || w) + (w.effect ? " — " + esc(w.effect) : "") + "</li>").join("") + "</ul></div>";
        }
        $("#pa-msg", box).innerHTML = msg;
        setTimeout(refresh, 1200);
      } catch (e) { $("#pa-msg", box).innerHTML = '<div class="alert red">' + esc(e.message) + "</div>"; }
    };
    $$("[data-unassign]", box).forEach(b => b.onclick = async () => {
      try { await apiDel("/api/bibles/" + encodeURIComponent(b.dataset.unassign) + "/assign/" + encodeURIComponent(id)); toast("Bible di-unassign.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    });
    const asBtn = $("#ab-assign", box);
    if (asBtn) asBtn.onclick = async () => {
      try { await apiPost("/api/bibles/" + encodeURIComponent($("#ab-select", box).value) + "/assign", { project_id: id }); toast("Bible di-assign.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    $$("[data-edit-job]", box).forEach(b => b.onclick = () => {
      openModal('<h3>Edit Jobdesk</h3><div class="field mt12"><label>Jobdesk</label><textarea id="ej-text" rows="4">' + esc(b.dataset.job || "") + "</textarea></div>" +
        '<div class="row" style="justify-content:flex-end"><button class="btn secondary" onclick="closeModal()">Cancel</button><button class="btn" id="ej-save">Save</button></div>');
      $("#ej-save").onclick = async () => {
        try { await apiPut("/api/projects/" + encodeURIComponent(id) + "/agents/" + encodeURIComponent(b.dataset.editJob), { jobdesk: $("#ej-text").value.trim() }); closeModal(); toast("Jobdesk disimpan.", "ok"); refresh(); }
        catch (e) { apiErrorToast(e); }
      };
    });
    const lc = $("#leader-check", box);
    if (lc) lc.onclick = async () => {
      try { const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/leader/check", {}); $("#leader-result", box).innerHTML = '<div class="codebox">' + esc(JSON.stringify(d, null, 2)) + "</div>"; }
      catch (e) { apiErrorToast(e); }
    };
    const ls = $("#leader-summary", box);
    if (ls) ls.onclick = async () => {
      try { const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/leader/daily-summary", {}); $("#leader-result", box).innerHTML = '<div class="alert blue">' + esc(d.summary || JSON.stringify(d)) + "</div>"; }
      catch (e) { apiErrorToast(e); }
    };
    const da = $("#decide-agents", box);
    if (da) da.onclick = async () => {
      try { const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/leader/decide-agents", {}); toast("Agents created: " + (d.agents_created ?? "?") + ".", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    const lrs = $("#leader-rules-save", box);
    if (lrs) lrs.onclick = async () => {
      try {
        const rules = $("#leader-rules", box).value.split("\n").map(s => s.trim()).filter(Boolean);
        await apiPost("/api/projects/" + encodeURIComponent(id) + "/leader/rules", { rules });
        $("#leader-rules-msg", box).innerHTML = '<div class="alert green">Aturan leader disimpan.</div>';
      } catch (e) { apiErrorToast(e); }
    };
    const lt = $("#leader-tick", box);
    if (lt) lt.onclick = async () => {
      try { const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/leader/tick", {}); $("#leader-result", box).innerHTML = '<div class="codebox">' + esc(JSON.stringify(d, null, 2)) + "</div>"; }
      catch (e) { apiErrorToast(e); }
    };
    $$("[data-conn-link]", box).forEach(b => b.onclick = async () => {
      try {
        const cid = b.dataset.connLink;
        if (b.dataset.linked === "true") await apiDel("/api/projects/" + encodeURIComponent(id) + "/connections/" + encodeURIComponent(cid));
        else await apiPost("/api/projects/" + encodeURIComponent(id) + "/connections/" + encodeURIComponent(cid), {});
        toast(b.dataset.linked === "true" ? "Tautan dilepas." : "Koneksi ditautkan.", "ok"); refresh();
      } catch (e) { apiErrorToast(e); }
    });
    // Tambah koneksi via dropdown (hanya yang 'connected'); bila yang
    // dipilih sudah tertaut, beri tahu tanpa memanggil API.
    const pcAddBtn = $("#pc-add", box);
    if (pcAddBtn) pcAddBtn.onclick = async () => {
      const cid = $("#pc-add-select", box).value;
      const already = (projConns.connections || []).find(c => String(c.id) === String(cid));
      if (already && already.linked) {
        $("#pc-add-msg", box).innerHTML = '<div class="alert amber">Koneksi itu sudah tertaut ke project ini.</div>';
        return;
      }
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/connections/" + encodeURIComponent(cid), {}); toast("Koneksi ditautkan.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    // Edit koneksi tertaut: ganti dengan koneksi 'connected' lain yang
    // platform-nya sama (modal, seperti Edit Project).
    $$("[data-conn-edit]", box).forEach(b => b.onclick = () => {
      const oldId = b.dataset.connEdit;
      const platform = b.dataset.connPlatform;
      const candidates = (projConns.connections || []).filter(c => c.platform === platform && c.status === "connected" && String(c.id) !== String(oldId));
      if (!candidates.length) {
        openModal('<h3>Edit Koneksi</h3><p class="muted mt12">Tidak ada koneksi ' + esc(platform) + ' lain yang terkoneksi untuk diganti.</p>' +
          '<div class="row mt16" style="justify-content:flex-end"><button class="btn secondary" onclick="closeModal()">Batal</button></div>');
        return;
      }
      openModal('<h3>Edit Koneksi</h3><div class="field mt12"><label>Ganti dengan</label><select id="pc-edit-select">' +
        candidates.map(c => '<option value="' + esc(c.id) + '">' + esc(c.platform) + " — " + esc(c.account_name || "—") + "</option>").join("") +
        '</select></div>' +
        '<div class="row mt16" style="justify-content:flex-end"><button class="btn secondary" onclick="closeModal()">Batal</button><button class="btn" id="pc-edit-save">Simpan</button></div>');
      $("#pc-edit-save").onclick = async () => {
        try {
          await apiPut("/api/projects/" + encodeURIComponent(id) + "/connections/" + encodeURIComponent(oldId), { new_connection_id: parseInt($("#pc-edit-select").value, 10) });
          closeModal(); toast("Koneksi diganti.", "ok"); refresh();
        } catch (e) { apiErrorToast(e); }
      };
    });
    // Hapus koneksi dari AKUN (bukan sekadar Lepas dari project ini):
    // konfirmasi ganda dua langkah di halaman — klik pertama menampilkan
    // peringatan, klik "Yakin hapus?" baru menghapus.
    $$("[data-conn-del]", box).forEach(b => b.onclick = () => {
      const item = b.closest(".list-item");
      const cid = b.dataset.connDel;
      const label = esc(b.dataset.platform) + " (" + esc(b.dataset.name || "—") + ")";
      item.innerHTML = '<div class="alert red">Menghapus koneksi <b>' + label + '</b> dari AKUN — bukan hanya dari project ini. Project lain yang memakai koneksi ini juga kehilangan aksesnya; token OAuth dicabut.</div>' +
        '<div class="row mt8"><button class="btn sm" style="color:var(--red)" data-conn-confirm="' + esc(cid) + '">Yakin hapus?</button><button class="btn ghost sm" data-conn-cancel>Batal</button></div>';
      $("[data-conn-confirm]", item).onclick = async () => {
        try { await apiDel("/api/connections/" + encodeURIComponent(cid) + "?confirm=true"); toast("Koneksi dihapus.", "ok"); refresh(); }
        catch (e) { apiErrorToast(e); }
      };
      $("[data-conn-cancel]", item).onclick = () => refresh();
    });
  }

  if (tab === "tasks") {
    const list = tasks.tasks || [];
    box.innerHTML =
      '<div class="card"><h3>Tasks</h3>' +
      (list.length ? list.map(t => '<div class="list-item"><div class="space-between"><div><b>' + esc(t.title) + "</b> " +
        '<span class="pill ' + (t.status === "done" ? "green" : t.status === "failed" ? "red" : t.status === "needs_owner" ? "amber" : "blue") + '">' + esc(t.status || "—") + "</span>" +
        (t.kind ? ' <span class="kbd-tag">' + esc(t.kind) + "</span>" : "") +
        (t.agent_name ? ' <span class="muted small">· ' + esc(t.agent_name) + "</span>" : "") +
        (t.revision != null ? ' <span class="muted small">rev ' + esc(t.revision) + "</span>" : "") + "</div>" +
        '<div class="row"><select data-task-status="' + esc(t.id) + '">' + ["pending", "running", "done", "failed", "needs_owner"].map(s => '<option value="' + s + '"' + (t.status === s ? " selected" : "") + ">" + s + "</option>").join("") + "</select>" +
        '<button class="btn ghost sm" data-revise="' + esc(t.id) + '">Revise</button></div></div></div>').join("") : '<p class="empty">Belum ada task.</p>') +
      '<div class="form-grid mt16"><div class="field"><label>New Task Title</label><input id="nt-title" placeholder="Judul task"></div>' +
      '<div class="field"><label>Kind (opsional)</label><input id="nt-kind" placeholder="mis. content, research"></div></div>' +
      '<button class="btn" id="nt-add">Create Task</button></div>';
    $("#nt-add", box).onclick = async () => {
      const title = $("#nt-title", box).value.trim();
      if (!title) { toast("Isi judul task.", "error"); return; }
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/tasks", { title, kind: $("#nt-kind", box).value.trim() || undefined }); toast("Task dibuat.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    $$("[data-task-status]", box).forEach(sel => sel.onchange = async () => {
      try { await apiPut("/api/projects/" + encodeURIComponent(id) + "/tasks/" + encodeURIComponent(sel.dataset.taskStatus), { status: sel.value }); toast("Status task diubah.", "ok"); }
      catch (e) { apiErrorToast(e); refresh(); }
    });
    $$("[data-revise]", box).forEach(b => b.onclick = async () => {
      try { const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/tasks/" + encodeURIComponent(b.dataset.revise) + "/revise", {}); toast("Revisi ke-" + (d.revision ?? "?") + " — status: " + (d.status || "—") + (d.status === "needs_owner" ? " (butuh owner, masuk inbox urgent)" : "") + ".", d.status === "needs_owner" ? "error" : "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    });
  }

  if (tab === "scheduler") {
    const list = schedules.schedules || [];
    box.innerHTML =
      '<div class="card"><h3>Scheduler</h3><p class="muted small">Waktu ditampilkan dalam WIB untuk perbandingan.</p>' +
      (list.length ? list.map(s => '<div class="list-item"><div class="space-between"><div><b>' + esc(s.name) + '</b> ' +
        '<span class="pill ' + (s.enabled ? "green" : "gray") + '">' + (s.enabled ? "Enabled" : "Disabled") + "</span>" +
        '<div class="muted small">Time: ' + esc(s.time) + " (" + esc(s.timezone || p.timezone || "Asia/Jakarta") + ") · WIB: " + esc(s.wib || s.wib_label || "—") + " · Days: " + esc(s.days || "setiap hari") +
        " · Task: " + esc(s.task || "—") + " · Last run: " + fmtDate(s.last_run_at) + " (" + esc(s.last_status || "—") + ") · Retries: " + esc(s.retry_count ?? 0) + (s.dry_run_done ? " · Dry-run done" : "") + "</div></div>" +
        '<div class="row"><button class="btn ghost sm" data-sch-toggle="' + esc(s.id) + '" data-enabled="' + (s.enabled ? "false" : "true") + '">' + (s.enabled ? "Disable" : "Enable") + "</button>" +
        '<button class="btn ghost sm" data-sch-dry="' + esc(s.id) + '">Dry-Run</button>' +
        '<button class="btn ghost sm" data-sch-run="' + esc(s.id) + '">Run</button>' +
        '<button class="btn ghost sm" data-sch-retry="' + esc(s.id) + '">Retry</button>' +
        '<button class="btn ghost sm" style="color:var(--red)" data-sch-del="' + esc(s.id) + '">Delete</button></div></div></div>').join("") : '<p class="empty">Belum ada jadwal.</p>') +
      '<h3 class="mt16 mb8">Create Schedule</h3><div class="form-grid"><div class="field"><label>Name</label><input id="ns-name" placeholder="Nama jadwal"></div>' +
      '<div class="field"><label>Time (HH:MM)</label><input id="ns-time" type="time" value="09:00"></div>' +
      '<div class="field"><label>Timezone</label><select id="ns-tz"><option value="Asia/Jakarta">Asia/Jakarta (WIB)</option><option value="Asia/Makassar">Asia/Makassar (WITA)</option><option value="Asia/Jayapura">Asia/Jayapura (WIT)</option><option value="UTC">UTC</option><option value="America/New_York">America/New_York (ET)</option></select></div>' +
      '<div class="field"><label>Days (opsional)</label><input id="ns-days" placeholder="mis. Tue,Thu,Sat — kosongkan = setiap hari"></div>' +
      '<div class="field"><label>Task</label><input id="ns-task" placeholder="Tugas yang dijalankan"></div></div>' +
      '<button class="btn" id="ns-add">Create Schedule</button><div id="ns-msg" class="mt8"></div></div>';
    $("#ns-add", box).onclick = async () => {
      const name = $("#ns-name", box).value.trim(), time = $("#ns-time", box).value;
      if (!name || !time) { toast("Isi nama dan waktu jadwal.", "error"); return; }
      try {
        const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/schedules", { name, time, timezone: $("#ns-tz", box).value, days: $("#ns-days", box).value.trim() || undefined, task: $("#ns-task", box).value.trim() || undefined });
        $("#ns-msg", box).innerHTML = '<div class="alert green">Jadwal dibuat — WIB: ' + esc(d.wib || d.wib_label || "—") + "</div>";
        refresh();
      } catch (e) { apiErrorToast(e); }
    };
    const schAction = (attr, fn) => $$(`[${attr}]`, box).forEach(b => b.onclick = async () => { try { const d = await fn(b); toast(typeof d === "string" ? d : (d.message || d.note || "OK"), "ok"); refresh(); } catch (e) { apiErrorToast(e); } });
    schAction("data-sch-toggle", b => apiPost("/api/projects/" + encodeURIComponent(id) + "/schedules/" + encodeURIComponent(b.dataset.schToggle) + "/toggle", { enabled: b.dataset.enabled === "true" }));
    schAction("data-sch-dry", b => apiPost("/api/projects/" + encodeURIComponent(id) + "/schedules/" + encodeURIComponent(b.dataset.schDry) + "/dry-run", {}));
    schAction("data-sch-run", b => apiPost("/api/projects/" + encodeURIComponent(id) + "/schedules/" + encodeURIComponent(b.dataset.schRun) + "/run", {}));
    schAction("data-sch-retry", b => apiPost("/api/projects/" + encodeURIComponent(id) + "/schedules/" + encodeURIComponent(b.dataset.schRetry) + "/retry", {}));
    $$("[data-sch-del]", box).forEach(b => b.onclick = async () => {
      const ok = await confirmDialog("Delete Schedule", "Hapus jadwal ini?", "Yes, delete");
      if (!ok) return;
      try { await apiDel("/api/projects/" + encodeURIComponent(id) + "/schedules/" + encodeURIComponent(b.dataset.schDel)); toast("Jadwal dihapus.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    });
  }

  if (tab === "log") {
    const log = await apiGet("/api/projects/" + encodeURIComponent(id) + "/log").catch(() => ({ log: [] }));
    const mem = await apiGet("/api/projects/" + encodeURIComponent(id) + "/memory").catch(() => ({ memory: [] }));
    const entries = log.log || [];
    box.innerHTML =
      '<div class="grid grid2"><div class="card"><h3>Project Log</h3>' +
      (entries.length ? entries.slice(0, 50).map(x => '<div class="list-item small">' + esc(typeof x === "object" ? JSON.stringify(x) : String(x)) + "</div>").join("") : '<p class="empty">Belum ada log.</p>') + "</div>" +
      '<div class="card"><h3>Memory</h3>' +
      ((mem.memory || []).length ? (mem.memory || []).map(x => '<div class="list-item small">' + esc(typeof x === "object" ? JSON.stringify(x) : String(x)) + "</div>").join("") : '<p class="muted small">Belum ada memory.</p>') +
      '<div class="field mt12"><label>Add Memory</label><textarea id="mem-text" rows="2" placeholder="Tulis memory..."></textarea></div>' +
      '<button class="btn" id="mem-add">Add Memory</button></div></div>';
    $("#mem-add", box).onclick = async () => {
      const content = $("#mem-text", box).value.trim();
      if (!content) return;
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/memory", { content }); toast("Memory ditambahkan.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
  }

  if (tab === "other") {
    const [backs, snaps] = await Promise.all([
      apiGet("/api/projects/" + encodeURIComponent(id) + "/backups").catch(() => ({ backups: [] })),
      apiGet("/api/projects/" + encodeURIComponent(id) + "/snapshots").catch(() => ({ snapshots: [] })),
    ]);
    box.innerHTML =
      '<div class="grid grid2">' +
      '<div class="card"><h3>Export &amp; Backup</h3><p class="muted small">Export seluruh data project sebagai JSON, atau buat backup.</p>' +
      '<div class="row mt12"><button class="btn" id="exp-btn">Export Project (JSON)</button><button class="btn secondary" id="bkp-btn">Create Backup</button></div>' +
      '<div id="exp-msg" class="mt8"></div>' +
      '<h3 class="mt16 mb8">Backups</h3>' + ((backs.backups || []).length ? (backs.backups || []).map(b => '<div class="list-item small">' + esc(b.id) + " · " + fmtDate(b.at) + " · " + esc(b.kind || "—") + "</div>").join("") : '<p class="muted small">Belum ada backup.</p>') + "</div>" +
      '<div class="card"><h3>Snapshots &amp; Rollback</h3><p class="muted small">Snapshot keadaan project, dan rollback bila diperlukan.</p>' +
      '<div class="row mt12"><input id="snap-label" placeholder="Label snapshot"><button class="btn" id="snap-create">Create Snapshot</button></div>' +
      ((snaps.snapshots || []).length ? (snaps.snapshots || []).map(s => '<div class="list-item"><div class="space-between"><div><b>' + esc(s.label || s.id) + '</b><div class="muted small">' + fmtDate(s.at) + "</div></div>" +
        '<button class="btn ghost sm" data-rollback="' + esc(s.id) + '">Rollback</button></div></div>').join("") : '<p class="muted small mt8">Belum ada snapshot.</p>') + "</div></div>" +
      '<div class="card mt16"><h3>Archive / Restore</h3><p class="muted small">Archive menonaktifkan otomasi project. Restore mengembalikannya.</p>' +
      '<div class="row mt12"><button class="btn danger" id="arch-btn">Archive Project</button><button class="btn secondary" id="rest-btn">Restore Project</button></div></div>';
    $("#exp-btn", box).onclick = async () => {
      try {
        const d = await apiGet("/api/projects/" + encodeURIComponent(id) + "/export");
        const blob = new Blob([JSON.stringify(d, null, 2)], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "project-" + id + "-export.json";
        a.click();
        $("#exp-msg", box).innerHTML = '<div class="alert green">Export diunduh.</div>';
      } catch (e) { apiErrorToast(e); }
    };
    $("#bkp-btn", box).onclick = async () => {
      try { const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/backup", {}); toast("Backup dibuat: " + (d.backup_id || "") + ".", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    $("#snap-create", box).onclick = async () => {
      try { const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/snapshots", { label: $("#snap-label", box).value.trim() || undefined }); toast("Snapshot dibuat: " + (d.label || d.snapshot_id || "") + ".", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    $$("[data-rollback]", box).forEach(b => b.onclick = async () => {
      const ok = await confirmDialog("Rollback", "Rollback project ke snapshot ini? Perubahan setelah snapshot akan hilang.", "Yes, rollback");
      if (!ok) return;
      try { const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/snapshots/" + encodeURIComponent(b.dataset.rollback) + "/rollback", {}); toast("Rolled back ke: " + (d.label || "") + ".", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    });
    $("#arch-btn", box).onclick = async () => {
      const ok = await confirmDialog("Archive Project", "Archive project ini? Otomasi akan dimatikan.", "Yes, archive");
      if (!ok) return;
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/archive", {}); toast("Project di-archive.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    $("#rest-btn", box).onclick = async () => {
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/restore", {}); toast("Project di-restore.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
  }

  if (tab === "gallery") {
    const g = await apiGet("/api/projects/" + encodeURIComponent(id) + "/gallery").catch(() => ({ gallery: [], storage: "" }));
    const items = g.gallery || [];
    box.innerHTML =
      '<div class="card"><h3>Gallery</h3><p class="muted small">Storage: ' + esc(g.storage || "Google Drive") + '</p>' +
      (items.length ? '<div class="grid grid3 mt12">' + items.map(it =>
        '<div class="card" style="box-shadow:none;border:1px solid var(--border)"><b>' + esc(it.title) + '</b> ' + (it.kind ? '<span class="kbd-tag">' + esc(it.kind) + "</span>" : "") +
        (it.drive_url ? '<div class="mt8"><a href="' + esc(it.drive_url) + '" target="_blank" rel="noopener">Open in Drive →</a></div>' : "") +
        (it.drive_file_id ? '<div class="muted small mono mt8">' + esc(it.drive_file_id) + "</div>" : "") + "</div>").join("") + "</div>" : '<p class="empty mt12">Belum ada item gallery.</p>') +
      '<h3 class="mt16 mb8">Add Gallery Item</h3><div class="form-grid"><div class="field"><label>Title</label><input id="gal-title" placeholder="Judul item"></div>' +
      '<div class="field"><label>Kind (opsional)</label><input id="gal-kind" placeholder="mis. image, video"></div>' +
      '<div class="field"><label>Drive URL (opsional)</label><input id="gal-url" placeholder="https://drive.google.com/..."></div>' +
      '<div class="field"><label>Drive File ID (opsional)</label><input id="gal-fid" placeholder="file id"></div></div>' +
      '<button class="btn" id="gal-add">Add Item</button></div>';
    $("#gal-add", box).onclick = async () => {
      const title = $("#gal-title", box).value.trim();
      if (!title) { toast("Isi judul item.", "error"); return; }
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/gallery", { title, kind: $("#gal-kind", box).value.trim() || undefined, drive_url: $("#gal-url", box).value.trim() || undefined, drive_file_id: $("#gal-fid", box).value.trim() || undefined }); toast("Item gallery ditambahkan.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
  }

  if (tab === "stats") {
    const s = await apiGet("/api/projects/" + encodeURIComponent(id) + "/stats").catch(() => ({ totals: {}, daily: [] }));
    const t = s.totals || {};
    box.innerHTML =
      '<div class="grid grid4">' +
      '<div class="stat-card"><div class="stat-label">Views</div><div class="stat-num">' + esc(t.views ?? "—") + '</div></div>' +
      '<div class="stat-card"><div class="stat-label">Likes</div><div class="stat-num">' + esc(t.likes ?? "—") + '</div></div>' +
      '<div class="stat-card"><div class="stat-label">Followers</div><div class="stat-num">' + esc(t.followers ?? "—") + '</div></div>' +
      '<div class="stat-card"><div class="stat-label">Posts</div><div class="stat-num">' + esc(t.posts ?? "—") + '</div></div></div>' +
      '<div class="card mt16"><h3>Daily Stats</h3><div style="overflow-x:auto"><table><thead><tr><th>Date</th><th>Views</th><th>Likes</th><th>Followers</th><th>Posts</th></tr></thead><tbody>' +
      (((s.daily || []).length ? (s.daily || []).map(r => "<tr><td>" + fmtDateOnly(r.date) + "</td><td>" + esc(r.views ?? "—") + "</td><td>" + esc(r.likes ?? "—") + "</td><td>" + esc(r.followers ?? "—") + "</td><td>" + esc(r.posts ?? "—") + "</td></tr>").join("") : '<tr><td colspan="5"><p class="empty">Belum ada data harian.</p></td></tr>')) + "</tbody></table></div>" +
      '<h3 class="mt16 mb8">Add Daily Row</h3><div class="form-grid"><div class="field"><label>Date</label><input id="st-date" type="date"></div>' +
      '<div class="field"><label>Views</label><input id="st-views" type="number" min="0" placeholder="0"></div>' +
      '<div class="field"><label>Likes</label><input id="st-likes" type="number" min="0" placeholder="0"></div>' +
      '<div class="field"><label>Followers</label><input id="st-foll" type="number" min="0" placeholder="0"></div>' +
      '<div class="field"><label>Posts</label><input id="st-posts" type="number" min="0" placeholder="0"></div></div>' +
      '<button class="btn" id="st-add">Add Daily Row</button></div>';
    $("#st-add", box).onclick = async () => {
      const date = $("#st-date", box).value;
      if (!date) { toast("Pilih tanggal.", "error"); return; }
      const num = (el) => { const v = $(el, box).value; return v === "" ? undefined : Number(v); };
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/stats", { date, views: num("#st-views"), likes: num("#st-likes"), followers: num("#st-foll"), posts: num("#st-posts") }); toast("Data harian ditambahkan.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
  }

  if (tab === "calendar") {
    const [view, cal, h] = await Promise.all([
      apiGet("/api/projects/" + encodeURIComponent(id) + "/calendar-view").catch(() => ({ marks: [], summary: {}, from: "", to: "" })),
      apiGet("/api/projects/" + encodeURIComponent(id) + "/calendar").catch(() => ({ calendar: [] })),
      apiGet("/api/projects/" + encodeURIComponent(id) + "/holidays").catch(() => ({ holidays: [] })),
    ]);
    const marks = view.marks || [];
    const items = cal.calendar || [];
    const hols = h.holidays || [];
    const KIND_COLOR = { holiday: "#dc2626", priority: "#16a34a", low: "#9ca3af", event: "#d97706", schedule: "#2563eb", content: "#7c3aed" };
    const KIND_LABEL = { holiday: "Libur — tidak ada aktivitas", priority: "Prioritas eksekusi lebih", low: "Minat pelanggan rendah", event: "Event", schedule: "Jadwal berjalan", content: "Konten terjadwal" };
    const MONTHS = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"];
    const nowD = new Date();
    const todayStr = nowD.getFullYear() + "-" + String(nowD.getMonth() + 1).padStart(2, "0") + "-" + String(nowD.getDate()).padStart(2, "0");
    if (!state.calMonth || state.calMonth < todayStr.slice(0, 7)) state.calMonth = todayStr.slice(0, 7);
    if (!state.calHidden) state.calHidden = {};
    const byDate = {};
    marks.forEach(m => { (byDate[m.date] = byDate[m.date] || []).push(m); });
    const shiftMonth = (ym, delta) => {
      let [y, m] = ym.split("-").map(Number);
      m += delta;
      while (m < 1) { y -= 1; m += 12; }
      while (m > 12) { y += 1; m -= 12; }
      return y + "-" + String(m).padStart(2, "0");
    };
    const detailHtml = () => {
      if (!state.calSelected) return '<p class="muted small">Klik tanggal untuk melihat detail.</p>';
      const list = byDate[state.calSelected] || [];
      let h = "<b>" + esc(state.calSelected) + "</b>";
      if (!list.length) return h + '<p class="muted small">Tidak ada tanda di tanggal ini.</p>';
      return h + list.map(m => '<div class="list-item"><div><span class="cal-dot" style="background:' + KIND_COLOR[m.kind] + '"></span> <b>' + esc(m.title) + "</b> " +
        '<span class="pill gray">' + esc(KIND_LABEL[m.kind] || m.kind) + "</span>" +
        (m.note ? '<div class="muted small">' + esc(m.note) + "</div>" : "") +
        '<div class="muted small">Sumber: ' + esc(m.source || "—") + "</div></div></div>").join("");
    };
    const drawCal = () => {
      const wrap = $("#cal-grid-wrap", box);
      if (!wrap) return;
      const [y, mo] = state.calMonth.split("-").map(Number);
      const startOff = (new Date(y, mo - 1, 1).getDay() + 6) % 7;
      const dim = new Date(y, mo, 0).getDate();
      let cells = "";
      for (let i = 0; i < 42; i++) {
        const dnum = i - startOff + 1;
        if (dnum < 1 || dnum > dim) { cells += '<div class="cal-cell empty"></div>'; continue; }
        const ds = y + "-" + String(mo).padStart(2, "0") + "-" + String(dnum).padStart(2, "0");
        const dots = (byDate[ds] || []).filter(m => !state.calHidden[m.kind])
          .map(m => '<span class="cal-dot" title="' + esc(m.title) + '" style="background:' + KIND_COLOR[m.kind] + '"></span>').join("");
        cells += '<div class="cal-cell' + (state.calSelected === ds ? " sel" : "") + (ds === todayStr ? " today" : "") + '" data-cal-date="' + ds + '"><div class="cal-num">' + dnum + '</div><div class="cal-dots">' + dots + "</div></div>";
      }
      const minM = (view.from || "").slice(0, 7), maxM = (view.to || "").slice(0, 7);
      wrap.innerHTML =
        '<div class="cal-nav"><button class="btn ghost sm" id="cal-prev"' + (minM && state.calMonth <= minM ? " disabled" : "") + '>‹ Prev</button><b>' + MONTHS[mo - 1] + " " + y + '</b><button class="btn ghost sm" id="cal-next"' + (maxM && state.calMonth >= maxM ? " disabled" : "") + '>Next ›</button></div>' +
        '<div class="cal-grid">' + ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"].map(w => '<div class="cal-head">' + w + "</div>").join("") + cells + "</div>" +
        '<div class="cal-detail">' + detailHtml() + "</div>";
      $("#cal-prev", wrap).onclick = () => { state.calMonth = shiftMonth(state.calMonth, -1); drawCal(); drawMonthLists(); };
      $("#cal-next", wrap).onclick = () => { state.calMonth = shiftMonth(state.calMonth, 1); drawCal(); drawMonthLists(); };
      $$("[data-cal-date]", wrap).forEach(c => c.onclick = () => { state.calSelected = c.dataset.calDate; drawCal(); });
    };
    const evList = marks.filter(m => ["event", "priority", "low"].includes(m.kind) && m.id != null);
    // Daftar di bawah kalender HANYA menampilkan bulan yang terlihat di
    // kalender atas (3 Des 2026, perintah owner — seperti kalender biasa):
    // ganti bulan -> daftar ikut ganti. Dirender ulang tiap ganti bulan.
    const monthName = () => { const [y, mo] = state.calMonth.split("-").map(Number); return MONTHS[mo - 1] + " " + y; };
    const inMonth = (d) => (d || "").slice(0, 7) === state.calMonth;
    const drawMonthLists = () => {
      const evEl = $("#ev-list-wrap", box), calEl = $("#cal-list-wrap", box), holEl = $("#hol-list-wrap", box);
      if (evEl) {
        const list = evList.filter(m => inMonth(m.date));
        evEl.innerHTML = list.length ? list.map(m => '<div class="list-item"><div class="space-between"><div><b>' + esc(m.title) + "</b> " +
          '<span class="pill gray">' + esc(KIND_LABEL[m.kind]) + "</span>" +
          '<div class="muted small">' + esc(m.date) + (m.note ? " · " + esc(m.note) : "") + " · Sumber: " + esc(m.source || "—") + "</div></div>" +
          ((m.source === "owner" || m.source === "leader") ? '<button class="btn ghost sm" style="color:var(--red)" data-del-ev="' + esc(m.id) + '">Delete</button>' : "") + "</div></div>").join("")
          : '<p class="empty">Belum ada event di ' + esc(monthName()) + ".</p>";
        $$("[data-del-ev]", evEl).forEach(b => b.onclick = async () => {
          try { await apiDel("/api/projects/" + encodeURIComponent(id) + "/calendar-events/" + encodeURIComponent(b.dataset.delEv)); toast("Event dihapus.", "ok"); refresh(); }
          catch (e) { apiErrorToast(e); }
        });
      }
      if (calEl) {
        const list = items.filter(c => inMonth(c.date));
        calEl.innerHTML = list.length ? list.map(c => '<div class="list-item"><div class="space-between"><div><b>' + esc(c.title) + "</b> " +
          (c.kind ? '<span class="kbd-tag">' + esc(c.kind) + "</span>" : "") + (c.status ? ' <span class="pill blue">' + esc(c.status) + "</span>" : "") +
          '<div class="muted small">' + fmtDateOnly(c.date) + "</div></div>" +
          '<button class="btn ghost sm" style="color:var(--red)" data-del-cal="' + esc(c.id) + '">Delete</button></div></div>').join("")
          : '<p class="empty">Belum ada konten terjadwal di ' + esc(monthName()) + ".</p>";
        $$("[data-del-cal]", calEl).forEach(b => b.onclick = async () => {
          try { await apiDel("/api/projects/" + encodeURIComponent(id) + "/calendar/" + encodeURIComponent(b.dataset.delCal)); toast("Item kalender dihapus.", "ok"); refresh(); }
          catch (e) { apiErrorToast(e); }
        });
      }
      if (holEl) {
        const list = hols.filter(x => inMonth(x.date));
        holEl.innerHTML = list.length ? list.map(x => '<div class="list-item"><div class="space-between"><div><b>' + esc(x.name) + "</b><div class=\"muted small\">" + fmtDateOnly(x.date) + "</div></div>" +
          '<button class="btn ghost sm" style="color:var(--red)" data-del-hol="' + esc(x.id) + '">Delete</button></div></div>').join("")
          : '<p class="empty">Belum ada hari libur di ' + esc(monthName()) + ".</p>";
        $$("[data-del-hol]", holEl).forEach(b => b.onclick = async () => {
          try { await apiDel("/api/projects/" + encodeURIComponent(id) + "/holidays/" + encodeURIComponent(b.dataset.delHol)); toast("Hari libur dihapus.", "ok"); refresh(); }
          catch (e) { apiErrorToast(e); }
        });
      }
    };
    box.innerHTML =
      '<div class="card"><h3>Kalender Bulanan</h3><p class="muted small">12 bulan ke depan — libur nasional + event belanja sudah diisi (tanggal nyata, disusun leader). Klik tanggal untuk detail.</p>' +
      '<div id="cal-grid-wrap"></div>' +
      '<div class="cal-legend-row">' + Object.keys(KIND_LABEL).map(k =>
        '<label class="cal-legend"><input type="checkbox" data-cal-kind="' + k + '"' + (state.calHidden[k] ? "" : " checked") + '> <span class="cal-dot" style="background:' + KIND_COLOR[k] + '"></span> ' + esc(KIND_LABEL[k]) + "</label>").join("") + "</div></div>" +
      '<div class="card"><h3>Event Kalender</h3><p class="muted small">Event seed (tanggal tetap, sumber seed) tidak bisa dihapus — tanggalnya akan muncul lagi saat kalender dibuka. Event owner/leader bisa dihapus.</p>' +
      '<div id="ev-list-wrap"></div>' +
      '<h3 class="mt16 mb8">Tambah Event</h3><div class="form-grid"><div class="field"><label>Date</label><input id="ev-date" type="date"></div>' +
      '<div class="field"><label>Jenis</label><select id="ev-kind"><option value="event">Event</option><option value="priority">Prioritas eksekusi lebih</option><option value="low">Minat pelanggan rendah</option></select></div>' +
      '<div class="field"><label>Judul</label><input id="ev-title" placeholder="Judul event"></div>' +
      '<div class="field"><label>Keterangan</label><input id="ev-note" placeholder="Keterangan (opsional)"></div></div>' +
      '<button class="btn" id="ev-add">Tambah Event</button></div>' +
      '<div class="card"><h3>Content Calendar</h3>' +
      '<div id="cal-list-wrap"></div>' +
      '<h3 class="mt16 mb8">Add Content</h3><div class="form-grid"><div class="field"><label>Date</label><input id="cal-date" type="date"></div>' +
      '<div class="field"><label>Title</label><input id="cal-title" placeholder="Judul konten"></div>' +
      '<div class="field"><label>Kind (opsional)</label><input id="cal-kind" placeholder="mis. post, video"></div>' +
      '<div class="field"><label>Status (opsional)</label><input id="cal-status" placeholder="mis. draft, scheduled"></div></div>' +
      '<button class="btn" id="cal-add">Add to Calendar</button></div>' +
      '<div class="card"><h3>Holidays</h3><p class="muted small">Hari libur project — scheduler tidak menjalankan tugas di tanggal ini.</p>' +
      '<div id="hol-list-wrap"></div>' +
      '<h3 class="mt16 mb8">Add Holiday</h3><div class="form-grid"><div class="field"><label>Date</label><input id="hol-date" type="date"></div>' +
      '<div class="field"><label>Name</label><input id="hol-name" placeholder="Nama hari libur"></div></div>' +
      '<button class="btn" id="hol-add">Add Holiday</button></div>';
    drawCal();
    drawMonthLists();
    $$("[data-cal-kind]", box).forEach(cb => cb.onchange = () => { state.calHidden[cb.dataset.calKind] = !cb.checked; drawCal(); });
    $("#ev-add", box).onclick = async () => {
      const date = $("#ev-date", box).value, title = $("#ev-title", box).value.trim();
      if (!date || !title) { toast("Isi tanggal dan judul.", "error"); return; }
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/calendar-events", { date, kind: $("#ev-kind", box).value, title, note: $("#ev-note", box).value.trim() }); toast("Event ditambahkan.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    // (tombol Delete event/konten/libur diikat di dalam drawMonthLists —
    // daftar di-render ulang tiap ganti bulan)
    $("#cal-add", box).onclick = async () => {
      const date = $("#cal-date", box).value, title = $("#cal-title", box).value.trim();
      if (!date || !title) { toast("Isi tanggal dan judul.", "error"); return; }
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/calendar", { date, title, kind: $("#cal-kind", box).value.trim() || undefined, status: $("#cal-status", box).value.trim() || undefined }); toast("Konten ditambahkan ke kalender.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    $("#hol-add", box).onclick = async () => {
      const date = $("#hol-date", box).value, name = $("#hol-name", box).value.trim();
      if (!date || !name) { toast("Isi tanggal dan nama.", "error"); return; }
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/holidays", { date, name }); toast("Hari libur ditambahkan.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
  }

  if (tab === "ab") {
    const ab = await apiGet("/api/projects/" + encodeURIComponent(id) + "/ab-tests").catch(() => ({ ab_tests: [] }));
    const list = ab.ab_tests || [];
    box.innerHTML =
      '<div class="card"><h3>A/B Tests</h3>' +
      (list.length ? list.map(t => '<div class="list-item"><div class="space-between"><div><b>' + esc(t.name) + "</b>" +
        '<div class="muted small">A: ' + esc(t.variant_a) + " · B: " + esc(t.variant_b) +
        (t.winner ? " · Winner: <b>" + esc(t.winner) + "</b>" : "") +
        (t.metric_a != null ? " · Metric A: " + esc(t.metric_a) : "") + (t.metric_b != null ? " · Metric B: " + esc(t.metric_b) : "") + "</div></div>" +
        '<div class="row"><button class="btn ghost sm" data-metric="' + esc(t.id) + '" data-variant="a">Record A</button>' +
        '<button class="btn ghost sm" data-metric="' + esc(t.id) + '" data-variant="b">Record B</button>' +
        '<button class="btn sm" data-decide-ab="' + esc(t.id) + '">Decide</button></div></div></div>').join("") : '<p class="empty">Belum ada A/B test.</p>') +
      '<h3 class="mt16 mb8">Create A/B Test</h3><div class="form-grid"><div class="field"><label>Name</label><input id="ab-name" placeholder="Nama test"></div>' +
      '<div class="field"><label>Variant A</label><input id="ab-a" placeholder="Varian A"></div>' +
      '<div class="field"><label>Variant B</label><input id="ab-b" placeholder="Varian B"></div></div>' +
      '<button class="btn" id="ab-add">Create A/B Test</button></div>';
    $("#ab-add", box).onclick = async () => {
      const name = $("#ab-name", box).value.trim(), a = $("#ab-a", box).value.trim(), b = $("#ab-b", box).value.trim();
      if (!name || !a || !b) { toast("Isi nama dan kedua varian.", "error"); return; }
      try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/ab-tests", { name, variant_a: a, variant_b: b }); toast("A/B test dibuat.", "ok"); refresh(); }
      catch (e) { apiErrorToast(e); }
    };
    $$("[data-metric]", box).forEach(b => b.onclick = () => {
      openModal('<h3>Record Metric — Variant ' + esc(b.dataset.variant.toUpperCase()) + '</h3>' +
        '<div class="field mt12"><label>Value</label><input id="mt-val" type="number" step="any" placeholder="Nilai metrik"></div>' +
        '<div class="row" style="justify-content:flex-end"><button class="btn secondary" onclick="closeModal()">Cancel</button><button class="btn" id="mt-save">Record</button></div>');
      $("#mt-save").onclick = async () => {
        const value = Number($("#mt-val").value);
        if (isNaN(value)) { toast("Isi nilai numerik.", "error"); return; }
        try { await apiPost("/api/projects/" + encodeURIComponent(id) + "/ab-tests/" + encodeURIComponent(b.dataset.metric) + "/metric", { variant: b.dataset.variant, value }); closeModal(); toast("Metrik tercatat.", "ok"); refresh(); }
        catch (e) { apiErrorToast(e); }
      };
    });
    $$("[data-decide-ab]", box).forEach(b => b.onclick = async () => {
      try {
        const d = await apiPost("/api/projects/" + encodeURIComponent(id) + "/ab-tests/" + encodeURIComponent(b.dataset.decideAb) + "/decide", {});
        toast("Winner: " + (d.winner || (d.ab_test && d.ab_test.winner) || "?") + " (A: " + (d.metric_a ?? "?") + " vs B: " + (d.metric_b ?? "?") + ").", "ok");
        refresh();
      } catch (e) { apiErrorToast(e); }
    });
  }

}

/* ---------------- boot ---------------- */
render();
