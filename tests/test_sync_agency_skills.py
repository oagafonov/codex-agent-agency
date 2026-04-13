from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sync_agency_skills as sync


def write_skill(path: Path, body: str = "# skill\n") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / "SKILL.md").write_text(body, encoding="utf-8")
    return path


def write_agent_file(path: Path, *, name: str, description: str, body: str = "# body\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        (
            "---\n"
            f"name: {name}\n"
            f"description: {description}\n"
            "---\n\n"
            f"{body}"
        ),
        encoding="utf-8",
    )
    return path


def stage_source_skills(
    tmp_path: Path,
    *,
    source_names: list[str],
    active_names: set[str],
    backup_name: str = "agency-latest",
    overlay_root: Path | None = None,
) -> tuple[Path, Path, set[str], list[str]]:
    source_root = tmp_path / "source"
    source_skills: list[sync.SourceSkill] = []

    for name in source_names:
        skill_dir = write_skill(source_root / name)
        source_skills.append(sync.SourceSkill(skill_dir, sync.normalize_skill_name(name)))

    active_stage, backup_stage, applied_overlays = sync.stage_source_tree(
        source_skills,
        active_names,
        tmp_path / "staging",
        backup_name,
        overlay_root=overlay_root,
    )
    return (
        active_stage,
        backup_stage,
        {skill.target_name for skill in source_skills},
        applied_overlays,
    )


def test_sync_archives_unmanaged_agency_skills(tmp_path: Path) -> None:
    active_names = {"agency-foo"}
    active_stage, backup_stage, source_names, _ = stage_source_skills(
        tmp_path,
        source_names=["foo"],
        active_names=active_names,
        backup_name="custom-backup",
    )
    codex_home = tmp_path / "codex"
    unmanaged_skill = codex_home / "skills" / "agency-local-only"
    unmanaged_skill.mkdir(parents=True)
    (unmanaged_skill / "local.txt").write_text("keep me\n", encoding="utf-8")

    report = sync.sync_to_codex(
        codex_home=codex_home,
        active_stage=active_stage,
        backup_stage=backup_stage,
        active_names=active_names,
        source_names=source_names,
        backup_name="custom-backup",
        dry_run=False,
    )

    assert not unmanaged_skill.exists()
    assert (
        codex_home / "skills-disabled" / "custom-backup" / "agency-local-only" / "local.txt"
    ).read_text(encoding="utf-8") == "keep me\n"
    assert report["archived_unmanaged_active"] == ["agency-local-only"]


def test_sync_preserves_missing_allowlisted_skill(tmp_path: Path) -> None:
    active_names = {"agency-bar", "agency-foo"}
    active_stage, backup_stage, source_names, _ = stage_source_skills(
        tmp_path,
        source_names=["foo"],
        active_names=active_names,
    )
    codex_home = tmp_path / "codex"
    missing_skill = codex_home / "skills" / "agency-bar"
    missing_skill.mkdir(parents=True)
    (missing_skill / "local.txt").write_text("existing copy\n", encoding="utf-8")

    report = sync.sync_to_codex(
        codex_home=codex_home,
        active_stage=active_stage,
        backup_stage=backup_stage,
        active_names=active_names,
        source_names=source_names,
        backup_name="agency-latest",
        dry_run=False,
    )

    assert (codex_home / "skills" / "agency-bar" / "local.txt").read_text(
        encoding="utf-8"
    ) == "existing copy\n"
    assert report["missing_active"] == ["agency-bar"]
    assert report["preserved_missing_active"] == ["agency-bar"]
    assert not (codex_home / "skills-disabled" / "agency-latest" / "agency-bar").exists()


