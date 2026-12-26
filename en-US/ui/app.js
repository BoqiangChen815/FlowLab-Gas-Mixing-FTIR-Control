"use strict";
const $ = (id) => document.getElementById(id);
const all = (sel) => Array.from(document.querySelectorAll(sel));
const escapeHtml = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const icons = {
  trend: "M2 13h4l4-9 4 16 3-10 2 3h3",
  square: "M2 18h3V6h7v12h7V6h3",
  sliders: "M3 6h4m4 0h10M7 4v4M3 12h11m4 0h3m-7-2v4M3 18h6m4 0h8M9 16v4",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  play: "M6 4v16l14-8Z",
  stop: "M5 5h14v14H5Z",
  right: "m9 5 7 7-7 7",
  lock: "M5 10h14v11H5Zm3 0V7a4 4 0 1 1 8 0v3m-4 4v3",
  send: "m3 11 18-8-8 18-2-8-8-2Zm8 2L21 3",
  close: "M5 5l14 14M5 19 19 5",
  refresh: "M20 10a8 8 0 1 0 0 5m0-10v5h-5",
  valve: "M3 7v12l18-12v12L3 7Zm9 6V3m-4 0h8",
  ftir: "M3 3v18h18M6 16h2l2-6 3 7 3-13 2 10h3",
  globe: "M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0M3 12h18M12 3c5 5 5 13 0 18c-5-5-5-13 0-18",
  plug: "m15 8 5-5m-1 9 4-4M9 6l10 10M10 7l-5 5a5 5 0 0 0 7 7l6-5M6 18l-4 4",
};
for (const i of all("[data-icon]")) {
  const k = i.dataset.icon;
  i.innerHTML = `<svg viewBox="0 0 24 24" fill="${["play", "stop"].includes(k) ? "currentColor" : "none"}" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[k]}"/></svg>`;
}
const palette = ["#2762e7", "#009786", "#e89220", "#9254cc", "#d4476c", "#749b2e", "#447698"];
const color = (i) => palette[i] || `hsl(${(i * 137.51) % 360}, 60%,42%)`;
const n = (id) => ($(id).value === "" ? NaN : Number($(id).value));
const fmt = (x, d = 2) => (Number.isFinite(x) ? x.toFixed(d) : "—");
const compact = (x) => String(parseFloat(x.toFixed(7)));
let api,
  S,
  historyRows = [],
  muted = new Set(),
  range = 60,
  here = "home",
  signature = "",
  logSig = "",
  pointer = null,
  noticeTimer,
  requestId = 0,
  rendered = 0,
  busy = false;
