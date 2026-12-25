// Moves the progress along. Without this script the page reloads itself.
const box = document.getElementById("progress");
async function look() {
  try {
    const answer = await fetch(box.dataset.url);
    if (answer.status === 204) return location.reload();
    if (answer.ok) {
      const now = await answer.text();
      if (now.trim() !== box.innerHTML.trim()) box.innerHTML = now; // Made and escaped by our own server
    }
  } catch { /* Offline for a moment: look again */ }
  setTimeout(look, 1000);
}
setTimeout(look, 1000);
