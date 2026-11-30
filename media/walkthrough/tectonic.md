# The LaTeX engine

Open Scriptorium looks for Tectonic in this order:

1. the path in `openScriptorium.tectonicPath`, if set;
2. `tectonic` on your `PATH`;
3. its own managed copy in `~/.open-scriptorium/bin/`.

If none exists, **Install Tectonic** downloads the latest release from GitHub for your platform (a few MB). The first compile then fetches the LaTeX packages your document uses and caches them, so it can take a minute; later builds are fast and work offline.

The first compile installs Tectonic by itself too, unless `openScriptorium.tectonic.autoInstall` is off.
