// Only form values and presets use percentages. Running plans already contain SCCM.
const mixture = (() => {
  let mode = "flow",
    drafts = {};

  // Align the decimal strings sent to Python on a shared integer scale.
  // Binary floating-point rounding would turn e.g. 1.005 SCCM into 1.00.
  function scaled(values) {
    const parts = values.map((value) => {
      const [mantissa, exponent = 0] = String(value).split("e");
      const [integer, fraction = ""] = mantissa.split(".");
      return { value: BigInt(integer + fraction), digits: fraction.length - Number(exponent) };
    });
    const digits = Math.max(0, ...parts.map((part) => part.digits));
    return [10n ** BigInt(digits), ...parts.map((part) => part.value * 10n ** BigInt(digits - part.digits))];
  }

  function convert(raw) {
    if (raw.mode !== "percent") return { p: raw };
    const { stock, background, low, high, total, precision, constant } = raw;
    const invalid = (issue) => ({ p: raw, issue });
    if (![stock, background, low, high, total].every(Number.isFinite))
      return invalid(
        constant
          ? "请填写两路气体浓度、目标浓度和两路总流量。"
          : "请填写两路气体浓度、目标低浓度和高浓度，以及两路总流量。",
      );
    if (stock > 100 || background < 0 || stock <= background)
      return invalid("两路气体浓度应在 0–100% 内，原料气浓度须高于平衡气浓度。");
    if (constant && (low !== high || high < background || high > stock))
      return invalid("目标浓度须在平衡气与原料气浓度之间，含两端。");
    if (!constant && (low < background || high > stock || low >= high))
      return invalid("请满足平衡气浓度 ≤ 目标低浓度 < 目标高浓度 ≤ 原料气浓度。");
    if (total <= 0 || total > 1e8) return invalid("两路总流量应大于 0 且不超过 100000000 SCCM。");
    if (!Number.isInteger(precision) || precision < 0 || precision > 6)
      return invalid("请选择 0–6 位流量小数。");
    const [unit, value] = scaled([total]),
      scale = 10n ** BigInt(precision);
    if ((value * scale) % unit !== 0n) return invalid("请增加流量小数位，或减少总流量的小数位。");
    const steps = (value * scale) / unit;
    const [, stockPct, balancePct, lowPct, highPct] = scaled([stock, background, low, high]);
    const span = stockPct - balancePct;
    const flow = (pct) => Number((2n * steps * (pct - balancePct) + span) / (2n * span)) / Number(scale);
    const p = { ...raw, low_pct: low, high_pct: high, low: flow(lowPct), high: flow(highPct) };
    if (!constant && p.low === p.high)
      return { p, issue: "两档换算后流量相同，请增加流量小数位或扩大浓度差。" };
    return { p };
  }

  function balance(p, a) {
    return Number((p.total - a).toFixed(p.mode === "percent" ? p.precision : 9));
  }

  function estimate(p, key) {
    const goal = p[key + "_pct"],
      a = p[key];
    const [, stock, bg, pct, flow, total] = scaled([p.stock, p.background, goal, a, p.total]);
    if ((stock - bg) * flow === (pct - bg) * total) return goal + "%";
    const value = p.background + (p.stock - p.background) * (a / p.total);
    return "≈" + Number(value.toPrecision(8)) + "%";
  }

  function displayMode(next) {
    mode = next;
    const pct = mode === "percent";
    $("mod").classList.toggle("mixing", pct);
    for (const field of all(".mixGas")) field.hidden = !pct;
    for (const [id, pressed] of [
      ["mixFlow", !pct],
      ["mixPercent", pct],
    ]) {
      $(id).classList.toggle("on", pressed);
      $(id).setAttribute("aria-pressed", String(pressed));
    }
    $("targetLabel").textContent = pct ? "原料通道" : "调制通道";
    $("lowLabel").textContent = pct ? "目标低浓度" : "低值";
    $("fixedToggle").hidden = !pct;
    $("firstLabel").textContent = pct ? "起始浓度" : "起始流量";
    $("first").options[0].textContent = pct ? "从低浓度开始" : "从低值开始";
    $("first").options[1].textContent = pct ? "从高浓度开始" : "从高值开始";
    for (const id of ["low", "high"]) {
      $(id).nextElementSibling.textContent = pct ? "%" : "SCCM";
      if (pct) $(id).max = "100";
      else $(id).removeAttribute("max");
    }
  }

  function reset(real) {
    drafts = { percent: real ? ["", ""] : ["0", "5"] };
    $("stock").value = real ? "" : "20";
    $("background").value = real ? "" : "0";
    $("mixFixed").checked = false;
    $("precision").value = "2";
    displayMode("flow");
  }

  // Preserve low/high drafts independently so SCCM is never reinterpreted as %.
  function switchMode(next) {
    if (mode === next) return;
    drafts[mode] = [$("low").value, $("high").value];
    [$("low").value, $("high").value] = drafts[next];
    displayMode(next);
  }
  for (const [id, next] of [
    ["mixFlow", "flow"],
    ["mixPercent", "percent"],
  ]) {
    $(id).onclick = () => {
      if (!S || S.active || busy) return;
      switchMode(next);
      preview();
    };
  }
  $("precision").oninput = () => preview();

  function load(p) {
    switchMode(p.mode || "flow");
    $("mixFixed").checked = p.mode === "percent" && p.constant === true;
    if (mode === "percent") for (const key of ["stock", "background", "precision"]) $(key).value = p[key];
  }

  function fields() {
    return mode === "flow"
      ? { mode }
      : {
          mode,
          constant: $("mixFixed").checked,
          stock: n("stock"),
          background: n("background"),
          precision: n("precision"),
        };
  }

  function render(p) {
    const fixed = p.constant === true;
    $("mod").classList.toggle("fixedMix", fixed);
    for (const id of ["lowField", "firstField", "intervalField", "lowMix", "lowA", "lowB"])
      $(id).hidden = fixed;
    $("highLabel").textContent = fixed ? "目标浓度" : mode === "percent" ? "目标高浓度" : "高值";
    $("mixMode").hidden = S.active;
    $("mixPercent").disabled = $("mixFlow").disabled = $("precision").disabled = S.active || busy;
    $("mixPanel").hidden = p.mode !== "percent" || S.active;
    if ($("mixPanel").hidden) return;
    const valid = p.low_pct != null && p.target && p.balance && p.target !== p.balance;
    $("mixA").textContent = (p.target || "—") + " / SCCM";
    $("mixB").textContent = (p.balance || "—") + " / SCCM";
    for (const key of ["low", "high"]) {
      if (fixed && key === "low") {
        for (const id of ["lowMix", "lowA", "lowB"]) $(id).textContent = "";
        continue;
      }
      $(key + "Mix").textContent = valid ? estimate(p, key) : "—";
      $(key + "A").textContent = valid ? p[key] : "—";
      $(key + "B").textContent = valid ? balance(p, p[key]) : "—";
    }
  }

  function summary(p) {
    const targets = (p.constant ? ["high"] : ["low", "high"]).map((key) => {
      const goal = p[key + "_pct"] + "%",
        result = estimate(p, key);
      return goal === result ? goal : goal + " → " + result;
    });
    return `原料通道 ${p.target} 为 ${p.stock}%，平衡通道 ${p.balance} 为 ${p.background}%。${p.constant ? "恒定目标浓度为" : "两档目标浓度为"} ${targets.join(" 和 ")}，设定流量保留 ${p.precision} 位小数。`;
  }

  function targetText(p, i) {
    if (p.mode !== "percent") return "";
    return " " + (p.start_high !== Boolean(i % 2) ? p.high_pct : p.low_pct) + "%";
  }

  return { reset, fields, convert, balance, load, render, summary, targetText };
})();
