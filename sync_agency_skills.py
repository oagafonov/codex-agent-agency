#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


DEFAULT_REMOTE = "https://github.com/msitarzewski/agency-agents"
DEFAULT_REPO_DIR = Path("~/dev/agency-agents").expanduser()
DEFAULT_CODEX_HOME = Path("~/.codex").expanduser()
ACTIVE_FILE = Path(__file__).with_name("active_skills.txt")
OVERLAY_ROOT = Path(__file__).with_name("skill_overlays")
IGNORED_SOURCE_ROOTS = {".git", ".github", "examples", "integrations"}


@dataclass(frozen=True)
class SourceSkill:
    source_path: Path
    target_name: str
    description: str | None = None
    body: str | None = None


class SyncError(RuntimeError):
    """Expected operational error for the sync CLI."""


class CommandError(SyncError):
    def __init__(self, cmd: list[str], returncode: int, stdout: str, stderr: str):
        self.cmd = cmd
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        super().__init__(self._build_message())

    def _build_message(self) -> str:
        message = (
            f"Command failed with exit code {self.returncode}: "
            f"{shlex.join(self.cmd)}"
        )
        details = self.stderr.strip() or self.stdout.strip()
        if details:
            message = f"{message}\n{details}"
        return message


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sync agency-agents skills into the local Codex install."
    )
    parser.add_argument("--repo-dir", type=Path, default=DEFAULT_REPO_DIR)
    parser.add_argument("--remote-url", default=DEFAULT_REMOTE)
    parser.add_argument(
        "--source-dir",
        type=Path,
        help="Optional explicit directory containing generated skill folders.",
    )
    parser.add_argument(
        "--codex-home",
        type=Path,
        default=DEFAULT_CODEX_HOME,
        help="Codex home directory containing skills/ and skills-disabled/.",
    )
    parser.add_argument(
        "--active-file",
        type=Path,
        default=ACTIVE_FILE,
        help="Text file with one allowed active skill name per line.",
    )
    parser.add_argument(
        "--backup-name",
        default="agency-latest",
        help="Folder name under skills-disabled/ for non-active agency skills.",
    )
    parser.add_argument(
        "--skip-git-update",
        action="store_true",
        help="Do not run git clone/fetch; use the repo as-is.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the plan without mutating the filesystem.",
    )
    return parser.parse_args()


def run(cmd: list[str], cwd: Path | None = None) -> str:
    try:
        completed = subprocess.run(
            cmd,
            cwd=cwd,
            text=True,
            check=False,
            capture_output=True,
        )
    except FileNotFoundError as exc:
        raise SyncError(f"Required command not found: {cmd[0]}") from exc
    if completed.returncode != 0:
        raise CommandError(
            cmd,
            completed.returncode,
            completed.stdout,
            completed.stderr,
        )
    return completed.stdout.strip()


def ensure_repo(repo_dir: Path, remote_url: str, skip_git_update: bool) -> str:
    if not repo_dir.exists():
        if skip_git_update:
            raise SyncError(f"Repo directory does not exist: {repo_dir}")
        repo_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(
                prefix=f".{repo_dir.name}-clone-",
                dir=repo_dir.parent,
            ) as temp_root:
                temp_repo_dir = Path(temp_root) / repo_dir.name
                run(["git", "clone", remote_url, str(temp_repo_dir)])
                shutil.move(str(temp_repo_dir), str(repo_dir))
        except CommandError as exc:
            raise SyncError(
                f"Failed to clone {remote_url} into {repo_dir}.\n"
                f"{exc}\n"
                "Check network access and repository permissions, or rerun with "
                "--repo-dir /path/to/existing/agency-agents --skip-git-update."
            ) from exc
    elif not (repo_dir / ".git").exists():
        raise SyncError(f"{repo_dir} exists but is not a git repository")

    if not skip_git_update:
        try:
            run(["git", "-C", str(repo_dir), "fetch", "--all", "--prune"])
            branch = run(["git", "-C", str(repo_dir), "rev-parse", "--abbrev-ref", "HEAD"])
            if branch != "HEAD":
                run(["git", "-C", str(repo_dir), "pull", "--ff-only", "origin", branch])
        except CommandError as exc:
            raise SyncError(
                f"Failed to update git checkout at {repo_dir}.\n"
                f"{exc}\n"
                "If you want to use the local checkout as-is, rerun with --skip-git-update."
            ) from exc

    try:
        return run(["git", "-C", str(repo_dir), "rev-parse", "HEAD"])
    except CommandError as exc:
        raise SyncError(f"Failed to read git revision for {repo_dir}.\n{exc}") from exc


