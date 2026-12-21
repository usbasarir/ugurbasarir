/* Kanal Paneli arayüzü */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
marked.use({ renderer: { html: (t) => esc(t.text ?? t) } });
const md = (s) => marked.parse(s || "");
const nf = new Intl.NumberFormat("tr-TR");
const fmt = (n, d = 0) => (n == null || isNaN(n) ? "–" : new Intl.NumberFormat("tr-TR", { maximumFractionDigits: d, minimumFractionDigits: d }).format(n));
const compact = (n) => (n == null ? "–" : new Intl.NumberFormat("tr-TR", { notation: "compact", maximumFractionDigits: 1 }).format(n));
const PROV = { gemini: "Gemini", claude: "Claude", openai: "ChatGPT" };
const TYPE = { short: "Shorts", long: "Uzun", live: "Canlı", other: "Diğer" };
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
// Gelir hangi para biriminde kayıtlı (YouTube'dan TL çekilir; eski kayıtlar dolar olabilir)
const revCur = () => STATE.dash?.revenue_currency || STATE.status?.revenue_currency || "USD";
const money = (v, d) => v == null || isNaN(v) ? "–" : new Intl.NumberFormat("tr-TR", { style: "currency", currency: revCur(),
  maximumFractionDigits: d ?? (Math.abs(v) < 100 ? 2 : 0), minimumFractionDigits: d ?? (Math.abs(v) < 100 ? 2 : 0) }).format(v);
const evMark = (v) => (v.ev_estimated ? '<span class="muted" title="Geçici: herkese açık sayaç">~</span>' : "");
const showShorts = () => !!STATE.settings?.show_shorts;
const SERIES = () => showShorts() ? [["short", "Shorts", "--series-2"], ["long", "Uzun video", "--series-1"]] : [["long", "Uzun video", "--series-1"]];
function legends() {
  const html = SERIES().length > 1 ? SERIES().map(([, l, c]) => `<span class="lg" style="background:var(${c})"></span>${l}`).join(" ") : "";
  $$("#tab-panel .legend").forEach((el) => { el.innerHTML = html; el.hidden = !html; });
}
let STATE = { status: null, settings: null, days: 28, dailyMetric: "engaged_views", dash: null, script: null, version: null };
const charts = {};

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(data.detail || `Hata (${r.status})`); e.data = data; e.path = path; e.opts = opts; throw e; }
  return data;
}
/* Seçilen yapay zekâ cevap veremezse: başka biriyle dene, ya da prompt'u kopyalayıp uygulamasında kendin çalıştır */
function aiFailed(e) {
  return new Promise((resolve, reject) => {
    const d = e.data, m = $("#aifail"), body = e.opts?.body || {};
    const name = PROV[d.provider] || "Yapay zekâ";
    const pasteable = e.path === "/api/topics/suggest" || e.path === "/api/pool/analyze";
    const canSwitch = body && "provider" in body && !pasteable;  // konu sadece Gemini'yle aranır
    const others = Object.keys(PROV).filter((p) => p !== d.provider && STATE.status?.providers?.[p]);
    $("#af-title").textContent = `${name} şu an cevap veremedi`;
    $("#af-msg").textContent = d.detail;
    $("#af-switch").innerHTML = canSwitch && others.length ? others.map((p) => `<button class="primary" data-p="${p}">${PROV[p]} ile dene</button>`).join("") : "";
    $("#af-paste").hidden = !pasteable; $("#af-answer").value = "";
    $("#af-manual-help").textContent = pasteable
      ? `Prompt'u kopyala, ${name} uygulamasına (ya da sitesine) yapıştır, gelen cevabın tamamını aşağıya yapıştırıp "Cevabı işle"ye bas. Uygulama aynı kontrolleri yapar.`
      : `Prompt'u kopyala, ${name} uygulamasına (ya da sitesine) yapıştır; cevabı oradan alırsın.`;
    m.hidden = false;
    const close = () => { m.hidden = true; m.onclick = null; };
    m.onclick = async (ev) => {
      const b = ev.target.closest("button"); if (!b) return;
      if (b.dataset.p) {
        close();
        try { resolve(await busy(`${PROV[b.dataset.p]} deneniyor…`, () => api(e.path, { ...e.opts, body: { ...body, provider: b.dataset.p } }))); }
        catch (err) { reject(err); }
      } else if (b.id === "af-copy") {
        await navigator.clipboard.writeText(d.prompt || ""); toast("Prompt kopyalandı.", true);
      } else if (b.id === "af-run") {
        const text = $("#af-answer").value.trim(); if (!text) return toast("Önce cevabı yapıştır.");
        close();
        try { resolve(await busy("Cevap işleniyor ve YouTube'da kontrol ediliyor…", () => api(e.path, { ...e.opts, body: { ...body, raw_text: text } }))); }
        catch (err) { reject(err); }
      } else if (b.id === "af-close") { close(); const q = new Error(d.detail); q.silent = true; reject(q); }
    };
  });
}
function toast(msg, ok = false) {
  const t = $("#toast"); t.textContent = msg; t.className = ok ? "ok" : ""; t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), ok ? 3000 : 8000);
}
window.addEventListener("unhandledrejection", (e) => { if (!e.reason?.silent) toast(e.reason?.message || String(e.reason)); });
async function busy(text, fn) {
  $("#busy-text").textContent = text; $("#busy").hidden = false;
  let err;
  try { return await fn(); } catch (e) { err = e; } finally { $("#busy").hidden = true; }
  if (err.data?.ai_failed && err.data.prompt && !err.path?.startsWith("/api/llm/test")) return aiFailed(err);
  toast(err.message); err.silent = true; throw err;
}

