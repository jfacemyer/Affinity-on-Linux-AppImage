#!/usr/bin/env python3
"""Build the Affinity on Linux AppImage from a prefix and a Wine build.

    build-appimage.py --prefix PREFIX --wine WINE --manager MANAGER \\
                      --runtime RUNTIME --version 3.3.3-1 --work DIR

  PREFIX    a prefix with Affinity installed by the Affinity on Linux installer
            (Affinity in Program Files/Affinity/Affinity). Read, never changed.
  WINE      the Wine build: a directory, or the .tar.xz the builder makes.
  MANAGER   the Affinity on Linux Manager's source (the folder holding
            affinity_manager/). Its install and upgrade code goes into the
            image, so the AppImage and the manager do these things one way.
            The pieces it installs beside Affinity.exe (vkd3d-proton, the
            loader and its fixes, the document title, the launcher) go into
            the image at the versions it pins, whatever PREFIX has, so every
            image carries every fix released so far.
  RUNTIME   the AppImage runtime: the static one from AppImage/type2-runtime,
            which needs no libfuse2 on the host and reads zstd.

What goes in, and what is left out of the prefix:

  out   the Wine build and its link (the image carries Wine in usr/), what
        is in the Windows user profiles (each user's own: the image carries
        the profile's empty folders instead, which Wine's file dialogs and
        printing need, and the install links the home folders), the
        Windows Installer cache (a gigabyte, and the 2 GiB GitHub limit), the
        WebView2 installer's cached copies,
        temporary files, drive letters other than C: and Z:, the installer's
        Patch folder, font registrations naming files on the build machine, and
        Wine's records of the file associations it made there.
  in    everything else, as it is.

The result is <work>/out/Affinity-on-Linux-<version>-x86_64.AppImage, its .sha256, and
its .zsync when zsyncmake is installed (the zsync package). Nothing here needs
root.

Updates: the image carries update information (in the runtime's .upd_info
section) naming the .zsync of the latest GitHub release, so AppImageUpdate and
AppImageLauncher's "Update" fetch only the blocks that changed. Publish the
.zsync beside the AppImage in the same release, or those tools find nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
GITHUB_LIMIT = 2 * 1024 ** 3

# Where AppImageUpdate looks for the next version: the .zsync asset of the
# latest (non-prerelease) release of this repository.
IMAGE_NAME = "Affinity-on-Linux"
UPDATE_INFO = ("gh-releases-zsync|jfacemyer|Affinity-on-Linux-AppImage|latest|"
               f"{IMAGE_NAME}-*-x86_64.AppImage.zsync")

# Files in Affinity's folder that are not Serif's: laid over a kept newer
# Affinity on upgrade, so keeping it does not mean keeping old fixes. Not
# Serif.Affinity.dll, which the installer patches: that one belongs to one
# Affinity version.
# aol/plugins, not aol: aol/config holds the user's own settings for the fixes.
OVERLAY = ("affinity-on-linux.exe", "aol-bootstrap.dll", "aol-loader.dll",
           "0Harmony.dll", "aol/plugins", "aol/compat", "d3d12.dll", "d3d12core.dll",
           "LICENSE", "README.md", "LICENSE-aol-bootstrap.txt", "LICENSE-aol-loader.txt",
           "LICENSE-affinity-on-linux.txt")

# The Windows user every install of the image runs under, whoever runs it:
# AppRun sets USER to it (the name is written in the prefix, .windows-user).
# Wine names the profile after USER and stores paths under it in the registry
# (TEMP, the shell folders); a prefix built under one name and run under
# another points at folders that do not exist, and with no temporary folder
# Wine adds no printers. The source prefix has to be installed under this name
# (USER=affinityonlinux for the installer), or the build stops.
WINDOWS_USER = "affinityonlinux"
NOT_A_PERSON = {"public", "default", "all users", "default user"}

PREFIX_EXCLUDES = (
    "/ElementalWarriorWine", "/drive_c/users/", "/drive_c/windows/Installer/",
    "/drive_c/windows/temp/*", "/Patch/", "/*.log", "/.gpu_config",
    "/drive_c/windows/Fonts/*.tmp",
    # The WebView2 installer, cached twice by its updater (178 MB each). It
    # runs from EdgeWebView/Application; nothing reads these again.
    "/drive_c/Program Files (x86)/Microsoft/EdgeUpdate/Download/*",
    "/drive_c/Program Files (x86)/Microsoft/EdgeUpdate/Install/*",
)


def log(text):
    print(f"==> {text}", flush=True)


def run(argv, **kw):
    print("    $ " + " ".join(map(str, argv)), flush=True)
    subprocess.run(list(map(str, argv)), check=True, **kw)


def pe_version(exe: Path) -> str:
    blob = exe.read_bytes()
    at = blob.find("ProductVersion".encode("utf-16-le"))
    if at < 0:
        return "unknown"
    text = blob[at + 28: at + 28 + 128].decode("utf-16-le", "ignore")
    m = re.search(r"\d+\.\d+\.\d+(\.\d+)?", text)
    return m.group(0) if m else "unknown"


def wine_builds_in(prefix: Path) -> list[str]:
    return [d.name for d in prefix.iterdir()
            if d.is_dir() and not d.is_symlink() and (d / "bin" / "wine").is_file()]


# ── the prefix ───────────────────────────────────────────────────────────────


def copy_prefix(src: Path, dst: Path) -> None:
    log(f"Copying the prefix from {src}")
    excludes = list(PREFIX_EXCLUDES) + [f"/{b}/" for b in wine_builds_in(src)]
    argv = ["rsync", "-a", "--info=stats1"]
    for e in excludes:
        argv += ["--exclude", e]
    # Drive letters: only Wine's own two travel.
    argv += ["--include", "/dosdevices/c:", "--include", "/dosdevices/z:",
             "--exclude", "/dosdevices/*"]
    run(argv + [f"{src}/", f"{dst}/"])
    (dst / "drive_c" / "users").mkdir(exist_ok=True)
    (dst / "drive_c" / "windows" / "temp").mkdir(exist_ok=True)
    for f in (dst / ".appimage-setup-complete", dst / ".affinity-appimage.json"):
        if f.exists():
            f.unlink()


def check_windows_user(prefix: Path, user: str) -> None:
    """Stop unless every profile path in the prefix's registry is `user`'s."""
    names = set()
    for reg in ("user.reg", "system.reg", "userdef.reg"):
        try:
            text = (prefix / reg).read_text(errors="replace")
        except OSError:
            continue
        names |= {m.lower() for m in re.findall(r'C:\\\\users\\\\([^\\"]+)', text, re.IGNORECASE)}
    others = sorted(names - NOT_A_PERSON - {user.lower()})
    if others:
        sys.exit(f"{prefix} was made under the Windows user {', '.join(others)}, not "
                 f"{user}: its registry would name folders that do not exist on "
                 f"anybody else's machine. Install it with USER={user}.")


# Keys holding font registrations, whose values may name a file on the build
# machine (Z:\\...): Wine's and Windows' own, 64- and 32-bit.
FONT_KEYS = ("\\\\CurrentVersion\\\\Fonts]", "\\\\Wine\\\\Fonts\\\\External Fonts]")
# Keys that only record what Wine's menu builder wrote on the build machine:
# .desktop and .menu files, by host path. They name nothing anywhere else, and
# Wine writes its own on the user's machine.
HOST_RECORDS = ("[Software\\\\Wine\\\\FileOpenAssociations", "[Software\\\\Wine\\\\MenuFiles]")


def scrub_registry(prefix: Path) -> list[str]:
    """Font registrations that name a file on the build machine (Z:\\...)
    would name nothing on anybody else's. Their own fonts are registered on
    their machine. The same goes for Wine's records of the file associations
    it made on the build machine."""
    notes = []
    for name in ("system.reg", "user.reg"):
        path = prefix / name
        if not path.is_file():
            continue
        lines = path.read_text(encoding="latin-1").splitlines(keepends=True)
        out, section, dropped, records = [], "", 0, 0
        for line in lines:
            if line.startswith("["):
                section = line.split("]")[0] + "]"
                if section.startswith(HOST_RECORDS):
                    records += 1
            if section.startswith(HOST_RECORDS):
                continue
            if (section.endswith(FONT_KEYS) and line.startswith('"')
                    and '"Z:\\\\' in line):
                dropped += 1
                continue
            out.append(line)
        if dropped or records:
            path.write_text("".join(out), encoding="latin-1")
        if dropped:
            notes.append(f"{name}: {dropped} host font registration(s) removed")
        if records:
            notes.append(f"{name}: {records} menu builder record(s) removed")
    return notes


DLL_OVERRIDES = "[Software\\\\Wine\\\\DllOverrides]"
MENU_BUILDER_OFF = '"winemenubuilder.exe"=""\n'


def set_user_values(prefix: Path, section: str, values: list[str]) -> None:
    """Value lines into one section of user.reg, each replacing the value of
    that name if there is one, the section made if it is missing."""
    path = prefix / "user.reg"
    lines = path.read_text(encoding="latin-1").splitlines(keepends=True)
    names = {v.split("=", 1)[0].lower() + "=": v for v in values}
    out, current, placed = [], "", set()

    def place_rest():
        # Before the blank line that ends the section.
        at = len(out)
        while at and not out[at - 1].strip():
            at -= 1
        rest = [v for n, v in names.items() if n not in placed]
        out[at:at] = rest
        placed.update(names)

    for line in lines:
        if line.startswith("["):
            if current == section:
                place_rest()
            current = line.split("]")[0] + "]"
        if current == section:
            name = next((n for n in names if line.lower().startswith(n)), None)
            if name is not None:
                if name not in placed:
                    out.append(names[name])
                    placed.add(name)
                continue
        out.append(line)
    if current == section:
        place_rest()
    if len(placed) < len(names):
        if out and not out[-1].endswith("\n"):
            out[-1] += "\n"
        out += ["\n", f"{section} 0\n"] + [v for n, v in names.items() if n not in placed]
    path.write_text("".join(out), encoding="latin-1")


def menu_builder_off(prefix: Path) -> None:
    """Wine's menu builder off in the image's own settings, as the installer
    leaves it in a prefix it makes. AppRun turns it off as well, but anything
    run against the install with a WINEDLLOVERRIDES of its own (winetricks
    does that) would otherwise write Wine's menu entries and file handlers
    into the user's desktop."""
    set_user_values(prefix, DLL_OVERRIDES, [MENU_BUILDER_OFF])


