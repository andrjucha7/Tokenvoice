"""S7: `tokenvoice install` / `tokenvoice uninstall` make every change and undo it (D10, D17).

A real `Integrations` on a temp home with fixture settings files, edited by the "user"
between install and uninstall.
"""

import dataclasses
import json
import os
import stat
from pathlib import Path

import pytest

from tokenvoice import integrations
from tokenvoice.integrations import Bundle, IntegrationError, Integrations

USER_CLAUDE = {
    "model": "opus",
    "hooks": {
        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "guard.py"}]}],
        "Stop": [{"hooks": [{"type": "command", "command": "notify.sh"}]}],
    },
}
# The Python tokenvoiced runs on: the hooks run on it too, so a Mac needs no Python of its own (S13).
PYTHON = Path("/Applications/Token Voice.app/Contents/Resources/runtime/bin/python3")
ZSHRC = "export EDITOR=vim\n# TokenVoice\nalias claude=\"tokenvoice run claude\"\nalias ssh='tokenvoice ssh'\n"


@pytest.fixture
def env(tmp_path):
    home, data = tmp_path / "home", tmp_path / "data"
    for d in (".claude", ".codex", ".pi", ".local/bin"):
        (home / d).mkdir(parents=True)
    (home / ".claude" / "settings.json").write_text(json.dumps(USER_CLAUDE, indent=2))
    (home / ".zshrc").write_text(ZSHRC)
    cli = tmp_path / "venv" / "bin" / "tokenvoice"
    cli.parent.mkdir(parents=True)
    cli.write_text("#!/bin/sh\n")
    bundle = Bundle(hook=integrations.HOOK, pi_extension=integrations.PI_EXTENSION, cli=cli, python=PYTHON)
    path_env = f"{home / '.local/bin'}:/usr/bin"

    def make(**overrides):
        return Integrations(home, data, **{"bundle": bundle, "shell": "/bin/zsh", "path_env": path_env, **overrides})

    return home, data, cli, make


@pytest.fixture
def cli_env(env, monkeypatch):
    """`tokenvoice` run on the temp home."""
    from tokenvoice import cli

    home, data, _, _ = env
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("TOKENVOICE_HOME", str(data))
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.setenv("PATH", f"{home / '.local/bin'}:/usr/bin")
    return home, cli


def read_json(path):
    return json.loads(Path(path).read_text())


def commands(settings, event):
    return [h["command"] for e in settings.get("hooks", {}).get(event, []) for h in e["hooks"]]


def ours(cmds):
    return [c for c in cmds if "tokenvoice_hook.py" in c or "claude_hook.py" in c]