def load_active_names(path: Path) -> set[str]:
    if not path.exists():
        raise SyncError(f"Active skills file not found: {path}")
    names = {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    if not names:
        raise SyncError(f"Active skills file is empty: {path}")
    return names


def normalize_skill_name(raw_name: str) -> str:
    slug = raw_name.strip().lower().replace("_", "-")
    return slug if slug.startswith("agency-") else f"agency-{slug}"


def slugify_name(raw_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw_name.strip().lower())
    return re.sub(r"-{2,}", "-", slug).strip("-")


def parse_frontmatter(text: str) -> tuple[dict[str, str], str] | None:
    match = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.DOTALL)
    if not match:
        return None

    frontmatter: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        frontmatter[key.strip()] = value.strip()

    return frontmatter, match.group(2)


def candidate_skill_dirs(root: Path) -> Iterable[Path]:
    if not root.exists():
        raise SyncError(f"Source directory does not exist: {root}")

    direct = [path for path in root.iterdir() if path.is_dir() and (path / "SKILL.md").exists()]
    if direct:
        return sorted(direct)

    nested: list[Path] = []
    for skill_file in root.rglob("SKILL.md"):
        skill_dir = skill_file.parent
        depth = len(skill_dir.relative_to(root).parts)
        if depth <= 3:
            nested.append(skill_dir)
    unique = sorted({path.resolve() for path in nested})
    return unique


def candidate_agent_files(root: Path) -> list[Path]:
    candidates: list[Path] = []
    for path in root.rglob("*.md"):
        rel = path.relative_to(root)
        if rel.parts and rel.parts[0] in IGNORED_SOURCE_ROOTS:
            continue

        parsed = parse_frontmatter(path.read_text(encoding="utf-8"))
        if parsed is None:
            continue

        frontmatter, _ = parsed
        if not frontmatter.get("name") or not frontmatter.get("description"):
            continue
        candidates.append(path)

    return sorted(candidates)


def build_source_skill_from_agent_file(path: Path) -> SourceSkill:
    parsed = parse_frontmatter(path.read_text(encoding="utf-8"))
    if parsed is None:
        raise SyncError(f"Agent source file is missing YAML frontmatter: {path}")

    frontmatter, body = parsed
    raw_name = frontmatter.get("name")
    description = frontmatter.get("description")
    if not raw_name or not description:
        raise SyncError(f"Agent source file is missing name/description frontmatter: {path}")

    return SourceSkill(
        source_path=path,
        target_name=normalize_skill_name(slugify_name(raw_name)),
        description=description,
        body=body,
    )


