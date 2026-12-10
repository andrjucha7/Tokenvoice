"""`tokenvoice install` / `tokenvoice uninstall`: make every change the integrations need, and undo it (D10, D17).

Items:
- `claude`, `codex`: the hook copied into our data dir, plus one entry per event in
  ~/.claude/settings.json or ~/.codex/hooks.json (D18: one hook script, `--harness`);
- `pi`: the extension copied into ~/.pi/agent/extensions;
- `aliases`: a marked block of `tokenvoice run` aliases in ~/.zshrc (or ~/.bashrc);
- `path`: a ~/.local/bin/tokenvoice symlink to the running CLI.

Adapters are copied, not symlinked: the repo may sit in an iCloud folder whose files get
evicted, and a hook blocking on a download would stall the agent.

Every change is recorded in `<data>/install-manifest.json` before the next step, so a
failure half-way is still undone by `uninstall`. Uninstall removes only what the manifest
lists and leaves the user's own edits; it never restores a backup. A backup
(`<file>.tokenvoice-bak`) is taken once, before our first change to a file the user had.

The CLI and tokenvoiced (for the app, D17) both change the manifest, so install, uninstall
and refresh hold an exclusive file lock (`<manifest>.lock`) for their whole read-modify-write.
"""

from __future__ import annotations

import contextlib
import fcntl
import functools
import json
import os
import re
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .remote_install import EVENTS, OLD_HOOK  # OLD_HOOK: the Claude-only hook before S5
from .remote_install import HOOK as HOOK_NAME

REPO = Path(__file__).resolve().parents[2]
HOOK = REPO / "hooks" / HOOK_NAME
PI_EXTENSION = REPO / "integrations" / "pi" / "tokenvoice.ts"

ITEMS = ("claude", "codex", "pi", "aliases", "path")
HARNESSES = ("claude", "codex", "pi")
BLOCK_START = "# >>> tokenvoice >>>"
BLOCK_END = "# <<< tokenvoice <<<"
# The aliases call `tokenvoice` from ~/.local/bin, which not every shell has on its PATH (S13 try-it);
# the app installs with launchd's PATH, so only the shell can tell. Bash and zsh read this alike.
ON_PATH = 'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$HOME/.local/bin:$PATH" ;; esac\n'
MANIFEST = "install-manifest.json"

BACKUP = ".tokenvoice-bak"
# A hook command from an earlier install, under an older data dir (D6: still ours to replace).
_LEGACY = re.compile(rf"/(tokenvoice|agentvoice)/hooks/({re.escape(HOOK_NAME)}|{re.escape(OLD_HOOK)})\b", re.IGNORECASE)

def _exclusive(method):
    """Run `method` holding the manifest lock; `__wrapped__` is the unlocked method."""
    @functools.wraps(method)
    def locked(self, *args, **kwargs):
        with self.locked():
            return method(self, *args, **kwargs)
    return locked


class IntegrationError(Exception):
    """A step could not be done; the file is left as it was. `report` holds the steps done before it."""

    def __init__(self, message: str, report: Report | None = None):
        super().__init__(message)
        self.report = report


@dataclass(frozen=True)
class Bundle:
    """What gets installed: the hook and Pi extension sources, the CLI the symlink points at,
    and the Python the hooks run on."""

    hook: Path
    pi_extension: Path
    cli: Path
    # The Python that runs tokenvoiced, the release's own in the app (S13). No default: /usr/bin/python3
    # asks a Mac without the Command Line Tools to install them.
    python: Path


@dataclass(frozen=True)
class ItemStatus:
    item: str
    state: str  # installed | missing | update needed | edited
    detected: bool  # the harness's config dir exists (always True for aliases and path)
    version: str | None = None  # the installed adapter copy's VERSION, when it has one
    detail: str = ""

    def to_json(self) -> dict:
        return asdict(self)


_VERSION = re.compile(r"""\bVERSION\s*=\s*["']([a-z]+)/(\d+)["']""")


def adapter_version(text: str | None) -> tuple[str, int] | None:
    """`("hook", 3)` for a copy whose source says `VERSION = "hook/3"`."""
    m = _VERSION.search(text or "")
    return (m.group(1), int(m.group(2))) if m else None


