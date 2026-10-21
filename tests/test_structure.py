"""Checks on how the code is put together, which catch mistakes no single feature test would."""
import ast
import importlib
import pathlib
import unittest

from helpers import storage  # (sets up the temp data folder before sonora is imported)

ROOT = pathlib.Path(__file__).resolve().parent.parent
assert storage.DATA_DIR  # (imported for its setup)
MODULES = sorted(p.stem for p in (ROOT / "sonora").glob("*.py") if p.stem != "__init__")


class Structure(unittest.TestCase):
    def test_every_module_imports(self):
        for m in MODULES:
            importlib.import_module(f"sonora.{m}")

    def test_no_function_hides_a_module_it_uses(self):
        """e.g. a local variable called `names` inside a function that also calls names._main_artist(): Python then
        treats `names` as the variable everywhere in that function, and the call fails."""
        attrs = {m: set(dir(importlib.import_module(f"sonora.{m}"))) for m in MODULES}
        problems = []
        for m in MODULES:
            tree = ast.parse((ROOT / "sonora" / f"{m}.py").read_text(encoding="utf-8"))
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                bound = {a.arg for a in fn.args.args + fn.args.kwonlyargs + fn.args.posonlyargs}
                bound |= {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
                for mod in bound & set(MODULES):
                    if any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == mod
                           and n.attr in attrs[mod] for n in ast.walk(fn)):
                        problems.append(f"{m}.py: {fn.name} has a local '{mod}' but also uses the {mod} module")
        self.assertEqual(problems, [])

    def test_modules_use_only_names_that_exist(self):
        """Every module.name reference between Sonora's modules points at something that module defines."""
        attrs = {m: set(dir(importlib.import_module(f"sonora.{m}"))) for m in MODULES}
        missing = []
        for m in MODULES:
            tree = ast.parse((ROOT / "sonora" / f"{m}.py").read_text(encoding="utf-8"))
            for n in ast.walk(tree):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in attrs \
                        and n.value.id != m and n.attr not in attrs[n.value.id]:
                    missing.append(f"{m}.py line {n.lineno}: {n.value.id}.{n.attr}")
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
