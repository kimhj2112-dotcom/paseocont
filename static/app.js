// paseocont — 폰 한 화면에서 컴퓨터 · 프로젝트 상태를 보고 Paseo에 명령을 보낸다.
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const state = { data: null, machine: "all", filter: "all", q: "", detail: null };
const STATE_LABEL = { attention: "확인 필요", running: "실행 중", idle: "쉬는 중", quiet: "에이전트 없음" };
const OS_ICON = { linux: "🐧", windows: "🪟", android: "📱", ios: "📱", macos: "🍎", darwin: "🍎" };

async function api(path, body) {
  const opt = body
    ? { method: "POST", headers: { "Content-Type": "application/json", "X-Paseocont": "1" }, body: JSON.stringify(body) }
    : {};
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({ error: `응답을 읽지 못했어요 (${r.status})` }));
  if (!r.ok || j.error) throw new Error(j.error || r.statusText);
  return j;
}

function toast(msg, ms = 2600) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (t.hidden = true), ms);
}

function ago(iso) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (isNaN(s)) return "";
  if (s < 60) return "방금";
  if (s < 3600) return `${Math.floor(s / 60)}분 전`;
  if (s < 86400) return `${Math.floor(s / 3600)}시간 전`;
  if (s < 86400 * 400) return `${Math.floor(s / 86400)}일 전`;
  return "";
}
const bytes = (n) => (n > 1e9 ? (n / 1e9).toFixed(1) + "GB" : n > 1e6 ? (n / 1e6).toFixed(1) + "MB" : n > 1e3 ? Math.round(n / 1e3) + "KB" : n + "B");

// ---------------------------------------------------------------- 불러오기
async function load(fresh = false) {
  const btn = $("#refresh");
  btn.classList.add("spin");
  try {
    state.data = await api("/api/overview" + (fresh ? "?fresh=1" : ""));
    render();
    $("#updated").textContent = `${state.data.at} 기준`;
  } catch (e) {
    $("#updated").textContent = "불러오지 못했어요: " + e.message;
  } finally {
    btn.classList.remove("spin");
  }
}

function allProjects() {
  const d = state.data;
  const out = [];
  for (const m of d.machines) {
    const s = d.snapshots[m.key];
    for (const p of (s && s.projects) || []) out.push({ ...p, machine: m });
  }
  return out;
}

function render() {
  renderSummary();
  renderMachines();
  renderChips();
  renderProjects();
  const d = state.data;
  $("#foot").innerHTML = `볼트: ${esc(d.vault)}${d.vaultFound ? "" : " — <b>못 찾음</b>"} · 서버가 도는 PC의 Paseo CLI로 각 컴퓨터에 붙어요`;
}

function renderSummary() {
  const ms = state.data.machines;
  const pcs = ms.filter((m) => m.paseoHost);
  const ps = allProjects();
  const run = ps.reduce((a, p) => a + p.running, 0);
  const att = ps.filter((p) => p.state === "attention").length;
  $("#summary").innerHTML = `
    <div class="stat ok"><b>${ms.filter((m) => m.online).length}/${ms.length}</b><span>온라인 기기</span></div>
    <div class="stat"><b>${pcs.filter((m) => m.paseo && m.paseo.state === "ok").length}/${pcs.length}</b><span>Paseo 연결</span></div>
    <div class="stat run"><b>${run}</b><span>실행 중 에이전트</span></div>
    <div class="stat warn"><b>${att}</b><span>확인 필요</span></div>`;
}

function machineDot(m) {
  if (!m.online) return "bad";
  if (!m.paseoHost) return "ok";
  return m.paseo && m.paseo.state === "ok" ? "ok" : "warn";
}