def _shown_version(v: tuple[str, int] | None) -> str | None:
    return f"{v[0]}/{v[1]}" if v else None


@dataclass(frozen=True)
class _Copy:
    """An adapter file we copy out of the app bundle, and the items that run it."""
    source: Path
    mode: int
    items: tuple[str, ...]


@dataclass
class Report:
    changed: list[tuple[str, Path]] = field(default_factory=list)  # (what was done, file)
    unchanged: list[Path] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)  # (file, why)
    items: list[str] = field(default_factory=list)
    rc: Path | None = None
    stray_lines: list[str] = field(default_factory=list)  # TokenVoice lines in the rc file, outside the block
    bin_missing_from_path: Path | None = None


# ---------- files ----------

def _write(path: Path, text: str, mode: int = 0o644) -> None:
    """Write atomically, keeping the mode of what was there; a symlink stays a symlink."""
    target = Path(os.path.realpath(path))
    if target.exists():
        mode = target.stat().st_mode & 0o7777
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tokenvoice.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            tmp.unlink()


def _read(path: Path) -> str | None:
    """The file's text, or None if there is none."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def _backup(path: Path) -> Path | None:
    """Copy the file the user had, once; an existing backup is never overwritten."""
    bak = path.with_name(path.name + BACKUP)
    if not path.exists():
        return None
    if not bak.exists():
        shutil.copy(path, bak)  # the target's text and mode
    return bak


def _load_hooks_file(path: Path, shown: str) -> tuple[dict, str | None]:
    raw = _read(path)
    if raw is None or not raw.strip():
        return {}, raw
    try:
        settings = json.loads(raw)
    except ValueError:
        raise IntegrationError(f"{shown} is not valid JSON; left it alone") from None
    if not isinstance(settings, dict):
        raise IntegrationError(f"{shown} is not a JSON object; left it alone")
    if not isinstance(settings.get("hooks", {}), dict):
        raise IntegrationError(f"`hooks` in {shown} is not an object; left it alone")
    return settings, raw


def _dump(settings: dict) -> str:
    return json.dumps(settings, indent=2, ensure_ascii=False) + "\n"


def _inner_hooks_without(entries: list, drop) -> list:
    """The event's entries minus the inner hooks `drop` picks; entries left empty go too."""
    kept = []
    for entry in entries or []:
        if isinstance(entry, dict) and isinstance(entry.get("hooks"), list):
            inner = [h for h in entry["hooks"] if not (isinstance(h, dict) and drop(str(h.get("command") or "")))]
            if not inner:
                continue
            entry = dict(entry, hooks=inner)
        kept.append(entry)
    return kept


def _hook_commands(settings: dict):
    """Every inner hook command in a hooks file, under any event."""
    for event in settings.get("hooks", {}).values():
        for entry in event if isinstance(event, list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("hooks"), list):
                yield from (str(h.get("command") or "") for h in entry["hooks"] if isinstance(h, dict))


def _alias(harness: str) -> str:
    return f"alias {harness}='tokenvoice run {harness}'\n"


def _split_block(lines: list[str]) -> tuple[list[str], list[str]] | None:
    """The lines before and after our block, or None if there is none. The block is the last
    start line before the first end line after it, so a lone start line the user left above
    is not taken for ours."""
    start = None
    for i, line in enumerate(lines):
        if line.rstrip("\n") == BLOCK_START:
            start = i
        elif line.rstrip("\n") == BLOCK_END and start is not None:
            return lines[:start], lines[i + 1:]
    return None