def snapshot(root):
    out = {}
    for p in sorted(Path(root).rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            out[rel] = ("link", os.readlink(p))
        elif p.is_file():
            out[rel] = ("file", p.read_bytes())
        else:
            out[rel] = ("dir",)
    return out


# ---------- install ----------

def test_install_adds_one_entry_per_event_and_keeps_the_rest(env):
    home, data, cli, make = env
    make().install()

    hook = data / "hooks" / "tokenvoice_hook.py"
    assert hook.read_text() == integrations.HOOK.read_text() and os.access(hook, os.X_OK)
    for path, harness in ((home / ".claude/settings.json", "claude"), (home / ".codex/hooks.json", "codex")):
        s = read_json(path)
        for event in ("Stop", "UserPromptSubmit"):
            assert ours(commands(s, event)) == [f"'{PYTHON}' -I -B '{hook}' --harness {harness}"]
    claude = read_json(home / ".claude/settings.json")
    assert claude["model"] == "opus"
    assert claude["hooks"]["PreToolUse"] == USER_CLAUDE["hooks"]["PreToolUse"]
    assert "notify.sh" in commands(claude, "Stop")
    assert all(h["timeout"] <= 2 for e in claude["hooks"]["Stop"] for h in e["hooks"]
               if "tokenvoice_hook" in h["command"])

    rc = (home / ".zshrc").read_text()
    assert rc.startswith(ZSHRC)
    block = rc[rc.index(integrations.BLOCK_START):rc.index(integrations.BLOCK_END)]
    for agent in ("claude", "codex", "pi"):
        assert f"alias {agent}='tokenvoice run {agent}'" in block
    link = home / ".local/bin/tokenvoice"
    assert link.is_symlink() and Path(os.readlink(link)) == cli
    assert (home / ".pi/agent/extensions/tokenvoice.ts").read_text() == integrations.PI_EXTENSION.read_text()
    assert (data / "install-manifest.json").exists()


def test_hooks_run_on_another_python_need_an_update(env):
    # Installed by the dev venv, or by an app since moved: the stored command names another Python.
    home, data, _, make = env
    make(bundle=dataclasses.replace(make().bundle, python=Path("/usr/bin/python3"))).install()
    status = {s.item: s.state for s in make().status()}
    assert status["claude"] == status["codex"] == "update needed"
    make().install()
    assert {s.item: s.state for s in make().status()}["claude"] == "installed"
    assert ours(commands(read_json(home / ".claude/settings.json"), "Stop")) == [
        f"'{PYTHON}' -I -B '{data}/hooks/tokenvoice_hook.py' --harness claude"]


def test_old_and_outdated_entries_are_replaced_and_a_rerun_changes_nothing(env):
    home, data, _, make = env
    s = read_json(home / ".claude/settings.json")
    old = f"/usr/bin/python3 '{data}/hooks/claude_hook.py'"
    legacy = "/usr/bin/python3 '/Users/x/.local/share/tokenvoice/hooks/tokenvoice_hook.py' --harness claude"
    s["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": old, "timeout": 2}]})
    s["hooks"]["UserPromptSubmit"] = [{"hooks": [{"type": "command", "command": legacy}]}]
    (home / ".claude/settings.json").write_text(json.dumps(s))
    (data / "hooks").mkdir(parents=True)
    (data / "hooks" / "claude_hook.py").write_text("old")

    make().install()
    first = snapshot(home), snapshot(data)
    s = read_json(home / ".claude/settings.json")
    for event in ("Stop", "UserPromptSubmit"):
        [cmd] = ours(commands(s, event))
        assert "tokenvoice_hook.py" in cmd and str(data) in cmd
    assert "notify.sh" in commands(s, "Stop")
    # kept: a settings.local.json or project settings file may still run it, and a missing hook blocks prompts
    assert (data / "hooks" / "claude_hook.py").read_text() == "old"

    make().install()
    assert (snapshot(home), snapshot(data)) == first


def test_detect_and_default_items(env):
    home, _, _, make = env
    assert set(make().detect()) == {"claude", "codex", "pi"}
    os.rmdir(home / ".pi")
    (home / ".codex").rmdir()
    assert make().detect() == ["claude"]
    make().install()
    assert not (home / ".codex").exists() and not (home / ".pi").exists()
    rc = (home / ".zshrc").read_text()
    assert "alias claude='tokenvoice run claude'" in rc and "run codex" not in rc
    assert (home / ".local/bin/tokenvoice").is_symlink()


def test_install_only_the_given_items(env):
    home, _, _, make = env
    make().install(["aliases"])
    assert integrations.BLOCK_START in (home / ".zshrc").read_text()
    assert not (home / ".codex/hooks.json").exists()
    assert ours(commands(read_json(home / ".claude/settings.json"), "Stop")) == []
    assert not (home / ".local/bin/tokenvoice").exists()
    with pytest.raises(ValueError):
        make().install(["nope"])


def test_backup_is_taken_once_before_the_first_change(env):
    home, _, _, make = env
    original = (home / ".claude/settings.json").read_text()
    make().install()
    bak = home / ".claude/settings.json.tokenvoice-bak"
    assert bak.read_text() == original
    assert (home / ".zshrc.tokenvoice-bak").read_text() == ZSHRC
    assert not (home / ".codex/hooks.json.tokenvoice-bak").exists()  # there was nothing to back up
    (home / ".claude/settings.json").write_text(json.dumps({"model": "sonnet"}))
    make().install()
    assert bak.read_text() == original


