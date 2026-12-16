"""The AppImage build's registry edits, on throw-away files."""

import importlib.util
import os
from pathlib import Path

import pytest

BUILD = Path(__file__).resolve().parents[1] / "build-appimage.py"
spec = importlib.util.spec_from_file_location("build_appimage", BUILD)
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

HEAD = "WINE REGISTRY Version 2\n;; All keys relative to \\\\User\\\\S-1-5-21\n\n"
OFF = '"winemenubuilder.exe"=""\n'


def overrides(text):
    """The DllOverrides section's value lines."""
    out, inside = [], False
    for line in text.splitlines(keepends=True):
        if line.startswith("["):
            inside = line.startswith("[Software\\\\Wine\\\\DllOverrides]")
        elif inside and line.strip():
            out.append(line)
    return out


def test_added_to_an_existing_section(tmp_path):
    (tmp_path / "user.reg").write_text(
        HEAD + "[Software\\\\Wine\\\\DllOverrides] 1\n"
        '"d3d12"="native,builtin"\n\n'
        "[Software\\\\Wine\\\\X11 Driver] 2\n\"Decorated\"=\"Y\"\n")
    build.menu_builder_off(tmp_path)
    text = (tmp_path / "user.reg").read_text()
    assert overrides(text) == ['"d3d12"="native,builtin"\n', OFF]
    assert '\n\n[Software\\\\Wine\\\\X11 Driver] 2\n' in text


def test_an_enabled_menu_builder_is_replaced(tmp_path):
    (tmp_path / "user.reg").write_text(
        HEAD + "[Software\\\\Wine\\\\DllOverrides] 1\n"
        '"winemenubuilder.exe"="builtin"\n"d3d12"="native"\n')
    build.menu_builder_off(tmp_path)
    assert overrides((tmp_path / "user.reg").read_text()) == [OFF, '"d3d12"="native"\n']


def test_section_made_when_missing(tmp_path):
    (tmp_path / "user.reg").write_text(HEAD + "[Software\\\\Wine] 1\n\"Version\"=\"win10\"\n")
    build.menu_builder_off(tmp_path)
    text = (tmp_path / "user.reg").read_text()
    assert overrides(text) == [OFF]
    assert text.count("[Software\\\\Wine\\\\DllOverrides]") == 1


def test_running_twice_changes_nothing(tmp_path):
    (tmp_path / "user.reg").write_text(HEAD + "[Software\\\\Wine\\\\DllOverrides] 1\n\"a\"=\"b\"\n\n")
    build.menu_builder_off(tmp_path)
    once = (tmp_path / "user.reg").read_text()
    build.menu_builder_off(tmp_path)
    assert (tmp_path / "user.reg").read_text() == once


# ── HKCU\Environment TEMP and TMP ────────────────────────────────────────────

TEMP = '"TEMP"=str(2):"%USERPROFILE%\\\\AppData\\\\Local\\\\Temp"\n'
TMP = '"TMP"=str(2):"%USERPROFILE%\\\\AppData\\\\Local\\\\Temp"\n'


def environment(text):
    out, inside = [], False
    for line in text.splitlines(keepends=True):
        if line.startswith("["):
            inside = line.startswith("[Environment]")
        elif inside and line.strip() and not line.startswith("#"):
            out.append(line)
    return out


def test_a_builders_own_temp_path_is_replaced(tmp_path):
    (tmp_path / "user.reg").write_text(
        HEAD + "[Environment] 1\n#time=1d\n"
        '"TEMP"="C:\\\\users\\\\matt\\\\AppData\\\\Local\\\\Temp"\n'
        '"PATH"="x"\n"TMP"="C:\\\\users\\\\matt\\\\AppData\\\\Local\\\\Temp"\n\n'
        "[Software\\\\Wine] 2\n")
    build.temp_through_profile(tmp_path)
    text = (tmp_path / "user.reg").read_text()
    assert environment(text) == [TEMP, '"PATH"="x"\n', TMP]
    assert "matt" not in text