class Integrations:
    def __init__(self, home: Path, data: Path, bundle: Bundle, shell: str | None = None, path_env: str | None = None):
        self.home, self.data, self.bundle = Path(home), Path(data), bundle
        self.shell = shell if shell is not None else os.environ.get("SHELL", "")
        self.path_env = path_env if path_env is not None else os.environ.get("PATH", "")

    # ---------- what is where ----------

    def detect(self) -> list[str]:
        """The harnesses whose config dir exists."""
        return [h for h in HARNESSES if (self.home / f".{h}").is_dir()]

    def shown(self, path: Path) -> str:
        return display(path, self.home)

    @property
    def manifest_path(self) -> Path:
        return self.data / MANIFEST

    @property
    def hook_copy(self) -> Path:
        return self.data / "hooks" / HOOK_NAME

    @property
    def rc_path(self) -> Path:
        return self.home / (".bashrc" if Path(self.shell).name == "bash" else ".zshrc")

    def aliases(self) -> tuple[str, Path]:
        """The aliases' state, as `status()` has it, and the file their block is in (from the
        manifest; without one, where it would go). One manifest read, for the S27 hint."""
        try:
            entries = self._load_manifest()
        except IntegrationError:
            return "edited", self.rc_path
        rc = next((Path(e["file"]) for e in entries if e.get("kind") == "block"), self.rc_path)
        return self._item_status("aliases", entries).state, rc

    @property
    def link_path(self) -> Path:
        return self.home / ".local" / "bin" / "tokenvoice"

    def hooks_file(self, harness: str) -> Path:
        return self.home / ".claude" / "settings.json" if harness == "claude" else self.home / ".codex" / "hooks.json"

    def command(self, harness: str) -> str:
        # -I: no PYTHON* variables, user site or script directory; -B: no .pyc into the signed bundle.
        return f"{_quoted(self.bundle.python)} -I -B {_quoted(self.hook_copy)} --harness {harness}"

    def _is_ours(self, command: str) -> bool:
        under_data = any(f"{self.data}/hooks/{name}" in command for name in (HOOK_NAME, OLD_HOOK))
        return under_data or bool(_LEGACY.search(command))

    # ---------- manifest ----------

    @contextlib.contextmanager
    def locked(self):
        """Hold the manifest lock: other processes (and other Integrations here) wait."""
        self.data.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.manifest_path.with_name(MANIFEST + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)  # closing drops the lock

    def _load_manifest(self) -> list[dict]:
        raw = _read(self.manifest_path)
        if not raw:
            return []
        try:
            entries = json.loads(raw)["entries"]
            if isinstance(entries, list) and all(isinstance(e, dict) and "kind" in e and "file" in e for e in entries):
                return entries
        except (ValueError, TypeError, KeyError):
            pass
        raise IntegrationError(f"{self.shown(self.manifest_path)} is unreadable; left it alone")

    def _save_manifest(self, entries: list[dict]) -> None:
        if not entries:
            if self.manifest_path.exists():
                self.manifest_path.unlink()
            return
        text = json.dumps({"version": 1, "entries": entries}, indent=2) + "\n"
        if _read(self.manifest_path) != text:
            _write(self.manifest_path, text, 0o600)

    def _record(self, entries: list[dict], new: dict) -> None:
        """Add or update the entry for (kind, file) and save at once, before the next step."""
        for i, old in enumerate(entries):
            if (old["kind"], old["file"]) == (new["kind"], new["file"]):
                new = dict(new)
                if "created" in new:  # the file existed at the rerun because we created it the first time
                    new["created"] = old.get("created", False) or new["created"]
                if "backup" in new:  # the backup is taken once
                    new["backup"] = old.get("backup") or new["backup"]
                entries[i] = new
                break
        else:
            entries.append(new)
        self._save_manifest(entries)

    # ---------- install ----------

    @_exclusive
    def install(self, items: list[str] | None = None) -> Report:
        items = list(items) if items else [*self.detect(), "aliases", "path"]
        unknown = [i for i in items if i not in ITEMS]
        if unknown:
            raise ValueError(f"unknown item {', '.join(unknown)}; pick from {', '.join(ITEMS)}")
        report = Report(items=[i for i in ITEMS if i in items])
        entries = self._load_manifest()
        for item in report.items:
            try:
                getattr(self, f"_install_{item}")(entries, report)
            except IntegrationError as exc:
                exc.report = report
                raise
            except OSError as exc:
                path = Path(exc.filename) if exc.filename else None
                where = self.shown(path) if path else item
                raise IntegrationError(f"could not change {where}: {exc.strerror or exc}", report) from exc
        return report

    def _copy(self, dst: Path, entries: list[dict], report: Report) -> None:
        text = self._copies[dst].source.read_text(encoding="utf-8")  # before the record: a broken bundle records nothing
        self._record(entries, {"kind": "copy", "file": str(dst)})
        if self._put(dst, text):
            report.changed.append(("copied", dst))

    def _put(self, dst: Path, text: str) -> bool:
        """Write an adapter copy with its mode; whether its text changed."""
        changed = _read(dst) != text
        if changed:
            _write(dst, text, self._copies[dst].mode)
        os.chmod(dst, self._copies[dst].mode)
        return changed

    def _change(self, path: Path, raw: str | None, text: str, what: str, entry: dict,
                entries: list[dict], report: Report) -> None:
        """Back up, record, then write: uninstall finds the change even if we die right after it."""
        changed = raw != text
        backup = _backup(path) if changed else None
        self._record(entries, {**entry, "file": str(path), "created": raw is None,
                               "backup": str(backup) if backup else None})
        if changed:
            _write(path, text)
            report.changed.append((what, path))
        else:
            report.unchanged.append(path)

    def _install_hooks(self, harness: str, entries: list[dict], report: Report) -> None:
        path = self.hooks_file(harness)
        settings, raw = _load_hooks_file(path, self.shown(path))  # before anything changes
        self._copy(self.hook_copy, entries, report)
        command = self.command(harness)
        hooks = settings.setdefault("hooks", {})
        for event in EVENTS:
            kept = _inner_hooks_without(hooks.get(event), self._is_ours)
            kept.append({"hooks": [{"type": "command", "command": command, "timeout": 2}]})
            hooks[event] = kept
        self._change(path, raw, _dump(settings), f"{len(EVENTS)} hook entries",
                     {"item": harness, "kind": "hooks", "commands": [command]}, entries, report)

    def _install_claude(self, entries, report):
        # An old OLD_HOOK copy stays: settings.local.json or a project's settings may still run it,
        # and a missing hook makes python3 exit 2, which Claude Code takes as "block the prompt".
        self._install_hooks("claude", entries, report)

    def _install_codex(self, entries, report):
        self._install_hooks("codex", entries, report)

    def _install_pi(self, entries, report):
        self._copy(self.pi_path, entries, report)

    def _install_aliases(self, entries, report):
        path = self.rc_path
        report.rc = path
        raw = _read(path)
        lines = (raw or "").splitlines(keepends=True)
        block = [BLOCK_START + "\n", "# Added by `tokenvoice install`; `tokenvoice uninstall` removes it.\n",
                 ON_PATH, *(_alias(h) for h in self.detect()), BLOCK_END + "\n"]
        before, after = _split_block(lines) or (
            lines + (["\n"] if lines and not lines[-1].endswith("\n") else []), [])
        new, outside = before + block + after, before + after
        report.stray_lines = [line.rstrip("\n") for line in outside if "tokenvoice" in line.lower()]
        self._change(path, raw, "".join(new), "alias block", {"item": "aliases", "kind": "block"}, entries, report)

    def _install_path(self, entries, report):
        link, cli = self.link_path, self.bundle.cli
        if str(link.parent) not in self.path_env.split(os.pathsep):
            report.bin_missing_from_path = link.parent
        ours = link.is_symlink() and Path(os.readlink(link)) == cli
        if not ours and (link.exists() or link.is_symlink()):
            report.skipped.append((link, "something else is there; left it alone"))
            return
        self._record(entries, {"item": "path", "kind": "link", "file": str(link), "target": str(cli)})
        if ours:
            report.unchanged.append(link)
        else:
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(cli)
            report.changed.append(("linked to " + str(cli), link))

    # ---------- status and refresh (D5, D17, D19) ----------

    @property
    def pi_path(self) -> Path:
        return self.home / ".pi" / "agent" / "extensions" / "tokenvoice.ts"

    @property
    def _copies(self) -> dict[Path, _Copy]:
        """Every adapter copy we install: Claude and Codex share the hook, Pi has its extension."""
        return {self.hook_copy: _Copy(self.bundle.hook, 0o755, ("claude", "codex")),
                self.pi_path: _Copy(self.bundle.pi_extension, 0o644, ("pi",))}

    @staticmethod
    def _older(have: tuple[str, int] | None, bundled: tuple[str, int] | None) -> bool:
        return bundled is not None and (have is None or have[1] < bundled[1])

    def status(self) -> list[ItemStatus]:
        """Each item's state, from the manifest and the files it lists. Reads only."""
        try:
            entries = self._load_manifest()
        except IntegrationError as exc:
            return [ItemStatus(i, "edited", self._detected(i), detail=str(exc)) for i in ITEMS]
        return [self._item_status(item, entries) for item in ITEMS]

    def _detected(self, item: str) -> bool:
        return item not in HARNESSES or (self.home / f".{item}").is_dir()

    def _item_status(self, item: str, entries: list[dict]) -> ItemStatus:
        detected = self._detected(item)
        copy = next((p for p, c in self._copies.items() if item in c.items), None)
        # Copy entries carry no item: a copy only one item runs (Pi's) is all that item has.
        sole = copy is not None and self._copies[copy].items == (item,)
        own = [e for e in entries if e.get("item") == item or (sole and e["file"] == str(copy))]
        if not own:
            return ItemStatus(item, "missing", detected)
        mine = own + [e for e in entries if copy and e not in own and e["kind"] == "copy" and e["file"] == str(copy)]
        have = adapter_version(_read(copy)) if copy is not None else None
        version = _shown_version(have)
        for e in mine:
            path = Path(e["file"])
            if not self._entry_in_place(e, path):
                return ItemStatus(item, "edited", detected, version, f"{self.shown(path)} no longer has it")
        if copy is not None and self._older(have, adapter_version(_read(self._copies[copy].source))):
            return ItemStatus(item, "update needed", detected, version, f"{self.shown(copy)} is older than this release")
        if any(e["kind"] == "hooks" and e.get("commands") != [self.command(item)] for e in own):
            return ItemStatus(item, "update needed", detected, version, "the hooks run on another Python")
        for e in own:
            if e["kind"] == "block" and (why := self._block_outdated(Path(e["file"]))):
                return ItemStatus(item, "update needed", detected, version, why)
        return ItemStatus(item, "installed", detected, version)

    def _block_outdated(self, path: Path) -> str | None:
        """Why the alias block needs rewriting, or None."""
        lines = (_read(path) or "").splitlines(keepends=True)
        split = _split_block(lines)
        block = lines[len(split[0]):len(lines) - len(split[1])] if split else []
        if ON_PATH not in block:  # blocks from before S13 call `tokenvoice` without it
            return "the alias block doesn't put ~/.local/bin on the PATH"
        # A harness installed after the block runs outside `tokenvoice run` (S27).
        if missing := [h for h in self.detect() if _alias(h) not in block]:
            return f"the alias block has no alias for {', '.join(missing)}"
        return None

    def _entry_in_place(self, entry: dict, path: Path) -> bool:
        kind = entry["kind"]
        if kind == "copy":
            return path.is_file()
        if kind == "hooks":
            try:
                settings, _ = _load_hooks_file(path, self.shown(path))
            except IntegrationError:
                return False
            ours = set(entry.get("commands") or [])
            return bool(ours) and ours <= set(_hook_commands(settings))
        if kind == "block":
            return _split_block((_read(path) or "").splitlines(keepends=True)) is not None
        if kind == "link":
            return path.is_symlink() and os.readlink(path) == entry["target"]
        return False

    def refresh(self) -> Report:
        """Re-copy each adapter copy the manifest lists that is older than the bundled one.

        Runs at every app launch without asking (D5): it changes nothing else, never
        re-creates a copy the user removed and never replaces a newer one."""
        if not self.manifest_path.exists():
            return Report()  # nothing installed: don't even create the data dir for the lock
        return self._refresh()

    @_exclusive
    def _refresh(self) -> Report:
        report = Report()
        try:
            entries = self._load_manifest()
        except IntegrationError as exc:
            report.skipped.append((self.manifest_path, str(exc)))
            return report
        for e in entries:
            path = Path(e["file"])
            copy = self._copies.get(path)
            if e["kind"] != "copy" or copy is None or not path.is_file():
                continue
            text = _read(copy.source)
            if text is None:  # a broken app bundle: say so rather than refresh nothing
                report.skipped.append((path, f"the bundled {copy.source} is missing"))
                continue
            before, bundled = adapter_version(_read(path)), adapter_version(text)
            if not self._older(before, bundled):
                continue
            try:
                self._put(path, text)
            except OSError as exc:
                report.skipped.append((path, exc.strerror or str(exc)))
                continue
            was = _shown_version(before) or "an unversioned copy"
            report.changed.append((f"updated {was} to {_shown_version(bundled)}", path))
        return report

    # ---------- uninstall ----------

    @_exclusive
    def uninstall(self, items: list[str] | None = None) -> Report:
        """Undo what the manifest lists: everything, or only `items`' entries. The shared hook
        copy goes with the last harness that runs it."""
        unknown = [i for i in items or () if i not in ITEMS]
        if unknown:
            raise ValueError(f"unknown item {', '.join(unknown)}; pick from {', '.join(ITEMS)}")
        report = Report()
        entries = self._load_manifest()
        if not entries:
            self._save_manifest([])
            return report
        for entry in reversed(self._entries_of(entries, items)):
            path = Path(entry["file"])
            try:
                done = getattr(self, f"_undo_{entry['kind']}")(entry, path)
            except (IntegrationError, OSError) as exc:
                report.skipped.append((path, str(exc)))
                continue
            if done:
                report.changed.append((done, path))
            else:
                report.unchanged.append(path)
            entries.remove(entry)
            self._save_manifest(entries)
        return report

    def _entries_of(self, entries: list[dict], items: list[str] | None) -> list[dict]:
        if not items:
            return list(entries)
        hooks_left = any(e.get("item") in HARNESSES and e.get("item") not in items for e in entries)

        def picked(e: dict) -> bool:
            if e.get("item") in items:
                return True
            copy = self._copies.get(Path(e["file"])) if e["kind"] == "copy" else None
            if copy is None:
                return False
            if len(copy.items) == 1:
                return copy.items[0] in items
            return not hooks_left  # the hook copy, also when no harness entry is left to run it

        return [e for e in entries if picked(e)]

    def _undo_copy(self, entry, path):
        # A missing hook makes python3 exit 2, which Claude Code takes as "block the prompt".
        # A hooks entry left in the manifest failed to undo, so its file still runs the hook.
        if path == self.hook_copy:
            for harness in ("claude", "codex"):
                if self._runs_hook_copy(self.hooks_file(harness)):
                    raise IntegrationError(f"{self.shown(self.hooks_file(harness))} still runs it; kept it")
        if path.exists():
            path.unlink()
            return "removed"
        return None

    def _runs_hook_copy(self, path: Path) -> bool:
        """Whether a hooks file, ours or hand-made, has a command running our hook copy."""
        try:
            settings, _ = _load_hooks_file(path, self.shown(path))
        except IntegrationError:
            return True  # can't tell, so keep the hook
        names = {str(self.hook_copy), _quoted(self.hook_copy)}
        return any(name in command for command in _hook_commands(settings) for name in names)

    def _undo_hooks(self, entry, path):
        settings, raw = _load_hooks_file(path, self.shown(path))
        if raw is None:
            return None
        ours = set(entry.get("commands") or [])
        hooks = settings.get("hooks", {})
        for event in EVENTS:
            if event not in hooks:
                continue
            kept = _inner_hooks_without(hooks[event], lambda c: c in ours)
            if kept:
                hooks[event] = kept
            else:
                del hooks[event]
        if entry.get("created") and settings in ({}, {"hooks": {}}):
            path.unlink()
            return "removed (TokenVoice created it)"
        text = _dump(settings)
        if text == raw:
            return None
        _write(path, text)
        return "removed the hook entries"

    def _undo_block(self, entry, path):
        raw = _read(path)
        if raw is None:
            return None
        lines = raw.splitlines(keepends=True)
        split = _split_block(lines)
        if not split:
            return None
        text = "".join(split[0] + split[1])
        if entry.get("created") and not text.strip():
            path.unlink()
            return "removed (TokenVoice created it)"
        _write(path, text)
        return "removed the alias block"

    def _undo_link(self, entry, path):
        if path.is_symlink() and os.readlink(path) == entry["target"]:
            path.unlink()
            return "removed"
        return None