# ---------- uninstall ----------

def test_uninstall_removes_only_what_the_manifest_lists(env):
    home, data, _, make = env
    make().install()
    # the user edits every file after the install
    s = read_json(home / ".claude/settings.json")
    s["theme"] = "dark"
    s["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "later.sh"}]})
    (home / ".claude/settings.json").write_text(json.dumps(s, indent=2))
    c = read_json(home / ".codex/hooks.json")
    c["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "mine.sh"}]})
    (home / ".codex/hooks.json").write_text(json.dumps(c))
    with open(home / ".zshrc", "a") as f:
        f.write("alias ll='ls -l'\n")

    make().uninstall()

    s = read_json(home / ".claude/settings.json")
    assert s["model"] == "opus" and s["theme"] == "dark"
    assert s["hooks"]["PreToolUse"] == USER_CLAUDE["hooks"]["PreToolUse"]
    assert commands(s, "Stop") == ["notify.sh", "later.sh"]
    assert "UserPromptSubmit" not in s["hooks"]
    c = read_json(home / ".codex/hooks.json")
    assert commands(c, "Stop") == ["mine.sh"] and "UserPromptSubmit" not in c["hooks"]
    assert (home / ".zshrc").read_text() == ZSHRC + "alias ll='ls -l'\n"  # hand-made TokenVoice lines stay
    assert not (home / ".local/bin/tokenvoice").exists()
    assert not (home / ".pi/agent/extensions/tokenvoice.ts").exists()
    assert not (data / "hooks" / "tokenvoice_hook.py").exists()
    assert (home / ".claude/settings.json.tokenvoice-bak").exists()
    assert (home / ".zshrc.tokenvoice-bak").exists()
    assert not (data / "install-manifest.json").exists()


def test_uninstall_deletes_a_file_it_created_if_nothing_else_is_in_it(env):
    home, _, _, make = env
    make().install()
    assert (home / ".codex/hooks.json").exists()
    make().uninstall()
    assert not (home / ".codex/hooks.json").exists()


def test_uninstall_leaves_a_symlink_that_no_longer_points_at_our_cli(env, tmp_path):
    home, _, _, make = env
    make().install()
    link = home / ".local/bin/tokenvoice"
    link.unlink()
    link.symlink_to(tmp_path / "elsewhere")
    make().uninstall()
    assert link.is_symlink() and Path(os.readlink(link)) == tmp_path / "elsewhere"


def test_uninstall_keeps_the_hook_while_a_hooks_file_still_runs_it(env):
    # A missing hook script makes python3 exit 2, which Claude Code takes as "block the prompt".
    home, data, _, make = env
    make().install()
    good = (home / ".claude/settings.json").read_text()
    (home / ".claude/settings.json").write_text("[" + good + "]")  # a bad hand edit
    report = make().uninstall()
    assert (data / "hooks" / "tokenvoice_hook.py").exists()
    assert "settings.json" in integrations.uninstall_report(report, home)
    assert not (home / ".codex/hooks.json").exists()  # the rest is still undone
    (home / ".claude/settings.json").write_text(good)  # the user fixes it and reruns
    make().uninstall()
    assert not ours(commands(read_json(home / ".claude/settings.json"), "Stop"))
    assert not (data / "hooks" / "tokenvoice_hook.py").exists()
    assert not (data / "install-manifest.json").exists()


def test_uninstall_without_a_manifest_changes_nothing(env):
    home, _, _, make = env
    before = snapshot(home)
    report = make().uninstall()
    assert snapshot(home) == before
    assert "nothing" in integrations.uninstall_report(report, home).lower()


# ---------- failures ----------

@pytest.mark.parametrize("content", ["{not json", "[]", '{"hooks": []}'])
def test_a_broken_hooks_file_is_left_alone_and_install_stops(env, content):
    home, _, _, make = env
    (home / ".codex/hooks.json").write_text(content)
    with pytest.raises(IntegrationError, match="hooks.json"):
        make().install()
    assert (home / ".codex/hooks.json").read_text() == content
    assert not (home / ".codex/hooks.json.tokenvoice-bak").exists()
    # claude came first: recorded, so uninstall undoes it
    assert ours(commands(read_json(home / ".claude/settings.json"), "Stop"))
    make().uninstall()
    assert not ours(commands(read_json(home / ".claude/settings.json"), "Stop"))


def test_a_failure_half_way_still_uninstalls_cleanly(env):
    home, data, _, make = env
    (home / ".zshrc").unlink()
    (home / ".zshrc").mkdir()  # can't be read or written as a file
    with pytest.raises(IntegrationError, match=".zshrc"):
        make().install()
    assert read_json(data / "install-manifest.json")
    make().uninstall()
    assert not ours(commands(read_json(home / ".claude/settings.json"), "Stop"))
    assert not (home / ".codex/hooks.json").exists()
    assert not (data / "install-manifest.json").exists()


def test_permissions_are_kept_and_a_symlinked_file_stays_a_symlink(env, tmp_path):
    home, _, _, make = env
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir()
    real = dotfiles / "settings.json"
    real.write_text(json.dumps(USER_CLAUDE))
    real.chmod(0o600)
    (home / ".claude/settings.json").unlink()
    (home / ".claude/settings.json").symlink_to(real)
    (home / ".zshrc").chmod(0o640)

    make().install()
    assert (home / ".claude/settings.json").is_symlink()
    assert ours(commands(read_json(real), "Stop"))
    assert stat.S_IMODE(real.stat().st_mode) == 0o600
    assert stat.S_IMODE((home / ".zshrc").stat().st_mode) == 0o640
    assert not list(dotfiles.glob("*.tmp")) and not list((home / ".claude").glob("*.tmp"))


def test_a_foreign_file_on_the_path_link_is_left_alone(env):
    home, _, _, make = env
    foreign = home / ".local/bin/tokenvoice"
    foreign.write_text("someone else's")
    report = make().install()
    assert foreign.read_text() == "someone else's" and not foreign.is_symlink()
    assert "~/.local/bin/tokenvoice" in integrations.install_report(report, home)
    make().uninstall()
    assert foreign.read_text() == "someone else's"


def test_nothing_outside_the_expected_files_is_written(env, tmp_path):
    *_, make = env
    before = snapshot(tmp_path)
    make().install()
    make().uninstall()
    make().install()
    after = snapshot(tmp_path)
    allowed = (".claude/", ".codex/", ".pi/", ".zshrc", ".local/bin/")
    for rel in set(before) | set(after):
        if before.get(rel) != after.get(rel):
            assert rel.startswith("data") or (
                rel.startswith("home/") and rel[5:].startswith(allowed)), rel


# ---------- reports ----------

def test_the_install_report_says_what_changed_and_what_to_do(env):
    home, _, _, make = env
    text = integrations.install_report(make().install(), home)
    assert "~/.claude/settings.json" in text and "~/.codex/hooks.json" in text
    assert "/hooks" in text  # Codex runs a new hook only after the user trusts it
    assert "~/.zshrc" in text and "new terminal" in text
    # the hand-made lines outside the block are named, for the user to remove
    assert 'alias claude="tokenvoice run claude"' in text
    assert "alias ssh='tokenvoice ssh'" in text
    assert "export EDITOR" not in text


def test_the_report_names_a_bin_dir_missing_from_path(env):
    home, _, _, make = env
    bundle = Bundle(integrations.HOOK, integrations.PI_EXTENSION, Path("/x/tokenvoice"), PYTHON)
    report = make(bundle=bundle, path_env="/usr/bin").install(["path"])
    assert "PATH" in integrations.install_report(report, home)


def test_the_report_leaves_out_the_path_step_when_the_alias_block_adds_it(env):
    home, _, _, make = env
    report = make(path_env="/usr/bin").install(["aliases", "path"])
    assert report.bin_missing_from_path and report.rc
    assert "is not on your PATH" not in integrations.install_report(report, home)


@pytest.mark.parametrize("shell", ["/bin/zsh", "/bin/bash"])
def test_a_new_shell_finds_tokenvoice_when_local_bin_was_not_on_its_path(env, shell):
    """A Mac whose PATH lacks ~/.local/bin (S13 try-it): the alias block puts it there, once."""
    import subprocess

    home, _, cli, make = env
    cli.chmod(0o755)
    make(shell=shell).install(["aliases", "path"])
    rc = home / (".bashrc" if shell.endswith("bash") else ".zshrc")
    script = f'source "{rc}"; source "{rc}"; command -v tokenvoice; echo "$PATH"'
    env_vars = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    out = subprocess.run([shell, "-c", script], env=env_vars, capture_output=True, text=True, check=True).stdout
    found, path = out.splitlines()
    assert found == str(home / ".local/bin/tokenvoice")
    assert path == f"{home}/.local/bin:/usr/bin:/bin"


def test_bash_uses_bashrc(env):
    home, _, _, make = env
    make(shell="/bin/bash", path_env="").install(["aliases"])
    assert integrations.BLOCK_START in (home / ".bashrc").read_text()
    assert integrations.BLOCK_START not in (home / ".zshrc").read_text()


def test_the_cli_installs_and_uninstalls(cli_env, capsys):
    home, cli = cli_env
    assert cli.main(["install", "--only", "codex,aliases"]) == 0
    out = capsys.readouterr().out
    assert "~/.codex/hooks.json" in out and "/hooks" in out
    assert 'alias claude="tokenvoice run claude"' in out  # the hand-made line outside the block
    assert not ours(commands(read_json(home / ".claude/settings.json"), "Stop"))

    assert cli.main(["install", "--only", "nope"]) == 2
    assert cli.main(["uninstall"]) == 0
    assert "~/.zshrc" in capsys.readouterr().out
    assert (home / ".zshrc").read_text() == ZSHRC


def test_the_uninstall_report_lists_what_it_removed(env):
    home, _, _, make = env
    make().install()
    text = integrations.uninstall_report(make().uninstall(), home)
    assert "~/.claude/settings.json" in text and "~/.zshrc" in text and "~/.local/bin/tokenvoice" in text


# ---------- review (S7) ----------

def test_the_cli_reports_a_stopped_install_and_a_partial_uninstall(cli_env, capsys):
    home, cli = cli_env
    (home / ".codex/hooks.json").write_text("{not json")

    assert cli.main(["install"]) == 1
    out, err = capsys.readouterr()
    assert "~/.claude/settings.json" in out  # the steps done before it
    assert "hooks.json" in err and "tokenvoice uninstall" in err

    good = (home / ".claude/settings.json").read_text()
    (home / ".claude/settings.json").write_text("[" + good + "]")
    assert cli.main(["uninstall"]) == 1
    assert "Rerun" in capsys.readouterr().out


@pytest.mark.parametrize("content", ["{not json", "[]", '{"entries": 3}'])
def test_a_broken_manifest_stops_install_and_uninstall_with_a_message(env, content):
    home, data, _, make = env
    data.mkdir()
    (data / "install-manifest.json").write_text(content)
    before = snapshot(home)
    for step in (make().install, make().uninstall):
        with pytest.raises(IntegrationError, match="install-manifest.json"):
            step()
    assert snapshot(home) == before
    assert (data / "install-manifest.json").read_text() == content


def test_a_lone_block_start_line_keeps_the_lines_after_it(env):
    home, _, _, make = env
    rc = ZSHRC + integrations.BLOCK_START + "\nexport FOO=1\n"
    (home / ".zshrc").write_text(rc)
    make().install(["aliases"])
    make().install(["aliases"])
    assert "export FOO=1" in (home / ".zshrc").read_text()
    make().uninstall()
    assert (home / ".zshrc").read_text() == rc


def test_a_change_is_recorded_before_it_is_made(env, monkeypatch):
    # Killed right after writing settings.json: uninstall must still find our entries,
    # or it deletes the hook they run and python3's exit 2 blocks every prompt.
    home, _, _, make = env
    real_write = integrations._write

    def write_then_die(path, text, mode=0o644):
        real_write(path, text, mode)
        if Path(path).name == "settings.json":
            raise KeyboardInterrupt

    monkeypatch.setattr(integrations, "_write", write_then_die)
    with pytest.raises(KeyboardInterrupt):
        make().install()
    monkeypatch.undo()
    make().uninstall()
    assert not ours(commands(read_json(home / ".claude/settings.json"), "Stop"))


def test_uninstall_keeps_the_hook_while_a_hand_made_entry_runs_it(env):
    home, data, _, make = env
    s = read_json(home / ".claude/settings.json")
    s["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": make().command("claude")}]})
    (home / ".claude/settings.json").write_text(json.dumps(s))
    make().install(["codex"])
    make().uninstall()
    assert (data / "hooks" / "tokenvoice_hook.py").exists()
    assert not (home / ".codex/hooks.json").exists()


