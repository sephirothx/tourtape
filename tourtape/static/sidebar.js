// Collapses the sidebar and remembers it. Loaded before the page is drawn, so nothing jumps.
(() => {
  const root = document.documentElement;
  const KEY = "sidebar-collapsed";
  root.classList.toggle("collapsed", localStorage.getItem(KEY) === "yes");

  document.addEventListener("DOMContentLoaded", () => {
    const button = document.querySelector(".sidebar .collapse");
    if (!button) return; // Signed out, so there is no sidebar.
    const show = () => {
      const collapsed = root.classList.contains("collapsed");
      button.setAttribute("aria-pressed", collapsed);
      button.title = collapsed ? "Expand" : "Collapse";
    };
    button.addEventListener("click", () => {
      const collapsed = root.classList.toggle("collapsed");
      localStorage.setItem(KEY, collapsed ? "yes" : "no");
      show();
    });
    show();
  });
})();