/* ---------------------------------------------------------------- sekmeler */
$$("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
function showTab(name) {
  $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach((s) => s.classList.toggle("active", s.id === "tab-" + name));
  if (location.hash.slice(1) !== name) history.replaceState(null, "", "#" + name);
  ({ panel: loadDashboard, videolar: loadVideos, rapor: loadReports, konular: loadTopics, paket: loadPaket,
     senaryo: loadScripts, profil: loadProfile, ayarlar: loadSettings })[name]?.();
}

/* ---------------------------------------------------------------- durum */
async function loadStatus() {
  const s = (STATE.status = await api("/api/status"));
  $("#ch-title").textContent = s.channel?.title || "Kanal Paneli";
  $("#demo-badge").hidden = !s.demo;
  const h = s.last_sync.hourly, d = s.last_sync.daily;
  const when = (x) => (x ? new Date(x.ts).toLocaleString("tr-TR", { dateStyle: "short", timeStyle: "short" }) + (x.ok ? "" : " ⚠") : "–");
  $("#sync-info").textContent = `Saatlik: ${when(h)} · Günlük: ${when(d)}`;
  $("#sync-info").title = [h, d].filter((x) => x && !x.ok).map((x) => x.message).join("\n");
  const hint = $("#setup-hint");
  const steps = [];
  if (!s.demo && !s.youtube.connected) steps.push("YouTube kanalını bağla");
  if (!Object.values(s.providers).some(Boolean)) steps.push("en az bir yapay zekâ bağlantısı kur (Claude Code, Codex ya da Gemini CLI)");
  hint.hidden = !steps.length;
  hint.innerHTML = `Başlamak için <a href="#ayarlar" onclick="showTab('ayarlar')">Ayarlar</a> sayfasından: ${steps.join(", ")}.`;
  fillProviderSelects();
  showUpdate(s.update || {});
}
function showUpdate(u) {
  const b = $("#update-banner");
  if (!u.checked) { setTimeout(async () => showUpdate((await api("/api/status")).update || {}), 4000); return; }
  if (u.version && !$("#sync-info").textContent.includes("Sürüm")) $("#sync-info").textContent += ` · Sürüm ${u.version}`;
  if (u.pending_restart) {
    b.innerHTML = "<b>Yeni sürüm indirildi.</b> Görmek için uygulamayı ⌘Q ile kapatıp yeniden aç.";
  } else if (u.behind && u.error) {
    b.innerHTML = `<b>Güncelleme yüklenemedi</b> (${u.behind} yeni değişiklik var). Terminal'de şunu çalıştırıp çıktısını gönder:<pre>cd ~/Desktop/Youtube/kanal-paneli && git status && git pull</pre><span class="muted small">${esc(u.error)}</span>`;
  } else { b.hidden = true; return; }
  b.hidden = false;
}
function fillProviderSelects() {
  const set = STATE.settings, conf = STATE.status?.providers || {};
  const defaults = { "report-prov": "report_provider", "c-prov": "topics_provider",
    "p-prov": "topics_provider", "s-prov": "script_provider", "d-topics": "topics_provider",
    "d-report": "report_provider", "d-script": "script_provider",
    "rc-prov": "report_provider", "pk-prov": "topics_provider", "an-prov": "report_provider" };
  $$("select.prov").forEach((sel) => {
    const cur = sel.value || (set && set[defaults[sel.id]]) || "gemini";
    const lm = STATE.status?.last_models || {};
    sel.innerHTML = Object.entries(PROV).map(([k, v]) =>
      `<option value="${k}" ${k === cur ? "selected" : ""}>${v}${lm[k] ? " · " + esc(shortModel(lm[k]).split(" · ").pop()) : ""}${sel.classList.contains("plain") || conf[k] ? "" : (set?.[k + "_mode"] === "api" ? " (anahtar yok)" : " (kurulu değil)")}</option>`).join("");
  });
}

/* ---------------------------------------------------------------- panel */
$$("#range-seg button").forEach((b) => b.addEventListener("click", () => {
  $$("#range-seg button").forEach((x) => x.classList.toggle("active", x === b));
  STATE.days = +b.dataset.days; loadDashboard();
}));
$$("#daily-metric button").forEach((b) => b.addEventListener("click", () => {
  $$("#daily-metric button").forEach((x) => x.classList.toggle("active", x === b));
  STATE.dailyMetric = b.dataset.m; drawDaily();
}));

async function loadDashboard() {
  const d = (STATE.dash = await api(`/api/dashboard?days=${STATE.days}`));
  $("#range-label").textContent = `${d.range.start} – ${d.range.end} · önceki ${d.range.days} günle kıyas`;
  legends(); drawKpis(d); drawDaily(); drawHourly(d.hourly); drawRevenue(d);
  const st = showShorts();
  $("#top-table").innerHTML = `<tr><th>Video</th>${st ? "<th>Tür</th>" : ""}<th class="num">Günlük ort.</th><th class="num">Etkileşimli</th><th class="num">RPM</th></tr>` +
    d.top.filter((v) => v.views_per_day >= 0 && v.age_days <= 60).slice(0, 8).map((v) =>
      `<tr><td>${esc(v.title)}</td>${st ? `<td><span class="pill ${v.content_type}">${TYPE[v.content_type]}</span></td>` : ""}
       <td class="num">${evMark(v)}${fmt(v.views_per_day)}</td><td class="num">${evMark(v)}${fmt(v.ev)}</td><td class="num">${money(v.rpm, 2)}</td></tr>`).join("");
}

function drawKpis(d) {
  const tiles = [
    ["Tahmini gelir", (r) => r.rev, money], ["RPM", (r) => r.rpm, (v) => money(v, 2)],
    ["Etkileşimli izlenme", (r) => r.ev ?? r.v], ["Günlük ort. etkileşimli", (r) => (r.ev ?? r.v) == null ? null : (r.ev ?? r.v) / d.range.days],
    ["İzlenme süresi", (r) => (r.mw ?? 0) / 60, (v) => compact(v) + " sa"],
    ["Abone (net)", (r) => (r.sg ?? 0) - (r.sl ?? 0), (v) => (v > 0 ? "+" : "") + compact(v)],
  ];
  const rows = SERIES().map(([t, label]) => [t, label]);
  if (!d.current.long && d.current.all) rows.push(["all", "Toplam"]);
  $("#kpis").innerHTML = rows.map(([t, label]) => {
    const c = d.current[t] || {}, p = d.previous[t] || {};
    const cells = tiles.map(([name, get, f]) => {
      const v = get(c), pv = get(p);
      if (t === "all" && v == null) return "";
      const ch = v != null && pv ? ((v - pv) / Math.abs(pv)) * 100 : null;
      return `<div class="tile"><div class="h">${name}</div><div class="v">${v == null ? "–" : f ? f(v) : compact(v)}</div>
        <div class="d ${ch == null ? "muted" : ch >= 0 ? "up" : "down"}">${ch == null ? "&nbsp;" : (ch >= 0 ? "▲ " : "▼ ") + fmt(Math.abs(ch), 0) + "% <span class=muted>önceki döneme göre</span>"}</div></div>`;
    }).join("");
    return (rows.length > 1 ? `<div class="tiles-h">${label}</div>` : "") + `<div class="tiles">${cells}</div>`;
  }).join("");
  const lc = d.current.long || d.current.all || {};
  const note = [];
  if (lc.rev_last && lc.rev_last < d.range.end)
    note.push(`Gelir ve RPM ${lc.rev_last.split("-").reverse().join(".")} tarihine kadarki günlerden hesaplandı; YouTube son günlerin gelirini birkaç gün gecikmeyle yazıyor.`);
  if (d.has_revenue && d.revenue_currency !== d.currency && !STATE.status?.demo)
    note.push("Gelirler bir sonraki günlük çekimde TL olarak yenilenecek (Ayarlar → Verileri şimdi çek ile hemen yapabilirsin).");
  $("#rev-note").textContent = note.join(" ");
  $("#rev-note").hidden = !note.length;
}

function baseOpts(yFmt = compact) {
  const grid = css("--grid"), txt = css("--text-secondary"), fg = css("--text-primary");
  return {
    responsive: true, maintainAspectRatio: false, animation: false,
    interaction: { mode: "index", intersect: false },
    plugins: { legend: { display: false },
      tooltip: { backgroundColor: css("--tooltip-bg"), borderColor: css("--border-strong"), borderWidth: 1, titleColor: fg, bodyColor: fg,
        cornerRadius: 10, padding: 10, usePointStyle: true, boxPadding: 4,
        callbacks: { label: (c) => ` ${c.dataset.label}: ${yFmt(c.parsed.y)}` } } },
    scales: { x: { grid: { display: false }, ticks: { color: txt, maxRotation: 0, autoSkipPadding: 16 }, border: { color: grid } },
              y: { grid: { color: grid }, ticks: { color: txt, callback: (v) => yFmt(v) }, border: { display: false }, beginAtZero: true } },
  };
}
function chart(id, cfg) { charts[id]?.destroy(); charts[id] = new Chart($("#" + id), cfg); }
const series = (rows, type, key, keyFn) => {
  const m = new Map(rows.filter((r) => r.content_type === type || r.t === type).map((r) => [keyFn(r), r[key]]));
  return m;
};

function drawDaily() {
  const d = STATE.dash; if (!d) return;
  const m = STATE.dailyMetric;
  const dates = [...new Set(d.daily.map((r) => r.date))].sort();
  const conv = m === "minutes_watched" ? (v) => (v == null ? null : v / 60) : (v) => v;
  const ds = SERIES().map(([t, label, col]) => {
    const s = series(d.daily, t, m, (r) => r.date);
    return { label, data: dates.map((x) => conv(s.get(x) ?? null)), borderColor: css(col), backgroundColor: css(col),
      borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.25 };
  });
  chart("c-daily", { type: "line", data: { labels: dates.map((x) => x.slice(5).split("-").reverse().join(".")), datasets: ds },
    options: baseOpts(m === "minutes_watched" ? (v) => compact(v) + " sa" : compact) });
}

function drawHourly(rows) {
  const hours = [...new Set(rows.map((r) => r.ts))].sort();
  $("#hourly-empty").hidden = hours.length > 1;
  const lab = hours.map((ts) => { const d = new Date(ts); return d.toLocaleString("tr-TR", { weekday: "short", hour: "2-digit", minute: "2-digit" }); });
  const ds = SERIES().map(([t, label, col]) => {
    const s = series(rows, t, "views", (r) => r.ts);
    return { label, data: hours.map((h) => s.get(h) ?? 0), backgroundColor: css(col), borderColor: css("--surface-1"),
      borderWidth: { top: 2 }, borderRadius: 4, borderSkipped: "bottom", stack: "a", barPercentage: 0.9, categoryPercentage: 0.9, maxBarThickness: 28 };
  });
  const o = baseOpts(); o.scales.x.stacked = true; o.scales.y.stacked = true;
  chart("c-hourly", { type: "bar", data: { labels: lab, datasets: ds }, options: o });
}

function drawRevenue(d) {
  $("#rev-card").hidden = !d.has_revenue;
  if (!d.has_revenue) return;
  const dates = [...new Set(d.revenue.map((r) => r.date))].sort();
  const types = [...new Set(d.revenue.map((r) => r.content_type))];
  const defs = types.includes("long") ? SERIES() : [["all", "Toplam", "--series-1"]];
  $("#rev-title").textContent = `Günlük gelir (tahmini, ${revCur() === "TRY" ? "₺" : revCur()})`;
  const ds = defs.map(([t, label, col]) => {
    const s = series(d.revenue, t, "revenue", (r) => r.date);
    return { label, data: dates.map((x) => s.get(x) ?? null), borderColor: css(col), backgroundColor: css(col),
      borderWidth: 2, pointRadius: 0, pointHoverRadius: 4, tension: 0.25 };
  });
  chart("c-rev", { type: "line", data: { labels: dates.map((x) => x.slice(5).split("-").reverse().join(".")), datasets: ds },
    options: baseOpts((v) => money(v, v < 10 ? 2 : 0)) });
}

/* ---------------------------------------------------------------- videolar */
let vType = null;
$$("#vtype button").forEach((b) => b.addEventListener("click", () => {
  $$("#vtype button").forEach((x) => x.classList.toggle("active", x === b)); vType = b.dataset.t; loadVideos();
}));
$("#vsort").addEventListener("change", loadVideos);
async function loadVideos() {
  $("#vtype").hidden = !showShorts();
  const type = showShorts() ? vType : "long";
  const vs = await api(`/api/videos?sort=${$("#vsort").value}${type ? "&type=" + type : ""}`);
  const st = showShorts();
  const rs = STATE.status?.reach || {};
  $("#reach-note").hidden = !(rs.error || !rs.days);
  $("#reach-note").innerHTML = rs.error ? `<b>Gösterim verisi alınamadı:</b> ${esc(rs.error).replace(/(https:\/\/\S+)/, '<a href="$1" target="_blank">$1</a>')}`
    : `<b>Gösterim ve tıklama oranı</b> YouTube'dan günlük toplu rapor olarak geliyor; ilk veriler rapor işi açıldıktan sonra 1-2 gün içinde görünür.`;
  $("#video-table").innerHTML = `<tr><th>Video</th>${st ? "<th>Tür</th>" : ""}<th>Yayın</th><th class="num">Gösterim</th><th class="num">TO</th><th class="num">Etkileşimli izlenme</th><th class="num">Günlük ort.</th>
    <th class="num">İzlenme oranı</th><th class="num">Ort. süre</th><th class="num">Beğeni %</th><th class="num">Yorum</th><th class="num">Paylaşım</th>
    <th class="num">Abone</th><th class="num">Gelir</th><th class="num">RPM</th><th class="num">Kat skoru</th></tr>` +
    vs.map((v) => `<tr><td><a href="https://youtu.be/${esc(v.id)}" target="_blank" rel="noopener">${esc(v.title)}</a></td>
      ${st ? `<td><span class="pill ${v.content_type}">${TYPE[v.content_type] || v.content_type}</span></td>` : ""}
      <td>${new Date(v.published_at).toLocaleDateString("tr-TR")}</td>
      <td class="num">${v.impressions == null ? "–" : fmt(v.impressions)}${v.low_exposure ? ` <span class="pill warn" title="Aynı türdeki videoların yarısından az gösterildi: başarısız değil, az insana gösterildi">az gösterildi</span>` : ""}</td>
      <td class="num">${v.ctr == null ? "–" : "%" + fmt(v.ctr, 1)}</td>
      <td class="num">${evMark(v)}${fmt(v.ev)}</td><td class="num">${evMark(v)}${fmt(v.views_per_day)}</td>
      <td class="num">${v.avg_view_pct == null ? "–" : "%" + fmt(v.avg_view_pct, 0)}</td>
      <td class="num">${v.avg_view_duration == null ? "–" : fmt(v.avg_view_duration) + " sn"}</td>
      <td class="num">${fmt(v.like_rate, 1)}</td><td class="num">${fmt(v.comments)}</td><td class="num">${fmt(v.shares)}</td>
      <td class="num">${fmt(v.subs_gained)}</td><td class="num">${money(v.revenue)}</td><td class="num">${money(v.rpm, 2)}</td>
      <td class="num">${v.outlier == null ? "–" : `<b class="${v.outlier >= 2 ? "up" : v.outlier < 0.5 ? "down" : ""}">${fmt(v.outlier, 1)}x</b>`}</td></tr>`).join("");
}

/* ---------------------------------------------------------------- rapor */
$("#report-btn").addEventListener("click", async () => {
  const p = $("#report-prov").value;
  await busy(`${PROV[p]} kanal raporunu yazıyor… (1-2 dakika sürebilir)`, () => api("/api/report", { method: "POST", body: { provider: p } }));
  loadReports();
});
async function loadReports() {
  const rs = await api("/api/reports");
  const when = (r) => new Date(r.created_at).toLocaleString("tr-TR", { dateStyle: "medium", timeStyle: "short" });
  const cur = $("#rc-report").value;
  $("#rc-report").innerHTML = rs.length ? rs.map((r, i) => `<option value="${r.id}" ${String(r.id) === cur ? "selected" : ""}>${i ? "" : "Son rapor · "}${when(r)}</option>`).join("")
    : `<option value="">Rapor yok (kanal verisine sorulur)</option>`;
  $("#reports").innerHTML = rs.length ? rs.map((r, i) => `<details class="card report" ${i ? "" : "open"} data-id="${r.id}">
    <summary><span><b>${i ? "Rapor" : "Son rapor"}</b> · ${when(r)} · <span class="muted">${esc(shortModel(r.provider))}</span></span>
      <span class="row gap"><button class="small ask">Bu rapora sor</button><button class="small ghost del">Sil</button></span></summary>
    <div class="md">${md(r.content)}</div></details>`).join("") : `<p class="muted">Henüz rapor yok.</p>`;
  $$("#reports .report").forEach((el) => {
    $(".ask", el).addEventListener("click", (e) => { e.preventDefault(); $("#rc-report").value = el.dataset.id; loadReportChat(); $("#rc-q").focus(); $("#rc-card").scrollIntoView({ behavior: "smooth" }); });
    $(".del", el).addEventListener("click", async (e) => {
      e.preventDefault();
      if (!confirm("Bu rapor ve sohbeti silinsin mi?")) return;
      await api(`/api/reports/${el.dataset.id}`, { method: "DELETE" });
      loadReports();
    });
  });
  loadReportChat();
}
async function loadReportChat() {
  const rid = $("#rc-report").value;
  const r = await api("/api/report/chat" + (rid ? `?report_id=${rid}` : ""));
  renderChat(r.messages);
}
function renderChat(ms) {
  const box = $("#rc-msgs");
  box.innerHTML = ms.map((m) => `<div class="q">${esc(m.question)}</div><div class="a"><div class="meta muted">${esc(shortModel(m.provider))}</div><div class="md">${md(m.answer)}</div></div>`).join("");
  box.scrollTop = box.scrollHeight;
}
$("#rc-report").addEventListener("change", loadReportChat);
$("#rc-send").addEventListener("click", async () => {
  const q = $("#rc-q").value.trim();
  if (!q) return;
  const p = $("#rc-prov").value, rid = $("#rc-report").value;
  const r = await busy(`${PROV[p]} cevaplıyor…`, () => api("/api/report/ask", { method: "POST", body: { question: q, provider: p, report_id: rid ? +rid : null } }));
  $("#rc-q").value = "";
  renderChat(r.messages);
});
$("#rc-q").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#rc-send").click(); } });

/* ---------------------------------------------------------------- kapak & başlık */
async function loadPaket() {
  loadStyle(); loadAnalysis(); loadPackages();
  const [saved, sugg, scripts] = await Promise.all([api("/api/topics?status=saved"), api("/api/topics?status="), api("/api/scripts")]);
  const names = [...new Set([...scripts.map((x) => x.title), ...saved.map((x) => x.title), ...sugg.slice(0, 20).map((x) => x.title)])];
  $("#pk-topics").innerHTML = names.map((n) => `<option value="${esc(n)}">`).join("");
}
async function loadStyle() {
  const fs = await api("/api/paket/style");
  $("#ps-list").innerHTML = fs.length ? fs.map((f) => `<div class="th"><img src="${f.url}" alt=""><button class="small" data-n="${esc(f.name)}" title="Sil">×</button></div>`).join("")
    : `<p class="muted small">Henüz kapak yüklenmedi.</p>`;
  $$("#ps-list button").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/paket/style/${encodeURIComponent(b.dataset.n)}`, { method: "DELETE" });
    loadStyle();
  }));
}
$("#ps-file").addEventListener("change", async (e) => {
  const files = [...e.target.files];
  const read = (f) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok({ name: f.name, data: r.result }); r.onerror = no; r.readAsDataURL(f); });
  const data = await Promise.all(files.map(read));
  await busy("Kapaklar yükleniyor…", () => api("/api/paket/style", { method: "POST", body: { files: data } }));
  e.target.value = "";
  loadStyle();
  toast(`${files.length} kapak eklendi.`, true);
});
async function loadAnalysis() {
  const a = await api("/api/paket/analysis");
  $("#pa-out").innerHTML = a.text ? `<div class="meta muted">${new Date(a.at).toLocaleString("tr-TR")} · ${esc(shortModel(a.model))}</div>` + md(a.text)
    : `<p class="muted small">Henüz analiz yapılmadı.</p>`;
}
$("#pa-btn").addEventListener("click", async () => {
  const p = $("#pa-prov").value;
  await busy(`${$("#pa-prov").selectedOptions[0].text} kapaklarını inceliyor… (1-3 dakika)`, () => api("/api/paket/analysis", { method: "POST", body: { provider: p } }));
  loadAnalysis();
});
$("#pk-btn").addEventListener("click", async () => {
  const topic = $("#pk-topic").value.trim();
  if (!topic) return toast("Video konusunu yaz.");
  const p = $("#pk-prov").value;
  await busy(`${PROV[p]} başlık ve kapak paketlerini hazırlıyor…`, () => api("/api/paket", { method: "POST", body: { topic, notes: $("#pk-notes").value, provider: p, count: +$("#pk-count").value } }));
  loadPackages();
});
async function loadPackages() {
  const ps = await api("/api/paket");
  $("#pk-list").innerHTML = ps.map((p) => {
    const c = p.content;
    const pks = (c.paketler || []).map((k, i) => `<div class="pk" data-i="${i}">
      <div><span class="ad">${esc(k.ad || String.fromCharCode(65 + i))}</span>${k.puan ? `<span class="pill live">${esc(k.puan)}/10</span>` : ""}</div>
      <div class="pk-t">${esc(k.baslik)}</div>
      ${k.vaat ? `<div class="muted">${esc(k.vaat)}</div>` : ""}
      ${field("Kapak", k.kapak_gorsel)}${k.kapak_yazi ? field("Kapak yazısı", "“" + k.kapak_yazi + "”") : ""}
      ${field("Renk / yerleşim", k.renk_kompozisyon, "muted")}${field("Neden tıklatır", k.neden)}${field("Riski", k.risk, "muted")}
      <div class="row gap nowrap"><input class="extra" placeholder="Kapak için ek not (isteğe bağlı)"><button class="small mk">Kapak prompt'u hazırla</button></div>
      <div class="pk-out"></div>
    </div>`).join("");
    const ab = (c.ab_testleri || []).length ? `<h4>A/B testleri (YouTube Studio → Test ve karşılaştır)</h4><table class="ab"><tr><th>Test</th><th>Varyantlar</th><th>Hipotez</th><th>Nasıl</th></tr>`
      + c.ab_testleri.map((t) => `<tr><td>${esc(t.test)}</td><td>${esc((t.varyantlar || []).join(" / "))}</td><td>${esc(t.hipotez)}</td><td>${esc(t.nasil)}</td></tr>`).join("") + `</table>` : "";
    return `<div class="card pkg" data-id="${p.id}">
      <div class="row between"><h3>${esc(p.topic)}</h3><span class="row gap"><span class="muted small">${new Date(p.created_at).toLocaleString("tr-TR")} · ${esc(shortModel(p.provider))}</span><button class="small ghost del">Sil</button></span></div>
      ${c.neden_tutar ? `<div class="md">${md(c.neden_tutar)}</div>` : ""}
      <div class="pk-grid">${pks}</div>${ab}</div>`;
  }).join("");
  $$("#pk-list .pkg").forEach((el) => {
    const id = el.dataset.id;
    $(".del", el).addEventListener("click", async () => {
      if (!confirm("Bu paket silinsin mi?")) return;
      await api(`/api/paket/${id}`, { method: "DELETE" });
      loadPackages();
    });
    $$(".pk", el).forEach((pk) => $(".mk", pk).addEventListener("click", async () => {
      const r = await api(`/api/paket/${id}/prompt/${pk.dataset.i}`, { method: "POST", body: { extra: $(".extra", pk).value } });
      $(".pk-out", pk).innerHTML = `<div class="prompt-box">
        <div class="row between"><b>1. Referansları ekle</b><span class="muted small">Gemini / ChatGPT'de görsel ekle düğmesiyle</span></div>
        ${r.refs.length ? `<div class="pk-imgs">${r.refs.map((x, n) => `<a href="${x.url}" download title="${esc(x.label)}"><img src="${x.url}" alt=""><span class="small muted">Referans ${n + 1} · indir</span></a>`).join("")}</div>`
          : `<p class="muted small">Referans yok: önce "Kapak tarzım"a kapak yükle.</p>`}
        <div class="muted small">Klasör: <code>${esc(r.folder)}</code></div>
        <div class="row between mt"><b>2. Prompt'u yapıştır</b><button class="small primary cp">Prompt'u kopyala</button></div>
        <pre class="prompt">${esc(r.prompt)}</pre></div>`;
      $(".pk-out .cp", pk).addEventListener("click", async () => { await navigator.clipboard.writeText(r.prompt); toast("Prompt kopyalandı.", true); });
    }));
  });
}

/* ---------------------------------------------------------------- konular */
function showTopicNotes(r) {
  $("#t-notes").innerHTML = (r.notes || []).map((n) => `<div>• ${esc(n)}</div>`).join("");
  $("#t-notes").hidden = !(r.notes || []).length;
}
const toPool = () => { topicView = ""; $$("#t-view button").forEach((x) => x.classList.toggle("active", x.dataset.s === "")); loadTopics(); };
$("#pp-copy").addEventListener("click", async () => {
  const r = await busy("Kanal verileriyle prompt hazırlanıyor…", () => api(`/api/pool/prompt?count=${+$("#t-count").value || 10}&extra=${encodeURIComponent($("#t-extra").value)}`));
  await navigator.clipboard.writeText(r.prompt);
  toast(`Prompt kopyalandı (${fmt(r.prompt.length)} karakter). Gemini'ye yapıştır.`, true);
});
$("#pa-add").addEventListener("click", async () => {
  const text = $("#pa-text").value.trim(); if (!text) return toast("Önce Gemini'den seçtiğin konuları yapıştır.");
  const r = await busy("Konular ayrılıyor ve YouTube'da kontrol ediliyor…", () => api("/api/pool/add", { method: "POST", body: { text } }));
  showTopicNotes({ notes: [...(r.added.length ? [`Havuza eklendi: ${r.added.join(" · ")}`] : []), ...r.skipped.map((x) => "Eklenmedi: " + x), ...(r.notes || [])] });
  if (r.added.length) { $("#pa-text").value = ""; toast(`${r.added.length} konu havuza eklendi.`, true); }
  toPool();
});
$("#an-btn").addEventListener("click", async () => {
  const p = $("#an-prov").value;
  const r = await busy(`${PROV[p]} havuzu kanal istatistiklerinle karşılaştırıyor…`, () => api("/api/pool/analyze", { method: "POST", body: { provider: p } }));
  showTopicNotes(r); toPool();
});
async function loadPoolAnalysis() {
  const a = await api("/api/pool/analysis"); const el = $("#pool-analysis");
  el.hidden = topicView !== "" || !a.summary;
  if (a.summary) el.innerHTML = `<div class="meta">Havuz analizi · ${new Date(a.at).toLocaleString("tr-TR")} · ${esc(shortModel(a.model))}</div>` + md(a.summary);
}
$("#c-btn").addEventListener("click", async () => {
  const topic = $("#c-topic").value.trim(); if (!topic) return;
  const p = $("#c-prov").value;
  const r = await busy(`${PROV[p]} konuyu değerlendiriyor…`, () => api("/api/topics/check", { method: "POST", body: { topic, provider: p } }));
  $("#c-result").innerHTML = `<div class="meta mt">${esc(r.model)}</div>` + md(r.text);
});