@pytest.mark.parametrize("command", [
    "/usr/bin/python3 '/Users/x/Library/Application Support/AgentVoice/hooks/claude_hook.py'",
    "/usr/bin/python3 '/Users/x/Library/Application Support/TokenVoice/hooks/tokenvoice_hook.py' --harness claude",
])
def test_entries_under_an_older_data_dir_are_replaced(env, command):
    home, _, _, make = env
    s = read_json(home / ".claude/settings.json")
    s["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": command}]})
    (home / ".claude/settings.json").write_text(json.dumps(s))
    make().install(["claude"])
    assert ours(commands(read_json(home / ".claude/settings.json"), "Stop")) == [make().command("claude")]


def test_non_ascii_in_a_hooks_file_is_kept_as_written(env):
    home, _, _, make = env
    s = read_json(home / ".claude/settings.json")
    s["statusLine"] = "Grüezi ✓"
    (home / ".claude/settings.json").write_text(json.dumps(s, ensure_ascii=False))
    make().install(["claude"])
    assert "Grüezi ✓" in (home / ".claude/settings.json").read_text(encoding="utf-8")


# ---------- S8a: status() and refresh() at launch (D5, D17, D19) ----------

def states(ig):
    return {s.item: s.state for s in ig.status()}


def age(path, old, new):
    """Make an installed copy look like an older (or newer) release."""
    path.write_text(path.read_text().replace(old, new))