function renderMachines() {
  $("#machines").innerHTML = state.data.machines
    .map((m) => {
      const conn = m.self ? "이 서버가 도는 PC" : m.direct ? `직접 연결 ${esc(m.direct)}` : m.relay ? `릴레이(${esc(m.relay)})` : m.online ? "연결 대기" : "꺼짐";
      const pas = !m.paseoHost
        ? `<span class="muted">없음 (폰 · 태블릿)</span>`
        : m.paseo.state === "ok"
          ? `연결됨 · 프로젝트 ${m.projectCount} · 에이전트 ${m.agentCount}${m.running ? ` · <b style="color:var(--run)">실행 ${m.running}</b>` : ""}`
          : `<span style="color:var(--warn)">${esc(m.paseo.msg || "연결 안 됨")}</span>`;
      return `
      <article class="machine ${m.online ? "" : "offline"}">
        <div class="m-head">
          <span class="os">${OS_ICON[m.os] || "💻"}</span>
          <div class="grow">
            <div class="m-name">${esc(m.name)}${m.self ? ' <span class="pill">여기</span>' : ""}</div>
            <div class="sub">${esc(m.dns || m.os)}</div>
          </div>
          <span class="dot ${machineDot(m)}" title="${m.online ? "온라인" : "오프라인"}"></span>
        </div>
        <dl class="kv">
          <dt>IP</dt><dd><button class="ip" data-copy="${esc(m.ip)}">${esc(m.ip || "-")}</button></dd>
          <dt>연결</dt><dd>${conn}${!m.online && m.lastSeen ? ` · 마지막 ${esc(ago(m.lastSeen))}` : ""}</dd>
          ${m.rx || m.tx ? `<dt>주고받음</dt><dd>받음 ${bytes(m.rx)} · 보냄 ${bytes(m.tx)}</dd>` : ""}
          <dt>Paseo</dt><dd>${pas}</dd>
          ${m.user ? `<dt>계정</dt><dd class="small">${esc(m.user)}</dd>` : ""}
        </dl>
        <div class="m-actions">
          ${m.ip && !m.self ? `<button class="btn small" data-ping="${esc(m.key)}">핑</button>` : ""}
          ${m.paseoHost && m.paseo.state === "ok" ? `<button class="btn small" data-only="${esc(m.key)}">프로젝트 보기</button>` : ""}
        </div>
        <pre class="out" id="ping-${esc(m.key)}" hidden></pre>
      </article>`;
    })
    .join("");
}

function renderChips() {
  const ms = state.data.machines.filter((m) => m.paseoHost && m.paseo.state === "ok");
  $("#machine-chips").innerHTML = [["all", "모든 컴퓨터"], ...ms.map((m) => [m.key, m.name])]
    .map(([k, l]) => `<button class="chip ${state.machine === k ? "on" : ""}" data-machine="${esc(k)}">${esc(l)}</button>`)
    .join("");
  const ps = allProjects().filter((p) => state.machine === "all" || p.machine.key === state.machine);
  const count = (f) => ps.filter(f).length;
  const filters = [
    ["all", "전체", ps.length],
    ["active", "움직이는 것", count((p) => p.state === "attention" || p.state === "running")],
    ["vault", "볼트 연결", count((p) => p.vault)],
    ["todo", "할 일 남음", count((p) => p.vault && p.vault.todo && p.vault.todo.open)],
    ["novault", "볼트 없음", count((p) => !p.vault)],
  ];
  $("#state-chips").innerHTML = filters
    .map(([k, l, n]) => `<button class="chip ${state.filter === k ? "on" : ""}" data-filter="${k}">${l} ${n}</button>`)
    .join("");
}

function matches(p) {
  if (state.machine !== "all" && p.machine.key !== state.machine) return false;
  const f = state.filter;
  if (f === "active" && !(p.state === "attention" || p.state === "running")) return false;
  if (f === "vault" && !p.vault) return false;
  if (f === "novault" && p.vault) return false;
  if (f === "todo" && !(p.vault && p.vault.todo && p.vault.todo.open)) return false;
  if (state.q) {
    const hay = [p.name, p.path, p.vault && p.vault.folder, p.vault && p.vault.card && p.vault.card.purpose].join(" ").toLowerCase();
    if (!hay.includes(state.q.toLowerCase())) return false;
  }
  return true;
}

