// The settings found by the search. Choosing one shows the tabs again.
(() => {
  const search = document.getElementById("search");
  const results = document.getElementById("results");

  results.addEventListener("click", (event) => {
    if (!event.target.closest("a") || event.ctrlKey || event.metaKey || event.shiftKey) return;
    // The setting can be on this very page, which then isn't loaded again.
    results.replaceChildren();
    search.value = "";
  });
})();
