// Form values are quantities in the selected units. Plan values on the bridge are seconds.
const ms = (seconds) => Math.round(seconds * 1000);
function timeText(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  const t = Math.max(0, ms(seconds)),
    hh = Math.floor(t / 3600000);
  const pair = (x) => String(x).padStart(2, "0");
  const fraction = String(t % 1000)
    .padStart(3, "0")
    .replace(/0+$/, "");
  return (
    (hh ? pair(hh) + ":" : "") +
    pair(Math.floor(t / 60000) % 60) +
    ":" +
    pair(Math.floor(t / 1000) % 60) +
    (fraction ? "." + fraction : "")
  );
}
function countdown(sec) {
  const t = Math.max(0, ms(sec));
  return timeText(t >= 10000 ? Math.ceil(t / 1000) : Math.ceil(t / 100) / 10);
}
function human(sec) {
  const t = ms(sec);
  const parts = [];
  if (t >= 3600000) parts.push(Math.floor(t / 3600000) + " h");
  if (t % 3600000 >= 60000) parts.push((Math.floor(t / 60000) % 60) + " min");
  if (t % 60000 || !t) parts.push((t % 60000) / 1000 + " s");
  return parts.join(" ");
}
function readTime(id) {
  const raw = n(id) * n(id + "Unit") * 1000;
  return Math.abs(raw - Math.round(raw)) < 0.00001 ? Math.round(raw) / 1000 : NaN;
}
function plan() {
  const mix = mixture.fields();
  return {
    ...mix,
    target: $("target").value,
    balance: $("balance").value,
    low: n(mix.constant ? "high" : "low"),
    high: n("high"),
    total: n("total"),
    interval: readTime(mix.constant ? "duration" : "interval"),
    duration: readTime("duration"),
    interval_unit: n(mix.constant ? "durationUnit" : "intervalUnit"),
    duration_unit: n("durationUnit"),
    start_high: mix.constant || $("first").value === "high",
    linked: $("linked").checked,
    command: $("cmd").value.trim(),
  };
}
function inspectPlan(raw) {
  const { p, issue } = mixture.convert(raw);
  return { p, issue: issue || planIssue(p) };
}
function planIssue(p) {
  const { target: a, balance: b, low: l, high: h, total: t, interval: s, duration: d } = p;
  if (!a || !b || a === b) return "Choose two different flow controllers.";
  if (![l, h, t].every(Number.isFinite)) return "Enter the low, high, and total flow rates.";
  if (l < 0 || (p.constant ? l !== h : l >= h) || h > t || t > 1e8) return "Use 0 ≤ low < high ≤ total flow.";
  const minimum = S.real ? 1 : 0.25;
  if (p.constant && (!Number.isFinite(d) || d < minimum || d > 86400))
    return `Enter a duration from ${minimum} s to 24 h, in whole milliseconds.`;
  if (![s, d].every(Number.isFinite))
    return "Enter a switch interval and total duration to the nearest millisecond.";
  if (s < minimum || d < minimum || s > 86400)
    return `Use at least ${minimum} s for both times. The maximum interval is 24 h.`;
  if (countOf(p) > 100000) return "Over 100,000 segments. Shorten the run or increase the interval.";
  if (h > S.limits[a]) return `${a} needs ${h} SCCM, above its ${S.limits[a]} SCCM limit.`;
  const maxBalance = mixture.balance(p, l);
  if (maxBalance > S.limits[b]) return `${b} needs ${maxBalance} SCCM, above its ${S.limits[b]} SCCM limit.`;
  return "";
}
const countOf = (p) => Math.ceil(ms(p.duration) / ms(p.interval));
const levelAt = (p, i) => (p.constant ? "Fixed" : p.start_high !== Boolean(i % 2) ? "High" : "Low");
function stage(p, i) {
  const a = p.start_high !== Boolean(i % 2) ? p.high : p.low;
  const from = i * ms(p.interval),
    until = Math.min(from + ms(p.interval), ms(p.duration));
  return {
    a,
    b: mixture.balance(p, a),
    from: from / 1000,
    until: until / 1000,
    length: (until - from) / 1000,
  };
}
function nextChange(p) {
  if (p.constant) return "Hold setpoints after the run";
  const current = stage(p, S.step);
  const left = Math.max(0, ms(current.until - S.elapsed));
  const wait = left >= 60000 ? countdown(left / 1000) : human(Math.ceil(left / 100) / 10);
  return S.step + 1 === countOf(p)
    ? "Final segment · Hold setpoints"
    : `Switch to ${levelAt(p, S.step + 1).toLowerCase()} in ${wait}`;
}
function renderProgress(p) {
  const left = Math.max(0, p.duration - S.elapsed),
    current = stage(p, S.step);
  const stopTime = new Date(Date.now() + ms(left));
  const nextDay = stopTime.toDateString() !== new Date().toDateString();
  const endClock = stopTime.toLocaleTimeString("en-US", { hour12: true });
  $("endTime").textContent =
    "Est. end " + (nextDay ? stopTime.toLocaleDateString("en-US") + " " : "") + endClock;
  $("remaining").textContent = countdown(left);
  $("percent").textContent = Math.floor((100 * S.elapsed) / p.duration) + "%";
  $("completion").value = S.elapsed / p.duration;
  $("elapsed").textContent =
    "Elapsed " + timeText(S.elapsed < 10 ? Math.floor(S.elapsed * 10) / 10 : Math.floor(S.elapsed));
  $("overall").textContent = "Total " + timeText(p.duration);
  $("currentLevel").textContent =
    levelAt(p, S.step) + (p.mode === "percent" ? " target" + mixture.targetText(p, S.step) : " flow");
  $("currentNumber").textContent = `Segment ${S.segment} of ${S.segments}`;
  $("upcoming").textContent = nextChange(p);
  $("liveTargets").textContent = `${p.target} ${current.a} SCCM · ${p.balance} ${current.b} SCCM`;
}
function renderWave(p) {
  const size = countOf(p),
    count = Math.min(size, 16);
  const first = S.active ? Math.min(Math.max(S.step - 5, 0), size - count) : 0;
  const start = first * ms(p.interval);
  const end = Math.min((first + count) * ms(p.interval), ms(p.duration));
  const x = (t) => 2 + (356 * (t - start)) / (end - start);
  const y = (value) => 43 - (38 * value) / p.total;
  function trace(k, field) {
    let path = `M2 ${y(stage(p, first)[field])}`;
    for (let i = first; i < first + count; i++) {
      const row = stage(p, i);
      path += `V${y(row[field])}H${x(ms(row.until))}`;
    }
    return `<path d="${path}" fill="none" stroke="${color(S.ids.indexOf(k))}" stroke-width="2.2" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"/>`;
  }
  let highlight = "";
  if (S.active) {
    const row = stage(p, S.step),
      left = x(ms(row.from)),
      width = x(ms(row.until)) - left;
    highlight = `<rect x="${left}" y="0" width="${width}" height="48" fill="#dae8ff" rx="3"/>`;
  }
  $("wave").innerHTML = highlight + trace(p.target, "a") + trace(p.balance, "b");
  $("wave").setAttribute("aria-label", `Setpoints for segments ${first + 1} to ${first + count}`);
  return size > count ? `Segments ${first + 1}–${first + count}` : "";
}
const switches = (n) => n + (n === 1 ? " switch" : " switches");
const segments = (n) => n + (n === 1 ? " segment" : " segments");
function preview() {
  if (!S) return;
  const { p, issue } = S.active ? { p: S.plan, issue: "" } : inspectPlan(plan());
  mixture.render(p);
  const linkIssue = !S.active && p.linked && (!p.command || !S.opus || !S.position || S.opus_busy);
  $("params").hidden = S.active;
  $("progress").hidden = !S.active;
  $("recipes").hidden = S.active;
  $("recipes").disabled = busy;
  $("preview").classList.toggle("bad", !!issue || linkIssue);
  $("wave").toggleAttribute("hidden", !!issue);
  $("schedule").hidden = !!issue;
  $("schedule").disabled = busy;
  if (S.active) renderProgress(p);
  if (issue) {
    $("planTitle").textContent = "Check settings";
    $("previewNote").textContent = issue;
  } else {
    const size = countOf(p),
      tail = stage(p, size - 1),
      windowText = renderWave(p);
    const cycles = Math.floor(ms(p.duration) / (ms(p.interval) * 2));
    const complete = ms(p.duration) % (2 * ms(p.interval)) === 0;
    $("planTitle").textContent = p.constant
      ? "Fixed target" + mixture.targetText(p, 0)
      : size === 1
        ? levelAt(p, 0) + " throughout"
        : `${complete ? cycles + (cycles === 1 ? " cycle" : " cycles") : segments(size)} · ${switches(size - 1)}`;
    const final = p.constant
      ? "Hold setpoints at end"
      : `${size === 1 ? "Run" : "Last"} ${human(tail.length)} · Hold ${levelAt(p, size - 1).toLowerCase()}`;
    const head = stage(p, 0),
      next = stage(p, 1);
    const balance = `${p.balance} ${head.b}${size === 1 ? "" : " ⇄ " + next.b} SCCM`;
    const initial = p.constant ? human(p.duration) : `Start${mixture.targetText(p, 0)}`;
    $("previewNote").innerHTML = linkIssue
      ? "Check the valve, FTIR command, and OPUS status."
      : `<span>${escapeHtml(windowText || (p.mode === "percent" && !S.active ? initial : balance))}</span><span>${escapeHtml(final)}</span>`;
  }
  $("start").disabled = !!issue || linkIssue || !S.armed || busy || !S.connected;
  $("start").hidden = S.active;
  $("stop").hidden = !S.active;
  $("linked").parentElement.hidden = S.active;
  if ($("dialogStop")) $("dialogStop").hidden = !S.active;
}
for (const field of all("#params input,#params select,#linked,#cmd")) field.oninput = preview;
$("start").onclick = () => {
  const raw = plan(),
    { p, issue } = inspectPlan(raw);
  if (issue) return toast(issue, true);
  const size = countOf(p),
    first = stage(p, 0),
    last = stage(p, size - 1);
  const summary = p.constant
    ? [
        `Run for ${human(p.duration)} with ${p.target} at ${first.a} SCCM and ${p.balance} at ${first.b} SCCM.`,
        "The setpoints remain in effect after the run. Gas flow does not shut off automatically.",
      ]
    : [
        `Run for ${human(p.duration)}${size === 1 ? " without switching" : ", switching every " + human(p.interval) + " (" + switches(size - 1) + ")"}.`,
        `Start ${levelAt(p, 0).toLowerCase()} with ${p.target} at ${first.a} SCCM and ${p.balance} at ${first.b} SCCM.`,
        `The final segment lasts ${human(last.length)}. FlowLab keeps the final setpoints of ${last.a} SCCM on ${p.target} and ${last.b} SCCM on ${p.balance}. Gas flow does not shut off automatically.`,
      ];
  if (size > 1)
    summary.splice(
      2,
      0,
      `At the first switch, ${p.target} goes to ${stage(p, 1).a} SCCM and ${p.balance} to ${stage(p, 1).b} SCCM.`,
    );
  if (p.linked)
    summary.push(
      `The valve moves to B (Reaction) first. After setting the initial flows, FlowLab sends this command to OPUS.\n${p.command}`,
    );
  if (p.mode === "percent") summary.unshift(mixture.summary(p));
  const payload = raw.linked ? { ...raw, timeout: opusTimeout() } : raw;
  send("start", payload, "Modulation started.", summary.join("\n"));
};

