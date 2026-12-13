"""Keep Claude and Polytoken orchestration contracts aligned."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
RECIPES = [
    ROOT / "tools/skills/issue-to-merged-pr/SKILL.md",
    ROOT / "tools/skills/issue-to-merged-pr-polytoken/SKILL.md",
]


def _assert_mirrors_match(
    test_case: unittest.TestCase,
    source_skills: Path,
    temporary_root: Path,
    mirrored_skills: tuple[str, ...],
) -> None:
    generated = temporary_root / ".polytoken/skills"
    for skill_name in mirrored_skills:
        skill_source = source_skills / skill_name
        source_paths = {
            path.relative_to(skill_source): path
            for path in skill_source.rglob("*")
            if path.is_file()
        }
        if skill_name == "issue-to-merged-pr-polytoken":
            sibling = source_skills / "issue-to-merged-pr"
            for asset in sibling.iterdir():
                if asset.name in {"SKILL.md", "README.md", "references"}:
                    continue
                if asset.is_dir():
                    for path in asset.rglob("*"):
                        if path.is_file():
                            source_paths[Path(asset.name) / path.relative_to(asset)] = path
                elif asset.is_file():
                    source_paths[Path(asset.name)] = asset

        destination = generated / skill_name
        generated_paths = {
            path.relative_to(destination) for path in destination.rglob("*") if path.is_file()
        }
        test_case.assertEqual(generated_paths, set(source_paths), skill_name)
        for relative_path, source_path in source_paths.items():
            test_case.assertEqual(
                source_path.read_bytes(),
                (destination / relative_path).read_bytes(),
                f"{skill_name}/{relative_path}",
            )


class WorkflowParityTests(unittest.TestCase):
    def test_both_recipes_name_the_same_discovery_states_and_gate(self) -> None:
        texts = [path.read_text() for path in RECIPES]
        required = {
            "discovery:lane=lightweight;state=complete",
            "state=awaiting-stakeholder",
            "spec:approved",
            "validate-discovery.sh",
            "product brief/PRD",
            "demo directions or screenshot variants",
            "implementation-quality-reviewer",
            "intent-ambiguity-critic",
            "scope-simplicity-critic",
            "selected/skipped",
            "tools/skills/real-testing/",
            "PR_VERIFICATION",
            "### 6a. Evidence challenge",
            "<!-- evidence-answer -->",
            "`## Open evidence challenges`",
        }
        for path, text in zip(RECIPES, texts, strict=True):
            missing = sorted(token for token in required if token not in text)
            self.assertEqual(missing, [], f"{path} is missing parity tokens: {missing}")

    def test_label_first_and_contextual_approval_policies(self) -> None:
        for path in RECIPES:
            text = path.read_text()
            for token in (
                "issue-workflow-state.sh",
                "start-work.sh <N> --resume",
                "approve-spec.sh",
                "--explicit-chat-approval --personal-session",
                "no required read-through",
                "material design changes",
            ):
                self.assertIn(token, text, str(path))
            self.assertNotIn("MUST NEVER apply `spec:approved`", text)
            self.assertNotIn("single mandatory first call", text)
            self.assertLess(
                text.index("issue-workflow-state.sh"), text.index("scripts/start-work.sh")
            )

    def test_polytoken_native_handoff_and_claude_independence(self) -> None:
        polytoken = RECIPES[1].read_text()
        self.assertIn("handoff_plan(facet=orchestrate)", polytoken)
        self.assertIn("write_plan", polytoken)
        self.assertIn("edit_plan", polytoken)
        self.assertIn("native permission/approval boundary", polytoken)
        self.assertNotIn("codex/*", polytoken)
        claude = RECIPES[0].read_text()
        self.assertNotIn("handoff_plan", claude)
        planning = (ROOT / "tools/skills/writing-plans/SKILL.md").read_text()
        self.assertIn("native Polytoken", planning)
        self.assertIn("handoff_plan", planning)

    def test_generated_routes_and_shared_assets_match_sources(self) -> None:
        mirrored_skills = (
            "issue-to-merged-pr-polytoken",
            "brainstorming",
            "writing-plans",
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_root = Path(temporary_directory)
            source_skills = ROOT / "tools/skills"
            temporary_skills = temporary_root / "tools/skills"
            temporary_skills.mkdir(parents=True)
            for skill_name in (*mirrored_skills, "issue-to-merged-pr"):
                shutil.copytree(source_skills / skill_name, temporary_skills / skill_name)
            sync_script = temporary_skills / "sync-polytoken-skills.sh"
            shutil.copy2(source_skills / "sync-polytoken-skills.sh", sync_script)
            subprocess.run(["bash", str(sync_script)], check=True, cwd=temporary_root)
            _assert_mirrors_match(self, source_skills, temporary_root, mirrored_skills)

    def test_shared_policy_has_no_manual_only_approval_rule(self) -> None:
        for relative in (
            "CLAUDE.md",
            "tools/skills/brainstorming/SKILL.md",
            "docs/adr/0020-feature-specs-live-in-the-issue-body.md",
        ):
            text = (ROOT / relative).read_text()
            self.assertIn("approve-spec.sh", text, relative)
            self.assertNotIn("MUST NEVER apply `spec:approved`", text, relative)
            self.assertNotIn("do NOT apply `spec:approved`", text, relative)

    def test_both_recipes_dispatch_the_same_narrow_reviewer_catalog(self) -> None:
        texts = [path.read_text() for path in RECIPES]
        reviewers = {
            "schema-shape-reviewer",
            "migration-reviewer",
            "blast-radius-reviewer",
            "mock-fidelity-reviewer",
            "outcome-delivery-reviewer",
            "typeclass-creation-reviewer",
            "derived-classifier-reviewer",
            "enumerated-set-reviewer",
            "portal-code-deploy-reviewer",
            "demo-fidelity-reviewer",
            "evidence-challenge-reviewer",
        }
        for reviewer in reviewers:
            self.assertTrue(all(reviewer in text for text in texts), reviewer)


if __name__ == "__main__":
    unittest.main()