def running_cli() -> Path:
    """The `tokenvoice` script of the venv this runs in, for the ~/.local/bin symlink."""
    script = Path(sys.executable).parent / "tokenvoice"
    return script if script.exists() else Path(os.path.realpath(sys.argv[0]))


def hook_python(prefix: Path, executable: Path) -> Path:
    """The runtime's bin/python3, the path Supervisor starts tokenvoiced on, whether this CLI was
    started on python3 or python3.12; the running Python when the runtime has no python3."""
    python3 = prefix / "bin" / "python3"
    return python3 if python3.exists() else executable


def _quoted(path: Path) -> str:
    # Always quoted, unlike shlex.quote, so the command text _is_ours matches never changes shape.
    return "'" + str(path).replace("'", "'\\''") + "'"


def for_user(home: Path | None = None, data: Path | None = None) -> Integrations:
    """The integrations of this user with this release's adapters: what the CLI and tokenvoiced use."""
    from .client import data_dir

    # The hooks run on the Python running this: the release's own in the app, the venv's in dev.
    bundle = Bundle(HOOK, PI_EXTENSION, running_cli(), hook_python(Path(sys.prefix), Path(sys.executable)))
    return Integrations(home or Path.home(), data or data_dir(), bundle)


# ---------- reports ----------

def display(path: Path, home: Path) -> str:
    path, home = Path(path), Path(home)
    try:
        return "~/" + str(path.relative_to(home))
    except ValueError:
        return str(path)