function timeline(p, offset) {
  const size = countOf(p),
    pageSize = 8,
    pages = Math.ceil(size / pageSize);
  const current = Math.min(pages - 1, Math.max(0, offset)),
    start = current * pageSize;
  const rows = [];
  for (let i = start; i < Math.min(start + pageSize, size); i++) {
    const r = stage(p, i);
    rows.push(
      `<tr><td>${i + 1}</td><td>${timeText(r.from)} – ${timeText(r.until)}</td><td>${timeText(r.length)}</td><td>${levelAt(p, i)}${mixture.targetText(p, i)}</td><td>${r.a}</td><td>${r.b}</td></tr>`,
    );
  }
  const last = stage(p, size - 1);
  modal(
    "Modulation schedule",
    `<div class="between"><b>Total duration ${human(p.duration)}</b><span>${p.constant ? "Fixed concentration" : `${segments(size)} · ${switches(size - 1)}`}</span></div>
    <div class="scheduleScroll"><table id="stages"><thead><tr><th>Segment</th><th>Start – End</th><th>Duration</th><th>Level</th><th>${p.target} / SCCM</th><th>${p.balance} / SCCM</th></tr></thead><tbody>${rows.join("")}</tbody></table></div>
    <div id="pager" ${pages === 1 ? "hidden" : ""}><button class="link" id="firstPage">First</button><button class="link" id="prevPage">Previous</button> <span>${current + 1} / ${pages}</span> <button class="link" id="nextPage">Next</button><button class="link" id="lastPage">Last</button></div>
    <div class="hint">Times are relative to the start of modulation. At the end, FlowLab keeps the setpoints at ${last.a} SCCM on ${p.target} and ${last.b} SCCM on ${p.balance}.</div>
    <div class="footer"><button class="stop" id="dialogStop" ${S.active ? "" : "hidden"}>Stop modulation</button><button class="secondary" id="goBack">Back to dashboard</button></div>`,
  );
  $("modal").classList.add("largeDialog");
  for (const [id, index] of Object.entries({
    firstPage: 0,
    prevPage: current - 1,
    nextPage: current + 1,
    lastPage: pages - 1,
  })) {
    $(id).disabled = index === current || index < 0 || index >= pages;
    $(id).onclick = () => timeline(p, index);
  }
  $("dialogStop").onclick = () => {
    $("modal").close();
    $("stop").click();
  };
  $("goBack").onclick = () => $("modal").close();
}
$("schedule").onclick = () =>
  timeline(S.active ? S.plan : inspectPlan(plan()).p, S.active ? Math.floor(S.step / 8) : 0);