def test_main_uses_backup_name_flag(tmp_path: Path, monkeypatch, capsys) -> None:
    repo_dir = tmp_path / "repo"
    active_file = tmp_path / "active_skills.txt"
    codex_home = tmp_path / "codex"
    write_skill(repo_dir / "foo")
    write_skill(repo_dir / "bar")
    active_file.write_text("agency-foo\n", encoding="utf-8")

    monkeypatch.setattr(sync, "ensure_repo", lambda *args, **kwargs: "deadbeef")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sync_agency_skills.py",
            "--repo-dir",
            str(repo_dir),
            "--codex-home",
            str(codex_home),
            "--active-file",
            str(active_file),
            "--backup-name",
            "custom-backup",
            "--skip-git-update",
        ],
    )

    exit_code = sync.main()
    output = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert output["backup_dir"] == str(codex_home / "skills-disabled" / "custom-backup")
    assert (codex_home / "skills-disabled" / "custom-backup" / "agency-bar").exists()
    assert not (codex_home / "skills-disabled" / "agency-latest").exists()


def test_stage_source_tree_applies_local_overlay_for_skill_dirs(tmp_path: Path) -> None:
    overlay_root = tmp_path / "overlays"
    overlay_skill = overlay_root / "agency-foo"
    overlay_skill.mkdir(parents=True)
    (overlay_skill / "SKILL.md").write_text("# overlaid\n", encoding="utf-8")

    active_stage, _backup_stage, _source_names, applied_overlays = stage_source_skills(
        tmp_path,
        source_names=["foo"],
        active_names={"agency-foo"},
        overlay_root=overlay_root,
    )

    assert applied_overlays == ["agency-foo"]
    assert (active_stage / "agency-foo" / "SKILL.md").read_text(encoding="utf-8") == "# overlaid\n"


def test_stage_source_tree_applies_local_overlay_for_agent_markdown(tmp_path: Path) -> None:
    repo_dir = tmp_path / "agency-agents"
    overlay_root = tmp_path / "overlays"
    write_agent_file(
        repo_dir / "engineering" / "engineering-ai-engineer.md",
        name="AI Engineer",
        description="Builds AI systems",
        body="# Upstream Body\n",
    )
    overlay_skill = overlay_root / "agency-ai-engineer"
    overlay_skill.mkdir(parents=True)
    (overlay_skill / "SKILL.md").write_text("# local overlay\n", encoding="utf-8")

    source_skills = sync.discover_source_skills(repo_dir, None)
    active_stage, _backup_stage, applied_overlays = sync.stage_source_tree(
        source_skills,
        {"agency-ai-engineer"},
        tmp_path / "staging",
        "agency-latest",
        overlay_root=overlay_root,
    )

    assert applied_overlays == ["agency-ai-engineer"]
    assert (active_stage / "agency-ai-engineer" / "SKILL.md").read_text(
        encoding="utf-8"
    ) == "# local overlay\n"


def test_discover_source_skills_supports_upstream_agent_markdown(tmp_path: Path) -> None:
    repo_dir = tmp_path / "agency-agents"
    write_agent_file(
        repo_dir / "engineering" / "engineering-backend-architect.md",
        name="Backend Architect",
        description="Builds backend systems",
        body="# Backend Architect\n",
    )

    discovered = sync.discover_source_skills(repo_dir, None)

    assert len(discovered) == 1
    assert discovered[0].target_name == "agency-backend-architect"
    assert discovered[0].source_path.name == "engineering-backend-architect.md"
    assert discovered[0].description == "Builds backend systems"