def test_status_before_and_after_install(env):
    home, data, cli, make = env
    ig = make()
    assert states(ig) == dict.fromkeys(integrations.ITEMS, "missing")
    assert all(s.detected for s in ig.status())
    (home / ".pi").rename(home / "pi-aside")
    assert {s.item for s in ig.status() if not s.detected} == {"pi"}
    (home / "pi-aside").rename(home / ".pi")
    ig.install()
    assert states(ig) == dict.fromkeys(integrations.ITEMS, "installed")


def test_status_flags_an_older_copy_as_update_needed(env):
    home, data, cli, make = env
    ig = make()
    ig.install()
    age(ig.hook_copy, 'VERSION = "hook/4"', 'VERSION = "hook/2"')
    age(home / ".pi/agent/extensions/tokenvoice.ts", 'const VERSION = "pi/2"', 'const VERSION = "pi/1"')
    st = states(ig)
    assert st["claude"] == st["codex"] == st["pi"] == "update needed"
    assert st["aliases"] == st["path"] == "installed"


def test_status_flags_an_entry_the_user_removed_as_edited(env):
    home, data, cli, make = env
    ig = make()
    ig.install()
    settings = home / ".claude/settings.json"
    s = read_json(settings)
    s["hooks"] = {e: v for e, v in s["hooks"].items() if not ours(commands(s, e))}
    settings.write_text(json.dumps(s))
    (home / ".pi/agent/extensions/tokenvoice.ts").unlink()
    (home / ".zshrc").write_text("export EDITOR=vim\n")
    (home / ".local/bin/tokenvoice").unlink()
    assert states(ig) == {"claude": "edited", "codex": "installed", "pi": "edited",
                          "aliases": "edited", "path": "edited"}