def install_report(report: Report, home: Path) -> str:
    lines = []
    for what, path in report.changed:
        lines.append(f"  changed   {display(path, home)}: {what}")
    for path in report.unchanged:
        lines.append(f"  in place  {display(path, home)}")
    for path, why in report.skipped:
        lines.append(f"  skipped   {display(path, home)}: {why}")
    lines = ["TokenVoice install:", *(lines or ["  nothing to do"])]
    steps = []
    if "codex" in report.items:
        steps.append("Open Codex and trust the new hook with /hooks: Codex runs it only after that.")
    if "pi" in report.items:
        steps.append("Run /reload in open Pi sessions.")
    if report.rc:
        steps.append(f"Open a new terminal (or `source {display(report.rc, home)}`) to get the aliases.")
    if report.bin_missing_from_path and not report.rc:  # the alias block adds it to the PATH
        steps.append(f"{display(report.bin_missing_from_path, home)} is not on your PATH; add it so `tokenvoice` is found.")
    if report.stray_lines:
        steps.append(f"These TokenVoice lines in {display(report.rc, home)} sit outside the block; "
                     "remove the ones the block now covers:")
    if steps:
        lines += ["", "Next:", *(f"- {s}" for s in steps), *(f"    {line}" for line in report.stray_lines)]
    return "\n".join(lines)


def uninstall_report(report: Report, home: Path) -> str:
    if not report.changed and not report.unchanged and not report.skipped:
        return "Nothing to uninstall: no TokenVoice install was recorded."
    lines = ["TokenVoice uninstall:"]
    lines += [f"  {display(p, home)}: {what}" for what, p in report.changed]
    lines += [f"  {display(p, home)}: nothing of ours left" for p in report.unchanged]
    lines += [f"  {display(p, home)}: kept, {why}" for p, why in report.skipped]
    if report.skipped:
        lines.append("Rerun `tokenvoice uninstall` after fixing these.")
    lines.append("Backups (*.tokenvoice-bak) are kept. Open a new terminal to drop the aliases.")
    return "\n".join(lines)
