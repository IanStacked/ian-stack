"""Runs the project-down wake on a made-up computer, with a health check of its own for each site."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from computer import Computer

CHECKS = {
    "food-review": "health.sh",
    "personal-site": "health.sh",
    "samhorse": "health.sh",
    "usage-audit": "health.py",
}


class ProjectDownTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.computer = Computer(Path(folder.name) / "computer")
        self.computer.bring()

    def problems(self, *says):
        """{(id, project): problem}, when the sites' health checks say this, in the order of CHECKS."""
        for (name, check), liveness in zip(CHECKS.items(), says):
            health = {"liveness": liveness, "services": [{"name": "web", "status": liveness, "detail": f"{name}'s detail"}]}
            printed = "nonsense" if liveness == "broken" else json.dumps(health)
            script = self.computer.put(
                f"dev/github.com/IanStacked/{name}/scripts/{check}", f"#!/bin/sh\ncat <<'END'\n{printed}\nEND\n"
            )
            script.chmod(0o755)
        wake = self.computer.repo / "add-ons/project-down/project-down"
        done = subprocess.run([wake], env=self.computer.env, capture_output=True, text=True, check=True)
        listed = json.loads(done.stdout)
        for problem in listed:
            self.assertTrue(Path(problem["project"]).is_dir())  # Intake refuses one that isn't there
        found = {(problem["id"], Path(problem["project"]).name): problem for problem in listed}
        self.assertEqual(len(found), len(listed))
        return found

    def test_nothing_to_say_when_all_is_well(self):
        self.assertEqual(self.problems("green", "green", "green", "green"), {})

    def test_a_site_that_cannot_be_reached_is_down_when_another_answered(self):
        found = self.problems("unknown", "green", "unknown", "green")
        self.assertEqual(found.keys(), {("down", "food-review"), ("down", "samhorse")})
        self.assertEqual(found["down", "samhorse"]["title"], "samhorse is down")
        self.assertIn("samhorse's detail", found["down", "samhorse"]["text"])

    def test_a_site_that_answers_badly_is_an_answer_too(self):
        found = self.problems("down", "unknown", "unknown", "unknown")
        self.assertEqual(found.keys(), {("down", name) for name in CHECKS})

    def test_no_site_at_all_is_one_problem_with_this_computer(self):
        found = self.problems("unknown", "unknown", "unknown", "unknown")
        self.assertEqual(found.keys(), {("offline", "ian-stack")})
        self.assertIn("no internet", found["offline", "ian-stack"]["title"])

    def test_a_broken_check_does_not_show_that_the_internet_works(self):
        found = self.problems("broken", "unknown", "unknown", "unknown")
        self.assertEqual(found.keys(), {("down", "food-review"), ("offline", "ian-stack")})
        self.assertIn("didn't work", found["down", "food-review"]["text"])


if __name__ == "__main__":
    unittest.main()