ENVIRONMENT = "[Environment]"
# Through %USERPROFILE%, as REG_EXPAND_SZ: Wine writes the absolute path of
# whoever made the prefix, and only when there is none, so a builder's own
# path (C:\users\matt\..., in the published 3.3.1) was never corrected, and
# with no temporary folder winspool adds no printers.
TEMP_VALUES = ['"TEMP"=str(2):"%USERPROFILE%\\\\AppData\\\\Local\\\\Temp"\n',
               '"TMP"=str(2):"%USERPROFILE%\\\\AppData\\\\Local\\\\Temp"\n']


def temp_through_profile(prefix: Path) -> None:
    """HKCU\\Environment TEMP and TMP: the user's own AppData\\Local\\Temp,
    whatever the user is called."""
    set_user_values(prefix, ENVIRONMENT, TEMP_VALUES)


def profile_skeleton(prefix: Path, user: str, manager: Path) -> int:
    """The Windows profile's empty folders, by the manager's own list
    (winprofile), under the image's user name, and Public's. Without them
    every file dialog crashes Affinity (discussion #252): the profiles are
    left out of the copy, and nothing runs wineboot on the user's machine.
    Folders only: no links (the install links the home folders), no files.
    Returns how many were made."""
    sys.path.insert(0, str(manager))
    try:
        from affinity_manager import winprofile  # ty: ignore[import-not-found]
    except ImportError:
        sys.exit(f"{manager} has no affinity_manager/winprofile.py: use a newer "
                 "manager checkout.")
    finally:
        sys.path.remove(str(manager))
    return len(winprofile.ensure(prefix, user, link_home=False))


