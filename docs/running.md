# Running Tourtape

To install it, see [Getting started](getting-started.md).

## Options

The options are for running it without a container. The image already sets the data folder (`/data`), the host and the port, and takes the variables.

| Option | Variable | Default |
|---|---|---|
| `--data` | `TOURTAPE_DATA` | `data`, in the current folder |
| `--host` | `TOURTAPE_HOST` | `127.0.0.1`, so only this computer |
| `--port` | `TOURTAPE_PORT` | `8788` |
| `--hostnames` | `TOURTAPE_HOSTNAMES` | none; see [Names and https](#names-and-https) |

`TZ`, such as `Europe/Zurich`, sets the time zone of the scheduled checks and of the times on the pages. Without it, the computer's own time zone counts.

Tourtape is meant for a home network and Tailscale, not for the public internet.

## Data

All data is in the one data folder: `tourtape.db` (settings, artists, tours, the Plex token, the setlist.fm key and the Lidarr key, so keep it private) and `pictures/` (copies that Tourtape fetches again when they are gone).

## Sign in

**Go through setup right after the first start.** Until you have chosen your music library, anyone who can open Tourtape can set it up for themselves. After that, every page needs you to sign in.

You choose between a Tourtape password, your Plex account, or either one. Only the Plex account that connected Tourtape is accepted, not those of people you share Plex with. Until you choose, that account is the way in.

- **Change it** under Settings, Security. Saving a new method or password signs out every other browser.
- **Connecting Tourtape to another Plex account** makes that account the accepted one, and signs out every other browser.
- **When Plex is down** you can't sign in with Plex, but browsers that are signed in stay so. A password works anyway.
- A sign-in lasts 90 days. After five wrong passwords, a device has to wait before each new attempt, up to 15 minutes.
- Approve a Plex sign-in for Tourtape only if you started it yourself. It lets in the browser that asked.

## Locked out

Tourtape can keep running. In a container, the command is:

```sh
docker exec tourtape python -m tourtape reset-sign-in
```

Use the name of your container, which is `Tourtape` on Unraid. Without a container, run this on the computer that runs Tourtape, with the same `--data` or `TOURTAPE_DATA`, and as the same user:

```sh
.venv/bin/python -m tourtape reset-sign-in
```

1. It signs out every browser, removes the method and the password, and prints a code. Your artists, the connection and everything else stay.
2. Open Tourtape and sign in with the code. It works once and doesn't need Plex.
3. Choose how to sign in from now on.

If you lose the code, run the command again.

## Names and https

Tourtape answers to IP addresses, names without a dot such as `tower`, and names that end in `.local`, `.lan`, `.home`, `.home.arpa`, `.internal`, `.localdomain`, `.localhost` or `.ts.net`. List any other name in `TOURTAPE_HOSTNAMES`, separated by commas, such as `tourtape.example.com`. This keeps websites from reaching Tourtape through your browser by pointing their own name at its address.

Over plain http, others on the same network could read your password and session, so prefer https (such as `tailscale serve`) where you don't trust the network. Behind a reverse proxy:

- It must pass on the `Host` header as the browser sent it, including the port if there is one. Otherwise every change is refused.
- Cookies are marked `Secure` whenever the browser uses https. This needs no setting.
- If the proxy runs on another computer or in another container, or if Tourtape itself runs in a container, set `FORWARDED_ALLOW_IPS` to the proxy's address as Tourtape sees it. The [guide for Unraid](unraid.md#tailscale-or-a-reverse-proxy) says how to find it. Otherwise all devices share one count of wrong passwords, and one limit of 20 unfinished Plex sign-ins. Never set it to `*`.
- It must set `X-Forwarded-For` to the visitor's address, or append that address to it. If it passes on what the visitor sent, a visitor can avoid the wait after wrong passwords by making up addresses.
