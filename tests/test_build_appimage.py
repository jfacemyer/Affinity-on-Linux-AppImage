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
