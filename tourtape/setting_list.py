"""Every setting: its words on the pages, and what the search finds it by.

The pages take the name, hint and options of a field from here, and a field that isn't here can't
be shown (see templates/setting.html). So the search knows every setting.
"""

from calendar import day_name
from collections.abc import Iterable
from dataclasses import dataclass, replace

from tourtape.spelling import simple

TABS = {
    "connections": "Connections",
    "playlists": "Playlists",
    "your-choices": "Your choices",
    "missing-songs": "Missing songs",
    "schedule": "Schedule",
    "security": "Security",
    "about": "About",
}


@dataclass(frozen=True)
class Option:
    value: str
    label: str
    hint: str = ""


@dataclass(frozen=True)
class Setting:
    """{server} stands for the name of the media server."""

    id: str
    tab: str | None  # None if it is above the tabs.
    label: str
    hint: str
    words: str  # What else someone may call it.
    options: tuple[Option, ...] = ()

    @property
    def path(self) -> str:
        return f"/settings/{self.tab or next(iter(TABS))}#setting-{self.id}"

    @property
    def place(self) -> str:
        return f"in {TABS[self.tab]}" if self.tab else "at the top of Settings"


SETTINGS = [
    Setting(
        "theme",
        None,
        "Theme",
        "Counts on all your devices, and on the page where you sign in.",
        "dark mode light mode night colours colors appearance look design",
        (
            Option("device", "Same as the device"),
            Option("light", "Light"),
            Option("dark", "Dark"),
        ),
    ),
    Setting(
        "media-server-account",
        "connections",
        "{server} account",
        "Tour playlists belong to this account.",
        "media server user login sign in again token connect",
    ),
    Setting(
        "media-server-server",
        "connections",
        "{server} server",
        "Where your music is.",
        "media server address url host ip port connection",
    ),
    Setting(
        "media-server-library",
        "connections",
        "Music library",
        "The one whose artists you can track.",
        "{server} media server section folder collection",
    ),
    Setting(
        "setlistfm-key",
        "connections",
        "setlist.fm key",
        "A new key can take about a minute to work. Tourtape never shows a saved key.",
        "setlistfm api key apikey token secret tours shows setlists requests limit",
    ),
    Setting(
        "lidarr-address",
        "connections",
        "Lidarr address",
        "With the URL base if Lidarr has one, such as http://tower:8686/lidarr. An https address "
        "needs a certificate that this computer trusts. A self-signed one doesn't work.",
        "url host ip port server connection arr",
    ),
    Setting(
        "lidarr-key",
        "connections",
        "Lidarr API key",
        "In Lidarr under Settings, General. Tourtape never shows a saved key.",
        "apikey token secret connection arr",
    ),
    Setting(
        "other-songs",
        "playlists",
        "Songs outside the typical set",
        "Added after it, most-played first.",
        "other songs rarities extras rare all every played most length tour playlist",
        (Option("include", "Include"), Option("leave_out", "Leave out")),
    ),
    Setting(
        "covers",
        "playlists",
        "Covers",
        "If you only own the original.",
        "cover original artist recording version missing songs",
        (Option("original", "Use the original"), Option("missing", "Count as missing")),
    ),
    Setting(
        "version",
        "playlists",
        "Version",
        "When you own several.",
        "album recording track release date oldest first newest live compilation remaster match",
        (Option("earliest", "Earliest studio album"), Option("latest", "Latest release")),
    ),
    Setting(
        "better-matches",
        "playlists",
        "Better matches",
        "When a better one arrives for a song whose track you chose.",
        "choice own track replace automatic ask upgrade arrives new",
        (Option("ask", "Ask me"), Option("use", "Use them automatically")),
    ),
    Setting(
        "playlist-name",
        "playlists",
        "Playlist name",
        "Used for new tours. {Artist}, {Tour} and {Year} are filled in.",
        "title rename naming format pattern template placeholder",
    ),
    Setting(
        "artists-view",
        "playlists",
        "Show artists as",
        "The Artists page has the same buttons.",
        "view layout grid list look display",
        (Option("cards", "Cards"), Option("table", "Table")),
    ),
    Setting(
        "tour-view",
        "playlists",
        "Show a tour as",
        "The page of each tour has the same buttons.",
        "view layout setlist songs look display",
        (Option("sheet", "Setlist sheet"), Option("table", "Song table")),
    ),
    Setting(
        "song-choices",
        "your-choices",
        "Songs you chose or ignored",
        "These count for a song on every tour of the artist who plays it.",
        "chosen track match override fix ignore ignored hidden undo reset library",
    ),
    Setting(
        "lidarr-mode",
        "missing-songs",
        "Albums of missing songs",
        "Whether Tourtape may ask Lidarr for them.",
        "lidarr download request add album approve turn off disable enable monitor",
        (
            Option("ask", "Ask", "A missing song gets an Add album button if its album is found."),
            Option(
                "off",
                "Off",
                "Missing songs are only listed. Lidarr is only contacted when you test it, "
                "and MusicBrainz never.",
            ),
        ),
    ),
    Setting(
        "scheduled-checks",
        "schedule",
        "Scheduled checks",
        "They look for new shows, and for songs that arrived in your library.",
        "automatic turn off disable enable stop pause update sync refresh",
        (
            Option("on", "On"),
            Option("off", "Off", "Then only Check now looks for new shows."),
        ),
    ),
    Setting(
        "check-interval",
        "schedule",
        "How often",
        "A change starts the count again, with the next day that fits.",
        "schedule scheduled checks interval every daily weekly biweekly monthly day(s) week(s) "
        "weekday frequency cron when update sync refresh automatic",
        tuple(Option(str(number), day) for number, day in enumerate(day_name)),
    ),
    Setting(
        "check-time",
        "schedule",
        "Time of the scheduled checks",
        "If that time has passed today, today doesn't count.",
        "schedule hour clock when cron update sync refresh automatic night",
    ),
    Setting(
        "sign-in",
        "security",
        "Sign in with",
        "How you and nobody else gets in.",
        "password again change password login log in account security authentication method user",
        (
            Option("password", "A Tourtape password", "Also works when {server} is down."),
            Option(
                "media_server",
                "Your {server} account",
                "No extra password, but you can't sign in while {server} is down.",
            ),
            Option("either", "Either one", "The password is your backup."),
        ),
    ),
    Setting(
        "new-versions",
        "about",
        "Look for new versions",
        "Tourtape then asks GitHub, and only tells you. It never updates itself.",
        "update upgrade release newer notify notification changelog about github",
        (Option("off", "Off"), Option("on", "Once a day")),
    ),
]


