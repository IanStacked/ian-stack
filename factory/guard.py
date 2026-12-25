"""The push guard: git runs guard.sh in every copy of a project that the Factory's agents work in."""

from importlib.resources import files

from . import github, store, t3

# Every hook git runs in a checkout. Git looks for all of them in one folder, so guard.sh stands in for each.
HOOKS = """applypatch-msg pre-applypatch post-applypatch pre-commit pre-merge-commit prepare-commit-msg commit-msg
post-commit pre-rebase post-checkout post-merge pre-push pre-auto-gc post-rewrite sendemail-validate
post-index-change reference-transaction""".split()


def install():
    """Write the hooks to the Factory's folder, with the git setting that points to them."""
    folder = store.HOME.absolute() / "hooks"
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o755)
    for hook in HOOKS:
        new = folder / "new"
        new.unlink(missing_ok=True)
        new.write_text((files("factory") / "guard.sh").read_text())
        new.chmod(0o555)
        new.replace(folder / hook)  # in one go, because an agent may be using it
    folder.chmod(0o555)  # tools that install hooks write to the folder git names, and this one is for every project
    github.run("git", "config", "--file", str(folder.parent / "guard.config"), "core.hooksPath", str(folder))


def attach(repo):
    """Have git use that setting in the Factory's copies of this project, also ones that don't exist yet.

    All copies of a project share one git config, so the entry names the ones it is for.
    """
    github.git(repo, "config", f"includeIf.gitdir:worktrees/{t3.COPIES}.path", str(store.HOME.absolute() / "guard.config"))
