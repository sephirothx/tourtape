// Keeps the Missing page where it is while its list is replaced. A browser scrolls to the song that
// was tapped last when htmx puts its checkbox into the new list.
(() => {
  let top = 0;
  document.addEventListener("htmx:beforeSwap", () => { top = scrollY; });
  document.addEventListener("htmx:afterSwap", () => { scrollTo({ top, behavior: "instant" }); });
})();