def test_temp_is_added_when_missing_and_twice_changes_nothing(tmp_path):
    (tmp_path / "user.reg").write_text(HEAD + "[Software\\\\Wine] 1\n\"Version\"=\"win10\"\n")
    build.temp_through_profile(tmp_path)
    once = (tmp_path / "user.reg").read_text()
    assert environment(once) == [TEMP, TMP]
    build.temp_through_profile(tmp_path)
    assert (tmp_path / "user.reg").read_text() == once


# ── the empty profile (discussion #252) ──────────────────────────────────────

# An Affinity on Linux Manager checkout: $AFFINITY_MANAGER, or one beside this
# repository.
MANAGER = Path(os.environ.get("AFFINITY_MANAGER")
               or Path(__file__).resolve().parents[2] / "Affinity-on-Linux-Manager")


@pytest.mark.skipif(not (MANAGER / "affinity_manager" / "winprofile.py").is_file(),
                    reason="needs an Affinity on Linux Manager checkout with winprofile.py "
                           "(set AFFINITY_MANAGER)")
def test_the_image_gets_an_empty_profile_and_nothing_else(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    prefix = tmp_path / "wineprefix"
    (prefix / "drive_c" / "users").mkdir(parents=True)
    made = build.profile_skeleton(prefix, "affinityonlinux", MANAGER)
    users = prefix / "drive_c" / "users"
    for rel in ("Desktop", "Documents", "Downloads", "Pictures/Screenshots",
                "AppData/Local/Temp", "AppData/Roaming/Microsoft/Windows/Templates"):
        assert (users / "affinityonlinux" / rel).is_dir(), rel
    assert (users / "Public" / "Desktop").is_dir()
    assert sorted(p.name for p in users.iterdir()) == ["Public", "affinityonlinux"]
    everything = list(users.rglob("*"))
    assert made >= 30                       # the folders Wine makes, not counting parents
    assert all(p.is_dir() and not p.is_symlink() for p in everything)


# ── the pieces beside Affinity.exe ───────────────────────────────────────────

def _tar_xz(top, files):
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as tar:
        for rel, data in files.items():
            info = tarfile.TarInfo(f"{top}/{rel}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@pytest.mark.skipif(not (MANAGER / "affinity_manager" / "setup" / "checks.py").is_file(),
                    reason="needs an Affinity on Linux Manager checkout (set AFFINITY_MANAGER)")
def test_every_piece_comes_at_the_managers_version_whatever_the_prefix_had(tmp_path):
    """A source prefix from loader 1.0.2 days (old loader, no title plugin,
    an old launcher, no vkd3d overrides) comes out with everything the
    catalog pins, placed by the manager's own install code."""
    import hashlib
    import sys
    sys.path.insert(0, str(MANAGER))
    try:
        from affinity_manager.setup import catalog  # ty: ignore[import-not-found]
    finally:
        sys.path.remove(str(MANAGER))

    def sha(data):
        return hashlib.sha256(data).hexdigest()

    served = {}

    def piece(name, top, files):
        data = _tar_xz(top, files)
        served[f"https://e.org/{name}"] = data
        return {"id": "9", "version": "9.0", "url": f"https://e.org/{name}", "sha256": sha(data),
                "size": len(data), "top": top, "files": {k: sha(v) for k, v in files.items()}}

    loader = {"aol-loader.dll": b"loader 9", "aol-bootstrap.dll": b"bootstrap 9",
              "aol/plugins/aol-fixes.dll": b"fixes 9", "affinity-on-linux.exe": b"launcher 9"}
    vkd3d = {"x64/d3d12.dll": b"d3d12 9", "x64/d3d12core.dll": b"d3d12core 9"}
    title = {"aol/plugins/aol-document-title.dll": b"title 9"}
    cat = catalog.parse({"schema": 1, "wine": [
        {"id": "12.0-rc1-r5", "version": "12.0-rc1", "revision": 5, "recommended": True,
         "url": "https://e.org/w", "sha256": "a" * 64, "size": 1}], "pieces": {
        "vkd3d-proton": piece("vkd3d.tar.xz", "vkd3d-proton-9", vkd3d),
        "loader": piece("loader.tar.xz", "aol-loader", loader),
        "document-title": piece("title.tar.xz", "aol-document-title", title),
        "launcher": {"in": "loader", "files": {"affinity-on-linux.exe": sha(b"launcher 9")}},
    }})

    def fetch(url, dest, progress, total):
        Path(dest).write_bytes(served[url])

    prefix = tmp_path / "AppDir" / "wineprefix"
    app = prefix / "drive_c" / "Program Files" / "Affinity" / "Affinity"
    (app / "aol" / "plugins").mkdir(parents=True)
    (app / "Affinity.exe").write_bytes(b"MZ")
    (app / "aol-loader.dll").write_bytes(b"loader 1.0.2")
    (app / "aol" / "plugins" / "aol-fixes.dll").write_bytes(b"fixes 1.0.2")
    (app / "affinity-on-linux.exe").write_bytes(b"launcher 1.0")
    (prefix / "user.reg").write_text(HEAD)

    now = build.current_pieces(prefix, MANAGER, tmp_path, {"catalog": cat, "fetch": fetch})

    assert list(now) == ["vkd3d-proton", "loader", "document-title", "launcher"]
    for rel, data in {**loader, **title}.items():
        assert (app / rel).read_bytes() == data, rel
    assert (app / "d3d12.dll").read_bytes() == b"d3d12 9"
    assert '"d3d12"="native,builtin"' in (prefix / "user.reg").read_text()
    # Downloads and the unpacked pieces stay in the build folder.
    assert (tmp_path / "cache" / "AffinityOnLinux" / "downloads").is_dir()
    assert (tmp_path / "manager" / "Store").is_dir()


FACADES = ("System.Runtime.WindowsRuntime", "System.Runtime.WindowsRuntime.UI.Xaml")


def _facade(prefix, name):
    return (prefix / "drive_c/windows/Microsoft.NET/assembly/GAC_MSIL" / name
            / "v4.0_4.0.0.0__b77a5c561934e089" / f"{name}.dll")


@pytest.mark.skipif(not (MANAGER / "affinity_manager" / "setup" / "checks.py").is_file(),
                    reason="needs an Affinity on Linux Manager checkout (set AFFINITY_MANAGER)")
def test_a_prefix_with_the_winrt_facades_is_left_as_it_is(tmp_path):
    prefix = tmp_path / "wineprefix"
    for name in FACADES:
        _facade(prefix, name).parent.mkdir(parents=True)
        _facade(prefix, name).write_bytes(b"facade")

    def fetch(*a):
        raise AssertionError("nothing should be downloaded")

    now = build.current_pieces(prefix, MANAGER, tmp_path, {"fetch": fetch},
                               keys=build.PREFIX_ROWS)
    assert list(now) == ["winrt-facades"]
    assert _facade(prefix, FACADES[0]).read_bytes() == b"facade"


@pytest.mark.skipif(not (MANAGER / "affinity_manager" / "setup" / "checks.py").is_file(),
                    reason="needs an Affinity on Linux Manager checkout (set AFFINITY_MANAGER)")
def test_a_prefix_without_the_winrt_facades_is_not_built_without_them(tmp_path, monkeypatch):
    """A prefix from before 2026-12-11: the build installs the facades, and
    when it cannot, stops with the reason instead of packing an image whose
    Canva sign-in would leave a black window."""
    prefix = tmp_path / "wineprefix"
    (prefix / "drive_c").mkdir(parents=True)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "real-cache"))

    def fetch(url, dest, progress, total):
        raise OSError("no network in the test")

    with pytest.raises(SystemExit) as exit_:
        build.current_pieces(prefix, MANAGER, tmp_path, {"fetch": fetch},
                             keys=build.PREFIX_ROWS)
    assert ".NET WinRT facades could not be installed in the image" in str(exit_.value)
    assert not _facade(prefix, FACADES[0]).exists()