def test_refresh_recopies_only_older_copies_and_leaves_settings_alone(env):
    home, data, cli, make = env
    ig = make()
    ig.install()
    age(ig.hook_copy, 'VERSION = "hook/4"', 'VERSION = "hook/2"')
    before_home = snapshot(home)
    report = ig.refresh()
    assert [p for _, p in report.changed] == [ig.hook_copy]
    assert ig.hook_copy.read_text() == integrations.HOOK.read_text()
    assert os.stat(ig.hook_copy).st_mode & 0o777 == 0o755
    assert snapshot(home) == before_home  # settings, rc, link and the current Pi copy untouched
    assert states(ig)["claude"] == "installed"
    assert ig.refresh().changed == []


def test_refresh_updates_an_older_pi_copy(env):
    home, data, cli, make = env
    ig = make()
    ig.install()
    pi = home / ".pi/agent/extensions/tokenvoice.ts"
    age(pi, 'const VERSION = "pi/2"', 'const VERSION = "pi/1"')
    assert [p for _, p in ig.refresh().changed] == [pi]
    assert pi.read_text() == integrations.PI_EXTENSION.read_text()


def test_refresh_never_downgrades_or_recreates(env):
    home, data, cli, make = env
    ig = make()
    ig.install()
    age(ig.hook_copy, 'VERSION = "hook/4"', 'VERSION = "hook/9"')
    (home / ".pi/agent/extensions/tokenvoice.ts").unlink()
    assert ig.refresh().changed == []
    assert 'VERSION = "hook/9"' in ig.hook_copy.read_text()
    assert not (home / ".pi/agent/extensions/tokenvoice.ts").exists()


