// The virtual display page. No framework, no storage, no HTML built from text: the DOM is only
// ever changed with textContent, setAttribute and className, and every visible string comes from
// the page's own data- attributes or from the event stream (both written by the server).
"use strict";

(() => {
  const status = document.querySelector(".status");
  const statusText = status.children[1];
  const reason = status.querySelector(".reason");
  const image = document.querySelector("img.frame");
  const figure = document.querySelector(".screen");
  const knobLabel = document.querySelector(".knob-label");
  const quotaText = document.querySelector(".quota-text");
  const buttons = [...document.querySelectorAll("button[data-input]")];
  const keyButtons = ["key1", "key2", "key3"].map((name) =>
    document.querySelector('button[data-input="' + name + '"]'),
  );
  const TONES = ["success", "destructive", "muted"];

  // The token arrives in the URL fragment, which no server and no Referer ever sees. Take it,
  // take it out of the address bar, and keep it in memory only.
  let token = null;
  const found = /(?:^|&)token=([A-Za-z0-9_-]+)(?:&|$)/.exec(location.hash.slice(1));
  if (found) {
    token = found[1];
    history.replaceState(null, "", location.pathname + location.search);
  }

  let connected = false;

  function render() {
    status.dataset.state = connected ? "connected" : "disconnected";
    statusText.textContent = connected ? status.dataset.connected : status.dataset.disconnected;
    // read-only is simply "no token": there is no second flag to fall out of step with it
    const readOnly = token === null;
    reason.hidden = !(connected && readOnly);
    const enabled = connected && !readOnly;
    for (const button of buttons) {
      button.disabled = !enabled || button.dataset.unused === "true";
    }
  }

  function apply(state) {
    image.src = "frame.png?seq=" + Number(state.seq);
    image.width = Number(state.width);
    image.height = Number(state.height);
    figure.className = "screen is-" + (state.width >= state.height ? "landscape" : "portrait");
    state.keys.forEach((slot, index) => {
      const button = keyButtons[index];
      const tone = TONES.includes(slot.tone) ? slot.tone : "muted";
      button.setAttribute("aria-label", String(slot.aria));
      button.querySelector("kbd").textContent = String(slot.key);
      button.querySelector(".label").textContent = String(slot.label);
      button.className = slot.used ? "key tone-" + tone : "key";
      button.dataset.unused = slot.used ? "false" : "true";
    });
    knobLabel.textContent = String(state.knob);
    // only when it differs: a screen reader hears each change once, not every new frame
    const quota = String(state.quota);
    if (quotaText.textContent !== quota) quotaText.textContent = quota;
    render();
  }

  async function send(input) {
    if (!connected || token === null) return;
    try {
      const response = await fetch("action", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Agent-Desk-Token": token },
        body: JSON.stringify({ input }),
        credentials: "omit",
        cache: "no-store",
      });
      if (response.status === 403) {
        // the token is from another run of the daemon: this tab can only watch now
        token = null;
        render();
      }
    } catch (error) {
      // the stream's error event already shows the disconnected state
    }
  }

  for (const button of buttons) {
    button.addEventListener("click", () => send(button.dataset.input));
  }

  const SHORTCUTS = {
    1: "key1",
    2: "key2",
    3: "key3",
    ArrowLeft: "knob_ccw",
    Enter: "knob_press",
    ArrowRight: "knob_cw",
  };
  document.addEventListener("keydown", (event) => {
    // a held key is never an input, and a held Enter or space must not click a focused button
    // again and again (the browser fires one click per repeat)
    if (event.repeat) {
      if (event.key === "Enter" || event.key === " ") event.preventDefault();
      return;
    }
    if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    const input = SHORTCUTS[event.key];
    if (!input) return;
    // a focused button already handles Enter itself: do not send it twice
    if (event.key === "Enter" && document.activeElement instanceof HTMLButtonElement) return;
    event.preventDefault();
    send(input);
  });

  // The browser reconnects an event stream by itself, after the `retry` the server sent.
  const source = new EventSource("events");
  source.addEventListener("open", () => {
    connected = true;
    render();
  });
  source.addEventListener("error", () => {
    connected = false;
    render();
  });
  source.addEventListener("state", (event) => {
    try {
      apply(JSON.parse(event.data));
    } catch (error) {
      // a malformed event is ignored: the next one replaces it
    }
  });

  render();
})();