def settings_for(server: str) -> dict[str, Setting]:
    """All settings by their ID, with the name of the media server in their words."""

    def named(text: str) -> str:
        return text.replace("{server}", server)

    return {
        setting.id: replace(
            setting,
            label=named(setting.label),
            hint=named(setting.hint),
            words=named(setting.words),
            options=tuple(Option(o.value, named(o.label), named(o.hint)) for o in setting.options),
        )
        for setting in SETTINGS
    }


def find(settings: Iterable[Setting], search: str) -> list[Setting]:
    """The settings that have every word of the search somewhere, those in whose name first."""
    wanted = simple(search).split()

    def has_all(*texts: str) -> bool:
        text = simple(" ".join(texts))
        return all(word in text for word in wanted)

    def rank(setting: Setting) -> int | None:
        options = " ".join(f"{option.label} {option.hint}" for option in setting.options)
        tab = TABS.get(setting.tab, "")
        if has_all(setting.label):
            return 0
        if has_all(setting.label, setting.words, tab):
            return 1
        return 2 if has_all(setting.label, setting.words, tab, options, setting.hint) else None

    if not wanted:
        return []
    ranked = [(rank(setting), setting) for setting in settings]
    found = [(place, setting) for place, setting in ranked if place is not None]
    return [setting for _, setting in sorted(found, key=lambda pair: pair[0])]
