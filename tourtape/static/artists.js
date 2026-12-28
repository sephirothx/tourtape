// Keeps the Artists page steady while its list is replaced.
(() => {
  const form = document.getElementById("find");
  const found = document.getElementById("found");
  let hadFocus = false;

  found.addEventListener("htmx:beforeSwap", () => {
    hadFocus = found.contains(document.activeElement);
  });

  found.addEventListener("htmx:afterSwap", () => {
    // htmx gives focus back to an element with the same id. That one can be gone, such as the
    // switch of an artist who no longer fits the filter.
    if (hadFocus && !found.contains(document.activeElement)) found.focus({ preventScroll: true });
    hadFocus = false;

    const list = document.getElementById("artists");
    const wanted = new FormData(form);
    if (list.dataset.search !== wanted.get("search") || list.dataset.show !== wanted.get("show")) {
      htmx.trigger(form, "submit"); // This list answers an earlier search.
    } else {
      // So that coming back to this page or loading it again shows the same list.
      history.replaceState(history.state, "", `${form.getAttribute("action")}?${new URLSearchParams(wanted)}`);
    }
  });
})();
