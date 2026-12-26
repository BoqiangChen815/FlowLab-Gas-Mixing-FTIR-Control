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
          ? "Enter both gas concentrations, the target concentration and the total flow."
          : "Enter both gas concentrations, both targets and the total flow.",
      );
    if (stock > 100 || background < 0 || stock <= background)
      return invalid(
        "Use 0–100% for both gases. The stock concentration must exceed the balance concentration.",
      );
    if (constant && (low !== high || high < background || high > stock))
      return invalid("Use balance ≤ target ≤ stock.");
    if (!constant && (low < background || high > stock || low >= high))
      return invalid("Use balance ≤ low target < high target ≤ stock.");
    if (total <= 0 || total > 1e8)
      return invalid("Total flow must be positive and at most 100,000,000 SCCM.");
    if (!Number.isInteger(precision) || precision < 0 || precision > 6)
      return invalid("Choose 0–6 decimal places for flow.");
    const [unit, value] = scaled([total]),
      scale = 10n ** BigInt(precision);
    if ((value * scale) % unit !== 0n)
      return invalid("Increase the flow decimals or enter fewer decimal places for total flow.");
    const steps = (value * scale) / unit;
    const [, stockPct, balancePct, lowPct, highPct] = scaled([stock, background, low, high]);
    const span = stockPct - balancePct;
    const flow = (pct) => Number((2n * steps * (pct - balancePct) + span) / (2n * span)) / Number(scale);
    const p = { ...raw, low_pct: low, high_pct: high, low: flow(lowPct), high: flow(highPct) };
    if (!constant && p.low === p.high)
      return {
        p,
        issue: "Both targets round to the same flow. Increase the flow decimals or widen the target range.",
      };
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
    $("targetLabel").textContent = pct ? "Stock channel" : "Modulated channel";
    $("lowLabel").textContent = pct ? "Low target" : "Low flow";
    $("fixedToggle").hidden = !pct;
    $("firstLabel").textContent = pct ? "Start at" : "Start at";
    $("first").options[0].textContent = pct ? "Low target" : "Low flow";
    $("first").options[1].textContent = pct ? "High target" : "High flow";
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
    $("highLabel").textContent = fixed
      ? "Target concentration"
      : mode === "percent"
        ? "High target"
        : "High flow";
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
    return `Stock ${p.target} is ${p.stock}%, balance ${p.balance} is ${p.background}%. ${p.constant ? "Fixed target is" : "Low and high targets are"} ${targets.join(" and ")}. Flow setpoints use ${p.precision} decimal places.`;
  }

  function targetText(p, i) {
    if (p.mode !== "percent") return "";
    return " " + (p.start_high !== Boolean(i % 2) ? p.high_pct : p.low_pct) + "%";
  }

  return { reset, fields, convert, balance, load, render, summary, targetText };
})();