def test_main_supports_upstream_agent_markdown_sources(tmp_path: Path, monkeypatch, capsys) -> None:
    repo_dir = tmp_path / "agency-agents"
    active_file = tmp_path / "active_skills.txt"
    codex_home = tmp_path / "codex"
    write_agent_file(
        repo_dir / "engineering" / "engineering-backend-architect.md",
        name="Backend Architect",
        description="Builds backend systems",
        body="# Backend Architect\n\nBody text.\n",
    )
    write_agent_file(
        repo_dir / "testing" / "testing-reality-checker.md",
        name="Reality Checker",
        description="Finds risks",
        body="# Reality Checker\n\nChecks evidence.\n",
    )
    active_file.write_text("agency-backend-architect\n", encoding="utf-8")

    monkeypatch.setattr(sync, "ensure_repo", lambda *args, **kwargs: "deadbeef")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sync_agency_skills.py",
            "--repo-dir",
            str(repo_dir),
            "--codex-home",
            str(codex_home),
            "--active-file",
            str(active_file),
            "--skip-git-update",
        ],
    )

    exit_code = sync.main()
    output = json.loads(capsys.readouterr().out)
    active_skill = codex_home / "skills" / "agency-backend-architect" / "SKILL.md"
    backup_skill = (
        codex_home
        / "skills-disabled"
        / "agency-latest"
        / "agency-reality-checker"
        / "SKILL.md"
    )

    assert exit_code == 0
    assert output["source_skill_count"] == 2
    assert output["overlay_applied_skills"] == ["agency-reality-checker"]
    assert active_skill.exists()
    assert backup_skill.exists()
    assert 'name: "agency-backend-architect"' in active_skill.read_text(encoding="utf-8")
    assert 'name: "agency-reality-checker"' in backup_skill.read_text(encoding="utf-8")
    assert "Stops fantasy approvals" in backup_skill.read_text(encoding="utf-8")


def test_main_reports_applied_local_overlays(tmp_path: Path, monkeypatch, capsys) -> None:
    repo_dir = tmp_path / "repo"
    active_file = tmp_path / "active_skills.txt"
    codex_home = tmp_path / "codex"
    overlay_root = tmp_path / "overlays"

    write_skill(repo_dir / "foo")
    active_file.write_text("agency-foo\n", encoding="utf-8")
    overlay_skill = overlay_root / "agency-foo"
    overlay_skill.mkdir(parents=True)
    (overlay_skill / "SKILL.md").write_text("# local overlay\n", encoding="utf-8")

    monkeypatch.setattr(sync, "OVERLAY_ROOT", overlay_root)
    monkeypatch.setattr(sync, "ensure_repo", lambda *args, **kwargs: "deadbeef")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sync_agency_skills.py",
            "--repo-dir",
            str(repo_dir),
            "--codex-home",
            str(codex_home),
            "--active-file",
            str(active_file),
            "--skip-git-update",
        ],
    )

    exit_code = sync.main()
    output = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert output["overlay_applied_skills"] == ["agency-foo"]
    assert (codex_home / "skills" / "agency-foo" / "SKILL.md").read_text(
        encoding="utf-8"
    ) == "# local overlay\n"


def test_ensure_repo_reports_clone_failures_cleanly(tmp_path: Path, monkeypatch) -> None:
    repo_dir = tmp_path / "agency-agents"
    remote_url = "https://github.com/msitarzewski/agency-agents"

    def fake_run(cmd: list[str], cwd: Path | None = None) -> str:
        if cmd[:2] == ["git", "clone"]:
            raise sync.CommandError(cmd, 128, "", "fatal: repository not found")
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr(sync, "run", fake_run)

    with pytest.raises(sync.SyncError) as exc_info:
        sync.ensure_repo(repo_dir, remote_url, skip_git_update=False)

    message = str(exc_info.value)
    assert f"Failed to clone {remote_url} into {repo_dir}." in message
    assert "fatal: repository not found" in message
    assert "--skip-git-update" in message
    assert not repo_dir.exists()


def test_ensure_repo_requires_existing_checkout_for_skip_git_update(tmp_path: Path) -> None:
    repo_dir = tmp_path / "agency-agents"

    with pytest.raises(sync.SyncError) as exc_info:
        sync.ensure_repo(repo_dir, "https://github.com/msitarzewski/agency-agents", True)

    assert str(exc_info.value) == f"Repo directory does not exist: {repo_dir}"


def test_cli_prints_sync_errors_without_traceback(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sync, "main", lambda: (_ for _ in ()).throw(sync.SyncError("boom")))

    exit_code = sync.cli()
    captured = capsys.readouterr()

    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == "Error: boom\n"
