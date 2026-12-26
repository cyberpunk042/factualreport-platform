// What this browser remembers, and only if the person ticked the box: drafts, and which reports are theirs.
// It stays in the browser. Nothing here is ever sent. Without this script the box is not shown.
"use strict";
document.documentElement.classList.add("js");
const main = document.querySelector("main");
const own = main.dataset.own;

const KEY = "factualreport";
function read() {
  try { return { drafts: {}, reports: [], ...JSON.parse(localStorage.getItem(KEY)) }; } catch { return { drafts: {}, reports: [] }; }
}
function change(how) { // False: this browser does not let us keep anything
  try {
    const all = read();
    how(all);
    if (all.on || all.reports.length || Object.keys(all.drafts).length) localStorage.setItem(KEY, JSON.stringify(all));
    else localStorage.removeItem(KEY);
    return true;
  } catch { return false; }
}
const day = (at) => new Date(at).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
const listed = (reference) => read().reports.find((r) => r.reference === reference);
const add = (all, reference) => {
  if (!all.reports.some((r) => r.reference === reference)) all.reports.unshift({ reference, at: Date.now(), name: "" });
};
const nameOf = (r) => r.name || `Report of ${day(r.at)}`;
function button(words, kind, press) {
  const made = document.createElement("button");
  made.type = "button";
  made.className = kind;
  made.textContent = words;
  made.addEventListener("click", press);
  return made;
}

// The views of a report can be wider than a phone: show the one that is open
const tab = document.querySelector(".tabs [aria-current]");
const intoSight = () => { if (tab) tab.parentElement.scrollLeft = tab.offsetLeft - tab.parentElement.offsetLeft - 16; };
intoSight();
document.fonts?.ready.then(intoSight); // Our own font is wider than the one that stands in for it

// -- Leave quickly. No page of ours stays behind the new one's back button
document.getElementById("leave")?.addEventListener("click", (event) => {
  event.preventDefault();
  main.hidden = true;
  location.replace(event.currentTarget.href);
});

// -- Writing
const form = document.getElementById("write");
if (form) {
  const text = form.elements.text, key = form.elements.revises.value, box = document.querySelector("#remember input");
  const note = document.getElementById("draft"), count = document.getElementById("count");
  const tell = () => {
    const words = text.value.trim().split(/\s+/).filter(Boolean).length;
    count.textContent = words === 1 ? "1 word" : `${words.toLocaleString("en")} words`;
  };
  const keep = () => box.checked && change((all) => {
    if (text.value.trim()) all.drafts[key] = { text: text.value, at: Date.now() };
    else delete all.drafts[key];
  });
  const drop = () => { change((all) => delete all.drafts[key]); note.hidden = true; };
  const now = read(), draft = now.drafts[key];
  box.checked = Boolean(now.on);
  if (change((all) => delete all.sent)) document.getElementById("remember").hidden = false;
  if (draft && draft.text !== text.value) {
    const fill = () => {
      const before = text.value;
      text.value = draft.text;
      tell();
      note.replaceChildren(`This is your draft of ${day(draft.at)}. `,
        button("Delete the draft", "plain", () => { drop(); text.value = before; tell(); text.focus(); }));
    };
    if (text.value.trim()) note.replaceChildren(`This browser has a draft of ${day(draft.at)}. `, button("Go on with the draft", "plain", fill));
    else fill();
    note.hidden = false;
  }
  tell();
  let later;
  text.addEventListener("input", () => { tell(); clearTimeout(later); later = setTimeout(keep, 400); });
  addEventListener("pagehide", () => { if (later) { clearTimeout(later); keep(); } });
  box.addEventListener("change", () => {
    change((all) => { if (box.checked) all.on = true; else { delete all.on; delete all.drafts[key]; } });
    keep();
  });
  form.addEventListener("submit", () => {
    clearTimeout(later);
    later = null;
    keep();
    // Signing in can come first. The next page about a report of one's own is the one that this text became
    if (box.checked) change((all) => { all.sent = { key }; });
  });
}

