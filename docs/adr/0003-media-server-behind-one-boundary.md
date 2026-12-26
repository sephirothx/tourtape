# The media server sits behind one boundary

Only Plex is supported at first, but Stefano may want Jellyfin or others later. Everything specific to a media server (reading artists and tracks, writing playlists, signing in) goes through one interface, so another server can be added without touching tours, matching or the pages. No second server is built until it is needed.
