// Applies the saved theme before the page paints, and syncs all theme pickers on the page.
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

  const syncAll = () => {
    const current = read();
    document.querySelectorAll("[data-theme-select]").forEach((el) => {
      if (el instanceof HTMLSelectElement) el.value = current;
    });
  };
  document.addEventListener("DOMContentLoaded", syncAll);
  document.addEventListener("tailrd:page-updated", syncAll);
  document.addEventListener("change", (ev) => {
    const select = ev.target;
    if (!(select instanceof HTMLSelectElement) || !select.hasAttribute("data-theme-select")) return;
    try { localStorage.setItem(KEY, select.value); } catch (_) { /* private mode: not saved */ }
    apply(select.value);
    syncAll();
  });
})();
