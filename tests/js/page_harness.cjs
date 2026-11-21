// Runs src/agent_desk/displays/virtual/page.js against a tiny fake DOM and prints what happened
// as JSON. Used by tests/test_web_page_behavior.py. No dependency: only Node's own `vm`.
"use strict";
const fs = require("fs");
const vm = require("vm");

const [scenario, scriptPath, hash = ""] = process.argv.slice(2);

class El {
  constructor(dataset = {}) {
    this.dataset = dataset;
    this.attrs = {};
    this.children = [];
    this.found = {};
    this.listeners = {};
    this.textContent = "";
    this.hidden = false;
    this.disabled = false;
    this.className = "";
    this.src = "";
    this.width = 0;
    this.height = 0;
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  getAttribute(name) { return this.attrs[name]; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  querySelector(selector) { return this.found[selector] || null; }
  emit(type, event = {}) {
    if (type === "click" && this.disabled) return; // a browser never clicks a disabled button
    (this.listeners[type] || []).forEach((fn) => fn(event));
  }
}

class HTMLButtonElement extends El {}

const reason = new El();
reason.hidden = false;
const statusText = new El();
const status = new El({ connected: "Connected", disconnected: "Disconnected", state: "connected" });
status.children = [new El(), statusText];
status.found[".reason"] = reason;
const image = new El();
const figure = new El();
const knobLabel = new El();
const quotaText = new El();
quotaText.textContent = "Q0";  // the sentence the server wrote into the page
let quotaWrites = 0;
Object.defineProperty(quotaText, "textContent", {
  get() { return this._text; },
  set(value) { quotaWrites += 1; this._text = value; },
});
quotaText._text = "Q0";
quotaWrites = 0;
const names = ["key1", "key2", "key3", "knob_ccw", "knob_press", "knob_cw"];
const buttons = names.map((name) => {
  const button = new HTMLButtonElement({ input: name });
  button.disabled = true;
  button.found.kbd = new El();
  button.found[".label"] = new El();
  return button;
});

const fetchCalls = [];
let fetchStatus = 204;
const replaceCalls = [];
const sources = [];
const documentListeners = {};

const sandbox = {
  document: {
    activeElement: null,
    querySelector(selector) {
      if (selector === ".status") return status;
      if (selector === "img.frame") return image;
      if (selector === ".screen") return figure;
      if (selector === ".knob-label") return knobLabel;
      if (selector === ".quota-text") return quotaText;
      const match = /^button\[data-input="(\w+)"\]$/.exec(selector);
      return match ? buttons[names.indexOf(match[1])] : null;
    },
    querySelectorAll(selector) {
      return selector === "button[data-input]" ? buttons : [];
    },
    addEventListener(type, fn) { (documentListeners[type] = documentListeners[type] || []).push(fn); },
  },
  location: { hash, pathname: "/", search: "" },
  history: { replaceState: (...args) => replaceCalls.push(args) },
  EventSource: class {
    constructor(url) { this.url = url; this.listeners = {}; sources.push(this); }
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
    fire(type, event = {}) { (this.listeners[type] || []).forEach((fn) => fn(event)); }
  },
  fetch: async (url, options) => { fetchCalls.push({ url, options }); return { status: fetchStatus }; },
  HTMLButtonElement,
};
sandbox.document.activeElement = null;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(scriptPath, "utf8"), sandbox);

const source = sources[0];
const state = (overrides = {}) => JSON.stringify({
  seq: 7, width: 480, height: 320, knob: "next", quota: "Q0",
  keys: [
    { key: "1", label: "ALLOW", tone: "success", aria: "Key 1: ALLOW", used: true },
    { key: "2", label: "DENY", tone: "destructive", aria: "Key 2: DENY", used: true },
    { key: "3", label: "", tone: "muted", aria: "Key 3: not in use", used: false },
  ],
  ...overrides,
});
const prevented = [];
const key = (k, extra = {}) => documentListeners.keydown.forEach((fn) =>
  fn({ key: k, repeat: false, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false,
    preventDefault() { prevented.push({ key: k, repeat: Boolean(extra.repeat) }); }, ...extra }));
const tick = () => new Promise((resolve) => setImmediate(resolve));
const out = { eventSourceUrl: source.url, replaceCalls };
const view = () => ({
  state: status.dataset.state, text: statusText.textContent, reasonHidden: reason.hidden,
  disabled: Object.fromEntries(buttons.map((b) => [b.dataset.input, b.disabled])),
});

(async () => {
  if (scenario === "initial") {
    out.view = view();
  } else if (scenario === "connect") {
    source.fire("open");
    out.view = view();
  } else if (scenario === "state") {
    source.fire("open");
    source.fire("state", { data: state({ keys: [{ key: "1", label: "ALLOW", tone: 'x" onclick="y', aria: "Key 1: ALLOW", used: true }, ...JSON.parse(state()).keys.slice(1)] }) });
    out.view = view();
    out.image = { src: image.src, width: image.width, height: image.height };
    out.figure = figure.className;
    out.knob = knobLabel.textContent;
    out.keys = buttons.slice(0, 3).map((b) => ({
      aria: b.attrs["aria-label"], kbd: b.found.kbd.textContent, label: b.found[".label"].textContent,
      className: b.className, unused: b.dataset.unused,
    }));
  } else if (scenario === "malformed") {
    source.fire("open");
    let threw = false;
    try { source.fire("state", { data: "not json" }); source.fire("state", { data: "{}" }); } catch (e) { threw = true; }
    out.threw = threw;
    out.view = view();
  } else if (scenario === "quota") {
    source.fire("open");
    out.initial = quotaText.textContent;
    const seen = [];
    for (const sentence of ["Q0", "Q1", "Q1", "Q2", "Q2"]) {
      source.fire("state", { data: state({ quota: sentence }) });
      seen.push(quotaText.textContent);
    }
    out.seen = seen;
    out.writes = quotaWrites;
  } else if (scenario === "click") {
    source.fire("open");
    source.fire("state", { data: state() });
    buttons[0].emit("click");
    buttons[2].emit("click");
    await tick();
    out.calls = fetchCalls.map((c) => ({ url: c.url, method: c.options.method, headers: c.options.headers,
      body: c.options.body, credentials: c.options.credentials, cache: c.options.cache }));
  } else if (scenario === "refused") {
    fetchStatus = 403;
    source.fire("open");
    buttons[0].emit("click");
    await tick();
    out.afterRefusal = view();
    buttons[0].emit("click");
    await tick();
    out.calls = fetchCalls.length;
  } else if (scenario === "disconnect") {
    source.fire("open");
    source.fire("error");
    out.afterError = view();
    buttons[0].emit("click");
    key("1");
    await tick();
    out.callsWhileDown = fetchCalls.length;
    source.fire("open");
    out.afterReconnect = view();
  } else if (scenario === "repeat") {
    source.fire("open");
    source.fire("state", { data: state() });
    key("1");
    for (let n = 0; n < 5; n++) key("1", { repeat: true });
    sandbox.document.activeElement = buttons[0];
    key("Enter", { repeat: true });
    key(" ", { repeat: true });
    out.preventedWhileHeld = prevented.splice(0);
    key("Enter");
    out.preventedOnTap = prevented.splice(0);
    sandbox.document.activeElement = null;
    key("ArrowDown", { repeat: true });
    out.preventedOther = prevented.splice(0);
    await tick();
    out.sent = fetchCalls.map((c) => JSON.parse(c.options.body).input);
  } else if (scenario === "keys") {
    source.fire("open");
    source.fire("state", { data: state() });
    const sent = () => fetchCalls.map((c) => JSON.parse(c.options.body).input);
    for (const k of ["1", "2", "3", "ArrowLeft", "ArrowRight"]) key(k);
    key("Enter");
    sandbox.document.activeElement = buttons[0];
    key("Enter");
    sandbox.document.activeElement = null;
    key("x"); key("1", { ctrlKey: true }); key("1", { metaKey: true }); key("1", { altKey: true });
    key("1", { shiftKey: true }); key("1", { repeat: true });
    await tick();
    out.sent = sent();
  }
  console.log(JSON.stringify(out));
})();
