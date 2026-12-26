// Choosing a line marks its sentences, and choosing a sentence marks its lines. Without this script the links
// in each line do the same with a new page.
"use strict";
const lines = [...document.querySelectorAll("article [data-said]")], beside = document.querySelector(".beside");
const sentences = [...(beside?.querySelectorAll("[data-said]") ?? [])];
const numbers = (one) => one.dataset.said.split(" ");

function mark(one, on) {
  one.classList.toggle("on", on);
  for (const link of one.querySelectorAll("a.from, a[aria-label]")) on ? link.setAttribute("aria-current", "true") : link.removeAttribute("aria-current");
}
function choose(one) {
  const again = one.dataset.chosen;
  document.querySelectorAll("article .here").forEach((here) => here.remove());
  for (const each of [...lines, ...sentences]) { mark(each, false); delete each.dataset.chosen; }
  if (again) return;
  one.dataset.chosen = "yes";
  const said = numbers(one), ofLine = lines.includes(one);
  for (const s of sentences) mark(s, said.includes(s.dataset.said));
  for (const l of lines) mark(l, ofLine ? l === one : numbers(l).includes(said[0]));
  if (ofLine) {
    const here = document.createElement("span"), title = document.createElement("b");
    here.className = "here";
    title.textContent = "From the account";
    here.append(title, said.map((n) => sentences[n - 1]?.querySelector("span").textContent ?? "").join(" "));
    (one.classList.contains("said") ? one.closest(".account") : one).append(here);
    const first = sentences[said[0] - 1], box = beside.getBoundingClientRect(), at = first?.getBoundingClientRect();
    if (at && (at.top < box.top || at.bottom > box.bottom)) beside.scrollTop += at.top - box.top - 80;
  } else {
    const first = lines.find((l) => l.classList.contains("on") && l.offsetParent);
    const at = first?.getBoundingClientRect();
    if (at && (at.top < 0 || at.bottom > innerHeight)) first.scrollIntoView({ block: "center" });
  }
}
if (sentences.length) for (const one of [...lines, ...sentences]) {
  if (one.classList.contains("on") && location.search.includes(one.id || "sentence=")) one.dataset.chosen = "yes";
  one.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || String(getSelection())) return; // A new tab, or marking words to copy
    if (event.target.closest(".here")) return;
    event.preventDefault();
    choose(one);
  });
}
if (location.hash === "#print") addEventListener("load", () => print());
