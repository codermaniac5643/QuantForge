// Sign in, then go back to the page that sent us here (only a path on this server).
const $ = (id) => document.getElementById(id);
function nextPage() {
  const n = new URLSearchParams(location.search).get("next") || "/";
  return n.startsWith("/") && !n.startsWith("//") && !n.includes("\\") ? n : "/";
}
$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = $("username").value.trim(), password = $("password").value;
  if (!username || !password) { show("Enter your username and password."); return; }
  $("go").disabled = true; show("");
  try {
    const r = await fetch("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" },
      credentials: "same-origin", body: JSON.stringify({ username, password }) });
    if (r.ok) { location.replace(nextPage()); return; }
    const data = await r.json().catch(() => ({}));
    show(data.detail || `Sign-in failed (${r.status})`);
    $("password").value = ""; $("password").focus();
  } catch (err) { show("The QuantForge server is not answering. Is `quantforge serve` running?"); }
  $("go").disabled = false;
});
function show(text) { $("msg").textContent = text; $("msg").hidden = !text; }
