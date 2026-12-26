// OPUS editor. Only the command bar's explicit Send / linked start can contact OPUS.
const Opus = (() => {
  const en = document.documentElement.lang.startsWith("en");
  const t = (zh, english) => (en ? english : zh);
  const repeat = "MeasureRepeated",
    sample = "MeasureSample",
    reference = "MeasureReference";
  const actions = [repeat, sample, reference];
  const presets = [
    [repeat, t("重复采集", "Repeated measurement")],
    [sample, t("单次样品采集", "Sample measurement")],
    [reference, t("背景采集", "Background measurement")],
    ["GET_VERSION", t("查询版本", "Version")],
    ["GET_VERSION_EXTENDED", t("详细版本", "Extended version")],
    ["REQUEST_MODE", t("等待执行完成", "Wait for completion")],
    ["custom", t("自定义命令", "Custom command")],
  ];
  // Keep unsupported syntax in raw mode. Never discard additional parameters.
  function parse(command) {
    const match =
      /^COMMAND_LINE\s+(MeasureRepeated|MeasureSample|MeasureReference)\s*\(\s*0\s*,\s*\{(.*)\}\s*\)\s*$/i.exec(
        command.trim(),
      );
    if (!match) return null;
    const fn = actions.find((a) => a.toLowerCase() === match[1].toLowerCase());
    const fields = {},
      parts = match[2].split(/,(?=(?:[^']*'[^']*')*[^']*$)/);
    for (const part of parts) {
      const kv = /^\s*([A-Za-z]\w*)\s*=\s*('[^']*'|[-+.\w]+)\s*$/.exec(part);
      if (!kv || Object.hasOwn(fields, kv[1].toUpperCase())) return null;
      fields[kv[1].toUpperCase()] = kv[2];
    }
    for (const k of ["EXP", "XPP", "NAM", "PTH"]) if (k in fields && !fields[k].startsWith("'")) return null;
    if (!fields.EXP || (fn === repeat && (!fields.REP || !fields.DLR))) return null;
    for (const k of ["NSS", "NSR", "REP", "DLR"])
      if (k in fields && !/^\d+(\.\d+)?$/.test(fields[k])) return null;
    return { fn, fields };
  }
  function value(model, k) {
    const v = model.fields[k] || "";
    return v.startsWith("'") ? v.slice(1, -1) : v;
  }
  const scanKey = (fn) => (fn === reference ? "NSR" : "NSS");
  const keys = (fn) => [
    "EXP",
    "XPP",
    ...(fn === reference ? [] : ["NAM", "PTH"]),
    ...(fn === repeat ? ["REP", "DLR"] : []),
    scanKey(fn),
  ];
  function build(model, data) {
    const { fn } = model,
      fields = { ...model.fields };
    if (!actions.includes(fn)) throw Error(t("请选择测量类型", "Select a measurement type."));
    for (const k of keys(fn)) {
      const v = String(data[k] ?? "").trim();
      if (!v) {
        if (k === "EXP" || k === "REP" || k === "DLR") throw Error(k + t(" 不能为空", " is required."));
        if ((k === "NSS" || k === "NSR") && k in fields) {
          const mode = k === "NSS" ? "SOT" : "STR";
          if (fields[mode] === "0") delete fields[mode];
        }
        delete fields[k];
        continue;
      }
      if (["EXP", "XPP", "PTH", "NAM"].includes(k)) {
        if (/['"<>\x00-\x1f|?*]/.test(v) || (["EXP", "NAM"].includes(k) && /[\\/:]/.test(v)))
          throw Error(
            k +
              t(
                " 含无效字符，请将文件名和目录分开填写，勿加引号。",
                " contains invalid characters. Separate names from paths and omit quotes.",
              ),
          );
        if (k === "EXP" && !/\.xpm$/i.test(v))
          throw Error(
            t("请填写带 .xpm 扩展名的实验文件。", "Include the .xpm extension in the experiment filename."),
          );
        fields[k] = "'" + v + "'";
      } else if (k === "DLR") {
        if (!/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(v) || !Number.isFinite(+v) || +v > Number.MAX_SAFE_INTEGER)
          throw Error(t("请输入非负的等待秒数。", "Enter a nonnegative delay in seconds."));
        fields[k] = v.startsWith(".") ? "0" + v : v;
      } else {
        if (!/^\d+$/.test(v) || !Number.isSafeInteger(+v) || +v < 1)
          throw Error(k + t(" 必须是正整数。", " must be a positive integer."));
        fields[k] = v;
        // Request scans rather than time only when explicitly overriding the count.
        if ((k === "NSS" || k === "NSR") && v !== value(model, k)) fields[k === "NSS" ? "SOT" : "STR"] = "0";
      }
    }
    return `COMMAND_LINE ${fn} (0, {${Object.entries(fields)
      .map(([k, v]) => k + "=" + v)
      .join(", ")}})`;
  }
  const seconds = (rep, delay, per) => rep * per + (rep - 1) * delay;
  function formatTime(s) {
    return [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60]
      .map((v) => String(v).padStart(2, "0"))
      .join(":");
  }
  function validRaw(text) {
    if (!text.trim() || /[\r\n\0]/.test(text.trim()) || text.trim().length > 8192)
      throw Error(
        t("请输入一行 OPUS 命令，最多 8192 个字符。", "Enter one OPUS command, up to 8,192 characters."),
      );
    if (/^curl(?:\.exe)?(?:\s|$)/i.test(text.trim()))
      throw Error(t("仅填写 OPUS 命令，不需要 curl。", "Enter the OPUS command without curl."));
  }
  return {
    t,
    repeat,
    sample,
    reference,
    actions,
    presets,
    parse,
    value,
    keys,
    build,
    scanKey,
    seconds,
    formatTime,
    validRaw,
  };
})();

function opusTimeout() {
  return Number($("cmd").dataset.timeout || 3600);
}
function setOpusTimeout(seconds) {
  $("cmd").dataset.timeout = String(seconds);
  $("timeoutHint").textContent = seconds === 3600 ? "" : " · " + seconds + " s";
}

$("cmd").addEventListener("input", () => {
  delete $("cmd").dataset.estimate;
  $("linked").checked = false;
});
$("editOpus").onclick = async function openEditor() {
  if (!S || S.active || S.opus_busy || busy) return;
  const { t, repeat, reference, actions, presets, parse, value, keys, scanKey, build } = Opus;
  const generation = S.generation,
    original = $("cmd").value.trim();
  let model = null,
    items = [],
    requestPending = false,
    lastSaved = "",
    loadedCommand = "",
    changed = false;
  const field = (id, caption, placeholder = "", pick = "", type = "text") =>
    `<div class="opField"><label for="op${id}">${caption}</label><div><input id="op${id}" spellcheck="false" type="${type}" placeholder="${placeholder}" autocomplete="off" />${pick ? `<button class="secondary" id="opPick${id}" title="${pick}" aria-label="${pick}">…</button>` : ""}</div></div>`;
  const useXpm = t("沿用 XPM 设置", "Use XPM settings"),
    folder = t("选择目录", "Select folder");
  modal(
    t("OPUS 命令编辑器", "OPUS command editor"),
    `
    <div id="opEditor">
      <div class="opTop">
        <div class="opField"><label for="opTemplate">${t("命令模板", "Command template")}</label>
        <div><select id="opTemplate"></select><button class="secondary" id="opImport">${t("导入 TXT", "Import TXT")}</button></div></div>
        ${field("Timeout", t("响应超时 (s)", "Timeout (s)"), "3600", "", "number")}
      </div>
      <div id="opForm">
        <div class="opPaths">
          ${field("EXP", t("实验文件", "Experiment file") + " · EXP", "experiment.xpm", t("选择实验文件，自动填写目录", "Select XPM and fill its directory"))}
          ${field("XPP", t("实验文件目录", "Experiment directory") + " · XPP", t("OPUS 默认目录", "OPUS default"), folder)}
          ${field("NAM", t("光谱文件名", "Output filename") + " · NAM", useXpm)}
          ${field("PTH", t("光谱保存目录", "Output directory") + " · PTH", useXpm, folder)}
        </div>
        <div class="opCounts">
          ${field("REP", t("采集总张数", "Spectra") + " · REP", "1", "", "number")}
          ${field("DLR", t("间隔等待 (s)", "Delay (s)") + " · DLR", "0", "", "number")}
          ${field("Scans", "", t("沿用 XPM", "Use XPM"), "", "number")}
          ${field("Estimate", t("预计单张用时 (s)", "Est. s / spectrum"), t("仅估算，可选", "Optional"), "", "number")}
        </div>
        <div id="opTiming" aria-live="polite"></div>
      </div>
      <div class="opSource">
        <div class="between"><label for="opRaw" id="opCaption"></label><button class="link" id="opToggle"></button></div>
        <textarea rows="3" id="opRaw" maxlength="8192" wrap="soft" spellcheck="false" placeholder="${t("输入单行 OPUS 命令", "Enter a single OPUS command")}"></textarea>
        <div id="opHelp"></div>
      </div>
      <div id="opMessage" role="status"></div>
      <div class="opFooter">
        <input id="opName" maxlength="64" aria-label="${t("模板名称", "Template name")}" placeholder="${t("命名后可保存到本机", "Name this template to save it locally")}" />
        <button class="secondary" id="opSave">${t("保存模板", "Save template")}</button>
        <button class="link" id="opDelete">${t("删除", "Delete")}</button>
        <button class="primary" id="opApply">${t("填入命令栏", "Apply to command bar")}</button>
      </div>
      <div id="opConfirmation" hidden><span></span><button class="secondary" id="opNo">${t("取消", "Cancel")}</button>
        <button class="primary" id="opYes">${t("确认", "Confirm")}</button></div>
    </div>`,
  );
  const editor = $("opEditor"),
    templates = $("opTemplate"),
    raw = $("opRaw"),
    name = $("opName");
  const current = () => S.generation === generation && $("modal").open && editor === $("opEditor");
  const message = (s = "", error = false) => {
    $("opMessage").classList.toggle("opError", error);
    $("opMessage").textContent = s;
  };
  function options(selected = "current") {
    const group = (caption, entries) =>
      `<optgroup label="${caption}">${entries.map(([v, k]) => `<option value="${v}">${escapeHtml(k)}</option>`).join("")}</optgroup>`;
    templates.innerHTML =
      `<option value="current">${t("当前命令栏", "Current command")}</option>` +
      (items.length
        ? group(
            t("我的模板", "My templates"),
            items.map((item, i) => ["user" + i, item.name]),
          )
        : "") +
      group(
        t("内置模板", "Built-in templates"),
        presets.map(([v, k]) => [v, v === "custom" ? k : k + " · " + v]),
      );
    templates.value = selected;
  }
  function updateName() {
    $("opDelete").hidden = !lastSaved || lastSaved !== name.value.trim();
    $("opSave").textContent = items.some((i) => i.name === name.value.trim())
      ? t("更新模板", "Update template")
      : t("保存模板", "Save template");
  }
  function timing() {
    const node = $("opTiming");
    node.classList.remove("opWarn");
    if (model?.fn !== repeat) {
      node.textContent = t(
        "扫描次数留空时，沿用实验文件的采集设置。",
        "Leave scans blank to use the experiment's acquisition settings.",
      );
      return;
    }
    const count = n("opREP"),
      delay = n("opDLR"),
      per = n("opEstimate");
    let note = t(
      "每张采集结束后再等待，填 0 即连续采集。单张用时仅用于估算。",
      "Delay starts after each spectrum. Use 0 for back-to-back acquisitions. The time estimate is optional.",
    );
    if (Number.isInteger(count) && count > 0 && delay >= 0) {
      const seconds = Opus.seconds(count, delay, per > 0 ? per : 0);
      if (per > 0 && Number.isSafeInteger(Math.ceil(seconds))) {
        note =
          t("预计总用时 ", "Estimated time ") +
          Opus.formatTime(Math.ceil(seconds)) +
          t(" · 约每 ", " · Starts about every ") +
          compact(delay + per) +
          t(" 秒开始一张", " s");
      }
      if (seconds >= n("opTimeout")) {
        node.classList.add("opWarn");
        note =
          (per > 0 ? note + " · " : "") +
          t(
            "可能超时，请增加等待上限。超时不会停止 OPUS。",
            "May time out. Increase timeout. OPUS can continue after a timeout.",
          );
      } else if (!Number.isInteger(delay)) {
        node.classList.add("opWarn");
        note += " " + t("请核对当前 OPUS 是否支持小数秒。", "Check fractional seconds on your OPUS version.");
      }
    }
    node.textContent = note;
  }
  function savedEstimate() {
    return parse(raw.value)?.fn === repeat && n("opEstimate") > 0 ? n("opEstimate") : null;
  }
  function readForm() {
    const estimate = $("opEstimate");
    if (
      model.fn === repeat &&
      (estimate.validity.badInput || (estimate.value !== "" && !(n("opEstimate") > 0)))
    )
      throw Error(
        t("预计单张用时应为正数，也可留空。", "Use a positive time per spectrum or leave it blank."),
      );
    const data = {};
    for (const k of keys(model.fn)) data[k] = $("op" + (k === scanKey(model.fn) ? "Scans" : k)).value;
    if ($("opScans").validity.badInput) throw Error(t("请检查扫描次数。", "Check the scan count."));
    return build(model, data);
  }
  function previewEditor() {
    let ok = true;
    message();
    try {
      if (model) {
        timing();
        const generated = readForm();
        raw.value = changed ? generated : loadedCommand;
      }
      Opus.validRaw(raw.value);
      const seconds = n("opTimeout");
      if (!Number.isInteger(seconds) || seconds < 1 || seconds > 86400)
        throw Error(
          t("响应超时应为 1 至 86400 秒的整数。", "Enter a whole timeout between 1 and 86,400 seconds."),
        );
    } catch (e) {
      ok = false;
      if (model && changed) raw.value = "";
      message(e.message, true);
    }
    $("opApply").disabled = $("opSave").disabled = !ok;
    $("opToggle").disabled = model ? !raw.value : !parse(raw.value);
    return ok;
  }
  function display(next, command, template = false) {
    model = next;
    loadedCommand = command;
    changed = template;
    raw.value = command;
    raw.readOnly = !!model;
    $("opForm").hidden = !model;
    $("opCaption").textContent = model ? t("命令预览", "Command preview") : t("命令原文", "Command text");
    $("opToggle").textContent = model ? t("编辑原文", "Edit command") : t("转换为表单", "Edit as form");
    if (model) {
      const scan = scanKey(model.fn);
      for (const k of ["NAM", "PTH", "REP", "DLR"])
        $("op" + k).closest(".opField").hidden = !keys(model.fn).includes(k);
      $("opEstimate").closest(".opField").hidden = model.fn !== repeat;
      editor.querySelector('label[for="opScans"]').textContent =
        t("每张扫描次数", "Scans / spectrum") + " · " + scan;
      for (const k of keys(model.fn)) $("op" + (k === scan ? "Scans" : k)).value = value(model, k);
      if (template && model.fn === repeat) {
        $("opREP").value = "1";
        $("opDLR").value = "0";
      }
      $("opHelp").textContent = t(
        "填入或保存不会发送命令。未填写的选项由 OPUS 决定。",
        "Applying or saving never sends a command. OPUS supplies omitted settings.",
      );
      const mode = model.fields[scan === "NSR" ? "STR" : "SOT"];
      if (mode === "1")
        $("opHelp").textContent = t(
          "本命令按时间采集。修改扫描次数会切到按次数采集。",
          "This command uses timed acquisition. Editing scans switches to scan count.",
        );
    } else {
      $("opHelp").textContent =
        command.trim() === "REQUEST_MODE"
          ? t(
              "设置 OPUS 等待命令执行完毕后再返回结果。",
              "Tell OPUS to wait for completion before returning results.",
            )
          : t(
              "这里可以粘贴其他单行 OPUS 命令。保存和填入都不会发送命令。",
              "Paste any single OPUS command here. Saving or applying does not send it.",
            );
    }
    previewEditor();
    if (template)
      message(
        t(
          "请选择实验文件，或直接填写 .xpm 文件名。",
          "Select an experiment file or enter its .xpm filename.",
        ),
      );
  }
  function choose() {
    const key = templates.value,
      saved = key.startsWith("user") ? items[+key.slice(4)] : null;
    name.value = lastSaved = saved?.name || "";
    $("opTimeout").value = saved?.timeout ?? (key === "current" ? opusTimeout() : 3600);
    $("opEstimate").value = saved?.estimate ?? (key === "current" ? $("cmd").dataset.estimate || "" : "");
    if (actions.includes(key)) {
      display({ fn: key, fields: {} }, "", true);
    } else {
      const cmd = saved?.command ?? (key === "current" ? original : key === "custom" ? "" : key);
      display(parse(cmd), cmd);
      if (key === "custom") {
        message();
        raw.focus();
      }
    }
    updateName();
  }

  function confirmEdit(text, fn) {
    const area = $("opConfirmation");
    for (const child of editor.children) if (child !== area) child.inert = true;
    area.firstChild.textContent = text;
    area.hidden = false;
    const end = () => {
      area.hidden = true;
      for (const child of editor.children) child.inert = false;
    };
    $("opNo").onclick = end;
    $("opYes").onclick = () => {
      end();
      fn();
    };
    $("opNo").focus();
  }
  async function request(action, data = {}, after = () => {}) {
    if (!current() || requestPending) return;
    requestPending = true;
    editor.inert = true;
    try {
      const reply = await api.opus_editor(action, data);
      if (!current() || reply.canceled) return;
      if (!reply.ok) throw Error(reply.message);
      if (reply.items) items = reply.items;
      after(reply);
    } catch (e) {
      if (current()) message(e.message, true);
    } finally {
      requestPending = false;
      editor.inert = false;
    }
  }
  templates.onchange = choose;
  name.oninput = updateName;
  $("opTimeout").oninput = raw.oninput = previewEditor;
  $("opForm").oninput = (e) => {
    if (e.target !== $("opEstimate")) changed = true;
    if (["opScans", "opEXP", "opXPP"].includes(e.target.id)) $("opEstimate").value = "";
    previewEditor();
  };
  $("opToggle").onclick = () => {
    if (model) {
      display(null, raw.value);
      raw.focus();
    } else {
      const parsed = parse(raw.value);
      if (parsed) display(parsed, raw.value.trim());
    }
  };
  for (const k of ["EXP", "XPP", "PTH"])
    $("opPick" + k).onclick = () =>
      request(k === "EXP" ? "experiment" : "folder", {}, (r) => {
        if (k !== "PTH") $("opEstimate").value = "";
        if (k === "EXP") {
          $("opEXP").value = r.file;
          $("opXPP").value = r.folder;
        } else $("op" + k).value = r.folder;
        changed = true;
        previewEditor();
      });
  $("opSave").onclick = () => {
    if (!previewEditor()) return;
    const label = name.value.trim();
    if (!label) {
      message(t("请填写一个模板名称。", "Enter a template name."), true);
      name.focus();
      return;
    }
    const overwrite = items.some((i) => i.name === label);
    const save = () =>
      request(
        "save",
        {
          name: label,
          command: raw.value.trim(),
          timeout: n("opTimeout"),
          overwrite,
          estimate: savedEstimate(),
        },
        () => {
          lastSaved = name.value = label;
          options("user" + items.findIndex((i) => i.name === label));
          updateName();
          message(t("已保存到本机命令库。", "Saved to your local command library."));
        },
      );
    if (overwrite) confirmEdit(t("覆盖模板 ", "Replace template ") + label + "?", save);
    else save();
  };
  $("opDelete").onclick = () =>
    confirmEdit(t("删除模板 ", "Delete template ") + lastSaved + "?", () =>
      request("delete", { name: lastSaved }, () => {
        options();
        name.value = lastSaved = "";
        updateName();
        message(
          t("已删除模板。编辑区仍保留当前命令。", "Template deleted. The command is still in the editor."),
        );
      }),
    );
  $("opImport").onclick = () =>
    request("import", {}, (r) => {
      const key = templates.value;
      options(lastSaved ? "user" + items.findIndex((i) => i.name === lastSaved) : key);
      updateName();
      message(
        r.count
          ? t(
              `已导入 ${r.count} 条命令。请在「我的模板」中选择。`,
              `Imported ${r.count} command(s). Choose one under My templates.`,
            )
          : t(
              "没有新的可识别命令。重复项和说明文字已跳过。",
              "No new commands found. Duplicates and notes were skipped.",
            ),
      );
    });
  $("opApply").onclick = () => {
    if (!current() || S.active || S.opus_busy || busy || !previewEditor()) return;
    $("cmd").value = raw.value.trim();
    setOpusTimeout(n("opTimeout"));
    $("cmd").dataset.estimate = savedEstimate() ?? "";
    if ($("cmd").value !== original) $("linked").checked = false;
    $("modal").close();
    preview();
    toast(
      t(
        "已填入命令栏，尚未发送。联动启动请另行勾选。",
        "Command ready. Nothing sent. Check linked start separately if needed.",
      ),
    );
  };
  options();
  choose();
  await request("list", {}, () => {
    options();
    updateName();
  });
};
