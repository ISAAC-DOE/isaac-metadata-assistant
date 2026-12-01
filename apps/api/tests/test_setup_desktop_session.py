"""A Claude desktop app session: the skill runs from a temporary git worktree of the ISAAC folder.

The desktop app's Code tab starts each session in a NEW git worktree (``<repo>/.claude/worktrees/<name>``). That
worktree has the repository's files, the skill among them, but not the gitignored ``checkout-path.txt`` and not
``.venv``. So the ISAAC folder the skill works from is the worktree's MAIN checkout, which holds the durable setup:

* ``setup_isaac_local.sh --where`` prints that folder (read-only, no network), so the skill reads one line instead of
  asking the scientist where their ISAAC folder is;
* ``--check`` in such a worktree no longer reports a false ``[missing] skill path file``;
* run from the main checkout with ``--skill-dir <worktree>/.claude/skills``, the worktree's copy is compared by content:
  the same is ``[ok]``, different is ``[use main copy]`` (never ``[stale]``: nothing is copied, so no refresh could fix
  it), and a refresh or ``--install-skill`` (also the refresh ``--update`` ends with) never copies over files git tracks
  in the worktree: it names the main checkout's ``SKILL.md`` on its ``Skill written to:`` line, which the skill follows;
* only a LINKED worktree whose repository has a main ISAAC folder counts: an ISAAC folder unpacked inside another
  repository, or a clone with a separate git dir, is its own folder, and a worktree with no main ISAAC folder (a bare
  repository's) is refused by ``--where`` rather than printed as the place to install;
* a plain run in a worktree still acts on the worktree itself, never silently on the main checkout;
* the skill keeps its working folder out of the temporary worktree, and the guides say how the desktop app is used.

Everything here is synthetic: throwaway git repositories under the test's own temporary folder.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SETUP = REPO_ROOT / "scripts" / "setup_isaac_local.sh"
SKILL_REL = Path(".claude") / "skills" / "isaac-historical-import"
SKILL_DIR = REPO_ROOT / SKILL_REL

pytestmark = pytest.mark.skipif(shutil.which("git") is None or shutil.which("bash") is None, reason="needs git and bash")


def _env(tmp_path: Path) -> dict:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "ISAAC_PORTAL"))}
    env.update(HOME=str(home), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="SYN", GIT_AUTHOR_EMAIL="syn@example.invalid",
               GIT_COMMITTER_NAME="SYN", GIT_COMMITTER_EMAIL="syn@example.invalid")
    return env


def _git(repo: Path, *args: str, env: dict) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True,
                          text=True).stdout.strip()


def _seed(folder: Path, env: dict) -> None:
    (folder / "schema").mkdir(parents=True)
    (folder / "schema" / "isaac_record_v1.json").write_text("{}\n")
    (folder / "apps" / "api" / "isaac_api").mkdir(parents=True)
    (folder / "apps" / "api" / "isaac_api" / "__init__.py").write_text("")
    (folder / "scripts").mkdir()
    shutil.copy2(SETUP, folder / "scripts" / "setup_isaac_local.sh")
    (folder / "pyproject.toml").write_text("[project]\nname = 'syn'\n")
    (folder / SKILL_REL).mkdir(parents=True)
    (folder / SKILL_REL / "SKILL.md").write_text("SYN skill v1\n")
    # the real repository ignores the skill's path file; the synthetic one must too, or a refresh would dirty it
    (folder / ".gitignore").write_text(".claude/skills/isaac-historical-import/checkout-path.txt\n.claude/worktrees/\n")


@pytest.fixture()
def desk(tmp_path):
    """``(main checkout, desktop-style worktree, env)``: a SYN ISAAC folder cloned from a local bare ``origin``, and a
    detached worktree of it at ``<main>/.claude/worktrees/syn-session``, as the desktop app makes one."""
    env = _env(tmp_path)
    up = tmp_path / "upstream"
    up.mkdir()
    _git(up, "init", "-q", "-b", "main", env=env)
    _seed(up, env)
    _git(up, "add", "-A", env=env)
    _git(up, "commit", "-q", "-m", "SYN v1", env=env)
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(up), str(bare)], env=env, check=True)
    _git(up, "remote", "add", "origin", str(bare), env=env)
    main = (tmp_path / "ISAAC").resolve()
    subprocess.run(["git", "clone", "-q", str(bare), str(main)], env=env, check=True)
    wt = main / ".claude" / "worktrees" / "syn-session"
    _git(main, "worktree", "add", "-q", "--detach", str(wt), env=env)
    return main, wt, env, up


def _run(folder: Path, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(folder / "scripts" / "setup_isaac_local.sh"), *args], env=env,
                          capture_output=True, text=True, timeout=120)


def _line(out: str, label: str) -> str:
    [line] = [x for x in out.splitlines() if label in x] or [""]
    return line


def _tree(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*"))
            if p.is_file() and ".git" not in p.relative_to(folder).parts[:1] and "worktrees" not in p.parts}


# --- --where: the one line the skill reads ------------------------------------------------------------------------


def test_where_prints_the_main_folder_from_the_main_checkout_and_from_a_worktree(desk):
    main, wt, env, _ = desk
    for folder in (main, wt):
        done = _run(folder, env, "--where")
        assert done.returncode == 0, done.stderr
        assert done.stdout.splitlines() == [str(main)], folder
        assert done.stderr == ""


def test_where_prints_the_resolved_folder_even_when_reached_through_a_link(desk, tmp_path):
    main, wt, env, _ = desk
    link = tmp_path / "SYN link to ISAAC"
    link.symlink_to(main, target_is_directory=True)
    for folder in (link, link / ".claude" / "worktrees" / "syn-session"):
        done = _run(folder, env, "--where")
        assert done.returncode == 0 and done.stdout.splitlines() == [str(main)], (folder, done.stdout, done.stderr)


def test_where_changes_nothing_and_never_fetches(desk):
    main, wt, env, up = desk
    # GitHub (here: a local origin) has a newer commit; a fetch would move origin/main or write FETCH_HEAD
    (up / "SYN_new.txt").write_text("SYN\n")
    _git(up, "add", "-A", env=env)
    _git(up, "commit", "-q", "-m", "SYN newer", env=env)
    _git(up, "push", "-q", "origin", "main", env=env)
    remote_ref = _git(main, "rev-parse", "refs/remotes/origin/main", env=env)
    fetch_head = Path(_git(main, "rev-parse", "--path-format=absolute", "--git-common-dir", env=env)) / "FETCH_HEAD"
    fetch_before = fetch_head.read_bytes() if fetch_head.exists() else None
    before_main, before_wt = _tree(main), _tree(wt)
    for folder in (main, wt):
        done = _run(folder, env, "--where")
        assert done.returncode == 0 and done.stdout.strip() == str(main)
    assert _git(main, "rev-parse", "refs/remotes/origin/main", env=env) == remote_ref
    assert (fetch_head.read_bytes() if fetch_head.exists() else None) == fetch_before
    assert _tree(main) == before_main and _tree(wt) == before_wt
    assert not (wt / SKILL_REL / "checkout-path.txt").exists() and not (main / SKILL_REL / "checkout-path.txt").exists()
    # the control: --check DOES fetch, so the assertions above can see one
    _run(main, env, "--check")
    assert _git(main, "rev-parse", "refs/remotes/origin/main", env=env) != remote_ref


def test_where_is_never_combined_with_an_option_that_does_something(desk):
    main, _, env, _ = desk
    for extra in ("--check", "--update", "--refresh-skill", "--install-skill"):
        done = _run(main, env, "--where", extra)
        assert done.returncode == 2 and "--where only prints the ISAAC folder" in done.stderr, extra
        assert done.stdout == ""


def test_where_in_a_folder_that_is_not_a_git_checkout_prints_that_folder(tmp_path):
    env = _env(tmp_path)
    plain = (tmp_path / "plain ISAAC").resolve()
    plain.mkdir()
    _seed(plain, env)
    done = _run(plain, env, "--where")
    assert done.returncode == 0 and done.stdout.splitlines() == [str(plain)]


def test_an_isaac_folder_unpacked_inside_another_repository_is_its_own_folder(tmp_path):
    env = _env(tmp_path)
    outer = (tmp_path / "SYN other project").resolve()
    outer.mkdir()
    _git(outer, "init", "-q", "-b", "main", env=env)
    (outer / "README").write_text("SYN\n")
    _git(outer, "add", "README", env=env)
    _git(outer, "commit", "-q", "-m", "SYN", env=env)
    isaac = outer / "ISAAC unpacked"
    isaac.mkdir()
    _seed(isaac, env)  # no git of its own: a downloaded ZIP, unpacked here
    done = _run(isaac, env, "--where")
    assert done.returncode == 0 and done.stdout.splitlines() == [str(isaac)]
    out = _run(isaac, env, "--check", "--offline").stdout
    assert _line(out, "skill path file").startswith("[missing] skill path file")  # no false [ok]
    assert "worktree" not in out and str(outer) + "\n" not in out


def test_a_clone_with_a_separate_git_dir_is_its_own_folder(desk, tmp_path):
    _, _, env, _ = desk
    store = tmp_path / "SYN git store"
    store.mkdir()
    co = (tmp_path / "ISAAC separate").resolve()
    subprocess.run(["git", "clone", "-q", "--separate-git-dir", str(store / ".git"), str(tmp_path / "origin.git"),
                    str(co)], env=env, check=True)
    done = _run(co, env, "--where")
    assert done.returncode == 0 and done.stdout.splitlines() == [str(co)], done.stdout
    out = _run(co, env, "--check", "--offline").stdout
    assert "worktree" not in out and _line(out, "skill path file").startswith("[missing] skill path file")


def test_a_worktree_of_a_bare_repository_is_refused_not_printed(tmp_path, desk):
    _, _, env, _ = desk
    bare = tmp_path / "origin.git"
    wt = (tmp_path / "SYN bare worktree").resolve()
    _git(bare, "worktree", "add", "-q", "--detach", str(wt), "main", env=env)
    done = _run(wt, env, "--where")
    assert done.returncode == 2 and done.stdout == ""
    assert "git worktree" in done.stderr and "no main ISAAC folder" in done.stderr and str(wt) in done.stderr


def test_a_worktree_whose_main_checkout_has_no_setup_script_is_refused(desk):
    main, wt, env, _ = desk
    (main / "scripts" / "setup_isaac_local.sh").unlink()
    done = _run(wt, env, "--where")
    assert done.returncode == 2 and done.stdout == "" and "no main ISAAC folder" in done.stderr


def test_help_lists_where_and_ends_where_the_header_ends(desk):
    main, _, env, _ = desk
    done = _run(main, env, "--help")
    assert "--where" in done.stdout and "set -uo pipefail" not in done.stdout
    assert done.stdout.rstrip().endswith("upload or send anything.")


# --- --check in the worktree: no false alarm -----------------------------------------------------------------------


def test_check_in_a_worktree_says_the_skill_needs_no_path_file_and_names_the_main_folder(desk):
    main, wt, env, _ = desk
    out = _run(wt, env, "--check", "--offline").stdout
    line = _line(out, "skill path file")
    assert line.startswith("[ok] skill path file"), line
    assert "git worktree" in line and str(main) in line and "--refresh-skill" not in line
    assert "[missing] skill path file" not in out
    assert not (wt / SKILL_REL / "checkout-path.txt").exists(), "--check changes nothing"


def test_next_steps_in_a_worktree_point_at_the_main_folder(desk):
    main, wt, env, _ = desk
    out = _run(wt, env, "--check", "--offline").stdout
    steps = out.split("Next steps:", 1)[1]
    assert f"git worktree of {main}" in steps and "Claude desktop app" in steps
    assert f"In this folder ({wt}) start Claude Code" not in steps


def test_check_in_the_main_checkout_still_reports_a_missing_path_file(desk):
    main, _, env, _ = desk
    out = _run(main, env, "--check", "--offline").stdout
    line = _line(out, "skill path file")
    assert line.startswith("[missing] skill path file") and "--refresh-skill" in line
    assert "worktree" not in out  # a normal checkout's checklist says nothing about worktrees
    assert f"In this folder ({main}) start Claude Code:  claude" in out


def test_a_worktree_whose_path_file_points_elsewhere_is_still_reported(desk):
    main, wt, env, _ = desk
    (wt / SKILL_REL / "checkout-path.txt").write_text("/SYN/somewhere/else\n")
    line = _line(_run(wt, env, "--check", "--offline").stdout, "skill path file")
    assert line.startswith("[missing] skill path file") and "points elsewhere" in line


# --- from the main checkout, the worktree's copy of the skill ------------------------------------------------------


def test_the_main_checkout_compares_a_worktrees_copy_by_content(desk):
    main, wt, env, _ = desk
    skills = wt / ".claude" / "skills"
    line = _line(_run(main, env, "--check", "--offline", "--skill-dir", str(skills)).stdout, "] skill at")
    assert line.startswith("[ok] skill at") and "git worktree's own copy" in line and "same as" in line, line
    (wt / SKILL_REL / "SKILL.md").write_text("SYN skill in the worktree, older\n")
    out = _run(main, env, "--check", "--offline", "--skill-dir", str(skills)).stdout
    line = _line(out, "] skill at")
    assert line.startswith("[use main copy] skill at") and f"read {main}/{SKILL_REL}/SKILL.md" in line, line
    assert "[stale]" not in out and "--refresh-skill" not in line  # nothing to copy, so no "I'm updating it"


def test_check_then_refresh_then_check_ends_current_and_never_loops(desk):
    """The sequence the skill follows: check (worktree copy) -> read the main copy -> check with <skills> = the folder
    holding THAT copy. A refresh, if run anyway, copies nothing and names the same file. It ends [ok], not [stale]."""
    main, wt, env, _ = desk
    (wt / SKILL_REL / "SKILL.md").write_text("SYN skill in the worktree, older\n")
    first = _line(_run(main, env, "--check", "--offline", "--skill-dir", str(wt / ".claude" / "skills")).stdout, "] skill at")
    named = Path(first.split("read ", 1)[1].split(" and follow", 1)[0])
    assert first.startswith("[use main copy]") and named == main / SKILL_REL / "SKILL.md"
    refresh = _run(main, env, "--refresh-skill", "--skill-dir", str(wt / ".claude" / "skills"))
    assert refresh.returncode == 0 and f"Skill written to: {named}" in refresh.stdout
    again = _run(main, env, "--check", "--offline", "--skill-dir", str(named.parent.parent)).stdout
    assert _line(again, "] skill at").startswith("[ok] skill at") and "always current" in _line(again, "] skill at")
    assert "[stale]" not in again and "[use main copy]" not in again
    assert (wt / SKILL_REL / "SKILL.md").read_text() == "SYN skill in the worktree, older\n"


def test_a_refresh_into_a_worktree_copies_nothing_and_names_the_main_skill(desk):
    main, wt, env, _ = desk
    skills = wt / ".claude" / "skills"
    (wt / SKILL_REL / "SKILL.md").write_text("SYN skill in the worktree, older\n")
    done = _run(main, env, "--refresh-skill", "--skill-dir", str(skills))
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"Skill written to: {main}/{SKILL_REL}/SKILL.md" in done.stdout
    assert (wt / SKILL_REL / "SKILL.md").read_text() == "SYN skill in the worktree, older\n"  # never copied over
    assert not (wt / SKILL_REL / "checkout-path.txt").exists()
    assert sorted(p.name for p in skills.iterdir()) == ["isaac-historical-import"]  # no temp or .old folder


def test_install_skill_into_a_worktrees_own_copy_never_overwrites_its_tracked_files(desk):
    main, wt, env, up = desk
    (main / SKILL_REL / "SKILL.md").write_text("SYN skill edited in the main folder\n")  # so a copy would show
    done = _run(main, env, "--install-skill", "--skip-cli", "--skip-portal", "--offline",
                "--skill-dir", str(wt / ".claude" / "skills"))
    assert done.returncode in (0, 1), done.stdout + done.stderr  # 1: the tools are not installed in this SYN folder
    assert f"Skill written to: {main}/{SKILL_REL}/SKILL.md" in done.stdout
    assert (wt / SKILL_REL / "SKILL.md").read_text() == "SYN skill v1\n"
    assert _git(wt, "status", "--porcelain", "--ignored", env=env) == ""


def test_an_update_from_the_main_checkout_updates_it_and_names_its_skill(desk):
    main, wt, env, up = desk
    for k in range(2):
        (up / SKILL_REL / "SKILL.md").write_text(f"SYN skill v{k + 2}\n")
        _git(up, "commit", "-q", "-am", f"SYN v{k + 2}", env=env)
    _git(up, "push", "-q", "origin", "main", env=env)
    wt_head = _git(wt, "rev-parse", "HEAD", env=env)
    done = _run(main, env, "--update", "--skill-dir", str(wt / ".claude" / "skills"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Updated 2 commits" in done.stdout
    assert f"Skill written to: {main}/{SKILL_REL}/SKILL.md" in done.stdout
    assert (main / SKILL_REL / "SKILL.md").read_text() == "SYN skill v3\n"
    assert (wt / SKILL_REL / "SKILL.md").read_text() == "SYN skill v1\n"  # the session's copy is left as git has it
    assert _git(wt, "rev-parse", "HEAD", env=env) == wt_head and _git(wt, "status", "--porcelain", env=env) == ""


def test_a_run_that_changes_things_in_a_worktree_acts_on_the_worktree_not_the_main_checkout(desk):
    main, wt, env, _ = desk
    before = _tree(main)
    done = _run(wt, env, "--refresh-skill", "--skill-dir", str(wt / ".claude" / "skills"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert (wt / SKILL_REL / "checkout-path.txt").read_text() == f"{wt}\n"
    assert _tree(main) == before and not (main / SKILL_REL / "checkout-path.txt").exists()
    assert not (main / ".venv").exists()


# --- the skill and the scientist's guides say so ---------------------------------------------------------------------


def _skill() -> str:
    return (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")


def _section(start: str, stop: str) -> str:
    return " ".join(_skill().split(start, 1)[1].split(stop, 1)[0].split())


def _step0() -> str:
    return _section("## Step 0", "## Step 1")


def test_the_skill_finds_the_folder_before_it_ever_asks():
    assert len(_skill().splitlines()) <= 250
    step0 = _step0()
    assert "checkout-path.txt" in step0 and "--where" in step0
    ask = step0.index("It refuses, or neither works: ask where their ISAAC folder is")
    assert step0.index("checkout-path.txt") < step0.index("--where") < ask
    assert "https://github.com/ISAAC-DOE/isaac-metadata-assistant/blob/main/docs/START-HERE-scientist.md" in step0
    assert "`<setup>` is `<isaac-folder>/scripts/setup_isaac_local.sh`, always that full path" in step0
    assert "`<isaac>` is `<isaac-folder>/.venv/bin/isaac`" in step0
    assert "<folder>" not in step0  # <folder> is the beamtime folder everywhere else
    assert "the one fix is" not in step0


def test_the_isaac_folder_has_its_own_placeholder_in_the_references():
    trouble = (SKILL_DIR / "reference" / "troubleshooting.md").read_text(encoding="utf-8")
    assert "<folder>" not in trouble and "<isaac-folder>/.claude/skills/isaac-historical-import" in trouble


def test_the_skill_offers_to_run_the_setup_in_the_chat_and_says_what_it_puts_where():
    step0 = _step0()
    missing = step0.split("command `[missing]`", 1)[1].split("- processing", 1)[0]
    assert "ISAAC isn't set up on this computer yet. I can run the setup now" in missing
    for words in ("10 to 20 minutes", "needs the internet", "puts the ISAAC tools inside <isaac-folder>",
                  "(and, if this Mac has no Python 3.11, one in uv's own folder)", "asks you nothing",
                  "needs no password", "sends none of your data", "Shall I?", "in the background",
                  "start Step 0 again", "It stopped: say what its last lines tell them to do", "Terminal"):
        assert words in missing, words
    assert "only inside" not in missing
    assert "Offer to run it for them" in step0.split("- processing", 1)[1]
    flows = (SKILL_DIR / "reference" / "data-flow-and-consent.md").read_text(encoding="utf-8")
    [row] = [x for x in flows.splitlines() if x.startswith("| Setup (Step 0, on their yes)")]
    assert "(and, if this Mac has no Python 3.11, one in uv's own folder)" in row
    assert "Python package index" in row and "no file, name or value is sent" in row


def test_the_skill_follows_the_main_copy_without_claiming_an_update():
    step0 = _step0()
    main_copy = step0.split("skill `[use main copy]`", 1)[1].split("- skill `[stale]`", 1)[0]
    assert "nothing to say, nothing to run" in main_copy and "follow THAT text from Step 0 on" in main_copy
    assert "I'm updating it" not in main_copy
    assert "(`<skills>`: the folder that holds the folder of the skill file you are following)" in step0
    assert "`<setup> --update --skill-dir <skills>`, then follow the file its `Skill written to:` line names" in step0
    trouble = (SKILL_DIR / "reference" / "troubleshooting.md").read_text(encoding="utf-8")
    assert "ask where their ISAAC folder is if `checkout-path.txt` is missing" not in trouble
    [row] = [x for x in trouble.splitlines() if x.startswith("| `--check` says `[use main copy]`")]
    assert "temporary git worktree" in row and "always current" in row


def test_the_working_folder_never_lands_in_the_temporary_copy():
    step2 = _section("## Step 2", "## Step 3")
    where = step2.split("**Where the working folder lives.**", 1)[1].split("**The working folder already exists.**", 1)[0]
    assert "`<bundle>`, `<bundle>-notes/` and `<records>` are never inside the ISAAC folder or this session's own folder" in where
    assert "temporary copy that the app deletes" in where
    assert "The defaults sit beside the beamtime folder (its path without a trailing `/`)" in where
    assert "`<bundle>` is `<folder>-isaac`, `<records>` is `<folder>-isaac-records`" in where
    assert "A default inside either of those folders, or that cannot be written: ask where instead" in where
    assert "when `<folder>-isaac` exists, `<isaac> bundle status <bundle>` says whether it holds this beamtime" in where
    assert ("when it does not, ask once whether they already have a working folder for this beamtime from before "
            "(use it if so) before importing fresh") in where
    # the records folder the export writes and the upload dry run reads is the one this rule places
    skill = " ".join(_skill().split())
    assert "`<isaac> bundle export <bundle> --out <records>`" in skill and "bundle upload <records> --dry-run" in skill
    assert "<records>" not in skill.split("**Where the working folder lives.**", 1)[0]
    assert step2.index("**Where the working folder lives.**") < step2.index("**The working folder already exists.**")


def test_start_here_leads_with_the_desktop_app_and_keeps_terminal():
    text = (REPO_ROOT / "docs" / "START-HERE-scientist.md").read_text(encoding="utf-8")
    flat = " ".join(text.split())
    desktop = text.index("## In the Claude desktop app")
    terminal = text.index("## Or in Terminal")
    assert desktop < terminal
    part = " ".join(text[desktop:terminal].split())
    for words in ("**Code** tab", "**New session**", "`isaac-metadata-assistant` folder", "may ask whether you trust",
                  "/isaac-historical-import", "allow for this session", "offers to run the setup for you"):
        assert words in part, words
    assert "usually your home folder" in flat and "folder picker" in flat
    assert "working folder beside your beamtime folder" in flat and "archiving a chat loses nothing" in flat
    assert "scripts/setup_isaac_local.sh" in text[terminal:] and "claude" in text[terminal:]


def test_the_quickstart_does_not_install_a_second_copy_by_default():
    text = (REPO_ROOT / "docs" / "local-skill-quickstart.md").read_text(encoding="utf-8")
    flat = " ".join(text.split())
    install = flat.split("## Install", 1)[1].split("## Run it", 1)[0]
    assert "scripts/setup_isaac_local.sh --install-skill ```" not in install
    assert "Add `--install-skill` only to use the skill from outside the ISAAC folder" in install
    assert "**Code** tab" in flat.split("## Run it", 1)[1]
