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

// Your choices, whose list changes in place.
(() => {
  let hadFocus = false;
  const choices = () => document.getElementById("choices");
  if (!choices()) return;

  document.addEventListener("htmx:beforeSwap", () => {
    hadFocus = choices().contains(document.activeElement);
  });
  document.addEventListener("htmx:afterSwap", () => {
    // The button that was pressed is gone.
    if (hadFocus && !choices().contains(document.activeElement)) choices().focus({ preventScroll: true });
    hadFocus = false;
  });
  // It couldn't be done, so the page may be an old one.
  document.addEventListener("htmx:responseError", (event) => {
    if (event.detail.requestConfig.verb === "post") location.reload();
  });
})();