def test_refresh_reports_a_bundled_adapter_it_cannot_find(env, tmp_path):
    """An app bundle missing its adapters must say so, not skip the refresh silently."""
    home, data, cli, make = env
    make().install()
    gone = Bundle(hook=tmp_path / "nowhere" / "tokenvoice_hook.py", pi_extension=integrations.PI_EXTENSION, cli=cli,
                  python=PYTHON)
    ig = make(bundle=gone)
    age(ig.hook_copy, 'VERSION = "hook/4"', 'VERSION = "hook/1"')
    report = ig.refresh()
    assert report.changed == []
    assert [p for p, _ in report.skipped] == [ig.hook_copy]
    assert "nowhere" in report.skipped[0][1]


def test_refresh_without_an_install_does_nothing(env):
    home, data, cli, make = env
    before = snapshot(home)
    assert make().refresh().changed == []
    assert snapshot(home) == before and not data.exists()


def test_uninstall_of_some_items_leaves_the_others(env):
    """The Integrations section switches items off one at a time (`POST /integrations/uninstall`)."""
    home, data, cli, make = env
    ig = make()
    ig.install()
    report = ig.uninstall(["claude", "aliases"])
    assert not report.skipped
    st = states(ig)
    assert st == {"claude": "missing", "codex": "installed", "pi": "installed",
                  "aliases": "missing", "path": "installed"}
    assert ours(commands(read_json(home / ".claude/settings.json"), "Stop")) == []
    assert ig.hook_copy.exists()  # Codex still runs it
    ig.uninstall(["codex"])
    assert not ig.hook_copy.exists()  # the last hooks entry is gone, so is the shared copy
    assert states(ig)["pi"] == states(ig)["path"] == "installed"


def test_uninstall_of_pi_removes_only_its_copy(env):
    home, data, cli, make = env
    ig = make()
    ig.install()
    ig.uninstall(["pi"])
    assert not (home / ".pi/agent/extensions/tokenvoice.ts").exists()
    assert states(ig) == {"claude": "installed", "codex": "installed", "pi": "missing",
                          "aliases": "installed", "path": "installed"}


