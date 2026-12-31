# Tourtape on Unraid

One container, one folder with all its data. You need a Plex Media Server with a music library and a free [setlist.fm key](https://www.setlist.fm/settings/api). Lidarr is optional.

Commands are for Unraid's own terminal (the `>_` icon at the top), unless a step says otherwise.

What is marked **(not confirmed)** has no official source, or wasn't tried on a real server. The source is [at the end](#source).

## Install

### 1. Add the template

Tourtape isn't in Community Applications, so add its [template](../unraid/tourtape.xml) yourself.

1. In Unraid's terminal, save it on the flash drive, where Unraid reads templates from:

   ```sh
   curl -fL -o /boot/config/plugins/dockerMan/templates-user/my-Tourtape.xml https://raw.githubusercontent.com/sephirothx/tourtape/main/unraid/tourtape.xml
   ```

2. On the **Docker** page, press **Add Container** and choose **Tourtape** under Template.
3. Check two fields, then press **Apply**:
   - **Web page:** the port, 8788 unless something else uses it.
   - **Data:** `/mnt/user/appdata/tourtape`. Unraid makes this folder with the right owner. The `appdata` share should be on a pool (cache), not on the array.

Leave **Use Tailscale** in the template off. Unraid then changes how the container starts, which doesn't fit a container without root rights (not confirmed). Tailscale on the server itself works, see [Tailscale or a reverse proxy](#tailscale-or-a-reverse-proxy).

### 2. Set it up right away

**Until setup has a music library, anyone on your network could set Tourtape up for themselves.** So click the container's icon, **WebUI**, and go through the wizard now.

Times on the pages, and of the scheduled checks, follow Unraid's time zone (Settings, Date and Time). Unraid passes it on when the container is made, so after a change press **Force update** or edit the container and apply.

## Update

1. Make a [backup](#backup). An older version can't be relied on to read data that a newer one has changed.
2. On the **Docker** page, press **Check for Updates**, then **apply update** next to Tourtape.

Settings, tracked artists and playlists stay, because they are in the data folder and in Plex. So do your sign-ins.

`latest` is the newest release. [Versions](running.md#versions) says what is new, how to hear of new ones, how to get changes before they are released, and how to see which version you run.

**To go back**, in this order, so that the earlier version never starts on data that the newer one has changed:

1. [Restore](#restore) the backup from before the update, but leave out the last command. Tourtape stays stopped.
2. Edit the container and replace `latest` in Repository with the earlier version, such as `0.1.0`. All of them are on the [releases page](https://github.com/sephirothx/tourtape/releases). If you had an image from before the first release, its name starts with `sha-`, and is on the repository's package page.
3. Press **Apply**, which starts it.

## Backup

Stop Tourtape first. While it runs, the newest changes can be in a second file, and a plain copy may not fit together.

Replace `/mnt/user/backups` with a share of yours that exists:

```sh
docker stop Tourtape
(umask 077; tar -czf /mnt/user/backups/tourtape-$(date +%F).tar.gz -C /mnt/user/appdata tourtape)
docker start Tourtape
```

**Keep the backup private.** It contains the Plex token and the keys of setlist.fm and Lidarr. The playlists themselves are in Plex, so back that up separately.

A backup plugin works as well, if it stops the container while it copies.

## Restore

```sh
docker stop Tourtape
mv /mnt/user/appdata/tourtape /mnt/user/appdata/tourtape-before-restore
tar -xzpf /mnt/user/backups/tourtape-YYYY-MM-DD.tar.gz --numeric-owner -C /mnt/user/appdata
docker start Tourtape
```

- Always replace the whole folder. A `tourtape.db-wal` that belongs to another `tourtape.db` can damage it.
- Tourtape doesn't know playlists that it made after the backup. It leaves them alone and may make a second one for the same tour. Delete the one that you don't want.
- Delete `tourtape-before-restore` when all is well.

## Locked out

Click the container's icon, **Console**, and run:

```sh
python -m tourtape reset-sign-in
```

It prints a code. Open Tourtape, sign in with the code, and choose how to sign in from now on. Everything else stays. See also [Locked out](running.md#locked-out).

## Tailscale or a reverse proxy

- **Names:** IP addresses, short names such as `tower`, `.local`, `.lan` and `.ts.net` work. List a name of your own under **Own host names** (advanced view).
- **A proxy hides who is visiting.** Everyone then has the address of the proxy, and shares one count of wrong passwords and one limit of unfinished Plex sign-ins. One person's typing errors can make all wait, for up to 15 minutes. Browsers that are signed in aren't affected.
- **To prevent that**, enter the proxy's address under **Reverse proxy**, as Tourtape sees it. For Tailscale Serve or a proxy on the Unraid host itself, that is the gateway of Docker's network, usually `172.17.0.1` (tested with plain Docker, not on Unraid). A proxy in another container has its own address. Never enter `*`.
- **To see which address counts:** the container's log (icon, **Logs**) has it in the line of each request, after `uvicorn.access:`. Ignore the lines with `127.0.0.1`: that is the container checking itself, once a minute.
- **Without a proxy**, Docker's bridge network normally passes on the address of each device (not confirmed on Unraid). If the log shows one other address for all devices, they share those limits too.

More on this under [Names and https](running.md#names-and-https).

## When something is wrong

- **The container stops at once:** look at its log. `Tourtape can't write to /data` means that the folder belongs to someone else, for example after copying files as root. This gives it back to the user that Tourtape runs as:

  ```sh
  chown -R 99:100 /mnt/user/appdata/tourtape
  ```

- **"unhealthy" on the Docker page:** Tourtape doesn't answer. Its log says why.

## Remove

1. On the **Docker** page, click the icon, **Remove**, and also remove the image.
2. Delete the data and the template:

   ```sh
   rm -r /mnt/user/appdata/tourtape
   rm /boot/config/plugins/dockerMan/templates-user/my-Tourtape.xml
   ```

3. In Plex, remove Tourtape under Settings, Authorized Devices.

The tour playlists stay in Plex. Delete them there if you don't want them.

## What the container may do

- It runs as user 99 and group 100 (`nobody` and `users`, the usual owner of `appdata`), without root rights. For another user, add `--user=UID:GID` to Extra Parameters and give that user the data folder.
- The template also makes everything but the data folder read-only, and takes away all special rights.
- It is built for x86-64 and, from the first version after 0.1.0, for 64-bit ARM.
- Tourtape's own licence, the GPL 3.0: `docker exec Tourtape cat /app/LICENSE`
- The licences of everything it reuses: `docker exec Tourtape cat /app/LICENCES.txt`

## Source

Read on 2026-12-27.

The [source of Unraid's web pages](https://github.com/unraid/webgui/tree/master/emhttp/plugins/dynamix.docker.manager/include) (`DockerClient.php`, `Helpers.php`): where templates are read from, the owner of a new folder, the time zone. The menu names were not checked on a real server.