function loadRecipe(entry) {
  const p = entry.plan;
  if (!S.data[p.target] || !S.data[p.balance]) {
    $("recipeMessage").textContent =
      "Connect both " + p.target + " and " + p.balance + " to load this preset.";
    return;
  }
  mixture.load(p);
  for (const key of ["target", "balance", "low", "high", "total"]) {
    if (p.constant && key === "low") continue;
    $(key).value = p[key];
  }
  for (const key of ["interval", "duration"]) {
    if (p.constant && key === "interval") continue;
    const unit = p[key + "_unit"];
    $(key + "Unit").value = String(unit);
    $(key).value = Number((p[key] / unit).toPrecision(15));
  }
  if (!p.constant) $("first").value = p.start_high ? "high" : "low";
  $("linked").checked = false;
  $("modal").close();
  preview();
  toast("Loaded “" + entry.name + "”. Review the settings before starting.");
}
async function recipeDialog(action = "list", details = {}) {
  const generation = S.generation;
  let reply;
  try {
    reply = await api.recipes(action, { ...details, generation });
  } catch (e) {
    reply = { ok: false, message: "Could not read presets. " + e };
  }
  if (S.generation !== generation || S.active) return;
  if (!reply.ok) {
    if ($("modal").open && $("recipeMessage")) $("recipeMessage").textContent = reply.message;
    else toast(reply.message, true);
    return;
  }
  const entries = reply.items,
    p = plan(),
    issue = inspectPlan(p).issue;
  const recipeTargets = (s) =>
    s.constant
      ? `Fixed ${s.high}%`
      : `${s.start_high ? s.high : s.low}${s.mode === "percent" ? "%" : ""} ⇄ ${s.start_high ? s.low : s.high}${s.mode === "percent" ? "%" : " SCCM"}`;
  const cards = entries
    .map(
      ({ name, plan: s }, i) => `<div class="recipe">
    <div><b>${escapeHtml(name)}</b><small>${s.target} / ${s.balance} · ${recipeTargets(s)} · Total ${s.total}${s.mode === "percent" ? ` SCCM</small><small>Stock ${s.stock}% · Balance ${s.background}%` : ""}</small>
    <small>Duration ${human(s.duration)}${s.constant ? "" : ` · Interval ${human(s.interval)}`}</small></div>
    <button class="soft" data-load="${i}">Load</button><button class="link removeRecipe" data-remove="${i}">Delete</button></div>`,
    )
    .join("");
  modal(
    "Presets · " + (S.real ? "Hardware" : "Simulation"),
    `<div class="muted">Presets save only modulation settings. Loading a preset disables linked valve and FTIR startup. Check gases and flows before starting.</div>
    <div class="command"><input id="recipeName" maxlength="30" aria-label="Preset name" placeholder="Enter a preset name" /><button id="saveRecipe" class="primary" ${issue ? "disabled" : ""}>Save preset</button></div>
    <div id="recipeMessage" role="status">${issue ? "Enter valid modulation settings to save a preset." : action === "save" ? "Preset saved. Select Load to reuse it." : action === "delete" ? "Preset deleted." : ""}</div>
    <div class="recipeList">${cards || '<div class="hint">No presets saved for this mode yet.</div>'}</div>`,
  );
  $("recipeName").onkeydown = (e) => {
    if (e.key === "Enter") $("saveRecipe").click();
  };
  $("saveRecipe").onclick = () => {
    const name = $("recipeName").value.trim();
    if (!name) {
      $("recipeMessage").textContent = "Enter a preset name.";
      $("recipeName").focus();
      return;
    }
    const overwrite = entries.some((item) => item.name === name);
    const { command, linked, ...params } = p;
    const save = () => recipeDialog("save", { name, plan: params, overwrite });
    if (overwrite)
      confirmAction(
        "Replace preset",
        `Replace “${name}” with the current modulation settings?`,
        save,
        "Replace",
      );
    else save();
  };
  for (const btn of all("[data-load]")) btn.onclick = () => loadRecipe(entries[Number(btn.dataset.load)]);
  for (const btn of all("[data-remove]"))
    btn.onclick = () => {
      const name = entries[Number(btn.dataset.remove)].name;
      confirmAction(
        "Delete preset",
        `Delete “${name}”? Your current settings will stay in place.`,
        () => recipeDialog("delete", { name }),
        "Delete",
      );
    };
}
$("recipes").onclick = () => recipeDialog();