// -- A report of one's own
if (own) {
  const { sent } = read();
  if (sent && (!sent.key || sent.key === own)) change((all) => { add(all, own); delete all.drafts[sent.key]; delete all.sent; });
  const title = document.getElementById("name"), entry = listed(own);
  if (title && entry?.name) { title.textContent = entry.name; document.title = `${entry.name} · FactualReport`; }
  const place = document.getElementById("listed");
  if (place?.tagName === "SPAN") place.hidden = !entry;
  else if (place) {
    const [status, press] = [place.querySelector("[role=status]"), place.querySelector("button")];
    const show = () => {
      const there = listed(own);
      status.textContent = there ? "This report is listed under “My reports”. Whoever uses this browser can open it."
        : "Put this report on the list “My reports”. Do not do it on a computer that others use.";
      press.textContent = there ? "Take off the list" : "Remember it";
    };
    press.addEventListener("click", () => {
      change((all) => { if (listed(own)) all.reports = all.reports.filter((r) => r.reference !== own); else add(all, own); });
      show();
    });
    show();
    place.hidden = false;
  }
}

// -- Deleting. The list forgets a report only once it is really gone
const goodbye = document.getElementById("delete");
goodbye?.addEventListener("submit", () => {
  const reference = goodbye.dataset.reference;
  if (listed(reference) || read().drafts[reference]) change((all) => { all.deleting = reference; });
});
if ("deleted" in main.dataset && read().deleting) change((all) => {
  all.reports = all.reports.filter((r) => r.reference !== all.deleting);
  delete all.drafts[all.deleting];
  delete all.deleting;
});

// -- My reports
if ("list" in main.dataset) {
  const list = document.getElementById("reports"), none = document.getElementById("none"), forget = document.getElementById("forget");
  const row = (title, about, address, more) => {
    const li = document.createElement("li"), what = document.createElement("div"), b = document.createElement("b"), span = document.createElement("span");
    const open = document.createElement("a");
    what.className = "what";
    b.textContent = title;
    span.textContent = about;
    what.append(b, span);
    open.className = "button";
    open.href = address;
    open.textContent = "Open";
    open.setAttribute("aria-label", `Open ${title}`);
    li.append(what, open, ...more);
    list.append(li);
    return what;
  };
  const show = () => {
    const all = read();
    list.replaceChildren();
    for (const [key, draft] of Object.entries(all.drafts)) {
      const of = all.reports.find((r) => r.reference === key);
      row(key ? `Changes to ${of ? nameOf(of) : "a report"}` : "Draft", `Not sent. “${draft.text.trim().slice(0, 60)}…”`,
        key ? `/r/${key}/revise` : "/write", [button("Delete", "plain", () => { change((a) => delete a.drafts[key]); show(); })]);
    }
    for (const r of all.reports) {
      const rename = button("Name it", "plain", () => {
        const field = document.createElement("input"), save = button("Save the name", "", () => {
          change((a) => { a.reports.find((x) => x.reference === r.reference).name = field.value.trim(); });
          show();
        });
        field.className = "field";
        field.maxLength = 80;
        field.value = r.name;
        field.setAttribute("aria-label", "A name for this report, only in this browser");
        field.addEventListener("keydown", (e) => { if (e.key === "Enter") save.click(); });
        const line = document.createElement("div");
        line.className = "inline";
        line.append(field, save);
        what.replaceChildren(line);
        rename.remove();
        field.focus();
      });
      const what = row(nameOf(r), r.name ? `Listed since ${day(r.at)}` : "", `/r/${r.reference}`, [rename,
        button("Take off this list", "plain", () => { change((a) => { a.reports = a.reports.filter((x) => x.reference !== r.reference); }); show(); })]);
    }
    list.hidden = !list.children.length;
    none.hidden = !list.hidden;
    forget.hidden = list.hidden && !all.on;
  };
  forget.querySelector("button").addEventListener("click", () => {
    if (!confirm("Forget every draft and report in this browser? The reports themselves stay, and only their addresses open them.")) return;
    try { localStorage.removeItem(KEY); } catch { /* Then there was nothing */ }
    show();
  });
  show();
}
