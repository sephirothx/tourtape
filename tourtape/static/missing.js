// Keeps the Missing page where it is while its list is replaced. A browser scrolls to the song that
// was tapped last when htmx puts its checkbox into the new list. One without moveBefore, such as
// Safari, also takes the keyboard's focus away from that checkbox.
(() => {
  let top = 0;
  let focused = "";
  document.addEventListener("htmx:beforeSwap", () => {
    top = scrollY;
    focused = document.activeElement?.id;
  });
  document.addEventListener("htmx:afterSwap", () => {
    if (focused && document.activeElement === document.body) document.getElementById(focused)?.focus({ preventScroll: true });
    if (scrollY !== top) scrollTo({ top, behavior: "instant" }); // It would stop a smooth scroll.
  });
})();

// The message with Undo. It goes away by itself, but not while it is pointed at or has the focus.
(() => {
  const STAYS = 10_000;
  const place = document.getElementById("undo");
  if (!place) return; // The page to add albums has none.
  let timer;
  let byKeyboard = false;

  const isPost = (event) => event.detail.requestConfig?.verb === "post";
  // After a tap, a touchscreen keeps saying that it is pointed at.
  const inUse = matchMedia("(hover: hover)").matches ? ":hover, :focus-within" : ":focus-within";
  function start() {
    clearTimeout(timer);
    timer = setTimeout(() => { if (!place.matches(inUse)) place.replaceChildren(); }, STAYS);
  }

  for (const kind of ["pointerleave", "focusout"]) place.addEventListener(kind, start);
  if (place.firstElementChild) start();

  document.addEventListener("htmx:beforeSwap", (event) => {
    if (isPost(event)) byKeyboard = !!document.activeElement?.matches("main :focus-visible");
  });
  document.addEventListener("htmx:afterSwap", (event) => {
    if (!isPost(event)) return;
    start();
    // The button that was pressed is gone.
    if (byKeyboard) (place.querySelector("button") ?? document.getElementById("main")).focus({ preventScroll: true });
    byKeyboard = false;
  });

  place.addEventListener("click", (event) => {
    if (!event.target.closest(".close")) return;
    event.preventDefault();
    place.replaceChildren();
    document.getElementById("main").focus({ preventScroll: true });
  });

  // It couldn't be done, so the page may be an old one.
  document.addEventListener("htmx:responseError", (event) => { if (isPost(event)) location.reload(); });
})();

// The choice of albums to add: a pop-up on the Missing page, or a page of its own.
(() => {
  const popUp = document.getElementById("pop-up");

  function prepare(form) {
    const albums = [...form.querySelectorAll("[name=album]")];
    const all = form.querySelector(".select-all input");
    const everything = [...form.querySelectorAll("[name=everything]")];
    const button = form.querySelector("button.main");
    const show = () => {
      for (const box of everything) {
        // It comes along with an album by the same artist.
        box.disabled = !albums.some((album) => album.checked && album.dataset.artist === box.value);
        if (box.disabled) box.checked = false; // Select All must not bring it back.
      }
      const ticked = albums.filter((album) => album.checked).length;
      if (all) {
        all.checked = ticked === albums.length;
        all.indeterminate = ticked > 0 && !all.checked;
      }
      button.disabled = !ticked;
      button.textContent = ticked ? `Add ${ticked} album${ticked === 1 ? "" : "s"}` : "Add albums";
    };
    if (!albums.length) return;
    if (all) {
      all.closest("label").hidden = false;
      all.addEventListener("change", () => {
        for (const album of albums) album.checked = all.checked;
        show();
      });
    }
    for (const album of albums) album.addEventListener("change", show);
    show();
  }

  const onPage = document.querySelector("main .add-albums");
  if (onPage) prepare(onPage);
  if (!popUp?.showModal) return; // The links lead to the page then.

  const refresh = () => htmx.ajax("GET", "/missing/list", { target: "#missing", swap: "outerHTML" });
  let opener = ""; // The ID of the link. The list may have been replaced since.
  let newest = 0; // Closing the pop-up counts too, so that an older answer can't change a new one.

  // Puts the answer into the pop-up. If that fails, the browser goes on with the Missing page.
  async function ask(address, options) {
    const number = ++newest;
    let answer;
    try {
      answer = await fetch(address, { ...options, headers: { "HX-Request": "true" } });
    } catch {
      return location.assign("/missing");
    }
    const elsewhere = answer.headers.get("HX-Redirect");
    if (elsewhere) return location.assign(elsewhere);
    const isOld = number !== newest;
    if (answer.status === 204) {
      if (!isOld) popUp.close();
      return refresh();
    }
    if (isOld) return;
    if (!answer.ok && answer.status !== 409) return location.assign("/missing");
    const part = await answer.text();
    if (number !== newest) return;
    popUp.innerHTML = part;
    prepare(popUp.querySelector("form"));
    if (!popUp.open) popUp.showModal();
    popUp.querySelector(".problem")?.focus();
  }

  popUp.addEventListener("close", () => {
    newest++;
    document.getElementById(opener)?.focus({ preventScroll: true });
  });

  document.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-pop-up]");
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    opener = link.id;
    ask(link.href);
  });

  popUp.addEventListener("click", (event) => {
    // The form fills the pop-up, so a click on the pop-up itself is one next to it.
    if (event.target !== popUp && !event.target.closest(".close")) return;
    event.preventDefault();
    popUp.close();
  });

  popUp.addEventListener("submit", (event) => {
    event.preventDefault();
    const form = event.target;
    const button = form.querySelector("button.main");
    const body = new URLSearchParams(new FormData(form));
    button.disabled = true;
    button.textContent = "Asking Lidarr…";
    ask(form.action, { method: "POST", body });
  });
})();
