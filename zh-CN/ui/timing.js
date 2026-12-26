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
  if (t >= 3600000) parts.push(Math.floor(t / 3600000) + " 小时");
  if (t % 3600000 >= 60000) parts.push((Math.floor(t / 60000) % 60) + (t % 60000 ? " 分" : " 分钟"));
  if (t % 60000 || !t) parts.push((t % 60000) / 1000 + " 秒");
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
  if (!a || !b || a === b) return "请选择两台不同的流量控制器。";
  if (![l, h, t].every(Number.isFinite)) return "请填写低值、高值和两路总流量。";
  if (l < 0 || (p.constant ? l !== h : l >= h) || h > t || t > 1e8)
    return "低值不能为负，高值要大于低值且不超过总流量。";
  const minimum = S.real ? 1 : 0.25;
  if (p.constant && (!Number.isFinite(d) || d < minimum || d > 86400))
    return `请填写 ${minimum} 秒至 24 小时的总时长，精确到整毫秒。`;
  if (![s, d].every(Number.isFinite)) return "请填入切换间隔和总时长，时间需为整毫秒。";
  if (s < minimum || d < minimum || s > 86400) return `间隔和总时长至少为 ${minimum} 秒，间隔最多 24 小时。`;
  if (countOf(p) > 100000) return "段数超过 100000，请缩短总时长或加大间隔。";
  if (h > S.limits[a]) return `${a} 路需要 ${h} SCCM，超过 ${S.limits[a]} SCCM 的上限。`;
  const maxBalance = mixture.balance(p, l);
  if (maxBalance > S.limits[b]) return `${b} 路需要 ${maxBalance} SCCM，超过 ${S.limits[b]} SCCM 的上限。`;
  return "";
}
const countOf = (p) => Math.ceil(ms(p.duration) / ms(p.interval));
const levelAt = (p, i) => (p.constant ? "恒定" : p.start_high !== Boolean(i % 2) ? "高值" : "低值");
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
  if (p.constant) return "结束后保持当前设定";
  const current = stage(p, S.step);
  const left = Math.max(0, ms(current.until - S.elapsed));
  const wait = left >= 60000 ? countdown(left / 1000) : human(Math.ceil(left / 100) / 10);
  return S.step + 1 === countOf(p)
    ? "最后一段，到时保持当前设定"
    : `${wait}后切换至${levelAt(p, S.step + 1)}`;
}
function renderProgress(p) {
  const left = Math.max(0, p.duration - S.elapsed),
    current = stage(p, S.step);
  const stopTime = new Date(Date.now() + ms(left));
  const nextDay = stopTime.toDateString() !== new Date().toDateString();
  const endClock = stopTime.toLocaleTimeString("zh-CN", { hour12: false });
  $("endTime").textContent =
    "预计 " + (nextDay ? stopTime.toLocaleDateString("zh-CN") + " " : "") + endClock + " 结束";
  $("remaining").textContent = countdown(left);
  $("percent").textContent = Math.floor((100 * S.elapsed) / p.duration) + "%";
  $("completion").value = S.elapsed / p.duration;
  $("elapsed").textContent =
    "已运行 " + timeText(S.elapsed < 10 ? Math.floor(S.elapsed * 10) / 10 : Math.floor(S.elapsed));
  $("overall").textContent = "总时长 " + timeText(p.duration);
  $("currentLevel").textContent = "当前" + levelAt(p, S.step) + mixture.targetText(p, S.step);
  $("currentNumber").textContent = `第 ${S.segment} / ${S.segments} 段`;
  $("upcoming").textContent = nextChange(p);
  $("liveTargets").textContent = `${p.target}　${current.a}　　${p.balance}　${current.b}　SCCM`;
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
  $("wave").setAttribute("aria-label", `第 ${first + 1} 至 ${first + count} 段设定波形`);
  return size > count ? `图示 ${first + 1}–${first + count} 段` : "";
}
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
    $("planTitle").textContent = "检查参数";
    $("previewNote").textContent = issue;
  } else {
    const size = countOf(p),
      tail = stage(p, size - 1),
      windowText = renderWave(p);
    const cycles = Math.floor(ms(p.duration) / (ms(p.interval) * 2));
    const complete = ms(p.duration) % (2 * ms(p.interval)) === 0;
    $("planTitle").textContent = p.constant
      ? "恒定目标" + mixture.targetText(p, 0)
      : size === 1
        ? "全程" + levelAt(p, 0) + " · 不切换"
        : `${complete ? cycles + " 个周期" : size + " 段"} · 切换 ${size - 1} 次`;
    const final = p.constant
      ? "结束后保持设定流量"
      : `${size === 1 ? "持续" : "末段"} ${human(tail.length)} · 结束保持${levelAt(p, size - 1)}`;
    const head = stage(p, 0),
      next = stage(p, 1);
    const balance = `${p.balance} 路 ${head.b}${size === 1 ? "" : " ⇄ " + next.b} SCCM`;
    const initial = p.constant ? human(p.duration) : `起始${mixture.targetText(p, 0)}`;
    $("previewNote").innerHTML = linkIssue
      ? "请核对阀门、FTIR 命令与 OPUS 状态。"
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
        `持续 ${human(p.duration)}，${p.target} 路 ${first.a}、${p.balance} 路 ${first.b} SCCM。`,
        "结束后保持上述设定，不自动关气。",
      ]
    : [
        `调制总时长 ${human(p.duration)}，${size === 1 ? "全程不切换" : "每 " + human(p.interval) + " 切换一次，共切换 " + (size - 1) + " 次"}。`,
        `从${levelAt(p, 0)}开始，${p.target} 路 ${first.a}、${p.balance} 路 ${first.b} SCCM。`,
        `最后一段持续 ${human(last.length)}。到时保持 ${p.target} 路 ${last.a}、${p.balance} 路 ${last.b} SCCM，不自动关气。`,
      ];
  if (size > 1)
    summary.splice(2, 0, `切换后为 ${p.target} 路 ${stage(p, 1).a}、${p.balance} 路 ${stage(p, 1).b} SCCM。`);
  if (p.linked) summary.push(`先切到反应位 B，设定起始流量后向 OPUS 发送\n${p.command}`);
  if (p.mode === "percent") summary.unshift(mixture.summary(p));
  const payload = raw.linked ? { ...raw, timeout: opusTimeout() } : raw;
  send("start", payload, "已开始调制", summary.join("\n"));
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
    "调制时间表",
    `<div class="between"><b>总时长 ${human(p.duration)}</b><span>${p.constant ? "恒定浓度" : `${size} 段 · 切换 ${size - 1} 次`}</span></div>
    <div class="scheduleScroll"><table id="stages"><thead><tr><th>段</th><th>起止时间</th><th>时长</th><th>状态</th><th>${p.target} / SCCM</th><th>${p.balance} / SCCM</th></tr></thead><tbody>${rows.join("")}</tbody></table></div>
    <div id="pager" ${pages === 1 ? "hidden" : ""}><button class="link" id="firstPage">首页</button><button class="link" id="prevPage">上一页</button> <span>${current + 1} / ${pages}</span> <button class="link" id="nextPage">下一页</button><button class="link" id="lastPage">末页</button></div>
    <div class="hint">结束后保持 ${p.target} 路 ${last.a} SCCM、${p.balance} 路 ${last.b} SCCM。时间从调制开始计算。</div>
    <div class="footer"><button class="stop" id="dialogStop" ${S.active ? "" : "hidden"}>停止调制</button><button class="secondary" id="goBack">返回控制台</button></div>`,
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
    $("recipeMessage").textContent = "该方案需要已连接的 " + p.target + "、" + p.balance + " 两路设备。";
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
  toast("已载入「" + entry.name + "」。请核对参数，尚未启动。");
}
async function recipeDialog(action = "list", details = {}) {
  const generation = S.generation;
  let reply;
  try {
    reply = await api.recipes(action, { ...details, generation });
  } catch (e) {
    reply = { ok: false, message: "读取方案失败。" + e };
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
      ? `恒定 ${s.high}%`
      : `${s.start_high ? s.high : s.low}${s.mode === "percent" ? "%" : ""} ⇄ ${s.start_high ? s.low : s.high}${s.mode === "percent" ? "%" : " SCCM"}`;
  const cards = entries
    .map(
      ({ name, plan: s }, i) => `<div class="recipe">
    <div><b>${escapeHtml(name)}</b><small>${s.target} / ${s.balance}　·　${recipeTargets(s)}　·　总量 ${s.total}${s.mode === "percent" ? ` SCCM</small><small>原料气 ${s.stock}% · 平衡气 ${s.background}%` : ""}</small>
    <small>总时长 ${human(s.duration)}${s.constant ? "" : `　·　间隔 ${human(s.interval)}`}</small></div>
    <button class="soft" data-load="${i}">载入</button><button class="link removeRecipe" data-remove="${i}">删除</button></div>`,
    )
    .join("");
  modal(
    "常用方案 · " + (S.real ? "真机" : "模拟"),
    `<div class="muted">仅保存调制参数。载入后请核对气体和流量，联动会自动取消勾选。</div>
    <div class="command"><input id="recipeName" maxlength="30" aria-label="方案名称" placeholder="输入方案名称" /><button id="saveRecipe" class="primary" ${issue ? "disabled" : ""}>保存当前参数</button></div>
    <div id="recipeMessage" role="status">${issue ? "填写有效的调制参数后即可保存。" : action === "save" ? "已保存，点击载入可重复使用。" : action === "delete" ? "已删除。" : ""}</div>
    <div class="recipeList">${cards || '<div class="hint">当前模式还没有保存的方案。</div>'}</div>`,
  );
  $("recipeName").onkeydown = (e) => {
    if (e.key === "Enter") $("saveRecipe").click();
  };
  $("saveRecipe").onclick = () => {
    const name = $("recipeName").value.trim();
    if (!name) {
      $("recipeMessage").textContent = "请填写方案名称。";
      $("recipeName").focus();
      return;
    }
    const overwrite = entries.some((item) => item.name === name);
    const { command, linked, ...params } = p;
    const save = () => recipeDialog("save", { name, plan: params, overwrite });
    if (overwrite) confirmAction("替换已保存的方案", `用当前调制参数覆盖「${name}」？`, save, "确认覆盖");
    else save();
  };
  for (const btn of all("[data-load]")) btn.onclick = () => loadRecipe(entries[Number(btn.dataset.load)]);
  for (const btn of all("[data-remove]"))
    btn.onclick = () => {
      const name = entries[Number(btn.dataset.remove)].name;
      confirmAction(
        "删除方案",
        `确定删除「${name}」？本次输入的参数会保留。`,
        () => recipeDialog("delete", { name }),
        "确认删除",
      );
    };
}
$("recipes").onclick = () => recipeDialog();
