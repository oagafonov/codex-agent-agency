---
name: agent-agency-skills-audit
description: Audit and repair locally installed agency-* Codex skills after the deterministic sync script has refreshed them from the agency-agents source repository.
---

# Agent Agency Skills Audit

Use this skill only after the administrator has run the local sync script from this project.

## Goal

Review the freshly synced `agency-*` skills and repair problems that a deterministic copy step does not handle well:

- broken or misleading `SKILL.md` frontmatter
- stale descriptions that no longer match the skill body
- bad relative references to bundled files
- missing files referenced by the skill
- naming drift between upstream source and installed local skill
- content that clearly needs Codex-specific adaptation after sync

## Inputs

Expect these paths unless the user says otherwise:

- upstream checkout: `~/dev/agency-agents`
- active local skills: `~/.codex/skills`
- disabled local skills: `~/.codex/skills-disabled/agency-latest`
- allowlist: `active_skills.txt` in this project

## Workflow

1. Confirm stage 1 finished successfully by checking the sync report or re-reading the local directories.
2. Compare the active installed `agency-*` skills with the allowlist. Flag any missing allowed skill or unexpected active skill.
3. Inspect each active skill first. Open `SKILL.md`, then only load extra files that the skill references.
4. Compare installed active skills against the upstream checkout when needed to understand whether a problem comes from upstream or from local adaptation.
5. Fix concrete problems in the local Codex skill files. Prefer minimal edits that preserve the upstream intent.
6. If a problem is broad or systemic, document the pattern and repair at least one representative case unless the user asked for a full sweep.
7. Report:
   - what was fixed
   - what still looks risky
   - whether the issue should be fixed in this local project, in the sync script, or upstream in `agency-agents`

## Editing rules

- Treat this as a content and structure audit, not a product rewrite.
- Keep `SKILL.md` concise. Move bulky details into `references/` only if the skill truly needs them.
- Do not invent optional files unless they directly solve a discovered problem.
- Preserve the `agency-` prefix in local installed skill names.
- If you need to edit files under `~/.codex`, request escalation instead of working around filesystem restrictions.

## Good outcomes

- The 20 approved active skills in `~/.codex/skills` are internally consistent and usable.
- Disabled skills stay out of the active install unless the user explicitly changes the allowlist.
- The final report cleanly separates deterministic sync issues from content-quality issues.