def discover_source_skills(repo_dir: Path, source_dir: Path | None) -> list[SourceSkill]:
    root = source_dir if source_dir else repo_dir
    discovered: dict[str, Path] = {}
    for skill_dir in candidate_skill_dirs(root):
        target_name = normalize_skill_name(skill_dir.name)
        if target_name in discovered:
            raise SyncError(
                f"Duplicate target skill name {target_name!r}: "
                f"{discovered[target_name]} and {skill_dir}"
            )
        discovered[target_name] = skill_dir

    if discovered:
        return [SourceSkill(path, name) for name, path in sorted(discovered.items())]

    for agent_file in candidate_agent_files(root):
        source_skill = build_source_skill_from_agent_file(agent_file)
        if source_skill.target_name in discovered:
            raise SyncError(
                f"Duplicate target skill name {source_skill.target_name!r}: "
                f"{discovered[source_skill.target_name]} and {agent_file}"
            )
        discovered[source_skill.target_name] = agent_file

    if not discovered:
        raise SyncError(
            "No source skills found under "
            f"{root}. Expected either generated skill folders containing SKILL.md "
            "or upstream agent markdown files with name/description frontmatter."
        )
    return [build_source_skill_from_agent_file(path) for _, path in sorted(discovered.items())]


def yaml_scalar(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_skill_markdown(source_skill: SourceSkill) -> str:
    if source_skill.description is None or source_skill.body is None:
        raise SyncError(f"Source skill is missing converted content: {source_skill.source_path}")

    body = source_skill.body.rstrip()
    return (
        "---\n"
        f"name: {yaml_scalar(source_skill.target_name)}\n"
        f"description: {yaml_scalar(source_skill.description)}\n"
        "---\n\n"
        f"{body}\n"
    )


def apply_local_skill_overlay(
    skill_name: str,
    destination: Path,
    overlay_root: Path | None = None,
) -> bool:
    root = OVERLAY_ROOT if overlay_root is None else overlay_root
    overlay_dir = root / skill_name
    if not overlay_dir.exists():
        return False
    if not overlay_dir.is_dir():
        raise SyncError(f"Skill overlay exists but is not a directory: {overlay_dir}")
    shutil.copytree(overlay_dir, destination, dirs_exist_ok=True)
    return True


def stage_source_tree(
    source_skills: list[SourceSkill],
    active_names: set[str],
    staging_root: Path,
    backup_name: str,
    overlay_root: Path | None = None,
) -> tuple[Path, Path, list[str]]:
    active_stage = staging_root / "skills"
    backup_stage = staging_root / "skills-disabled" / backup_name
    active_stage.mkdir(parents=True, exist_ok=True)
    backup_stage.mkdir(parents=True, exist_ok=True)
    applied_overlays: list[str] = []

    for skill in source_skills:
        destination_root = active_stage if skill.target_name in active_names else backup_stage
        destination = destination_root / skill.target_name
        if skill.source_path.is_dir():
            shutil.copytree(skill.source_path, destination, dirs_exist_ok=False)
        else:
            destination.mkdir(parents=True, exist_ok=False)
            (destination / "SKILL.md").write_text(
                render_skill_markdown(skill),
                encoding="utf-8",
            )

        if apply_local_skill_overlay(
            skill.target_name,
            destination,
            overlay_root=overlay_root,
        ):
            applied_overlays.append(skill.target_name)

    return active_stage, backup_stage, sorted(applied_overlays)


def copy_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def replace_tree(src: Path, dst: Path, dry_run: bool) -> None:
    if dry_run:
        return
    copy_tree(src, dst)


def iter_agency_dirs(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted(
        entry for entry in root.iterdir() if entry.is_dir() and entry.name.startswith("agency-")
    )


def stage_agency_dirs(
    source_root: Path,
    destination_root: Path,
    *,
    names: set[str] | None = None,
    exclude_names: set[str] | None = None,
    overwrite: bool = True,
) -> list[str]:
    staged: list[str] = []
    if not source_root.exists():
        return staged

    selected_names = names
    excluded = exclude_names or set()
    destination_root.mkdir(parents=True, exist_ok=True)

    for entry in iter_agency_dirs(source_root):
        if selected_names is not None and entry.name not in selected_names:
            continue
        if entry.name in excluded:
            continue

        destination = destination_root / entry.name
        if destination.exists() and not overwrite:
            continue
        copy_tree(entry, destination)
        staged.append(entry.name)

    return staged


def sync_to_codex(
    codex_home: Path,
    active_stage: Path,
    backup_stage: Path,
    active_names: set[str],
    source_names: set[str],
    backup_name: str,
    dry_run: bool,
) -> dict[str, object]:
    skills_root = codex_home / "skills"
    disabled_root = codex_home / "skills-disabled"
    backup_root = disabled_root / backup_name
    missing_active = sorted(active_names - source_names)
    preserved_missing_active = stage_agency_dirs(
        skills_root,
        active_stage,
        names=set(missing_active),
        overwrite=False,
    )
    stage_agency_dirs(
        backup_root,
        backup_stage,
        exclude_names=active_names,
        overwrite=False,
    )
    archived_unmanaged = stage_agency_dirs(
        skills_root,
        backup_stage,
        exclude_names=active_names,
    )

    if not dry_run:
        skills_root.mkdir(parents=True, exist_ok=True)
        disabled_root.mkdir(parents=True, exist_ok=True)

        temp_active = skills_root / ".agency-sync-staging"
        temp_backup = disabled_root / ".agency-sync-staging"
        replace_tree(active_stage, temp_active, dry_run=dry_run)
        replace_tree(backup_stage, temp_backup, dry_run=dry_run)

    if not dry_run:
        for entry in iter_agency_dirs(skills_root):
            shutil.rmtree(entry)
        for skill_dir in sorted(temp_active.iterdir()):
            shutil.move(str(skill_dir), str(skills_root / skill_dir.name))
        shutil.rmtree(temp_active)

        if backup_root.exists():
            shutil.rmtree(backup_root)
        shutil.move(str(temp_backup), str(backup_root))

    active_count = len(list(active_stage.iterdir()))
    backup_count = len(list(backup_stage.iterdir()))

    return {
        "active_count": active_count,
        "backup_count": backup_count,
        "missing_active": missing_active,
        "archived_unmanaged_active": archived_unmanaged,
        "preserved_missing_active": preserved_missing_active,
        "backup_dir": str(backup_root),
    }


def main() -> int:
    args = parse_args()
    repo_dir = args.repo_dir.expanduser().resolve()
    source_dir = args.source_dir.expanduser().resolve() if args.source_dir else None
    codex_home = args.codex_home.expanduser().resolve()
    active_names = load_active_names(args.active_file.expanduser().resolve())

    commit = ensure_repo(repo_dir, args.remote_url, args.skip_git_update)
    source_skills = discover_source_skills(repo_dir, source_dir)
    source_names = {skill.target_name for skill in source_skills}

    with tempfile.TemporaryDirectory(prefix="agency-sync-") as temp_dir:
        staging_root = Path(temp_dir)
        active_stage, backup_stage, applied_overlays = stage_source_tree(
            source_skills,
            active_names,
            staging_root,
            args.backup_name,
        )
        report = sync_to_codex(
            codex_home=codex_home,
            active_stage=active_stage,
            backup_stage=backup_stage,
            active_names=active_names,
            source_names=source_names,
            backup_name=args.backup_name,
            dry_run=args.dry_run,
        )

    output = {
        "repo_dir": str(repo_dir),
        "commit": commit,
        "source_skill_count": len(source_skills),
        "active_skill_count": report["active_count"],
        "backup_skill_count": report["backup_count"],
        "missing_active_skills": report["missing_active"],
        "archived_unmanaged_active": report["archived_unmanaged_active"],
        "preserved_missing_active": report["preserved_missing_active"],
        "overlay_applied_skills": applied_overlays,
        "backup_dir": report["backup_dir"],
        "dry_run": args.dry_run,
    }
    json.dump(output, sys.stdout, ensure_ascii=True, indent=2)
    sys.stdout.write("\n")
    return 0 if not report["missing_active"] else 2


def cli() -> int:
    try:
        return main()
    except SyncError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())
