// Optional display layer. English stays in the program and is what every command uses.
// Text is translated on this PC by Microsoft Edge, then checked before it is shown.
const translation = (() => {
  // Text that is data, or that the program reads back from the page.
  const KEEP =
    "#ids,#cmd,#reply,#file,#legend,#target,#balance,#newGas,#port,#valveport,#intervalUnit,#durationUnit," +
    "#precision,#baud,#opRaw,.recipe b,.keep,pre,script,style,option:not([value]),option[value^=user],input:not([placeholder]):not([aria-label])";
  const ATTRIBUTES = ["title", "placeholder", "aria-label"];
  // Short labels need context to translate well.
  const CLEAR = {
    Set: "Adjust",
    Mix: "Mixture",
    Low: "Low level",
    High: "High level",
    Fixed: "Constant",
    Running: "In progress",
    Complete: "Finished",
    Level: "Flow level",
    Load: "Load this preset",
    First: "First page",
    Last: "Last page",
    Previous: "Previous page",
    Next: "Next page",
    Code: "Error code",
    None: "Not selected",
    Measured: "Measured value",
    Channel: "Flow channel",
    "Est. mix": "Estimated mixture",
    "Temp.": "Temperature",
    "Fixed %": "Constant %",
    "Live flow": "Real-time flow",
    "Low target": "Low target concentration",
    "High target": "High target concentration",
    "Start at": "Starting level",
    "Balance concentration": "Concentration in the balance gas",
    "Switch interval": "Switching interval",
    "Send command": "Send the command",
    "Stop modulation": "Stop the modulation",
    "Start modulation": "Start the modulation",
    "Hold setpoints": "Keep the setpoints",
    "Hold setpoints at end": "Keep the setpoints at the end",
    "Hold low": "Stay at the low level",
    "Hold high": "Stay at the high level",
    "Switching valve": "Gas switching valve",
    "Write access": "Permission to control devices",
    "Flow decimals": "Decimal places",
    "OPUS default": "Default OPUS folder",
  };
  // Laboratory words that a general translator reads in their everyday sense.
  const WORDS = [
    [/^(\d+) switch(?:es)?$/, "$1 flow changes"],
    [/^(\d+) channels?$/, "$1 flow channels"],
    [/^Last (?=\d)/, "Final segment lasts "],
    [/^Run (?=\d)/, "Runs for "],
    [/\bacquisition(s?)\b/g, "measurement$1"],
    [/\bAcquisition(s?)\b/g, "Measurement$1"],
    [/(?<!infrared )\bspectr(a|um)\b/g, "infrared spectr$1"],
    [/(?<=\b(?:[Aa]|[Tt]he|entire|second) )run\b/g, "experiment"],
    [/\bstock\b(?! channel)/g, "feed gas"],
    [/\bStock\b/g, "Feed gas"],
    [/\b([Bb])alance\b(?! gas)/g, "$1alance gas"],
  ];
  const clear = (key) => CLEAR[key] || WORDS.reduce((text, [find, use]) => text.replace(find, use), key);
  const SENTINELS = [417, 528, 639, 746, 853, 961, 274, 385, 492, 583, 694, 715, 826, 937, 248, 359];
  const numbers = /(?<![A-Za-z0-9_])\d+(?:[.,:]\d+)*(?![A-Za-z0-9_])/g;
  const names = new Intl.DisplayNames(["en"], { type: "language" });
  const own = (code) => {
    try {
      return new Intl.DisplayNames([code], { type: "language" }).of(code);
    } catch {
      return names.of(code);
    }
  };
  let language = "",
    supported = null,
    known = new Map(),
    queued = new Set(),
    refused = new Set(),
    working = false,
    observer = null,
    run = 0;
  const done = new WeakMap();

  // Channel letters, gases, units, commands, file names and quoted names must survive unchanged.
  function fixedParts(text) {
    const parts = [];
    const add = (pattern) => parts.push(...(text.match(pattern) || []));
    add(/\b(?:[A-Z][A-Z0-9_]+|[A-Z]+[a-z]+[A-Z][A-Za-z]*|[A-Z][a-z]?\d+)\b/g);
    add(/\b(?:Alicat|Bruker|LabVIEW|Windows|Hz)\b|°C|[⇄≤≥≈%]/g);
    add(/[^\s“”"()]*\\[^\s“”"()]*|[\w-]*\.(?:xpm|txt|csv|exe)\b/gi);
    for (const quoted of text.matchAll(/“([^”]+)”/g)) parts.push(quoted[1]);
    // "A" is also an article. Treat it as a channel unless it starts a sentence.
    for (const m of text.matchAll(/(^|[^A-Za-z0-9_])([A-Z])(?![A-Za-z0-9_'’])/g)) {
      const start = m.index + m[1].length;
      const rest = text.slice(start);
      const article =
        /^I verified /.test(rest) ||
        (/^A (?:[a-z]|\d+-[a-z])/.test(rest) && (!start || /[.?!:]\s$/.test(text.slice(0, start))));
      if (!article) parts.push(m[2]);
    }
    for (const gas of new Set(Object.values(S?.data || {}).map((d) => d.gas)))
      if (new RegExp(`(^|[^A-Za-z])${RegExp.escape?.(gas) ?? gas}(?![A-Za-z])`).test(text)) parts.push(gas);
    return parts;
  }
  const count = (text, part) =>
    /^[A-Za-z0-9_]+$/.test(part)
      ? (text.match(new RegExp(`(?<![A-Za-z0-9_])${part}(?![A-Za-z0-9_])`, "g")) || []).length
      : text.split(part).length - 1;
  const plainDigits = (text) =>
    text
      .replace(/[٠-٩]/g, (c) => c.charCodeAt(0) - 0x660)
      .replace(/[۰-۹]/g, (c) => c.charCodeAt(0) - 0x6f0)
      .replace(/٪/g, "%")
      .replace(/[०-९০-৯੦-੯૦-૯௦-௯౦-౯೦-೯൦-൯๐-๙]/g, (c) => (c.charCodeAt(0) - (c >= "๐" ? 0xe50 : 0x966)) % 0x80);

  // Live values change several times a second. Translate each sentence once with
  // stand-in numbers, then put the current values back.
  function template(text) {
    const values = [];
    const key = text.replace(numbers, (value) => {
      values.push(value);
      return SENTINELS[values.length - 1] ?? value;
    });
    return { key, values };
  }
  function wanted(text) {
    const rest = fixedParts(text)
      .sort((a, b) => b.length - a.length)
      .reduce((left, part) => left.replaceAll(part, " "), text.replace(numbers, " "));
    return /[A-Za-z]{2}/.test(rest.replace(/\b(?:min|ms|h|s)\b/g, " "));
  }
  // Reject a translation if a number, channel, gas, unit or command changed.
  function accept(key, result) {
    const text = plainDigits(result).trim();
    if (!text) return "";
    // Same numbers in the same order, so "from 20 to 25" cannot come back reversed.
    const digits = (value) => (value.match(numbers) || []).join();
    if (digits(text) !== digits(key)) return "";
    const parts = fixedParts(key);
    for (const part of new Set(parts)) {
      const expected = part.length === 1 && /[A-Z]/.test(part) ? parts.filter((p) => p === part).length : count(key, part);
      if (count(text, part) !== expected) return "";
    }
    // Channel letters must also keep their order next to those numbers.
    const channels = parts.filter((part) => /^[A-Z]$/.test(part));
    const shown = (text.match(/(?<![A-Za-z0-9_])[A-Z](?![A-Za-z0-9_])/g) || []).filter((c) => channels.includes(c));
    return shown.join() === channels.join() ? text : "";
  }
  // Chinese, Japanese and Thai put no space between sentences.
  const join = (a, b) => a + (/[\u0e00-\u0e7f\u3000-\u9fff\uff00-\uffef]$/.test(a) ? "" : " ") + b;
  // Returns undefined while a sentence waits for its translation.
  function sentence(text) {
    if (!wanted(text)) return text;
    const { key, values } = template(text);
    if (values.length > SENTINELS.length || refused.has(key)) return text;
    const ready = known.get(key);
    if (ready === undefined) {
      queued.add(key);
      flush();
      return undefined;
    }
    return ready.replace(numbers, (value) => values[SENTINELS.indexOf(Number(value))] ?? value);
  }
  function translate(source) {
    const text = source.replace(/\s+/g, " ").trim();
    if (!language || !text) return source;
    const parts = text
      .split(" · ")
      .map((part) => part.split(/(?<=[a-z\d)”%][.?!]) (?=[A-Z\d“])/).map(sentence));
    if (parts.flat().includes(undefined)) return source;
    // Isolate each part so Arabic or Hebrew does not reorder neighbouring values.
    const rtl = parts.length > 1 && /^(?:ar|fa|he|ur)/.test(language);
    const shown = parts
      .map((sentences) => sentences.reduce(join))
      .map((part) => (rtl ? "\u2068" + part + "\u2069" : part))
      .join(" · ");
    return shown === text ? source : source.match(/^\s*/)[0] + shown + source.match(/\s*$/)[0];
  }
  async function flush() {
    if (working || !queued.size) return;
    working = true;
    const mine = run,
      code = language;
    try {
      while (queued.size && mine === run) {
        await new Promise((next) => setTimeout(next, 40));
        const keys = [...queued].slice(0, 40);
        const reply = await api.translate("text", { language: code, texts: keys.map(clear) });
        if (mine !== run) break;
        if (!reply.ok) throw Error(reply.message);
        keys.forEach((key, i) => {
          queued.delete(key);
          const text = accept(clear(key), reply.texts[i] || "");
          if (text) known.set(key, text);
          else refused.add(key);
        });
        apply(document.body);
      }
    } catch (e) {
      if (mine === run) {
        off();
        toast("Translation stopped. The interface is back in English. " + e.message, true);
      }
    } finally {
      working = false;
      if (queued.size && language) flush();
    }
  }

  function put(node, source, write) {
    const shown = translate(source);
    if (shown === source) return false;
    done.set(node, { source, shown });
    write(shown);
    return true;
  }
  function textNode(node) {
    const last = done.get(node);
    if (last?.shown === node.data) return;
    put(node, node.data, (shown) => (node.data = shown));
  }
  // Help paragraphs contain bold words. Translate each paragraph as a whole.
  function paragraph(p) {
    const last = done.get(p);
    if (last?.shown === p.textContent) return;
    const markup = p.innerHTML;
    const source = p.textContent;
    const shown = translate(source);
    if (shown === source) return;
    done.set(p, { source, shown, markup });
    p.textContent = shown;
  }
  function attributes(element) {
    for (const name of ATTRIBUTES) {
      const value = element.getAttribute(name);
      if (!value) continue;
      const slots = done.get(element)?.slots || {};
      if (slots[name]?.shown === value) continue;
      const shown = translate(value);
      if (shown === value) continue;
      slots[name] = { source: value, shown };
      done.set(element, { ...done.get(element), slots });
      element.setAttribute(name, shown);
    }
  }
  function apply(root) {
    if (!language || !root.isConnected) return;
    if (root.nodeType === Node.TEXT_NODE) {
      const parent = root.parentElement;
      if (!parent || parent.closest(KEEP)) return;
      const p = parent.closest("#help p");
      if (p) paragraph(p);
      else textNode(root);
      return;
    }
    if (root.nodeType !== Node.ELEMENT_NODE || root.closest(KEEP)) return;
    attributes(root);
    if (root.matches("#help p")) return paragraph(root);
    for (const child of [...root.childNodes]) apply(child);
  }
  function restore(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) if (done.has(walker.currentNode)) nodes.push(walker.currentNode);
    for (const node of nodes) {
      const last = done.get(node);
      done.delete(node);
      if (node.nodeType === Node.TEXT_NODE) {
        if (node.data === last.shown) node.data = last.source;
        continue;
      }
      if (last.markup !== undefined && node.textContent === last.shown) node.innerHTML = last.markup;
      for (const [name, slot] of Object.entries(last.slots || {}))
        if (node.getAttribute(name) === slot.shown) node.setAttribute(name, slot.source);
    }
  }
  function watch() {
    observer ??= new MutationObserver((changes) => {
      for (const change of changes) {
        if (change.type === "childList") for (const node of change.addedNodes) apply(node);
        else if (change.type === "characterData") apply(change.target);
        else if (!change.target.closest(KEEP)) attributes(change.target);
      }
    });
    observer.observe(document.body, {
      subtree: true,
      childList: true,
      characterData: true,
      attributes: true,
      attributeFilter: ATTRIBUTES,
    });
  }
  function reset() {
    run++;
    observer?.disconnect();
    language = "";
    queued.clear();
    refused.clear();
    known.clear();
    restore(document.body);
    document.documentElement.lang = "en-US";
  }
  function label() {
    $("translateLabel").textContent = language ? own(language) : "Translate";
    $("translateLabel").classList.toggle("keep", !!language);
  }
  function off() {
    reset();
    label();
  }
  function on(code) {
    reset();
    language = code;
    document.documentElement.lang = code;
    label();
    watch();
    apply(document.body);
  }

  const cards = () =>
    Object.keys(supported)
      .map((code) => ({ code, name: names.of(code), own: own(code) }))
      .sort((a, b) => a.name.localeCompare(b.name, "en"))
      .map(
        (x) =>
          `<button class="lang ${x.code === language ? "on" : ""}" data-lang="${x.code}" data-find="${escapeHtml((x.name + " " + x.own).toLowerCase())}"><b lang="${x.code}">${escapeHtml(x.own)}</b><small>${escapeHtml(x.name)}</small></button>`,
      )
      .join("");
  let choosing = 0;
  async function choose(code) {
    const mine = ++choosing;
    const open = () => mine === choosing && $("langNote") && $("modal").open;
    const show = (text, bad = false) => {
      if (!open()) return;
      $("langNote").textContent = text;
      $("langNote").classList.toggle("opError", bad);
    };
    for (const button of all(".lang")) button.disabled = true;
    show("Starting Microsoft Edge…");
    let waiting = true;
    const progressLabel = (text) => ($("translateLabel").textContent = text);
    const follow = async () => {
      while (waiting && mine === choosing) {
        await new Promise((next) => setTimeout(next, 500));
        const { progress } = await api.translate("status", {});
        if (!waiting) break;
        if (progress) progressLabel(`Translate · ${Math.round(progress * 100)}%`);
        if (!open()) continue;
        $("langBar").hidden = false;
        if (progress) $("langBar").value = progress;
        show(
          progress
            ? `Downloading ${names.of(code)} · ${Math.round(progress * 100)}%`
            : `Preparing ${names.of(code)}. The first use downloads it, which can take a few minutes.`,
        );
      }
    };
    follow();
    const reply = await api.translate("prepare", { language: code }).catch((e) => ({ ok: false, message: String(e) }));
    waiting = false;
    if (mine !== choosing) return;
    label();
    if (!reply.ok) {
      if (open()) {
        $("langBar").hidden = true;
        for (const button of all(".lang")) button.disabled = false;
        show(reply.message, true);
      } else toast(reply.message, true);
      return;
    }
    if (open()) $("modal").close();
    on(code);
  }
  async function dialog() {
    modal(
      "Translate",
      `<div id="langDialog" class="keep">
        <p>Microsoft Edge translates the interface on this computer. Your data stays here. Each new language is downloaded once from Microsoft.</p>
        <input id="langFind" type="search" aria-label="Find a language" placeholder="Find a language" autocomplete="off" />
        <progress id="langBar" max="1" hidden></progress>
        <div id="langNote" role="status">Checking the languages in Microsoft Edge…</div>
        <div id="langList"></div>
        <p class="muted">Machine translation can be wrong. Numbers, units, channels, gases and OPUS commands are checked and stay unchanged. Text that fails the check stays in English. Confirmations for real hardware also show the English original.</p>
        <div class="footer"><button class="secondary" id="langOff">Show English</button></div>
      </div>`,
    );
    const box = $("langDialog");
    $("langOff").onclick = async () => {
      choosing++;
      off();
      $("modal").close();
      await api.translate("off", {});
    };
    $("langFind").oninput = () => {
      const find = $("langFind").value.trim().toLowerCase();
      for (const button of all(".lang")) button.hidden = !button.dataset.find.includes(find);
    };
    if (!supported) {
      const reply = await api.translate("languages", {}).catch((e) => ({ ok: false, message: String(e) }));
      if (reply.ok) supported = reply.languages;
      if (box !== $("langDialog")) return;
      if (!reply.ok) {
        $("langNote").textContent = reply.message;
        $("langNote").classList.add("opError");
        return;
      }
    }
    $("langNote").textContent = `${Object.keys(supported).length} languages available`;
    $("langList").innerHTML = cards();
    for (const button of all(".lang")) button.onclick = () => choose(button.dataset.lang);
    $("langFind").focus();
  }
  $("translate").onclick = dialog;
  return {
    on,
    off,
    accept,
    translate,
    restoreSaved: async () => {
      const { language: saved } = await api.translate("saved", {});
      if (saved) on(saved);
    },
    get language() {
      return language;
    },
    get waiting() {
      return queued.size;
    },
    get refused() {
      return [...refused];
    },
  };
})();
