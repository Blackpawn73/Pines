#!/usr/bin/env python3
"""Offline installer/updater for Pines source release ZIPs (Python 3.9+).

Only two managed application archives are replaced. Notes, configuration,
old extracted projects and existing example files are not updated or removed.
Close all Pines sessions before using install or rollback.
Use only trusted release ZIPs: this is not a signature verifier.
"""
from __future__ import annotations

import argparse
import ast
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager

DEFAULT_ROOT = Path.home() / "apps" / "pines"
CURRENT = "pines.pyz"
PREVIOUS = "pines-previous.pyz"
HELPER = "pines_update.py"
LAUNCHER = b"from pines.__main__ import main\nraise SystemExit(main())\n"
MAX_RELEASE_SIZE = 32 * 1024 * 1024
REQUIRED = {"__init__.py", "__main__.py", "model.py", "textfile.py", "ui.py",
            "actions.py", "mathrender.py", "themes.py"}
MODULE_NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\.py\Z")
EXAMPLE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.txt\Z")
VERSION_PATTERN = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")


class UpdateError(Exception):
    pass


def version_from_source(source: bytes) -> str:
    tree = ast.parse(source, filename="pines/__init__.py")
    versions = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets):
                value = ast.literal_eval(node.value)
                if isinstance(value, str) and VERSION_PATTERN.fullmatch(value):
                    versions.append(value)
                else:
                    raise UpdateError("invalid Pines version")
    if len(versions) != 1:
        raise UpdateError("release must contain exactly one literal Pines version")
    return versions[0]


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def checked_members(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Reject unsafe/ambiguous archives before reading any payload."""
    result = {}
    seen = set()
    total = 0
    for info in archive.infolist():
        name = info.filename
        parts = name.rstrip("/").split("/")
        if (not name or "\\" in name or ":" in name or
                any(part in ("", ".", "..") for part in parts)):
            raise UpdateError(f"unsafe archive member: {name!r}")
        folded = name.rstrip("/").casefold()
        if folded in seen:
            raise UpdateError(f"duplicate archive member: {name!r}")
        seen.add(folded)
        # Unix symlink or special file, if the archive supplies Unix mode bits.
        kind = (info.external_attr >> 16) & 0o170000
        if kind not in (0, 0o100000, 0o040000):
            raise UpdateError(f"unsupported archive member: {name!r}")
        total += info.file_size
        if total > MAX_RELEASE_SIZE:
            raise UpdateError("release exceeds the 32 MiB safety limit")
        if not info.is_dir():
            result[name] = info
    return result


def read_release(path: Path) -> tuple[str, dict[str, bytes], dict[str, bytes]]:
    """Read official source layout; never extract arbitrary archive paths."""
    with zipfile.ZipFile(path) as archive:
        members = checked_members(archive)
        modules = {}
        examples = {}
        for name, info in members.items():
            if name.startswith("pines/pines/"):
                leaf = name[len("pines/pines/"):]
                if not MODULE_NAME.fullmatch(leaf):
                    raise UpdateError(f"unsupported package layout: {name!r}")
                data = archive.read(info)
                compile(data, name, "exec")
                modules[leaf] = data
            elif name.startswith("pines/examples/"):
                leaf = name[len("pines/examples/"):]
                if EXAMPLE_NAME.fullmatch(leaf):
                    examples[leaf] = archive.read(info)
        missing = REQUIRED - modules.keys()
        if missing or "pines/pyproject.toml" not in members:
            raise UpdateError("not a supported Pines source release ZIP" +
                              (f" (missing {', '.join(sorted(missing))})" if missing else ""))
        if archive.testzip() is not None:
            raise UpdateError("release ZIP failed its CRC check")
    return version_from_source(modules["__init__.py"]), modules, examples


def check_regular(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise UpdateError(f"refusing to replace non-regular file: {path}")


def installed_version(path: Path) -> str | None:
    check_regular(path)
    if not path.exists():
        return None
    try:
        with zipfile.ZipFile(path) as archive:
            members = checked_members(archive)
            if any(name != "__main__.py" and (not name.startswith("pines/") or
                    not MODULE_NAME.fullmatch(name[len("pines/"):])) for name in members):
                raise UpdateError("unexpected files inside managed application")
            if not {"pines/" + m for m in REQUIRED}.issubset(members):
                raise UpdateError("missing application modules")
            if archive.read("__main__.py") != LAUNCHER:
                raise UpdateError("unrecognized application launcher")
            if archive.testzip() is not None:
                raise UpdateError("application archive failed its CRC check")
            return version_from_source(archive.read("pines/__init__.py"))
    except (OSError, KeyError, ValueError, SyntaxError, zipfile.BadZipFile, UpdateError) as exc:
        raise UpdateError(f"cannot verify managed application {path}: {exc}") from exc


@contextmanager
def temporary_file(root: Path):
    fd, name = tempfile.mkstemp(prefix=".pines-update-", suffix=".tmp", dir=root)
    os.close(fd)
    path = Path(name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


@contextmanager
def update_lock(root: Path):
    """Serialize updaters (not running editor sessions)."""
    lock = root / ".pines-update.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise UpdateError(f"another update may be running: {lock}\n"
                          "If a previous update crashed, remove this lock only after checking no updater is running.") from exc
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(str(os.getpid()) + "\n")
        yield
    finally:
        lock.unlink(missing_ok=True)


def build_application(path: Path, modules: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("__main__.py", LAUNCHER)
        for name, content in sorted(modules.items()):
            archive.writestr("pines/" + name, content)


def smoke_test(candidate: Path, version: str) -> None:
    """Check that the trusted new release actually imports and starts."""
    try:
        result = subprocess.run([sys.executable, "-I", str(candidate), "--version"],
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UpdateError(f"new application could not start: {exc}") from exc
    if result.returncode != 0 or result.stdout.strip() != f"pines {version}":
        raise UpdateError(f"new application failed its startup check: {result.stderr.strip()[:500]}")


def commit(root: Path, candidate: Path) -> None:
    """Stage a rollback copy, then atomically replace the current app file.

    If replacing the current application fails, restore the previous backup
    where possible. If interrupted after backup rotation, the current app is
    still intact (or already updated) and the backup contains the old current.
    """
    current, previous = root / CURRENT, root / PREVIOUS
    current_version = installed_version(current)
    previous_version = installed_version(previous)
    if current_version is None:
        os.replace(candidate, current)
        return
    with temporary_file(root) as old_current, temporary_file(root) as old_previous:
        shutil.copyfile(current, old_current)
        if previous_version is not None:
            shutil.copyfile(previous, old_previous)
        os.replace(old_current, previous)
        try:
            os.replace(candidate, current)
        except OSError:
            try:
                if previous_version is not None:
                    os.replace(old_previous, previous)
                else:
                    previous.unlink()
            except OSError as restore_error:
                raise UpdateError("update failed; current application is unchanged, "
                                  f"but backup rotation could not be reversed: {restore_error}") from restore_error
            raise


def write_if_absent(path: Path, content: bytes) -> bool:
    """Create optional helper/examples without replacing existing user files."""
    try:
        with path.open("xb") as stream:
            stream.write(content)
        return True
    except FileExistsError:
        return False


def install(root: Path, release: Path) -> str:
    if sys.version_info < (3, 9):
        raise UpdateError("Pines requires Python 3.9 or newer")
    version, modules, examples = read_release(release)
    root.mkdir(parents=True, exist_ok=True)
    with update_lock(root):
        current = installed_version(root / CURRENT)
        installed_version(root / PREVIOUS)
        if current is not None and version_key(version) < version_key(current):
            raise UpdateError(f"refusing downgrade from {current} to {version}; use rollback instead")
        changed = current != version
        if changed:
            with temporary_file(root) as candidate:
                build_application(candidate, modules)
                if installed_version(candidate) != version:
                    raise UpdateError("built application failed validation")
                smoke_test(candidate, version)
                commit(root, candidate)
        # Optional files never determine whether the application update succeeds.
        try:
            write_if_absent(root / HELPER, Path(__file__).read_bytes())
        except OSError as exc:
            print(f"Warning: could not install updater helper: {exc}", file=sys.stderr)
        examples_dir = root / "examples"
        try:
            if examples_dir.is_symlink():
                raise UpdateError("examples directory is a symbolic link; skipped")
            examples_dir.mkdir(exist_ok=True)
            for name, data in examples.items():
                write_if_absent(examples_dir / name, data)
        except (OSError, UpdateError) as exc:
            print(f"Warning: could not copy optional examples: {exc}", file=sys.stderr)
        return (f"Installed Pines {version} in {root}" if changed else
                f"Pines {version} is already installed in {root}")


def rollback(root: Path) -> str:
    if not root.is_dir():
        raise UpdateError("Pines is not installed here")
    with update_lock(root):
        current = installed_version(root / CURRENT)
        previous = installed_version(root / PREVIOUS)
        if previous is None:
            raise UpdateError("no previous version is available")
        with temporary_file(root) as candidate:
            shutil.copyfile(root / PREVIOUS, candidate)
            smoke_test(candidate, previous)
            commit(root, candidate)
        return f"Restored Pines {previous}" + (f" (previous slot now {current})" if current else "")


def status(root: Path) -> str:
    current = installed_version(root / CURRENT)
    previous = installed_version(root / PREVIOUS)
    return f"Installation: {root}\nCurrent: {current or 'not installed'}\nRollback: {previous or 'not available'}"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT,
                        help="installation directory (default: ~/apps/pines)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="show current and rollback versions")
    installer = commands.add_parser("install", help="install/update from a trusted source ZIP")
    installer.add_argument("release", type=Path)
    commands.add_parser("rollback", help="swap back to the previous version")
    args = parser.parse_args(argv)
    try:
        root = args.root.expanduser().resolve()
        if args.command == "install":
            message = install(root, args.release.expanduser())
        elif args.command == "rollback":
            message = rollback(root)
        else:
            message = status(root)
        print(message)
        return 0
    except (UpdateError, OSError, ValueError, SyntaxError, zipfile.BadZipFile, RuntimeError) as exc:
        print(f"Pines updater: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
