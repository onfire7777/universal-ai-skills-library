"""Check the public preflight and workflow contracts without calling a provider."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness


class ExcalidrawRouting(unittest.TestCase):
    def test_mermaid_to_png(self):
        prompt = "Convert Mermaid to Excalidraw and export a PNG."
        with tempfile.TemporaryDirectory() as home:
            env = {"HOME": home, "USERPROFILE": home, "SKILL_ROUTER_CONFIG_DIR": home}
            probe = harness.run_router(
                ["preflight", "--hook-event", "UserPromptSubmit", "--json", "--", prompt],
                env=env,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            result = json.loads(probe.stdout)
            self.assertEqual(result["decision"], "route")
            self.assertEqual(result["best"]["name"], "excalidraw")
            self.assertTrue(result["best"]["eligible"])
            self.assertTrue(result["workflow_recommended"])
            self.assertNotIn("workflow_candidate", result)

            request = Path(home) / "plan.json"
            request.write_text(json.dumps({
                "prompt": prompt,
                "runtime": [{"kind": "cli", "name": "excalidraw", "account": "none"}],
            }), encoding="utf-8")
            planned = harness.run_router(
                ["skills", "workflow", "plan", "--request", str(request)], env=env
            )
            self.assertEqual(planned.returncode, 0, planned.stderr)
            plan = json.loads(planned.stdout)
            self.assertFalse(plan.get("gaps"), plan.get("gaps"))
            first, second = plan["stages"]
            self.assertEqual(second["requirement"]["dependsOn"], [first["requirement"]["id"]])
            for stage in (first, second):
                contribution, = stage["contributions"]
                self.assertEqual(contribution["skill"], "excalidraw")
                self.assertEqual(contribution["status"], "planned")
                self.assertEqual(contribution["toolReadiness"]["state"], "ready")
                self.assertTrue(any(
                    element["file"] == "SKILL.md" for element in contribution["elements"]
                ))
