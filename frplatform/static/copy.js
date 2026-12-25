// A button beside each address, to copy it. Without this script it can be marked and copied by hand.
"use strict";
for (const code of document.querySelectorAll(".reference code")) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "plain";
  button.textContent = "Copy";
  button.setAttribute("aria-label", "Copy the address");
  const said = document.createElement("span");
  said.setAttribute("role", "status");
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(code.textContent);
      said.textContent = "Copied";
    } catch {
      getSelection().selectAllChildren(code);
      said.textContent = "Marked. Please copy it with your keyboard";
    }
  });
  code.after(" ", button, said);
}
