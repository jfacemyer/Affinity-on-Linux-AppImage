# Affinity on Linux AppImage

One file that installs and runs Affinity on Linux: a ready-made Wine prefix
with Affinity in it, the Wine build that runs it, and the code that installs,
upgrades and goes back.

It belongs with the [Affinity on Linux Manager](https://github.com/jfacemyer/Affinity-on-Linux-Manager),
the [Affinity on Linux loader](https://github.com/jfacemyer/AffinityOnLinuxLoader)
and the [Wine builds](https://github.com/jfacemyer/Affinity-on-Linux-Wine-Builder) made
for Affinity, and shares their code: the AppImage carries the manager's install
and upgrade code, so the two do these things one way.

Affinity is a trademark of Canva. This project is not made or endorsed by Canva
or Serif.

## For users

Start it. The first time, it copies its prefix to
`~/.affinity-appimage-wineprefix` (a few minutes, once) and starts Affinity.

When a **newer** AppImage is started, it offers to upgrade:

- Your settings, presets, fonts and sign-in are saved first (always), in
  `~/.affinity-appimage-wineprefix.backups`, and carried into the upgraded
  install.
- The old install can be kept as `~/.affinity-appimage-wineprefix.previous`. It
  is renamed, not copied, so keeping it costs no time. Only one is kept.
- If your Affinity is newer than the AppImage's, yours is kept and everything
  around it is updated.
- "Not now" is remembered for that AppImage.

An upgrade that is cut short (power, a full disk) is undone or finished the next
time the AppImage starts. Before the switch the old install is untouched; after
it the new one is complete.

Other commands:

```sh
Affinity-on-Linux.AppImage --manage status            # what is installed, from which AppImage
Affinity-on-Linux.AppImage --manage switch            # go back to the previous install (and again to return)
Affinity-on-Linux.AppImage --manage remove-previous   # delete it
Affinity-on-Linux.AppImage --manage snapshot          # save your settings now
Affinity-on-Linux.AppImage --manage snapshots         # list them
Affinity-on-Linux.AppImage --manage restore <name>    # put one back
Affinity-on-Linux.AppImage --wine winecfg             # Wine's tools, against the install
Affinity-on-Linux.AppImage --update setup.exe         # install a newer Affinity into it
Affinity-on-Linux.AppImage --dpi                      # choose the interface scaling again
Affinity-on-Linux.AppImage --manage make-default      # open Affinity documents and the Canva sign-in with it
```

**Opening documents and the Canva sign-in.** On a machine with no other
Affinity install, the AppImage sets itself up as the program for Affinity
documents the first time it starts: double-clicked documents open in it, file
managers show their thumbnails, and the Canva sign-in comes back to it. If
another install already does that, one made by the Affinity on Linux
installer or chosen as the Default in the manager, the AppImage asks once
whether to take over, and remembers the answer until a different install
holds it. The manager's **Make Default** moves it between installs at any
time. Moving the AppImage file is fine: the next start updates the entries.

**Signing in to Canva while another install is the default.** With the
Affinity on Linux Manager installed, its sign-in handler takes the Canva
sign-in for every install, and an AppImage built with manager 1.0-rc2 or
later lists itself with it on each start. So signing in from the AppImage
comes back to it even when you keep the other default, and its question
about becoming the default says so. Without the manager, the sign-in goes to whichever
install is the default: make the AppImage the default to sign in from it.

`AFFINITY_APPIMAGE_PREFIX=/some/folder` runs a different install, so several
can sit side by side.

**Coming from the earlier Affinity AppImage** (the `Affinity-3.3.3-*` images
published with the Affinity on Linux installer): this one uses the same
install folder, so the first start offers the usual upgrade, with your
settings saved first and the old install kept to go back to. From then on,
updates come from this project.

**Getting the next version.** AppImageLauncher's *Update* and AppImageUpdate
know where this project's releases are published and download only the parts of the file that
changed. Starting the new file then offers the upgrade as above. Downloading it
by hand from the releases page works the same way.

Installing, upgrading and going back need `python3` (3.10 or newer), which
desktop Linux has. Without it the AppImage still installs and starts Affinity.

## With the Affinity on Linux Manager

The manager does all of the above with buttons (**AppImage…**), lists AppImage
installs with the others, and backs them up, clones them and copies settings
between them and other prefixes. **Install from AppImage…** puts an AppImage's
Affinity into a prefix with a name, in the manager's folder or anywhere:
*self-contained* (the AppImage's Wine is copied in) or *linked* (the AppImage
runs it).

The two share one implementation: the AppImage carries the manager's
`affinity_manager` package in `usr/share/affinity-manager`.

## Building

```sh
./build-appimage.py \
    --prefix  ~/.AffinityLinuxManager/<a fresh install> \
    --wine    ElementalWarrior-wine-11.22.tar.xz --wine-version 11.22-r4 \
    --manager <Affinity on Linux Manager checkout> \
    --runtime runtime-x86_64 \
    --opencl  libOpenCL.so.1 \
    --version 3.3.3-1 \
    --work    /some/empty/folder
```

- **The prefix** is a fresh install made by the Affinity on Linux installer,
  started once. The build leaves out its Wine (carried in `usr/` instead), the
  Windows user profiles, the Windows Installer cache, the WebView2 installer's
  cached copies, drive letters other than C: and Z:, and font registrations
  that name files on the build machine. The source prefix is only read.
- **The profile's empty folders** go in instead of the profiles: Desktop,
  Documents, `AppData\Local\Temp` and the rest of what wineboot makes, by the
  manager's list (`affinity_manager/winprofile.py`, so `--manager` must be a
  checkout that has it). The document types and the thumbnailer come from the
  manager too (`affinity_manager/mime`). Without them every Open and Save As dialog crashes
  Affinity, and with no Temp folder there are no printers. HKCU\Environment
  TEMP and TMP are set to `%USERPROFILE%\AppData\Local\Temp`. Installing
  links Desktop, Documents and the other home folders to the user's own, and
  every start puts back any folder an install lacks, which repairs installs
  from the earlier images that shipped none (`Affinity-3.3.3-4` to `-6`).
- **The runtime** is the static one from
  [AppImage/type2-runtime](https://github.com/AppImage/type2-runtime/releases):
  it needs no libfuse2 on the host, and it reads zstd, which the image uses.
- **The size** must stay under GitHub's 2 GiB per file. A build with WebView2
  and .NET is about 1.7 GiB.
- `-processors` defaults to three quarters of the cores, at `nice 10`.

The output is `Affinity-on-Linux-<version>-x86_64.AppImage`, its `.sha256`, its
`.zsync` (when `zsyncmake`, from the zsync package, is installed; or
`--zsyncmake PATH`), and the manifest as `.json`.

**Releasing.** Upload the AppImage **and its `.zsync`** to a release that is
not marked pre-release: the image's update information points at the `.zsync`
of the latest release of this repository
(`--update-info` changes that; `--update-info ''` leaves it out). A release
without the `.zsync` is one that AppImageUpdate cannot see.

**Versions.** `<Affinity's version>-<build>`: `3.3.3-1`, `3.3.3-2`, and back to
`-1` with each new Affinity. Which image is newer is decided on build time,
not on the version, so this project's `3.3.3-1` upgrades an install made by
the earlier `Affinity-3.3.3-6`.

```sh
python3 -m pytest tests     # AFFINITY_MANAGER=<manager checkout> for the profile test
```

## Licenses

The build code and `AppRun` here are under the MIT license (`LICENSE`). What an
image carries keeps its own license: Affinity is Canva's, under Canva's terms;
Wine is under the LGPL, with the source and patches of each build in
[Affinity on Linux Wine Builder](https://github.com/jfacemyer/Affinity-on-Linux-Wine-Builder);
the manager's code is under its repository's license.
