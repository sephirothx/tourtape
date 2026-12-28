// Collapses the sidebar and remembers it, and brings the current link into sight. Loaded before the page is drawn, so nothing jumps.
(() => {
  const root = document.documentElement;
  const KEY = "sidebar-collapsed";
  root.classList.toggle("collapsed", localStorage.getItem(KEY) === "yes");

  document.addEventListener("DOMContentLoaded", () => {
    // On a narrow screen a row of links scrolls sideways, and the current one can be out of sight.
    for (const current of document.querySelectorAll("nav [aria-current]")) {
      const [link, nav] = [current, current.closest("nav")].map((e) => e.getBoundingClientRect());
      current.closest("nav").scrollLeft += link.left + link.width / 2 - nav.left - nav.width / 2;
    }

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
