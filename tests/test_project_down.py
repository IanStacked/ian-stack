"""Runs the project-down wake with a fake home folder and a health check for each site."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WAKE = Path(__file__).resolve().parent.parent / "configs/ian/add-ons/project-down/project-down"
CHECKS = {
    "personal-site": "health.sh",
    "samhorse": "health.sh",
}


class ProjectDownTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        (self.home / "dev/github.com/IanStacked/ian-stack").mkdir(parents=True)

    def problems(self, *says):
        """{(id, project): problem}, when the sites' health checks say this, in the order of CHECKS."""
        for (name, check), liveness in zip(CHECKS.items(), says):
            health = {"liveness": liveness, "services": [{"name": "web", "status": liveness, "detail": f"{name}'s detail"}]}
            printed = "nonsense" if liveness == "broken" else json.dumps(health)
            script = self.home / f"dev/github.com/IanStacked/{name}/scripts/{check}"
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text(f"#!/bin/sh\ncat <<'END'\n{printed}\nEND\n")
            script.chmod(0o755)
        done = subprocess.run([sys.executable, WAKE], env={**os.environ, "HOME": str(self.home)}, capture_output=True, text=True, check=True)
        listed = json.loads(done.stdout)
        for problem in listed:
            self.assertTrue(Path(problem["project"]).is_dir())  # Intake refuses one that isn't there
        found = {(problem["id"], Path(problem["project"]).name): problem for problem in listed}
        self.assertEqual(len(found), len(listed))
        return found

    def test_nothing_to_say_when_all_is_well(self):
        self.assertEqual(self.problems("green", "green"), {})

    def test_a_site_that_cannot_be_reached_is_down_when_another_answered(self):
        found = self.problems("green", "unknown")
        self.assertEqual(found.keys(), {("down", "samhorse")})
        self.assertEqual(found["down", "samhorse"]["title"], "samhorse is down")
        self.assertIn("samhorse's detail", found["down", "samhorse"]["text"])

    def test_a_site_that_answers_badly_is_an_answer_too(self):
        found = self.problems("down", "unknown")
        self.assertEqual(found.keys(), {("down", name) for name in CHECKS})

    def test_no_site_at_all_is_one_problem_with_this_computer(self):
        found = self.problems("unknown", "unknown")
        self.assertEqual(found.keys(), {("offline", "ian-stack")})
        self.assertIn("no internet", found["offline", "ian-stack"]["title"])

    def test_a_broken_check_does_not_show_that_the_internet_works(self):
        found = self.problems("broken", "unknown")
        self.assertEqual(found.keys(), {("down", "personal-site"), ("offline", "ian-stack")})
        self.assertIn("didn't work", found["down", "personal-site"]["text"])


if __name__ == "__main__":
    unittest.main()
