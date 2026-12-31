// Plays the tour playlist in Plexamp on this computer, without leaving the page. Plexamp allows
// other pages to ask. The link itself would open a tab with nothing but Plexamp's answer.
document.addEventListener("click", async (event) => {
  const link = event.target.closest("a.for-computer");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  if (link.ariaBusy === "true") return;

  hide();
  link.ariaBusy = "true";
  try {
    const answer = await fetch(link.href, {
      credentials: "omit",
      referrerPolicy: "no-referrer",
      signal: AbortSignal.timeout(5000),
    });
    if (!answer.ok) throw new Error(answer.status);
  } catch {
    show(
      "Plexamp didn't answer. Open it on this computer, check that Remote Control is on in its " +
        "settings, and try again.",
      link.id,
    );
  } finally {
    link.ariaBusy = null;
  }
});

function hide() {
  document.getElementById("plexamp-says").replaceChildren();
}

function show(text, pressed) {
  const says = document.createElement("p");
  says.textContent = text;
  const close = document.createElement("button");
  close.textContent = "Close";
  close.addEventListener("click", () => {
    hide();
    document.getElementById(pressed)?.focus(); // The page may have replaced the link meanwhile.
  });
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.append(says, close);
  document.getElementById("plexamp-says").replaceChildren(toast);
}
