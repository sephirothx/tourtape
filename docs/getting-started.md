# Getting started

## What you need

- A Plex Media Server with a music library.
- A free [setlist.fm key](https://www.setlist.fm/settings/api).
- A computer that stays on. The image is for x86-64 and, [from the first version after 0.1.0](running.md#versions), for 64-bit ARM, such as a Raspberry Pi with a 64-bit system.
- Lidarr, if you want missing albums added. It is optional.

Tourtape is meant for a home network or Tailscale, not for the public internet.

## 1. Install

### Unraid

Follow the [guide for Unraid](unraid.md), which also covers updates and backups. Then go on with [setup](#2-set-it-up-right-away).

### Docker

Put in your own time zone:

```sh
docker run -d --name tourtape --restart unless-stopped \
  -p 8788:8788 -v tourtape:/data -e TZ=Europe/Zurich \
  ghcr.io/sephirothx/tourtape:latest
```

Everything that Tourtape keeps is in the volume `tourtape`. To use a folder instead, give it to user 99 and group 100, which Tourtape runs as.

**To update**, run these, and then the command above again:

```sh
docker pull ghcr.io/sephirothx/tourtape:latest
docker rm -f tourtape
```

[Versions](running.md#versions) says what is new, which images there are, and how to go back.

### Without a container

You need Python 3.14. In a copy of this repository, once:

```sh
python3.14 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.txt
```

Then start it:

```sh
.venv/bin/python -m tourtape
```

Only this computer can open it, unless you change the [options](running.md#options).

## 2. Set it up right away

**Until setup has a music library, anyone on your network could set Tourtape up for themselves.** So open `http://your-server:8788` now, with the name or address of your server, or `http://localhost:8788` on the same computer.

The wizard asks for Plex, the setlist.fm key, Lidarr, how you want to sign in, and your first artists.

## 3. Play a tour

When you finish the wizard, the first check starts. As soon as an artist's tour is read, press **Play in Plexamp** on the artist's page, or look for the playlist in Plex.

From then on, a check every day keeps the playlists up to date, or as often as you choose. [Using Tourtape](using.md) explains the rest.