function renderProjects() {
  const ps = allProjects().filter(matches);
  if (!ps.length) {
    $("#projects").innerHTML = `<div class="empty">보일 프로젝트가 없어요</div>`;
    return;
  }
  const multi = state.machine === "all";
  const seen = {};
  ps.forEach((p) => (seen[p.name] = (seen[p.name] || 0) + 1));
  $("#projects").innerHTML = ps
    .map((p, i) => {
      const v = p.vault;
      const purpose = v && v.card && v.card.purpose ? stripMd(v.card.purpose) : "";
      const t = v && v.todo;
      const pct = t && t.done + t.open ? Math.round((100 * t.done) / (t.done + t.open)) : null;
      return `
      <button class="project" data-open="${i}">
        <div class="p-head">
          <span class="p-name grow">${esc(p.name)}</span>
          ${v && v.archived ? '<span class="pill archived">보관</span>' : ""}
          <span class="pill ${p.state}">${STATE_LABEL[p.state]}</span>
        </div>
        <div class="p-purpose ${purpose ? "" : "none"}">${esc(purpose || (v ? "카드에 목적이 아직 없어요" : "볼트에 이 프로젝트 노트가 없어요"))}</div>
        ${pct !== null ? `<div class="bar" title="할 일 ${t.done}/${t.done + t.open}"><i style="width:${pct}%"></i></div>` : ""}
        <div class="p-meta">
          ${seen[p.name] > 1 ? `<span>📁 ${esc(p.path)}</span>` : ""}
          ${multi ? `<span>${OS_ICON[p.machine.os] || "💻"} ${esc(p.machine.name)}</span>` : ""}
          ${t ? `<span>할 일 ${t.done}/${t.done + t.open}</span>` : ""}
          ${v && v.lastLog ? `<span>기록 ${esc(v.lastLog.date)}</span>` : ""}
          <span>에이전트 ${p.agents}${p.running ? ` (실행 ${p.running})` : ""}</span>
          ${p.lastActivity ? `<span>${esc(ago(p.lastActivity))}</span>` : ""}
        </div>
      </button>`;
    })
    .join("");
  state.visible = ps;
}

