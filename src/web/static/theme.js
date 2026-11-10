// Applies the saved theme before the page paints, and handles the theme picker on the settings page.
(() => {
  const KEY = "tailrd-theme";
  const root = document.documentElement;
  const read = () => {
    try { return localStorage.getItem(KEY) || "system"; } catch (_) { return "system"; }
  };
  const apply = (value) => {
    if (value === "light" || value === "dark") root.setAttribute("data-theme", value);
    else root.removeAttribute("data-theme");
  };
  apply(read());

  const sync = () => {
    const select = document.querySelector("[data-theme-select]");
    if (select) select.value = read();
  };
  document.addEventListener("DOMContentLoaded", sync);
  document.addEventListener("change", (ev) => {
    const select = ev.target;
    if (!(select instanceof HTMLSelectElement) || !select.hasAttribute("data-theme-select")) return;
    try { localStorage.setItem(KEY, select.value); } catch (_) { /* private mode: not saved */ }
    apply(select.value);
  });
})();
