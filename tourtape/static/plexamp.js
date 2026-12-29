// Plays the tour playlist in Plexamp on this computer, without leaving the page. Plexamp allows
// other pages to ask. The link itself would open a tab with nothing but Plexamp's answer.
document.addEventListener("click", async (event) => {
  const link = event.target.closest("a.for-computer");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();

  // The note is looked up each time, because the page replaces its parts now and then.
  const say = (text) => {
    const note = document.querySelector("p.for-computer");
    if (note) note.textContent = text;
  };
  say("Asking Plexamp…");
  try {
    const answer = await fetch(link.href, {
      credentials: "omit",
      referrerPolicy: "no-referrer",
      signal: AbortSignal.timeout(5000),
    });
    if (!answer.ok) throw new Error(answer.status);
    say("Plexamp is starting the playlist.");
  } catch {
    say(
      "Plexamp didn't answer. Open it on this computer, check that Remote Control is on in its " +
        "settings, and try again.",
    );
  }
});
