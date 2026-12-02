// Runs in <head> before paint (a classic script, not a module) so the page never flashes the wrong theme.
// Saved choice wins; otherwise follow the OS setting.
(function () {
  var t = null;
  try { t = localStorage.getItem("jdia.theme"); } catch (e) { /* storage blocked */ }
  if (t !== "light" && t !== "dark") {
    t = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  document.documentElement.setAttribute("data-theme", t);
})();
