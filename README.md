# codex-agent-agency

Two-stage workflow for maintaining local Codex `agency-*` skills.

## Stage 1: Physical sync

Run [`sync_agency_skills.py`](/Users/oleg/dev/codex-agent-agency/sync_agency_skills.py) locally as the computer administrator. The script:

- clones or updates the `agency-agents` repository
- discovers either generated skill folders containing `SKILL.md` or upstream agent `.md` files with frontmatter
- normalizes names to the `agency-` prefix
- merges any local deterministic overlays from `skill_overlays/<agency-skill>/`
- installs only the approved skills into `~/.codex/skills`
- moves all other `agency-*` skills into `~/.codex/skills-disabled/<backup-name>` (default: `agency-latest`)
- prints the upstream commit, active/backup counts, and any applied overlays

Example:

```bash
python3 sync_agency_skills.py --repo-dir ~/dev/agency-agents
```

Dry run:

```bash
python3 sync_agency_skills.py --repo-dir ~/dev/agency-agents --dry-run
```

## Stage 2: Codex audit and repair

After the physical sync finishes, run Codex in this project and use the local skill in [`skills/agent-agency-skills-audit/SKILL.md`](/Users/oleg/dev/codex-agent-agency/skills/agent-agency-skills-audit/SKILL.md).

This second stage is for content-quality work that should remain agentic:

- inspect the freshly synced `agency-*` skills
- compare installed skills with the upstream checkout
- find broken metadata, stale instructions, bad links, naming drift, or structural issues
- patch the local Codex skill files or codify repeatable fixes under `skill_overlays/`
- report what was fixed and what still needs a human decision

## Files

- [`sync_agency_skills.py`](/Users/oleg/dev/codex-agent-agency/sync_agency_skills.py): deterministic sync script
- [`active_skills.txt`](/Users/oleg/dev/codex-agent-agency/active_skills.txt): approved active `agency-*` skill names
- `skill_overlays/`: deterministic local Codex-specific overlays merged after upstream sync
- [`skills/agent-agency-skills-audit/SKILL.md`](/Users/oleg/dev/codex-agent-agency/skills/agent-agency-skills-audit/SKILL.md): local Codex skill for the audit/fix pass