function toast(msg, bad = false) {
  $("toast").textContent = msg;
  $("toast").classList.toggle("err", bad);
  $("toast").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => ($("toast").hidden = true), bad ? 6500 : 3000);
}
function page(id) {
  here = id;
  for (const section of all("main>section")) section.hidden = section.id !== id;
  for (const btn of all("nav button")) btn.classList.toggle("selected", btn.dataset.page === id);
  window.scrollTo(0, 0);
  if (S) {
    render();
    if (id === "devices") refreshPorts();
  }
}
for (const btn of all("nav button")) btn.onclick = () => page(btn.dataset.page);
$("mode").onclick = () => page("devices");
$("back").onclick = () => page("home");
$("close").onclick = () => $("modal").close();
function modal(title, markup) {
  $("modal").classList.remove("largeDialog");
  $("modalTitle").textContent = title;
  $("modalBody").innerHTML = markup;
  if (!$("modal").open) $("modal").showModal();
}
function confirmAction(title, detail, go, label = "Confirm") {
  // The English text is authoritative. Keep it visible beside a machine translation.
  const original =
    translation.language && S.real
      ? `<div class="original keep" lang="en"><b>English original</b><br>${escapeHtml(title)}<br>${escapeHtml(detail).replaceAll("\n", "<br>")}</div>`
      : "";
  modal(
    title,
    `<p>${escapeHtml(detail).replaceAll("\n", "<br>")}</p>${original}<div class="footer"><button class="secondary" id="cancelBtn">Cancel</button><button class="primary" id="confirmBtn">${escapeHtml(label)}</button></div>`,
  );
  $("cancelBtn").onclick = () => $("modal").close();
  $("confirmBtn").onclick = () => {
    $("modal").close();
    go();
  };
  $("cancelBtn").focus();
}
function send(name, payload = {}, message = "", summary = "") {
  if (busy && !["stop", "lock"].includes(name)) return;
  const generation = S.generation;
  const go = async () => {
    const interrupt = ["stop", "lock"].includes(name);
    if (!interrupt) busy = true;
    render();
    try {
      const result = await api.action(name, { ...payload, generation });
      if (!result.ok) toast(result.message, true);
      else if (message) toast(message);
      await refresh();
      if (result.ok && (name === "arm" || (name === "connect" && !payload.real))) page("home");
    } catch (e) {
      toast("Action failed. Check the event log. " + e, true);
    } finally {
      if (!interrupt) busy = false;
      render();
    }
  };
  if (S.real && summary) confirmAction("Confirm hardware action", summary, go);
  else go();
}
async function refresh() {
  const req = ++requestId;
  const state = await api.state(historyRows.at(-1)?.[0] ?? null);
  if (req < rendered) return;
  rendered = req;
  if (!S || S.generation !== state.generation) {
    if (S) {
      const fresh = await api.state(null);
      if (req < rendered || fresh.generation !== state.generation) return;
      state.samples = fresh.samples;
    }
    signature = logSig = "";
    historyRows = [];
    muted.clear();
    pointer = null;
    $("linked").checked = $("ack").checked = false;
    $("cmd").value = "GET_VERSION_EXTENDED";
    setOpusTimeout(3600);
    delete $("cmd").dataset.estimate;
    for (const [id, value] of Object.entries({ low: 20, high: 42, total: 100, interval: 10, duration: 1 }))
      $(id).value = state.real ? "" : value;
    mixture.reset(state.real);
    $("durationUnit").value = "60";
    $("intervalUnit").value = "1";
    $("first").value = "low";
    $("target").innerHTML = $("balance").innerHTML = "";
    $("limits").innerHTML = state.ids
      .map(
        (k) =>
          `<label>Channel ${k} limit<div class="input"><input id="limit${k}" type="number" min="0.001" step="any"><span>SCCM</span></div></label>`,
      )
      .join("");
    $("modal").close();
  }
  S = state;
  historyRows.push(...state.samples);
  while (historyRows.length && historyRows[0][0] < S.time - 302) historyRows.shift();
  render();
}
function updateTable() {
  const entries = Object.values(S.data);
  const sig = S.ids.join("") + ":" + entries.map((d) => d.id + d.gas).join("-");
  if (sig !== signature) {
    signature = sig;
    $("legend").innerHTML = entries
      .map(
        (d, i) =>
          `<button data-id="${d.id}" class="${muted.has(d.id) ? "off" : ""}"><span class="mark" style="--color:${color(i)}"></span>${d.id} · ${escapeHtml(d.gas)} <b id="legend${d.id}"></b></button>`,
      )
      .join("");
    for (const b of all("#legend button"))
      b.onclick = () => {
        const k = b.dataset.id;
        if (muted.has(k)) muted.delete(k);
        else muted.add(k);
        b.classList.toggle("off", muted.has(k));
        draw();
      };
    $("rows").innerHTML =
      entries
        .map(
          (d, i) =>
            `<tr id="tr${d.id}"><td><span class="channel"><span class="mark" style="--color:${color(i)}"></span>${d.id}</span></td><td>${escapeHtml(d.gas)}</td><td></td><td></td><td></td><td></td><td><button class="link" data-id="${d.id}">Set</button></td></tr>`,
        )
        .join("") ||
      '<tr><td colspan="7" class="muted">No readings. Select flow controllers under Devices.</td></tr>';
    for (const btn of all("#rows button")) btn.onclick = () => manual(btn.dataset.id);
    for (const [i, id] of ["target", "balance"].entries()) {
      const old = $(id).value;
      $(id).innerHTML = entries
        .map((d) => `<option value="${d.id}">${d.id} ${escapeHtml(d.gas)}</option>`)
        .join("");
      $(id).value = S.data[old] ? old : entries[i]?.id || "";
    }
  }
  for (const d of entries) {
    const cells = $("tr" + d.id).cells;
    [d.mass_flow, d.setpoint, d.pressure, d.temperature].forEach(
      (v, i) => (cells[i + 2].textContent = fmt(v, i === 1 && Math.round(v * 100) / 100 !== v ? 4 : 2)),
    );
    $("legend" + d.id).textContent = fmt(d.mass_flow);
    cells[6].firstElementChild.textContent = S.active || !S.armed ? "Details" : "Set";
  }
}
function manual(k) {
  const d = S.data[k],
    disabled = !S.armed || S.active || busy ? "disabled" : "";
  if (!d) return;
  const options = S.gases
    .map((g) => `<option ${g === d.gas ? "selected" : ""}>${escapeHtml(g)}</option>`)
    .join("");
  const readouts = [
    ["Mass flow", fmt(d.mass_flow, 3) + " SCCM"],
    ["Volumetric flow", fmt(d.volumetric_flow, 3) + " CCM"],
    ["Absolute pressure", fmt(d.pressure, 3) + " PSIA"],
    ["Temperature", fmt(d.temperature) + " °C"],
    ["Totalized flow", d.totalizer == null ? "—" : fmt(d.totalizer, 3) + " SCC"],
    ["Current setpoint", d.setpoint + " SCCM"],
  ];
  modal(
    "Channel " + k + " · " + d.gas,
    `<div class="measurements">${readouts.map(([a, b]) => `<div>${a}<strong>${b}</strong></div>`).join("")}</div>
 ${d.raw ? `<pre>${escapeHtml(d.raw)}</pre>` : ""}
 <div class="blockLabel">Manual setpoint ${S.limits[k] ? "(0 – " + S.limits[k] + " SCCM)" : ""}</div>
 <div class="command"><div class="input"><input id="newFlow" type="number" value="${d.setpoint}" min="0" step="any" ${disabled}><span>SCCM</span></div><button class="primary" id="setFlow" ${disabled}>Apply setpoint</button></div>
 <div class="command"><select id="newGas" ${disabled}>${options}</select><button class="secondary" id="setGas" ${disabled}>Set calibration</button></div>
 <p>${disabled ? "Readings are available in view-only mode." : "Before changing the gas calibration, set the flow to zero and wait for the measured flow to reach zero. Calibration does not change the gas supply."}</p>`,
  );
  $("setFlow").onclick = () => {
    const v = n("newFlow");
    if (!Number.isFinite(v) || v < 0 || v > S.limits[k]) {
      $("newFlow").setCustomValidity(translation.translate("Enter a flow within the allowed range."));
      $("newFlow").reportValidity();
      return;
    }
    $("modal").close();
    send(
      "set",
      { id: k, value: v },
      "Setpoint updated.",
      `Change channel ${k} (${d.gas}) from ${d.setpoint} to ${v} SCCM?`,
    );
  };
  $("newFlow").oninput = () => $("newFlow").setCustomValidity("");
  $("setGas").onclick = () => {
    const gas = $("newGas").value;
    $("modal").close();
    send(
      "gas",
      { id: k, gas },
      "Gas calibration updated.",
      `Change the gas calibration on channel ${k} from ${d.gas} to ${gas}? Verify the gas supply first.`,
    );
  };
}
for (const b of all(".stopRun"))
  b.onclick = () => send("stop", {}, "Modulation stopped. Setpoints are unchanged.");