/* Referans kanallar */
function loadRefChannels(r) {
  const s = STATE.settings || {};
  $("#rc-list").value = s.reference_channels || ""; $("#rc-src").value = s.source_channels || ""; $("#rc-ratio").value = s.gem_min_ratio || 5;
  $("#rc-years").value = s.tr_recent_years || 1; $("#rc-old").value = s.tr_old_max_views || 1000000;
  $("#rc-pool-auto").checked = !!s.pool_auto; $("#rc-pool-target").value = s.pool_target || 15;
  if (!r) return;
  const row = (c) => c.error
    ? `<div>🗑 <b>${esc(c.query)}</b>: bulunamadı, listeden silindi. Gerekirse @kullanıcıadı ya da kanal linkiyle yeniden ekle.</div>`
    : `<div>✅ <b>${esc(c.query)}</b> → ${esc(c.title)} ${c.handle ? `(${esc(c.handle)})` : ""} · ${compact(c.subs)} abone · ${compact(c.video_count)} video${c.moved ? " · <b>yabancı olduğu için konu alınacak kanallara taşındı</b>" : ""}</div>`;
  const tr = (r.channels || []).filter((c) => (c.kind || "tr") === "tr" && !c.moved), src = (r.channels || []).filter((c) => c.kind === "src" || c.moved);
  $("#rc-status").innerHTML = r.error ? `<span class="down">${esc(r.error)}</span>`
    : (tr.length ? `<div class="mt"><b>Türk kanallar (${tr.filter((c) => !c.error).length})</b></div>` + tr.map(row).join("") : "")
    + (src.length ? `<div class="mt"><b>Konu alınacak kanallar (${src.filter((c) => !c.error).length})</b></div>` + src.filter((c, i, a) => a.findIndex((x) => x.query === c.query) === i).map(row).join("") : "");
}
$("#rc-check").addEventListener("click", async () => {
  STATE.settings = await api("/api/settings", { method: "POST", body: {
    reference_channels: $("#rc-list").value, source_channels: $("#rc-src").value, gem_min_ratio: +$("#rc-ratio").value || 5,
    tr_recent_years: +$("#rc-years").value || 1, tr_old_max_views: +$("#rc-old").value || 1000000,
    pool_auto: $("#rc-pool-auto").checked, pool_target: +$("#rc-pool-target").value || 15 } });
  const r = await busy("Kanallar YouTube'da aranıyor ve videoları çekiliyor (kanal çoksa bir dakika sürebilir)…", () => api("/api/research/channels?refresh=true"));
  STATE.settings = await api("/api/settings");  // silinen / taşınan kanallar listelere yansısın
  loadRefChannels(r);
});