function stripMd(s) {
  return String(s).replace(/\[\[([^\]|]+)(\|([^\]]+))?\]\]/g, (_, a, __, b) => b || a).replace(/\*\*|`/g, "");
}

// ---------------------------------------------------------------- 상세
async function openProject(p) {
  state.detail = { machine: p.machine.key, id: p.id };
  $("#sheet-title").textContent = p.name;
  $("#sheet-sub").textContent = `${p.machine.name} · ${p.path}`;
  $("#sheet-content").innerHTML = `<p class="muted">불러오는 중…</p>`;
  $("#sheet").hidden = false;
  document.body.style.overflow = "hidden";
  history.pushState({ sheet: 1 }, "");
  try {
    const d = await api(`/api/project?machine=${encodeURIComponent(p.machine.key)}&id=${encodeURIComponent(p.id)}`);
    renderDetail(d, p.machine);
  } catch (e) {
    $("#sheet-content").innerHTML = `<p style="color:var(--bad)">${esc(e.message)}</p>`;
  }
}

function closeSheet(fromPop) {
  $("#sheet").hidden = true;
  document.body.style.overflow = "";
  state.detail = null;
  if (!fromPop && history.state && history.state.sheet) history.back();
}

function renderDetail(d, m) {
  const v = d.vault;
  const c = d.code;
  const card = v && v.card;
  const fields = card ? Object.entries(card.fields) : [];
  const html = [];

  // 명령 보내기
  html.push(`
    <section class="block">
      <h3>명령 보내기 — ${esc(m.name)}의 Paseo</h3>
      <div class="composer">
        <select id="cmd-target">
          <option value="">새 에이전트 열기 (이 프로젝트 폴더에서)</option>
          ${d.agentList.map((a) => `<option value="${esc(a.id)}">기존 대화: ${esc(a.name)} · ${esc(a.status)}</option>`).join("")}
        </select>
        <select id="cmd-mode">
          <option value="default">기본 — 명령마다 Paseo 앱에서 허가를 물어요</option>
          <option value="plan">계획만 — 고치지 않고 계획만 세워요</option>
          <option value="acceptEdits">파일 고치기 허용 — 편집은 묻지 않아요</option>
        </select>
        <textarea id="cmd-text" placeholder="예) 할 일.md에서 남은 첫 항목을 해 줘"></textarea>
        <div class="row">
          <button class="btn primary" id="cmd-send">보내기</button>
          <span class="small muted">대화와 허가 요청은 Paseo 앱에서 이어 봐요</span>
        </div>
      </div>
    </section>`);

  // 볼트
  if (v) {
    html.push(`
      <section class="block">
        <h3>목적 — 볼트 <code>${esc(v.path)}</code>${v.archived ? " (보관됨)" : ""}</h3>
        <p style="margin:0">${esc(stripMd(card && card.purpose) || "카드에 목적이 아직 없어요")}</p>
        ${fields.length ? `<dl class="kv">${fields.map(([k, val]) => `<dt>${esc(k)}</dt><dd>${esc(stripMd(val))}</dd>`).join("")}</dl>` : ""}
      </section>`);
    if (v.todo) {
      html.push(`
        <section class="block">
          <h3>할 일 — 끝남 ${v.todo.done} · 남음 ${v.todo.open}</h3>
          ${v.todo.openItems.length ? `<ul>${v.todo.openItems.map((t) => `<li>${esc(stripMd(t))}</li>`).join("")}</ul>` : `<p class="muted" style="margin:0">남은 할 일이 없어요</p>`}
        </section>`);
    }
    if (v.lastLog) {
      html.push(`
        <section class="block">
          <h3>가장 최근 진행 기록 — ${esc(v.lastLog.name)}</h3>
          <pre class="out">${esc(v.lastLog.text || "")}</pre>
        </section>`);
    }
  } else {
    html.push(`<section class="block"><h3>볼트</h3><p class="muted" style="margin:0">
      볼트 <code>1. Project/</code>에 이 프로젝트 폴더가 없어요. 이름이 다르면 저장소의 <code>machines.json</code> "vault"에 별칭을 적어요.</p></section>`);
  }

  // 구조
  if (c) {
    const g = c.git || {};
    html.push(`
      <section class="block">
        <h3>구조 — ${esc(c.where)}${c.same ? "" : " <span class='small'>(이 서버 PC의 같은 이름 폴더 기준)</span>"}</h3>
        ${c.readme ? `<p style="margin:0 0 8px">${esc(c.readme)}</p>` : ""}
        ${c.stack.length ? `<p class="small" style="margin:0 0 8px">쓰는 것: ${c.stack.map(esc).join(" · ")}</p>` : ""}
        <div class="files">${c.entries.map((e) => `<code>${esc(e)}</code>`).join("") || '<span class="muted">빈 폴더</span>'}</div>
        ${g.branch !== undefined ? `<p class="small" style="margin:10px 0 4px">브랜치 <b>${esc(g.branch)}</b>${g.dirty ? ` · 커밋 안 한 변경 ${g.dirty}개` : ""}</p>` : ""}
        ${g.commits && g.commits.length ? `<ul class="small">${g.commits.map((x) => `<li><code>${esc(x.hash)}</code> ${esc(x.msg)} <span class="muted">${esc(x.when)}</span></li>`).join("")}</ul>` : ""}
      </section>`);
  } else {
    html.push(`<section class="block"><h3>구조</h3><p class="muted" style="margin:0">이 서버 PC에서는 폴더를 볼 수 없어요 (${esc(d.path)}). 에이전트에게 「구조를 알려 줘」라고 보내 볼 수 있어요.</p></section>`);
  }

  // 에이전트
  html.push(`
    <section class="block">
      <h3>에이전트 ${d.agentList.length}</h3>
      ${d.agentList.length ? "" : '<p class="muted" style="margin:0">이 프로젝트에 열린 에이전트가 없어요</p>'}
      ${d.agentList
        .slice(0, 20)
        .map(
          (a) => `
        <div class="agent">
          <div class="row"><span class="dot ${a.status === "running" ? "ok" : a.waitingOn ? "warn" : ""}"></span>
            <span class="a-name grow">${esc(a.name)}</span></div>
          <div class="small muted">${esc(a.status)} · ${esc(a.provider || "")} · ${esc(ago(a.updatedAt))}${a.waitingOn ? " · 허가 기다림" : ""}</div>
          <div class="row">
            <button class="btn small" data-logs="${esc(a.id)}">최근 기록</button>
            ${a.status === "running" ? `<button class="btn small danger" data-stop="${esc(a.id)}">멈추기</button>` : ""}
          </div>
          <pre class="out" id="log-${esc(a.id)}" hidden></pre>
        </div>`
        )
        .join("")}
    </section>`);

  $("#sheet-content").innerHTML = html.join("");
  $("#cmd-send").onclick = () => sendCommand(d, m);
  $("#cmd-target").onchange = (e) => ($("#cmd-mode").hidden = !!e.target.value);
}

async function sendCommand(d, m) {
  const text = $("#cmd-text").value.trim();
  if (!text) return toast("보낼 말을 적어 주세요");
  const agentId = $("#cmd-target").value;
  const btn = $("#cmd-send");
  btn.disabled = true;
  btn.textContent = "보내는 중…";
  try {
    const r = await api("/api/command", { machine: m.key, agentId, cwd: d.path, prompt: text, mode: $("#cmd-mode").value, title: `paseocont · ${d.name}` });
    toast(r.msg);
    $("#cmd-text").value = "";
    setTimeout(() => state.detail && openProject({ ...d, machine: m }), 1500);
    load();
  } catch (e) {
    toast("못 보냈어요: " + e.message, 5000);
  } finally {
    btn.disabled = false;
    btn.textContent = "보내기";
  }
}

// ---------------------------------------------------------------- 이벤트
document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("button");
  if (!t) return;
  const ds = t.dataset;
  if (ds.copy) {
    try { await navigator.clipboard.writeText(ds.copy); toast(`${ds.copy} 복사했어요`); } catch { toast(ds.copy); }
  } else if (ds.ping) {
    const out = $(`#ping-${CSS.escape(ds.ping)}`);
    out.hidden = false;
    out.textContent = "핑 보내는 중…";
    try { out.textContent = (await api(`/api/ping?machine=${encodeURIComponent(ds.ping)}`)).text; } catch (e) { out.textContent = e.message; }
  } else if (ds.only) {
    state.machine = ds.only;
    renderChips(); renderProjects();
    $("#machine-chips").scrollIntoView({ behavior: "smooth", block: "start" });
  } else if (ds.machine) {
    state.machine = ds.machine;
    renderChips(); renderProjects();
  } else if (ds.filter) {
    state.filter = ds.filter;
    renderChips(); renderProjects();
  } else if (ds.open !== undefined) {
    openProject(state.visible[+ds.open]);
  } else if (ds.logs) {
    const out = $(`#log-${CSS.escape(ds.logs)}`);
    out.hidden = !out.hidden;
    if (out.hidden) return;
    out.textContent = "불러오는 중…";
    try { out.textContent = (await api(`/api/logs?machine=${encodeURIComponent(state.detail.machine)}&id=${encodeURIComponent(ds.logs)}`)).text || "(비어 있음)"; }
    catch (e) { out.textContent = e.message; }
  } else if (ds.stop) {
    t.disabled = true;
    try { toast((await api("/api/stop", { machine: state.detail.machine, agentId: ds.stop })).msg); load(); }
    catch (e) { toast(e.message, 5000); t.disabled = false; }
  }
});

$("#refresh").onclick = () => load(true);
$("#sheet-close").onclick = () => closeSheet(false);
window.addEventListener("popstate", () => { if (!$("#sheet").hidden) closeSheet(true); });
$("#search").addEventListener("input", (e) => { state.q = e.target.value.trim(); renderProjects(); });

// 주소 끝 #p=<컴퓨터>:<프로젝트 id> 이면 그 프로젝트를 바로 연다 (폰 즐겨찾기용)
load().then(() => {
  const m = location.hash.match(/^#p=([^:]+):(.+)$/);
  if (!m || !state.data) return;
  const p = allProjects().find((x) => x.machine.key === decodeURIComponent(m[1]) && x.id === decodeURIComponent(m[2]));
  if (p) openProject(p);
});
setInterval(() => { if (!document.hidden && !state.detail) load(); }, 30000);