# ── the pieces beside Affinity.exe ───────────────────────────────────────────

# What the manager installs beside Affinity.exe, by its component keys, in its
# own order. Every build brings each one to the version the manager pins,
# whatever the source prefix was made with.
PIECES = ("vkd3d-proton", "loader", "document-title", "launcher")

# Rows of the prefix itself that the image must have, by the same keys. The
# WinRT facades: without them a running Affinity drops the Canva sign-in and
# its window goes black, and an AppImage install has no button to repair it.
# Prefixes the manager made before 2026-12-11 lack them.
PREFIX_ROWS = ("winrt-facades",)


def current_pieces(prefix: Path, manager: Path, work: Path,
                   options: dict[str, object] | None = None,
                   keys: tuple[str, ...] = PIECES) -> dict[str, str]:
    """Each row in keys (PIECES by default) brought to the manager's pinned version by the
    manager's own install code (setup/checks), so the image and a manager
    install carry the same files. Downloads are checked against the catalog's
    SHA-256; they and the unpacked pieces stay under <work>. Exits if a piece
    is still not current afterwards. Returns what each one is now.

    options go to the manager's Context as they are (tests give a catalog
    and a fetch of their own)."""
    sys.path.insert(0, str(manager))
    try:
        from affinity_manager.setup import checks, engine  # ty: ignore[import-not-found]
    except ImportError:
        sys.exit(f"{manager} has no affinity_manager/setup: use a newer manager checkout.")
    finally:
        sys.path.remove(str(manager))
    ctx = engine.Context(prefix=prefix, options={"base": work / "manager", **(options or {})},
                         log=lambda line: print("    " + line))
    by_key = {c.key: c for c in checks.components()}
    now = {}
    cache = os.environ.get("XDG_CACHE_HOME")
    os.environ["XDG_CACHE_HOME"] = str(work / "cache")   # the manager's download cache
    try:
        for key in keys:
            check = by_key[key]
            before = check.status(ctx)
            if before.state is not engine.State.OK:
                print(f"    {check.title}: {before.detail}")
                try:
                    check.install(ctx)
                except engine.InstallError as exc:
                    sys.exit(f"{check.title} could not be installed in the image: {exc}")
            after = check.status(ctx)
            if after.state is not engine.State.OK:
                sys.exit(f"{check.title} is still not current in the image: {after.detail}")
            print(f"    {check.title}: {after.detail}")
            now[key] = after.detail
    finally:
        if cache is None:
            os.environ.pop("XDG_CACHE_HOME", None)
        else:
            os.environ["XDG_CACHE_HOME"] = cache
    return now


