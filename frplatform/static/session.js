// While somebody writes, the session stays alive: at most one message in five minutes.
"use strict";
const form = document.querySelector("main form");
let last = Date.now();
form.addEventListener("input", () => {
  if (Date.now() - last < 5 * 60 * 1000) return;
  last = Date.now();
  // If this fails nothing is lost: the text is kept, and the person signs in once more
  fetch("/session", { method: "POST" }).catch(() => {});
});