def test_uninstall_of_an_unknown_item_raises(env):
    home, data, cli, make = env
    with pytest.raises(ValueError, match="unknown item"):
        make().uninstall(["vim"])


# ---------- S8b: one manifest change at a time, across processes ----------

CHILD = """
import sys
from pathlib import Path
from tokenvoice import integrations
from tokenvoice.integrations import Bundle, Integrations
home, data, cli, item = sys.argv[1:]
ig = Integrations(Path(home), Path(data), Bundle(integrations.HOOK, integrations.PI_EXTENSION, Path(cli), Path(sys.executable)),
                  shell="/bin/zsh", path_env="/usr/bin")
ig.install([item])
"""


def test_a_second_process_waits_for_the_manifest_lock(env):
    # The CLI and tokenvoiced (for the app) can both change the manifest; without the lock
    # one read-modify-write would drop the other's entries.
    import subprocess
    import sys
    import time

    home, data, cli, make = env
    ig = make()
    with ig.locked():
        child = subprocess.Popen([sys.executable, "-c", CHILD, str(home), str(data), str(cli), "pi"])
        time.sleep(0.6)
        assert child.poll() is None, "the child changed the manifest while it was locked"
        ig.install.__wrapped__(ig, ["claude"])  # this process holds the lock: change without taking it again
    assert child.wait(10) == 0
    entries = read_json(ig.manifest_path)["entries"]
    assert "claude" in {e.get("item") for e in entries}
    assert str(ig.pi_path) in {e["file"] for e in entries}  # the child's change survived ours
    assert (data / "install-manifest.json.lock").exists()


def test_install_uninstall_and_refresh_take_the_lock(env, monkeypatch):
    _, _, _, make = env
    ig = make()
    taken = []
    real = Integrations.locked

    def spy(self):
        taken.append(True)
        return real(self)

    monkeypatch.setattr(Integrations, "locked", spy)
    ig.install(["pi"])
    ig.refresh()
    ig.uninstall()
    assert len(taken) == 3


def test_hooks_run_on_the_runtimes_python3_whichever_binary_started_the_cli(tmp_path):
    # Supervisor starts tokenvoiced on runtime/bin/python3; a CLI started on python3.12 must
    # record the same path, or the app's hooks read "update needed".
    (tmp_path / "bin").mkdir()
    for name in ("python3", "python3.12"):
        (tmp_path / "bin" / name).touch()
    assert integrations.hook_python(tmp_path, tmp_path / "bin" / "python3.12") == tmp_path / "bin" / "python3"


def test_without_a_python3_in_the_runtime_the_hooks_run_on_the_running_python(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "python3.12").touch()
    assert integrations.hook_python(tmp_path, tmp_path / "bin" / "python3.12") == tmp_path / "bin" / "python3.12"


def test_an_alias_block_from_before_the_path_line_needs_an_update(env):
    # Blocks written before S13 call `tokenvoice` without putting ~/.local/bin on the PATH.
    home, _, _, make = env
    ig = make()
    ig.install(["aliases"])
    rc = home / ".zshrc"
    rc.write_text(rc.read_text().replace(integrations.ON_PATH, ""))
    status = next(s for s in ig.status() if s.item == "aliases")
    assert (status.state, status.detail) == ("update needed", "the alias block doesn't put ~/.local/bin on the PATH")
    ig.install(["aliases"])
    assert states(ig)["aliases"] == "installed" and integrations.ON_PATH in rc.read_text()


def test_an_alias_block_without_a_detected_harness_needs_an_update(env):
    # S27: Codex installed after the aliases has no alias, so `codex` runs outside `tokenvoice run`.
    home, _, _, make = env
    (home / ".codex").rename(home / "codex-aside")
    ig = make()
    ig.install(["aliases"])
    assert states(ig)["aliases"] == "installed"
    (home / "codex-aside").rename(home / ".codex")
    status = next(s for s in ig.status() if s.item == "aliases")
    assert (status.state, status.detail) == ("update needed", "the alias block has no alias for codex")
    ig.install(["aliases"])
    assert states(ig)["aliases"] == "installed"