let topicView = "";
$("#t-guide").addEventListener("click", () => { guideId = "konu-editoru"; showTab("profil");
  setTimeout(() => $("#guide-text").scrollIntoView({ behavior: "smooth", block: "center" }), 300); });
$$("#t-view button").forEach((b) => b.addEventListener("click", () => {
  $$("#t-view button").forEach((x) => x.classList.toggle("active", x === b)); topicView = b.dataset.s; loadTopics();
}));
const field = (label, v, cls = "") => (v ? `<div class="${cls}"><b>${label}:</b> ${esc(v)}</div>` : "");
const scoreBadge = (t) => { const p = +t.puan; if (!p) return "";
  return `<span class="score ${p >= 8 ? "good" : p >= 6 ? "warn" : "bad"}">${fmt(p, 0)}/10</span>`; };
const ytLink = (v) => `<a href="https://youtu.be/${esc(v.id)}" target="_blank" rel="noopener">${esc(v.title)}</a>`;
function ytEvidence(y) {
  if (!y) return "";
  const parts = [];
  if (y.gem) parts.push(`<div class="up"><b>Fırsat:</b> ${ytLink(y.gem)} · ${esc(y.gem.channel)} · ${compact(y.gem.views)} izlenme, kanal ortalaması ${compact(y.gem.channel_avg)} → <b>${fmt(y.gem.ratio, 1)}x</b></div>`);
  if (y.top?.length) parts.push(`<div class="muted"><b>YouTube'da en çok izlenen</b> ("${esc(y.query)}"): ` + y.top.map((v) => `${ytLink(v)} (${esc(v.channel)}, ${compact(v.views)})`).join(" · ") + `</div>`);
  else parts.push(`<div class="muted"><b>Türkçe YouTube:</b> "${esc(y.query)}" aramasında Türkçe uzun video yok.</div>`);
  if (y.old_big) parts.push(`<div class="muted"><b>Eskiden yapılmış:</b> ${ytLink(y.old_big)} (${esc(y.old_big.channel)}, ${compact(y.old_big.views)}, ${esc(y.old_big.published.slice(0, 4))})</div>`);
  if (y.foreign?.length) parts.push(`<div class="muted"><b>Yabancıda:</b> ` + y.foreign.map((v) => `${ytLink(v)} (${esc(v.channel)}, ${compact(v.views)})`).join(" · ") + `</div>`);
  return parts.join("");
}
function editorBox(e) {
  if (!e) return "";
  const pill = (l, v) => `<span class="pill ${v >= 9 ? "good" : v >= 8 ? "live" : "warn"}">${l} ${fmt(v, 0)}</span>`;
  return `<div class="editor"><div class="row gap"><span class="score ${e.ort >= 8.5 ? "good" : "warn"}">Editör ${fmt(e.ort, 1)}/10</span>${pill("Hikâye", e.hikaye)}${pill("Merak", e.merak)}${pill("Derinlik", e.derinlik)}${pill("Niş", e.nis)}</div>${e.not ? `<div class="small">${esc(e.not)}</div>` : ""}</div>`;
}
function analysisBox(a) {
  if (!a) return "";
  const pill = (l, v) => (v != null ? `<span class="pill ${v >= 8 ? "good" : v >= 6 ? "live" : "warn"}">${l} ${fmt(+v, 0)}/10</span>` : "");
  return `<div class="analiz"><div class="row gap">${a.sira ? `<span class="score good">#${esc(a.sira)}</span>` : ""}${pill("Kanala uygun", a.uygunluk)}${pill("Büyütür", a.buyume)}${a.izlenme ? `<span class="pill live">Beklenen: ${esc(a.izlenme)}</span>` : ""}</div>
    ${a.neden ? `<div class="small">${esc(a.neden)}</div>` : ""}${a.benzer ? `<div class="small muted"><b>Benzer videon:</b> ${esc(a.benzer)}</div>` : ""}${a.risk ? `<div class="small muted"><b>Risk:</b> ${esc(a.risk)}</div>` : ""}</div>`;
}
async function loadPoolStatus() {
  const p = await api("/api/topics/pool");
  const last = p.last ? `son otomatik tur: ${new Date(p.last).toLocaleString("tr-TR")}` : "henüz otomatik tur olmadı";
  $("#pool-status").innerHTML = topicView ? "" : `Havuzda <b>${p.count}</b> konu (hedef ${p.target}) · en iyiler üstte · ${p.auto ? "her gün kendisi doluyor, " + last : "otomatik doldurma kapalı"}`
    + (p.error ? ` · <span class="down">son tur hata verdi: ${esc(p.error)}</span>` : "");
}
async function loadTopics() {
  loadRefChannels();
  loadPoolStatus(); loadPoolAnalysis();
  const ts = await api(`/api/topics?status=${topicView}`);
  let html = "";
  for (const t of ts) {
    const stBtns = topicView === "saved" ? `<button class="small st" data-st="">Kayıttan çıkar</button>`
      : topicView === "removed" ? `<button class="small st" data-st="">Geri al</button>`
      : `<button class="small st" data-st="saved">⭐ Sonrası için kaydet</button><button class="small st ghost danger" data-st="removed">Kaldır, bir daha önerme</button>`;
    html += `<div class="card topic" data-id="${t.id}">
      <div class="t">${esc(t.title)}</div>
      <div class="muted small">${new Date(t.created_at).toLocaleDateString("tr-TR")} · ${esc(shortModel(t.provider))}</div>
      ${analysisBox(t.analiz)}${editorBox(t.editor)}
      ${t.uyari ? `<div class="down small"><b>⚠ ${esc(t.uyari)}</b></div>` : ""}
      <div class="actions">
        <div class="row gap"><button class="icon ${t.vote > 0 ? "on" : ""}" data-v="1" title="Beğendim">👍</button><button class="icon ${t.vote < 0 ? "off" : ""}" data-v="-1" title="Beğenmedim">👎</button></div>
        <div class="row gap nowrap"><input class="note" placeholder="Yorumun (neden beğendin / beğenmedin)" value="${esc(t.note || "")}"><button class="small send">Gönder</button></div>
        <div class="row gap">${stBtns}</div>
        <button class="small to-script">Senaryoya dönüştür</button>
      </div>
      <div class="row gap">${scoreBadge(t)}${t.karar ? `<span class="pill ${/^yap/i.test(t.karar) ? "good" : /^ele/i.test(t.karar) ? "bad" : "warn"}">${esc(t.karar)}</span>` : ""}
        ${t.format ? `<span class="pill live">${esc(t.format)}</span>` : ""}${t.malzeme_dk ? `<span class="pill live">malzeme ~${esc(t.malzeme_dk)} dk</span>` : ""}${t.kaynak ? `<span class="pill live">kaynak: ${esc(t.kaynak)}</span>` : ""}</div>
      ${t.paket_baslik || t.baslik_fikri ? `<div class="paket"><div class="muted small-h">Paket</div><div class="pk-t">${esc(t.paket_baslik || t.baslik_fikri)}</div>${t.paket_kapak || t.kapak ? `<div><b>Kapak:</b> ${esc(t.paket_kapak || t.kapak)}</div>` : ""}</div>` : ""}
      ${t.hook ? `<div class="hook">“${esc(t.hook)}”</div>` : ""}
      ${field("Karakter", t.karakter)}${field("Karşısındaki güç", t.karsi_guc)}${field("Hikâye", t.hikaye)}
      ${field("Neden izletir", t.reason)}${field("Zayıf yanı", t.zayif_yan || t.risk, "muted")}
      ${field("Türkçe YouTube durumu", t.turkce_durum, "muted")}${t.kanit ? field("Kanıt", t.kanit, "muted") : ""}
      ${ytEvidence(t.youtube)}
      ${t.detay ? `<details><summary>Gemini'nin yazdığı tam metin</summary><div class="md">${md(t.detay)}</div></details>` : ""}
      ${Array.isArray(t.sahneler) && t.sahneler.length ? `<details><summary>Sahne iskeleti (${t.sahneler.length})</summary><ol>${t.sahneler.map((x) => `<li>${esc(x)}</li>`).join("")}</ol></details>` : ""}
    </div>`;
  }
  const empty = { "": "Havuz boş. \"Konu bul\"a bas ya da otomatik doldurmayı bekle.", saved: "Kaydedilen konu yok.", removed: "Kaldırılan konu yok." }[topicView];
  $("#topic-list").innerHTML = html || `<p class="muted">${empty}</p>`;
  $$("#topic-list .topic").forEach((el) => {
    const id = el.dataset.id, t = ts.find((x) => String(x.id) === id);
    const post = (body) => api(`/api/topics/${id}/vote`, { method: "POST", body });
    $$("button[data-v]", el).forEach((b) => b.addEventListener("click", async () => {
      const v = +b.dataset.v; const cur = b.classList.contains("on") || b.classList.contains("off");
      await post({ vote: cur ? 0 : v, note: $(".note", el).value });
      $$("button[data-v]", el).forEach((x) => x.classList.remove("on", "off"));
      if (!cur) b.classList.add(v > 0 ? "on" : "off");
    }));
    $(".send", el).addEventListener("click", async () => {
      await post({ note: $(".note", el).value }); toast("Yorum kaydedildi; bir sonraki öneride dikkate alınacak.", true);
    });
    $(".note", el).addEventListener("keydown", (e) => { if (e.key === "Enter") $(".send", el).click(); });
    $$(".st", el).forEach((b) => b.addEventListener("click", async () => {
      const st = b.dataset.st;
      await post({ status: st, note: $(".note", el).value, ...(st === "removed" ? { vote: -1 } : {}) });
      el.remove();
      toast(st === "saved" ? "Kaydedildi: Kaydedilenler sekmesinde." : st === "removed" ? "Kaldırıldı; bu konu ve benzerleri bir daha önerilmeyecek." : "Geri alındı.", true);
    }));
    $(".to-script", el).addEventListener("click", () => {
      $("#s-title").value = t.title;
      $("#s-format").value = /shorts/i.test(t.format) ? "short" : "long";
      $("#s-notes").value = [(t.paket_baslik || t.baslik_fikri) && "Paket başlık: " + (t.paket_baslik || t.baslik_fikri), (t.paket_kapak || t.kapak) && "Kapak: " + (t.paket_kapak || t.kapak), t.hook && "Açılış ayrıntısı: " + t.hook, t.karakter && "Karakter: " + t.karakter, t.hikaye && "Hikâye: " + t.hikaye, Array.isArray(t.sahneler) && t.sahneler.length && "Sahneler:\n- " + t.sahneler.join("\n- "), t.reason && "Neden: " + t.reason, t.kanit && "Kanıt: " + t.kanit].filter(Boolean).join("\n");
      showTab("senaryo");
    });
  });
}

/* ---------------------------------------------------------------- senaryo */
$("#s-create").addEventListener("click", async () => {
  const title = $("#s-title").value.trim(); if (!title) return toast("Konu yaz.");
  const p = $("#s-prov").value;
  const s = await busy(`${PROV[p]} taslağı yazıyor… (1-3 dakika sürebilir)`, () => api("/api/scripts", { method: "POST", body: {
    title, format: $("#s-format").value, notes: $("#s-notes").value, provider: p } }));
  $("#s-title").value = ""; $("#s-notes").value = "";
  STATE.version = null; await loadScripts(); renderScript(s);
});
async function loadScripts() {
  const ss = await api("/api/scripts");
  $("#script-list").innerHTML = ss.map((s) => `<li data-id="${s.id}" class="${STATE.script?.id === s.id ? "active" : ""}">
    <div>${esc(s.title)}</div><div class="muted small">${s.format === "short" ? "Shorts" : "Uzun"} · ${s.n} sürüm · ${new Date(s.updated_at).toLocaleDateString("tr-TR")}</div></li>`).join("")
    || `<li class="muted">Henüz senaryo yok.</li>`;
  $$("#script-list li[data-id]").forEach((li) => li.addEventListener("click", async () => {
    STATE.version = null; renderScript(await api(`/api/scripts/${li.dataset.id}`));
  }));
}
function wordBadge(s, v) {
  if (s.format === "short" || v.kind === "review" || v.kind === "video") return "";
  const n = (v.content || "").replace(/[#*_>`-]/g, " ").split(/\s+/).filter(Boolean).length;
  const ok = n >= 2000 && n <= 2500;
  return ` · <span class="pill ${ok ? "good" : n < 1200 ? "live" : "warn"}" title="Hedef: 2.000-2.500 kelime">${n.toLocaleString("tr-TR")} kelime${ok ? "" : n < 1200 ? " (taslak)" : n < 2000 ? " · kısa" : " · uzun"}</span>`;
}
const KIND = { draft: "Taslak", review: "İnceleme", merge: "Birleştirme", edit: "Düzeltme", manual: "Elle", video: "Video planı" };
function renderScript(s, versionId) {
  STATE.script = s;
  const vs = s.versions;
  const main = vs.filter((v) => v.kind !== "review" && v.kind !== "video");
  const cur = vs.find((v) => v.id === (versionId || STATE.version)) || main[main.length - 1] || vs[vs.length - 1];
  STATE.version = cur.id;
  const baseId = cur.kind === "review" || cur.kind === "video" ? cur.parent_id : cur.id;
  const reviews = vs.filter((v) => v.kind === "review" && v.parent_id === baseId);
  $$("#script-list li").forEach((li) => li.classList.toggle("active", li.dataset.id == s.id));
  $("#script-view").innerHTML = `
    <div class="row between"><h3>${esc(s.title)} <span class="pill ${s.format}">${s.format === "short" ? "Shorts" : "Uzun"}</span></h3>
      <button class="ghost small" id="s-del">Sil</button></div>
    <div class="versions">${vs.map((v, i) => `<button data-v="${v.id}" class="${v.id === cur.id ? "active" : ""} kind-${v.kind}" title="${esc(v.instruction || "")}">
      v${i + 1} · ${KIND[v.kind] || v.kind} · ${esc(shortModel(v.provider))}</button>`).join("")}</div>
    <div class="meta">${esc(cur.instruction || "")} · ${new Date(cur.created_at).toLocaleString("tr-TR")}${wordBadge(s, cur)}</div>
    <div class="toolbar">
      <div><h4>1. İncelet</h4>
        <label><input type="checkbox" value="gemini" class="rv" checked> Gemini</label>
        <label><input type="checkbox" value="openai" class="rv" checked> ChatGPT</label>
        <label><input type="checkbox" value="claude" class="rv"> Claude</label>
        <input id="rv-focus" placeholder="Odak (ör. hook, tempo, son vuruş)">
        <button id="rv-btn">Seçili sürümü incelet</button></div>
      <div><h4>2. İncelemeleri birleştir</h4>
        ${reviews.length ? reviews.map((r) => `<label><input type="checkbox" class="mg" value="${r.id}" checked> ${esc(shortModel(r.provider))} incelemesi</label>`).join("")
          : `<span class="muted small">Önce bu sürümü incelet.</span>`}
        <select class="prov" id="mg-prov"></select>
        <input id="mg-ins" placeholder="Ek talimat (isteğe bağlı)">
        <button id="mg-btn" ${reviews.length ? "" : "disabled"}>Yeni sürüm yaz</button></div>
      <div><h4>3. Talimatla düzelt</h4>
        <textarea id="ed-ins" rows="3" placeholder="ör. Hook'u daha iddialı yap, ikinci paragrafı kısalt"></textarea>
        <select class="prov" id="ed-prov"></select>
        <button id="ed-btn">Uygula</button></div>
      <div><h4>4. Video (RedPuppet)</h4>
        <span class="muted small">Sahne planını ve Gemini prompt'larını burada (Gemini ile ücretsiz) çıkar, render'ı Codex ya da Claude Code yapsın.</span>
        <select class="prov" id="vp-prov"></select>
        <input id="vp-notes" placeholder="Not (ör. sadece hook, harita sahnesi olsun)">
        <button id="vp-btn">Sahne planı + görsel prompt'ları</button>
        <button id="vp-export">Video projesine aktar</button></div>
    </div>
    <div class="row between"><span class="muted small">${cur.kind === "review" ? "Bu bir inceleme; birleştirmek için 2. adımı kullan." : ""}</span>
      <div class="row gap"><button class="small" id="copy-btn">Kopyala</button><button class="small" id="man-btn">Elle düzenle</button></div></div>
    <div class="script-body md" id="s-body">${md(cur.content)}</div>`;
  fillProviderSelects();
  $("#mg-prov").value = STATE.settings?.script_provider || "claude";
  $("#ed-prov").value = STATE.settings?.script_provider || "claude";
  $("#vp-prov").value = STATE.settings?.video_provider || "gemini";
  $("#vp-btn").onclick = async () => {
    const p = $("#vp-prov").value;
    const r = await busy(`${PROV[p]} sahne planını ve görsel prompt'larını hazırlıyor…`, () => api(`/api/scripts/${s.id}/video-plan`,
      { method: "POST", body: { version_id: baseId, provider: p, notes: $("#vp-notes").value } }));
    STATE.version = r.script.versions[r.script.versions.length - 1].id; renderScript(r.script); loadScripts();
  };
  $("#vp-export").onclick = async () => {
    const r = await api(`/api/scripts/${s.id}/export`, { method: "POST" });
    toast(`Proje klasörü hazır: ${r.path} (${r.files.join(", ")})` + (r.has_plan ? "" : " — önce sahne planı çıkarırsan o da eklenir."), true);
  };
  $$(".versions button").forEach((b) => b.addEventListener("click", () => renderScript(s, +b.dataset.v)));
  $("#s-del").onclick = async () => { if (!confirm("Senaryo ve tüm sürümleri silinsin mi?")) return;
    await api(`/api/scripts/${s.id}`, { method: "DELETE" }); STATE.script = null; $("#script-view").innerHTML = ""; loadScripts(); };
  $("#copy-btn").onclick = () => { navigator.clipboard.writeText(cur.content); toast("Kopyalandı", true); };
  $("#man-btn").onclick = () => {
    $("#s-body").innerHTML = `<textarea id="man-text">${esc(cur.content)}</textarea>`;
    $("#man-btn").textContent = "Kaydet";
    $("#man-btn").onclick = async () => { const r = await api(`/api/scripts/${s.id}/manual`, { method: "POST", body: { version_id: cur.id, content: $("#man-text").value } });
      STATE.version = null; renderScript(r.script); loadScripts(); };
  };
  $("#rv-btn").onclick = async () => {
    const providers = $$(".rv:checked").map((x) => x.value); if (!providers.length) return;
    const r = await busy(`${providers.map((p) => PROV[p]).join(", ")} senaryoyu inceliyor…`, () => api(`/api/scripts/${s.id}/review`,
      { method: "POST", body: { version_id: baseId, providers, focus: $("#rv-focus").value } }));
    Object.entries(r.errors || {}).forEach(([p, e]) => toast(`${PROV[p]}: ${e}`));
    renderScript(r.script, baseId); loadScripts();
  };
  $("#mg-btn").onclick = async () => {
    const ids = $$(".mg:checked").map((x) => +x.value); const p = $("#mg-prov").value;
    const r = await busy(`${PROV[p]} incelemeleri birleştirip yeni sürümü yazıyor…`, () => api(`/api/scripts/${s.id}/merge`,
      { method: "POST", body: { version_id: baseId, review_ids: ids, provider: p, instruction: $("#mg-ins").value } }));
    STATE.version = null; renderScript(r.script); loadScripts();
  };
  $("#ed-btn").onclick = async () => {
    const ins = $("#ed-ins").value.trim(); if (!ins) return; const p = $("#ed-prov").value;
    const r = await busy(`${PROV[p]} düzeltiyor…`, () => api(`/api/scripts/${s.id}/edit`,
      { method: "POST", body: { version_id: baseId, instruction: ins, provider: p } }));
    STATE.version = null; renderScript(r.script); loadScripts();
  };
}
// Model kimliğini okunur yapar: "Claude Code · claude-opus-5-5" → "Claude Code · Opus 5.5"
const prettyModel = (id) => {
  let m = (id || "").replace(/^models\//, "").replace(/\[.*?\]$/, "").replace(/-\d{8}$/, "");
  let x = m.match(/^claude-(opus|sonnet|haiku|fable)-(\d+)(?:-(\d+))?/);
  if (x) return x[1][0].toUpperCase() + x[1].slice(1) + " " + x[2] + (x[3] ? "." + x[3] : "");
  x = m.match(/^gpt-(.+)$/); if (x) return "GPT-" + x[1];
  x = m.match(/^gemini-(.+)$/);
  if (x) return "Gemini " + x[1].split("-").map((w) => /^\d/.test(w) ? w : w[0].toUpperCase() + w.slice(1)).join(" ");
  return m;
};
const shortModel = (m) => (m || "").split(" · ").map(prettyModel).join(" · ");

/* ---------------------------------------------------------------- profil */
async function loadProfile() {
  const p = await api("/api/profile");
  $("#profile-form").innerHTML = Object.entries(p.fields).map(([k, label]) =>
    `<label>${esc(label)}<textarea data-k="${k}" rows="${k === "otomatik" ? 10 : 3}">${esc(p.values[k] || "")}</textarea></label>`).join("");
  loadGuides(); loadRefs();
}
$("#p-save").addEventListener("click", async () => {
  const body = {}; $$("#profile-form textarea").forEach((t) => (body[t.dataset.k] = t.value));
  await api("/api/profile", { method: "POST", body }); toast("Profil kaydedildi", true);
});
$("#p-auto").addEventListener("click", async () => {
  const body = {}; $$("#profile-form textarea").forEach((t) => (body[t.dataset.k] = t.value));
  await api("/api/profile", { method: "POST", body });
  const p = $("#p-prov").value;
  await busy(`${PROV[p]} kanal verilerini inceliyor…`, () => api("/api/profile/auto", { method: "POST", body: { provider: p } }));
  loadProfile(); toast("Verilerden çıkan profil yazıldı; kontrol edip düzeltebilirsin.", true);
});

async function loadRefs() {
  const r = await api("/api/references");
  $("#ref-dir").value = STATE.settings?.reference_dir || r.folder;
  $("#ref-status").innerHTML = !r.exists ? `<span class="down">Klasör bulunamadı: ${esc(r.folder)}</span>`
    : !r.files.length ? `Klasör var ama okunabilir senaryo yok.`
    : `✅ ${r.files.length} senaryo okunuyor: ${r.files.map(esc).join(", ")}`;
  if (r.skipped.length) $("#ref-status").innerHTML += `<div class="muted">Okunamayan: ${r.skipped.map(esc).join(", ")}</div>`;
}
$("#ref-save").addEventListener("click", async () => {
  STATE.settings = await api("/api/settings", { method: "POST", body: { reference_dir: $("#ref-dir").value.trim() } });
  await loadRefs(); toast("Referans klasörü kaydedildi", true);
});

let GUIDES = [], guideId = null;
async function loadGuides() {
  GUIDES = await api("/api/guides");
  guideId = guideId || GUIDES[0].id;
  $("#guide-tabs").innerHTML = GUIDES.map((g) => `<button data-g="${g.id}" class="${g.id === guideId ? "active" : ""}">${esc(g.label)}</button>`).join("");
  $$("#guide-tabs button").forEach((b) => (b.onclick = () => { guideId = b.dataset.g; loadGuides(); }));
  $("#guide-text").value = GUIDES.find((g) => g.id === guideId).text;
}
$("#guide-save").addEventListener("click", async () => {
  await api(`/api/guides/${guideId}`, { method: "POST", body: { text: $("#guide-text").value } }); toast("Kılavuz kaydedildi", true);
});
$("#guide-reset").addEventListener("click", async () => {
  if (!confirm("Bu kılavuz ilk hâline dönsün mü? Uygulamada yaptığın değişiklikler silinir.")) return;
  await api(`/api/guides/${guideId}`, { method: "POST", body: { reset: true } }); loadGuides();
});

/* ---------------------------------------------------------------- ayarlar */
async function loadSettings() {
  const s = (STATE.settings = await api("/api/settings"));
  $("#k-gemini").value = s.gemini_key; $("#k-claude").value = s.anthropic_key; $("#k-openai").value = s.openai_key;
  $("#m-claude").value = s.claude_model; $("#m-gemini").value = s.gemini_model; $("#m-openai").value = s.openai_model;
  $("#d-shorts").checked = !!s.show_shorts; $("#d-currency").value = s.currency || "TRY";
  $("#d-search").checked = !!s.gemini_search; $("#t-search").checked = !!s.gemini_search;
  fillProviderSelects();
  $("#d-topics").value = s.topics_provider; $("#d-report").value = s.report_provider; $("#d-script").value = s.script_provider;
  const y = STATE.status?.youtube || {};
  $("#yt-status").innerHTML = STATE.status?.demo ? `<span class="badge">Demo modu: gerçek kanal bağlanmaz</span>` :
    y.connected ? `✅ Bağlı: <b>${esc(STATE.status.channel?.title || "kanal")}</b> · ${nf.format(STATE.status.video_count)} video`
    : y.running ? "⏳ Tarayıcıda Google izin ekranı açıldı, onay bekleniyor…"
    : y.has_client_secret ? "OAuth dosyası hazır. “YouTube'u bağla”ya bas." : "Önce OAuth dosyasını ekle (aşağıda).";
  if (y.running && y.url) $("#yt-status").innerHTML += `<div class="small mt">Tarayıcı açılmadıysa <a href="${esc(y.url)}" target="_blank" rel="noopener">buraya tıkla</a>.</div>`;
  if (y.error) $("#yt-status").innerHTML += `<div class="down small">${esc(y.error)}</div>`;
  $("#cs-box").open = !y.has_client_secret && !STATE.status?.demo;
  renderConn(await api("/api/cli"));
}
function renderConn(cli) {
  $("#ai-conn").innerHTML = Object.entries(cli).map(([p, c]) => `<div class="conn" data-p="${p}">
    <b>${PROV[p]}</b>
    <span class="st">${c.mode === "api" ? (STATE.status?.providers?.[p] ? "API anahtarı girilmiş" : "API anahtarı yok")
      : c.path ? `✅ ${esc(c.name)} bulundu` : `⚠ ${esc(c.name)} kurulu değil`}</span>
    <select class="mode"><option value="cli" ${c.mode === "cli" ? "selected" : ""}>Abonelik</option><option value="api" ${c.mode === "api" ? "selected" : ""}>API</option></select>
    <button class="small test">Test et</button>
    ${c.mode === "cli" ? `<div class="help">${c.path ? "" : `Kur (Terminal): <code>${esc(c.install)}</code><br>`}Bir kez giriş yap: <code>${esc(c.login)}</code></div>` : ""}
  </div>`).join("");
  $$("#ai-conn .conn").forEach((el) => {
    const p = el.dataset.p;
    $(".mode", el).onchange = async (e) => {
      STATE.settings = await api("/api/settings", { method: "POST", body: { [p + "_mode"]: e.target.value } });
      await loadStatus(); loadSettings();
    };
    $(".test", el).onclick = async () => {
      const r = await busy(`${PROV[p]} deneniyor…`, () => api(`/api/llm/test/${p}`, { method: "POST" }));
      toast(`${PROV[p]} çalışıyor (${r.model}): ${r.text}`, true);
    };
  });
}
$("#k-save").addEventListener("click", async () => {
  STATE.settings = await api("/api/settings", { method: "POST", body: {
    gemini_key: $("#k-gemini").value.trim(), anthropic_key: $("#k-claude").value.trim(), openai_key: $("#k-openai").value.trim(),
    claude_model: $("#m-claude").value.trim(), gemini_model: $("#m-gemini").value.trim(), openai_model: $("#m-openai").value.trim(),
    topics_provider: $("#d-topics").value, report_provider: $("#d-report").value, script_provider: $("#d-script").value,
    gemini_search: $("#d-search").checked,
    show_shorts: $("#d-shorts").checked, currency: $("#d-currency").value } });
  await loadStatus(); loadSettings(); toast("Kaydedildi", true);
});
$("#m-list").addEventListener("click", async () => {
  for (const p of ["gemini", "openai"]) {
    try { const r = await api(`/api/models/${p}`); $("#ml-" + p).innerHTML = r.models.map((m) => `<option value="${esc(m)}">`).join("");
      if (r.models.length) toast(`${PROV[p]}: ${r.models.length} model bulundu, kutuya tıklayıp seçebilirsin.`, true); }
    catch (e) { toast(`${PROV[p]}: ${e.message}`); }
  }
});
async function saveClientSecret(text) {
  if (!text.trim()) return toast("Kutu boş. client_secret dosyasını seç ya da içeriğini yapıştır.");
  await api("/api/settings/client-secret", { method: "POST", body: { json: text.trim() } });
  $("#cs-json").value = ""; $("#cs-file").value = ""; await loadStatus(); loadSettings();
  toast("OAuth dosyası kaydedildi. Şimdi “YouTube'u bağla”ya bas.", true);
}
$("#cs-save").addEventListener("click", () => saveClientSecret($("#cs-json").value));
$("#cs-file").addEventListener("change", async (e) => { const f = e.target.files[0]; if (f) saveClientSecret(await f.text()); });
$("#yt-connect").addEventListener("click", async () => {
  await api("/api/youtube/connect", { method: "POST" }); await loadStatus(); loadSettings();
  const poll = setInterval(async () => { await loadStatus(); loadSettings();
    if (!STATE.status.youtube.running) { clearInterval(poll); if (STATE.status.youtube.connected) toast("YouTube bağlandı, veriler çekiliyor…", true); } }, 2500);
});
$("#yt-sync").addEventListener("click", async () => {
  await busy("YouTube'dan veriler çekiliyor…", () => api("/api/sync?kind=all", { method: "POST" }));
  await loadStatus(); toast("Veriler güncellendi", true);
});
$("#yt-disconnect").addEventListener("click", async () => {
  if (!confirm("YouTube bağlantısı kesilsin mi? (Çekilmiş veriler silinmez)")) return;
  await api("/api/youtube/disconnect", { method: "POST" }); await loadStatus(); loadSettings();
});

window.addEventListener("hashchange", () => showTab(location.hash.slice(1) || "panel"));

/* ---------------------------------------------------------------- başlangıç */
(async () => {
  STATE.settings = await api("/api/settings");
  await loadStatus();
  showTab(location.hash.slice(1) || "panel");
})();

$("#app-quit").addEventListener("click", async () => {
  if (!confirm("Kanal Paneli kapansın mı? Kapalıyken saatlik veri toplanmaz.")) return;
  if (window.webkit?.messageHandlers?.app) return window.webkit.messageHandlers.app.postMessage("quit");
  await api("/api/shutdown", { method: "POST" }).catch(() => {});
  document.body.innerHTML = '<div style="margin:auto;padding:60px;text-align:center;font:16px -apple-system,system-ui;color:#8e8e93">Kanal Paneli kapandı. Tekrar açmak için uygulama simgesine tıkla.</div>';
});

// Mac açık/koyu moda geçince grafikleri yeni renklerle çiz
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => location.reload());
if (window.Chart) { Chart.defaults.font.family = '-apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif'; }
