"use strict";
// Follows a running task on its page. It only adds text to the page; every action is a form.
const log = document.getElementById("transcript");
const link = document.getElementById("review-link");
if (log && log.dataset.stream) {
  const task = log.dataset.task;
  const hidden = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}\p{Zl}\p{Zp}]|(?! )\p{Zs}|\\/gu;
  const named = { "\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t" };

  // Shows hiding characters the way the server does, so what you read is what is there.
  const shown = (text, layout) =>
    String(text).replace(hidden, (c) => {
      if (layout && (c === "\n" || c === "\t" || c === "\\")) {
        return c;
      }
      const code = c.codePointAt(0).toString(16).toUpperCase().padStart(4, "0");
      return named[c] || "\\u{" + code + "}";
    });

  const add = (who, text, tool, review) => {
    const entry = document.createElement("div");
    entry.className = tool ? "entry tool" : "entry";
    const label = document.createElement("p");
    label.className = "who";
    label.textContent = shown(who);
    const body = document.createElement("pre");
    body.textContent = shown(text, true); // entries keep their layout, as the terminal prints it
    entry.append(label, body);
    if (review && link) {
      entry.append(link.content.cloneNode(true)); // the page's own fixed link, never one built here
    }
    log.append(entry);
    // Motion is loaded after this script, so it is looked for when an entry arrives.
    if (window.Motion && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      window.Motion.animate(entry, { opacity: [0, 1], y: [8, 0] }, { duration: 0.18 });
    }
  };

  const source = new EventSource(log.dataset.stream);

  // The page's own fixed notice is only shown or hidden; nothing from the stream is put in it.
  const lost = document.getElementById("lost");
  source.onerror = () => {
    if (lost) {
      lost.hidden = false;
    }
  };
  source.onopen = () => {
    if (lost) {
      lost.hidden = true;
    }
  };

  const on = (kind, show) =>
    source.addEventListener(kind, (event) => {
      const data = JSON.parse(event.data);
      if (data.task === task) {
        show(data);
      }
    });

  // The page is read again: it holds the whole transcript as the server keeps it.
  const again = () => {
    source.close();
    window.location.reload();
  };

  on("model_text", (d) => add("AgentOS", d.text, false));
  on("tool_started", (d) => add("Tool " + d.tool, d.summary, true));
  on("tool_finished", (d) => add(d.tool + (d.ok ? " finished" : " failed"), d.brief, true));
  on("approval_asked", (d) => add("Approval needed for " + d.tool, d.summary + "\n" + d.reason, false, true));
  on("approval_answered", (d) => add("Approval " + d.answer, d.comment || "", false));
  on("task_finished", again);
  // The server cannot replay what was missed.
  source.addEventListener("reload", again);
}
