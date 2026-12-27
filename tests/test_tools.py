"""The tools stay independent: each works without the others, so none imports another's code."""

import ast
import re
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def programs(tool):
    """Every Python file of a tool, also the ones without .py in their name."""
    for file in tool.rglob("*"):
        hidden = any(part.startswith(".") for part in file.relative_to(tool).parts)  # such as .venv
        if file.is_file() and not hidden and "__pycache__" not in file.parts:
            if file.suffix == ".py" or b"python" in file.read_bytes().partition(b"\n")[0]:
                yield file


def provides(tool):
    """The names its code can be imported by."""
    return {file.stem for file in tool.glob("*.py")} | {file.parent.name for file in tool.glob("*/__init__.py")}


def imports(file):
    for node in ast.walk(ast.parse(file.read_text())):
        if isinstance(node, ast.Import):
            yield from (name.name.partition(".")[0] for name in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module.partition(".")[0]


class ToolsTest(unittest.TestCase):
    def test_no_tool_imports_another(self):
        names = {tool: provides(tool) for tool in TOOLS.iterdir() if tool.is_dir()}
        self.assertTrue(names and all(names.values()), names)
        for tool, own in names.items():
            others = set().union(*names.values()) - own
            for file in programs(tool):
                with self.subTest(str(file.relative_to(TOOLS))):
                    self.assertEqual(others & set(imports(file)), set(), "Each tool has to work without the others.")

    def test_the_factory_and_landing_mean_the_same_label(self):
        """It is all they share. If it differs, what the Factory ships never lands."""
        landing = re.search(r'^LABEL = "(.+?)"', (TOOLS / "landing/landing.py").read_text(), re.M)[1]
        factory = re.search(r'^LINE = "(.+?)"', (TOOLS / "factory/factory/github.py").read_text(), re.M)[1]
        self.assertEqual(landing, factory)


if __name__ == "__main__":
    unittest.main()