$("send").onclick = () => {
  const command = $("cmd").value.trim();
  send("opus", { command, timeout: opusTimeout() }, "Command submitted.", "Send this command to local OPUS?\n" + command);
};
$("responseBtn").onclick = () => modal("FTIR response", `<pre>${escapeHtml($("reply").textContent)}</pre>`);
for (const k of ["A", "B"])
  $("to" + k).onclick = () =>
    send(
      "valve",
      { position: k },
      "Valve moved to position " + k + ".",
      `Verify the valve plumbing before proceeding. Move the valve to ${k} (${k === "A" ? "pretreatment" : "reaction"})?`,
    );

for (const b of all("#ranges button"))
  b.onclick = () => {
    range = Number(b.dataset.window);
    for (const t of all("#ranges button")) t.classList.toggle("on", b === t);
    draw();
  };
const canvas = $("chart"),
  ctx = canvas.getContext("2d");
function draw() {
  if (!S || here !== "home") return;
  const W = canvas.clientWidth,
    H = canvas.clientHeight,
    dp = window.devicePixelRatio;
  if (W < 1 || H < 1) return;
  canvas.width = Math.round(W * dp);
  canvas.height = Math.round(H * dp);
  ctx.scale(dp, dp);
  ctx.font = "12px Segoe UI, sans-serif";
  const rows = historyRows.filter((r) => r[0] >= S.time - range - 0.5);
  const active = S.ids.map((id, i) => (muted.has(id) ? -1 : i)).filter((i) => i >= 0);
  let hi = 0,
    lo = 0;
  for (const r of rows)
    for (const i of active) {
      hi = Math.max(hi, r[i + 1]);
      lo = Math.min(lo, r[i + 1]);
    }
  const pow = 10 ** Math.floor(Math.log10((hi - lo || 100) / 4));
  const step =
    ([1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5, 10].find((v) => v * pow >= (hi - lo || 100) / 4) || 10) * pow;
  const bottom = Math.floor(lo / step) * step,
    top = Math.max(bottom + 4 * step, Math.ceil(hi / step) * step);
  const L = Math.max(38, ctx.measureText(compact(top)).width + 16),
    R = W - 13,
    B = H - 26,
    T = 10;
  const X = (t) => R + ((t - S.time) * (R - L)) / range,
    Y = (v) => B - ((v - bottom) / (top - bottom)) * (B - T);
  ctx.lineWidth = 1;
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  ctx.fillStyle = "#78879b";
  ctx.strokeStyle = "#dfe6f0";
  for (let j = 0; j <= Math.round((top - bottom) / step); j++) {
    const v = bottom + j * step,
      y = Math.round(Y(v)) + 0.5;
    ctx.fillText(compact(v), L - 10, y);
    ctx.beginPath();
    ctx.setLineDash(j ? [3, 4] : []);
    ctx.moveTo(L, y);
    ctx.lineTo(R, y);
    ctx.stroke();
  }
  ctx.textAlign = "center";
  ctx.setLineDash([]);
  for (let j = 0; j <= 6; j++) {
    const sec = range - (j * range) / 6,
      x = X(S.time - sec);
    const mark = sec ? "−" + compact(sec) + "s" : translation.translate("Now");
    ctx.fillText(mark, Math.min(x, W - ctx.measureText(mark).width / 2 - 1), H - 8);
  }
  ctx.save();
  ctx.beginPath();
  ctx.rect(L - 1, 0, R - L + 8, B + 3);
  ctx.clip();
  for (const i of active) {
    if (!rows.length) break;
    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.strokeStyle = ctx.fillStyle = color(i);
    ctx.beginPath();
    let last;
    for (const r of rows) {
      const x = X(r[0]),
        y = Y(r[i + 1]);
      if (!last || r[0] - last[0] > Math.max(2, 3 * S.period)) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
      last = r;
    }
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(X(last[0]), Y(last[i + 1]), 3.5, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
  const tip = $("tip");
  tip.hidden = true;
  if (pointer && rows.length && pointer.x >= L && pointer.x <= R && pointer.y <= B) {
    let close = rows.reduce((a, b) =>
      Math.abs(X(b[0]) - pointer.x) < Math.abs(X(a[0]) - pointer.x) ? b : a,
    );
    const x = X(close[0]);
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = "#667995";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, T);
    ctx.lineTo(x, B);
    ctx.stroke();
    tip.innerHTML = `${fmt(S.time - close[0], 1)} s ago${close[0] < 0 ? " · Sample" : ""}${active.map((i) => `<div><span class="mark" style="--color:${color(i)}"></span>${S.ids[i]} ${fmt(close[i + 1], 3)} SCCM</div>`).join("")}`;
    tip.hidden = false;
    tip.style.top = "4%";
    tip.style.left = (x > W / 2 ? x - tip.offsetWidth - 12 : x + 12) + "px";
  }
}
canvas.onmousemove = (e) => {
  pointer = { x: e.offsetX, y: e.offsetY };
  draw();
};
canvas.onmouseleave = () => {
  pointer = null;
  draw();
};
new ResizeObserver(draw).observe($("graph"));

$("ids").innerHTML = Array.from(
  "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
  (id) => `<button class="${"ACE".includes(id) ? "on" : ""}">${id}</button>`,
).join("");
for (const b of all("#ids button")) b.onclick = () => b.classList.toggle("on");
async function refreshPorts() {
  const available = await api.ports();
  for (const id of ["port", "valveport"]) {
    const old = $(id).value;
    $(id).innerHTML =
      '<option value="">None</option>' + available.map((v) => `<option>${escapeHtml(v)}</option>`).join("");
    if (available.includes(old)) $(id).value = old;
  }
  $("portHint").textContent = available.length
    ? `Found ${available.length} serial ${available.length === 1 ? "port" : "ports"}. Select the ports you need. Leave unused ports set to None.`
    : "No serial ports found. Connect a device and refresh, or enable OPUS on its own.";
}
$("refresh").onclick = refreshPorts;
$("connect").onclick = () => {
  const p = {
    real: true,
    port: $("port").value,
    baud: n("baud"),
    valveport: $("valveport").value,
    ids: all("#ids .on").map((b) => b.textContent),
    period: n("period"),
    opus: $("opus").checked,
  };
  send(
    "connect",
    p,
    "Connected in read-only mode.",
    "End the current session and connect to the selected devices? They will keep their current settings.",
  );
};
$("demo").onclick = () =>
  send(
    "connect",
    { real: false },
    "Returned to simulation.",
    "Disconnect hardware and return to simulation? Devices will keep their current settings. Any OPUS acquisition in progress can continue.",
  );
$("ack").onchange = () => render();
$("arm").onclick = () => {
  const limits = Object.fromEntries(S.ids.map((k) => [k, n("limit" + k)]));
  if (!Object.values(limits).every((v) => Number.isFinite(v) && v > 0))
    return toast("Enter a positive flow limit for each channel.", true);
  $("ack").checked = false;
  send("arm", { limits }, "Writes enabled for this session.");
};
$("lock").onclick = () => send("lock", {}, "Writes disabled. Instrument settings are unchanged.");
$("errorsOnly").onchange = () => {
  logSig = "";
  render();
};
$("folder").onclick = async () => {
  const result = await api.folder();
  if (result) toast(result, true);
};
$("export").onclick = async () => {
  const result = await api.export_csv();
  if (result.message) toast(result.message, !result.ok);
};
function render() {
  if (!S) return;
  const writeable = S.armed && S.connected;
  $("mode").innerHTML =
    "<i></i>" +
    (!S.real
      ? "Simulation"
      : !S.connected
        ? "Hardware · Disconnected"
        : S.armed
          ? "Hardware · Writes enabled"
          : "Hardware · Read-only");
  $("mode").className = !S.real ? "" : writeable ? "writing" : "real";
  $("export").disabled = !S.file;
  $("errCount").textContent = S.errors;
  $("errCount").hidden = !S.errors;
  $("fault").textContent =
    S.fault || (!S.file ? "Unable to save records. Check disk space and permissions, then reconnect." : "");
  $("fault").hidden = !$("fault").textContent;
  $("runBar").hidden = !S.active || here === "home";
  if (S.active)
    $("runInfo").textContent =
      `Running · ${countdown(S.plan.duration - S.elapsed)} left · ${nextChange(S.plan)}`;
  if (here === "home") {
    updateTable();
    draw();
    $("busLabel").textContent = S.real ? S.port || "Not connected" : "Alicat · Simulation";
    $("poll").textContent = S.connected
      ? `${Object.keys(S.data).length} ${Object.keys(S.data).length === 1 ? "channel" : "channels"} · ${Math.round(S.period * 1000)} ms`
      : "Disconnected";
    $("phase").textContent = {
      ready: "Ready",
      running: "Running",
      done: "Complete",
      stopped: "Stopped",
      fault: "Error",
    }[S.status];
    if (S.real && !S.armed) $("phase").textContent = S.connected ? "Read-only" : "Disconnected";
    $("phase").className = "status " + S.status;
    $("params").disabled = S.active || busy;
    $("linked").disabled = busy || S.active || !S.position || !S.opus;
    $("valvePort").textContent = S.real ? S.valveport || "Not connected" : "Simulation";
    const pos = S.position;
    $("position").textContent = pos
      ? "Position " + pos + " · " + (pos === "A" ? "Pretreatment" : "Reaction")
      : "Not connected";
    $("activePath").setAttribute(
      "d",
      !pos ? "" : pos === "A" ? "M7 40H75L107 13H150" : "M7 40H75L107 67H150",
    );
    $("valveDot").setAttribute("fill", pos ? "#008b81" : "#ccd7e7");
    for (const k of ["A", "B"]) {
      $("to" + k).disabled = !pos || pos === k || !writeable || busy || S.active;
      $("to" + k).classList.toggle("current", pos === k);
    }
    $("reply").textContent = !S.opus
      ? "OPUS is disabled."
      : S.opus_busy
        ? "Waiting for OPUS…"
        : S.response || "No command sent yet.";
    $("send").disabled = !S.opus || busy || !writeable || S.opus_busy || S.active;
    $("editOpus").disabled = $("cmd").disabled = S.active || busy || S.opus_busy;
    preview();
  } else if (here === "devices") {
    $("demo").disabled = !S.real || S.opus_busy || S.active || busy;
    $("connect").disabled = S.opus_busy || busy || S.active;
    $("connect").textContent = busy ? "Waiting for devices…" : "Connect in read-only mode";
    $("stateText").textContent = !S.real
      ? "Simulation is active. No commands will reach physical instruments."
      : !S.connected
        ? "No devices connected. Check ports and serial settings."
        : S.armed
          ? "Hardware writes are enabled. Disable writes before changing devices or flow limits."
          : "Hardware is in read-only mode. Check the dashboard readings against the instrument panels.";
    $("authorization").hidden = !S.real || S.armed || !S.connected;
    $("arm").disabled = !$("ack").checked || busy || !S.file;
    $("lock").hidden = !S.real || !S.armed;
  } else if (here === "logs") {
    $("file").textContent = S.file;
    const sig = S.generation + "-" + S.events[0]?.time + S.events.length;
    if (logSig !== sig) {
      logSig = sig;
      $("events").innerHTML =
        S.events
          .filter((e) => !$("errorsOnly").checked || e.level === "error")
          .map(
            (e) =>
              `<tr class="${e.level === "error" ? "error" : ""}">${[e.time, e.source, e.code || "—", e.text].map((x) => `<td>${escapeHtml(x)}</td>`).join("")}</tr>`,
          )
          .join("") || '<tr><td colspan="4" class="muted">No matching events.</td></tr>';
    }
  }
}
async function poll() {
  try {
    await refresh();
  } catch (e) {
    $("fault").hidden = false;
    $("fault").textContent = "The display could not refresh. Check the instruments. " + e;
  } finally {
    setTimeout(poll, 250);
  }
}
window.addEventListener(
  "pywebviewready",
  () => {
    api = window.pywebview.api;
    poll();
    translation.restoreSaved().catch(() => {});
  },
  { once: true },
);