# ── Wine ─────────────────────────────────────────────────────────────────────


def place_wine(wine: Path, usr: Path) -> str:
    """Wine into usr/, from a directory or the builder's tarball. Returns the
    build's directory name (ElementalWarrior-wine-11.21)."""
    log(f"Placing Wine from {wine}")
    usr.mkdir(parents=True)
    if wine.is_dir():
        run(["rsync", "-a", "--exclude", "/include/", f"{wine}/", f"{usr}/"])
        return wine.name
    with tarfile.open(wine) as tar:
        top = None
        members = []
        for m in tar.getmembers():
            parts = Path(m.name).parts
            if not parts:
                continue
            top = top or parts[0]
            if len(parts) > 1 and parts[1] == "include":
                continue
            m.name = str(Path(*parts[1:])) if len(parts) > 1 else "."
            members.append(m)
        tar.extractall(usr, members=members, filter="tar")
    return top or "wine"


# ── the AppDir ───────────────────────────────────────────────────────────────


def build_appdir(args, appdir: Path) -> dict:
    prefix_src = Path(args.prefix).expanduser()
    app = prefix_src / "drive_c" / "Program Files" / "Affinity" / "Affinity"
    if not (app / "Affinity.exe").is_file():
        sys.exit(f"{app}/Affinity.exe is missing: the prefix must be one the Affinity "
                 "on Linux installer made.")

    check_windows_user(prefix_src, args.windows_user)
    copy_prefix(prefix_src, appdir / "wineprefix")
    (appdir / "wineprefix" / ".windows-user").write_text(args.windows_user + "\n")
    for note in scrub_registry(appdir / "wineprefix"):
        print("    " + note)
    menu_builder_off(appdir / "wineprefix")
    print("    user.reg: Wine's menu builder turned off")
    temp_through_profile(appdir / "wineprefix")
    print("    user.reg: TEMP and TMP through %USERPROFILE%")
    made = profile_skeleton(appdir / "wineprefix", args.windows_user,
                            Path(args.manager).expanduser())
    print(f"    drive_c/users: {made} empty profile folders for {args.windows_user} and Public")
    log("Bringing the pieces beside Affinity.exe to the manager's versions")
    pieces = current_pieces(appdir / "wineprefix", Path(args.manager).expanduser(),
                            appdir.parent)
    log("Making sure the prefix has .NET's WinRT facades")
    current_pieces(appdir / "wineprefix", Path(args.manager).expanduser(), appdir.parent,
                   keys=PREFIX_ROWS)
    build = place_wine(Path(args.wine).expanduser(), appdir / "usr")

    if args.opencl:
        lib = appdir / "usr" / "lib"
        shutil.copy2(Path(args.opencl).resolve(), lib / "libOpenCL.so.1")
        (lib / "libOpenCL.so").symlink_to("libOpenCL.so.1")

    log("Adding the install and upgrade code")
    share = appdir / "usr" / "share" / "affinity-manager"
    pkg = share / "affinity_manager"
    pkg.mkdir(parents=True)
    src_pkg = Path(args.manager).expanduser() / "affinity_manager"
    for f in sorted(src_pkg.glob("*.py")):
        shutil.copy2(f, pkg / f.name)
    # The document types and the thumbnailer, which the AppImage installs when
    # it opens Affinity documents (appimagedefault): the manager's own files,
    # so the AppImage and the manager install the same definitions.
    mime_src = src_pkg / "mime"
    if not mime_src.is_dir():
        sys.exit(f"{mime_src} is missing: --manager must be an Affinity on Linux "
                 "Manager checkout that has affinity_manager/mime.")
    shutil.copytree(mime_src, share / "mime")
    (share / "appimage-cli.py").write_text(
        "#!/usr/bin/env python3\n"
        "# The AppImage's install and upgrade commands. python3 -I does not put\n"
        "# this folder on the path, so it is added here.\n"
        "import os, sys\n"
        "sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\n"
        "from affinity_manager.appimage_cli import main\n"
        "sys.exit(main())\n")
    manager_rev = subprocess.run(["git", "-C", str(src_pkg.parent), "rev-parse", "--short", "HEAD"],
                                 check=False, capture_output=True, text=True).stdout.strip()

    log("AppRun, desktop entry, icon")
    shutil.copy2(HERE / "AppRun", appdir / "AppRun")
    os.chmod(appdir / "AppRun", 0o755)
    shutil.copy2(HERE / "affinity.svg", appdir / "affinity.svg")
    (appdir / ".DirIcon").symlink_to("affinity.svg")
    (appdir / "affinity.desktop").write_text(
        "[Desktop Entry]\nName=Affinity\nComment=Affinity, under Wine\n"
        "Icon=affinity\nExec=affinity %F\nTerminal=false\nType=Application\n"
        "Categories=Graphics;\nStartupNotify=true\nStartupWMClass=affinity.exe\n")

    affinity = pe_version(app / "Affinity.exe")
    image_app = appdir / "wineprefix" / app.relative_to(prefix_src)
    manifest = {
        "format": 1,
        "image_version": args.version,
        "built": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "affinity": affinity,
        "wine": args.wine_version or build,
        "wine_build": build,
        "prefix_dir": "wineprefix",
        "wine_dir": "usr",
        "overlay": [n for n in OVERLAY if (image_app / n).exists()],
        "manager": manager_rev,
        "pieces": pieces,
        "windows_user": args.windows_user,
    }
    (appdir / "affinity-appimage.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def elf_section(path: Path, name: str) -> tuple[int, int] | None:
    """(file offset, size) of a section in a 64-bit little-endian ELF, or None."""
    import struct
    with open(path, "rb") as f:
        head = f.read(64)
        if head[:4] != b"\x7fELF" or head[4] != 2 or head[5] != 1:
            return None
        shoff, = struct.unpack_from("<Q", head, 0x28)
        shentsize, shnum, shstrndx = struct.unpack_from("<HHH", head, 0x3A)
        f.seek(shoff)
        table = f.read(shentsize * shnum)
        sections = [struct.unpack_from("<IIQQQQ", table, i * shentsize) for i in range(shnum)]
        _, _, _, _, str_off, str_size = sections[shstrndx]
        f.seek(str_off)
        names = f.read(str_size)
    for name_at, _, _, _, offset, size in sections:
        end = names.find(b"\0", name_at)
        if names[name_at:end].decode() == name:
            return offset, size
    return None


def embed_update_info(image: Path, runtime: Path, info: str) -> None:
    """Write the update information into the image's copy of the runtime.

    The runtime is the start of the image, so the section is at the same
    offset in both."""
    where = elf_section(runtime, ".upd_info")
    if where is None:
        sys.exit(f"{runtime} has no .upd_info section: use the type2 runtime.")
    offset, size = where
    data = info.encode()
    if len(data) >= size:
        sys.exit(f"The update information is longer than the runtime's {size} bytes.")
    with open(image, "r+b") as f:
        f.seek(offset)
        f.write(data + b"\0" * (size - len(data)))


def make_zsync(args, image: Path) -> Path | None:
    tool = args.zsyncmake or shutil.which("zsyncmake")
    if not tool:
        print("    zsyncmake not found (the zsync package): no .zsync made, so "
              "AppImageUpdate will not find this version", file=sys.stderr)
        return None
    target = image.with_name(image.name + ".zsync")
    log(f"Writing {target.name}")
    # -u: the AppImage's URL relative to the .zsync, so both sit in one release.
    run(["nice", "-n", "10", tool, "-u", image.name, "-o", target, image])
    return target


def squash(args, appdir: Path, out: Path, manifest: dict) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    fs = out / "image.squashfs"
    if fs.exists():
        fs.unlink()
    log("Compressing (zstd)")
    run(["nice", "-n", "10", "mksquashfs", appdir, fs, "-comp", "zstd",
         "-Xcompression-level", str(args.level), "-b", "1M", "-root-owned",
         "-noappend", "-no-xattrs", "-processors", str(args.processors), "-quiet"])
    image = out / f"{IMAGE_NAME}-{args.version}-x86_64.AppImage"
    log(f"Writing {image.name}")
    with open(image, "wb") as dst:
        for part in (Path(args.runtime), fs):
            with open(part, "rb") as src:
                shutil.copyfileobj(src, dst, 16 * 1024 * 1024)
    os.chmod(image, 0o755)
    fs.unlink()
    if args.update_info:
        embed_update_info(image, Path(args.runtime), args.update_info)
        print(f"    update information: {args.update_info}")
    digest = hashlib.sha256()
    with open(image, "rb") as f:
        for block in iter(lambda: f.read(16 * 1024 * 1024), b""):
            digest.update(block)
    (out / (image.name + ".sha256")).write_text(f"{digest.hexdigest()}  {image.name}\n")
    size = image.stat().st_size
    print(f"    {size / 1024 ** 3:.2f} GiB, sha256 {digest.hexdigest()}")
    if size > GITHUB_LIMIT:
        print("    WARNING: over GitHub's 2 GiB limit for a release asset", file=sys.stderr)
    (out / (image.name + ".json")).write_text(json.dumps(manifest, indent=2) + "\n")
    if args.update_info:
        make_zsync(args, image)
    return image


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prefix", required=True)
    p.add_argument("--wine", required=True)
    p.add_argument("--wine-version", help="what to call the Wine, e.g. 11.22-r1")
    p.add_argument("--manager", required=True)
    p.add_argument("--runtime", required=True)
    p.add_argument("--version", required=True, help="the image's version, e.g. 3.3.3-1")
    p.add_argument("--work", required=True, help="an empty or new folder to build in")
    p.add_argument("--windows-user", default=WINDOWS_USER,
                   help=f"the Windows user the image runs under (default {WINDOWS_USER}); "
                        "the prefix must have been installed under it")
    p.add_argument("--opencl", help="an OpenCL ICD loader (libOpenCL.so.1) to include")
    p.add_argument("--level", type=int, default=19, help="zstd level (default 19)")
    p.add_argument("--update-info", default=UPDATE_INFO,
                   help="where AppImageUpdate looks for the next version "
                        f"(default: {UPDATE_INFO}); '' for none")
    p.add_argument("--zsyncmake", help="the zsyncmake to use (default: the one on PATH)")
    p.add_argument("--processors", type=int, default=max(1, (os.cpu_count() or 4) * 3 // 4))
    args = p.parse_args(argv)

    work = Path(args.work).expanduser()
    appdir = work / "AppDir"
    if appdir.exists():
        sys.exit(f"{appdir} exists: use a new --work folder.")
    appdir.mkdir(parents=True)
    manifest = build_appdir(args, appdir)
    image = squash(args, appdir, work / "out", manifest)
    log(f"Done: {image}")


if __name__ == "__main__":
    main()
