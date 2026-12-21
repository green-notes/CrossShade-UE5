"""Unit tests for CrossShade-UE5 packaging, JSON Schemas, and AI/agent discoverability assets.

Zero third-party dependencies required (pure Python stdlib unittest, Python 3.10-3.13 compatible).
Covers:
  - pyproject.toml PEP 621 metadata, zero required dependencies, and [project.scripts] callables
  - schemas/preset.schema.json 1:1 parity with ue5/build_materials.py:MASTER_PARAMETER_SCHEMA
    across all 4 Master Material roles (surface, masked, outline, visor) + legacy 'toon' alias
  - schemas/outline_config.schema.json 1:1 parity with blender/build_inverted_hull_outline.py
  - Discoverability & troubleshooting docs (llms.txt, AGENTS.md, skills/crossshade-ue5/SKILL.md,
    docs/troubleshooting.md): existence, LF line endings, valid SKILL.md YAML frontmatter,
    and zero hardcoded local drive paths.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path
from typing import Any, Dict, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_module(name: str, rel_path: str) -> Any:
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"Failed to create spec for {path}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ue5_mod = _load_module("build_materials_schema_test", "ue5/build_materials.py")
blender_mod = _load_module("build_outline_schema_test", "blender/build_inverted_hull_outline.py")


def _parse_pyproject_toml(path: Path) -> Dict[str, Any]:
    """Parse pyproject.toml via stdlib tomllib (3.11+) or a minimal stdlib parser fallback (3.10)."""
    raw_bytes = path.read_bytes()
    try:
        import tomllib  # type: ignore[import-not-found]

        return tomllib.loads(raw_bytes.decode("utf-8"))
    except ImportError:
        pass

    # Minimal Python 3.10 stdlib fallback extracting sections, string scalars, and scripts map
    text = raw_bytes.decode("utf-8")
    data: Dict[str, Any] = {}
    current_table: Dict[str, Any] = data
    in_array_key: str | None = None
    array_buf: list[str] = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if in_array_key is not None:
            if line.startswith("]"):
                current_table[in_array_key] = array_buf
                in_array_key = None
                array_buf = []
            else:
                m_item = re.match(r'^"([^"]*)"', line)
                if m_item:
                    array_buf.append(m_item.group(1))
            continue

        m_sec = re.match(r"^\[([^\]]+)\]$", line)
        if m_sec:
            target = data
            for part in m_sec.group(1).split("."):
                target = target.setdefault(part.strip(), {})
            current_table = target
            continue

        m_kv = re.match(r"^([A-Za-z0-9_-]+)\s*=\s*(.+)$", line)
        if not m_kv:
            continue
        key, val = m_kv.group(1), m_kv.group(2).strip()
        if val == "[]":
            current_table[key] = []
        elif val == "[":
            in_array_key = key
            array_buf = []
        elif val.startswith("[") and val.endswith("]"):
            current_table[key] = re.findall(r'"([^"]*)"', val)
        elif val.startswith('"') and val.endswith('"'):
            current_table[key] = val[1:-1]
        elif val.startswith("{") and val.endswith("}"):
            inline: Dict[str, str] = {}
            for ik, iv in re.findall(r'([A-Za-z0-9_-]+)\s*=\s*"([^"]*)"', val):
                inline[ik] = iv
            current_table[key] = inline
    return data


def _resolve_ref(schema: Dict[str, Any], node: Dict[str, Any]) -> Dict[str, Any]:
    if "$ref" not in node:
        return node
    ref = node["$ref"]
    assert ref.startswith("#/$defs/"), f"Unexpected schema $ref: {ref}"
    def_name = ref.split("#/$defs/", 1)[1]
    return schema["$defs"][def_name]


def _parse_yaml_frontmatter(md_text: str) -> Tuple[Dict[str, str], str]:
    """Extract and validate simple YAML frontmatter delimited by leading '---' lines."""
    lines = md_text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("Missing opening '---' YAML frontmatter delimiter")
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise ValueError("Missing closing '---' YAML frontmatter delimiter")

    fm_lines = lines[1:end_idx]
    parsed: Dict[str, str] = {}
    current_key: str | None = None
    for line in fm_lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0].isspace() and current_key is not None:
            parsed[current_key] = (parsed[current_key] + " " + line.strip()).strip()
            continue
        m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if not m:
            raise ValueError(f"Invalid YAML frontmatter line: {line!r}")
        key = m.group(1)
        val = m.group(2).strip()
        if val in (">", "|", ">-", "|-"):
            val = ""
        elif len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        parsed[key] = val
        current_key = key

    body = "\n".join(lines[end_idx + 1 :])
    return parsed, body


class TestPyprojectAndCLIEntrypoints(unittest.TestCase):
    def test_pyproject_metadata_and_scripts_resolve(self) -> None:
        pyproject_path = REPO_ROOT / "pyproject.toml"
        self.assertTrue(pyproject_path.is_file(), "Missing pyproject.toml")
        self.assertNotIn(b"\r\n", pyproject_path.read_bytes(), "pyproject.toml must use LF line endings")

        cfg = _parse_pyproject_toml(pyproject_path)
        proj = cfg.get("project", {})
        self.assertEqual(proj.get("name"), "crossshade-ue5")
        self.assertEqual(proj.get("version"), "1.0.0")
        self.assertEqual(proj.get("dependencies", []), [])
        self.assertTrue(proj.get("requires-python", "").startswith(">=3.10"))

        opt_deps = proj.get("optional-dependencies", {})
        self.assertIn("pillow", opt_deps)

        scripts = proj.get("scripts", {})
        expected_scripts = {
            "crossshade-extract": "tools.extract_unity_mat_preset:main",
            "crossshade-pack-mro": "tools.pack_mro:main",
            "crossshade-audit-sm5": "tools.audit_cooked_sm5:main",
        }
        for cmd_name, expected_target in expected_scripts.items():
            self.assertEqual(scripts.get(cmd_name), expected_target)

        # Verify tools/__init__.py exists and every [project.scripts] entrypoint resolves to a callable
        self.assertTrue((REPO_ROOT / "tools" / "__init__.py").is_file())
        repo_str = str(REPO_ROOT)
        added_sys_path = False
        if repo_str not in sys.path:
            sys.path.insert(0, repo_str)
            added_sys_path = True
        try:
            for cmd_name, target in scripts.items():
                mod_name, attr_name = target.split(":", 1)
                mod = importlib.import_module(mod_name)
                fn = getattr(mod, attr_name, None)
                self.assertTrue(callable(fn), f"Script entrypoint {cmd_name} -> {target} is not callable")
        finally:
            if added_sys_path:
                sys.path.remove(repo_str)


class TestJSONSchemasSync(unittest.TestCase):
    def test_preset_schema_matches_build_materials_exactly(self) -> None:
        schema_path = REPO_ROOT / "schemas" / "preset.schema.json"
        self.assertTrue(schema_path.is_file(), "Missing schemas/preset.schema.json")
        raw = schema_path.read_bytes()
        self.assertNotIn(b"\r\n", raw, "preset.schema.json must use LF line endings")
        schema = json.loads(raw.decode("utf-8"))

        self.assertEqual(schema.get("$schema"), "https://json-schema.org/draft/2020-12/schema")
        self.assertEqual(set(schema.get("required", [])), {"material_dir", "materials"})

        # Verify masters covers all 4 roles + legacy 'toon' alias
        masters_props = set(schema["properties"]["masters"]["properties"].keys())
        self.assertEqual(masters_props, {"surface", "masked", "outline", "visor", "toon"})

        # Verify material_backend enum matches VALID_MATERIAL_BACKENDS exactly
        self.assertIn("material_backend", schema["properties"])
        self.assertEqual(
            tuple(schema["properties"]["material_backend"]["enum"]),
            ue5_mod.VALID_MATERIAL_BACKENDS,
        )
        self.assertEqual(schema["properties"]["material_backend"]["default"], "auto")

        # Verify textures_to_import includes flip_green_channel and core import properties
        tex_imp_props = set(schema["$defs"]["textureImportSpec"]["properties"].keys())
        for req_key in ("source", "asset_name", "compression", "srgb", "lod_group", "flip_green_channel", "clamp"):
            self.assertIn(req_key, tex_imp_props)

        # Verify exact 1:1 parameter sync for every role against MASTER_PARAMETER_SCHEMA
        role_to_def = {
            "surface": "surfaceMaterialSpec",
            "masked": "maskedMaterialSpec",
            "outline": "outlineMaterialSpec",
            "visor": "visorMaterialSpec",
        }
        self.assertEqual(set(role_to_def.keys()), set(ue5_mod.MASTER_PARAMETER_SCHEMA.keys()))

        for role, def_name in role_to_def.items():
            spec_def = schema["$defs"][def_name]
            expected_role = ue5_mod.MASTER_PARAMETER_SCHEMA[role]
            for param_group in ("textures", "scalars", "vectors"):
                group_node = _resolve_ref(schema, spec_def["properties"][param_group])
                schema_keys = set(group_node["properties"].keys())
                self.assertEqual(
                    schema_keys,
                    expected_role[param_group],
                    f"Schema drift in preset.schema.json for {role}.{param_group}",
                )

        # Verify legacy 'toon' alias is accepted on surfaceMaterialSpec
        self.assertIn("toon", schema["$defs"]["surfaceMaterialSpec"]["properties"]["master"]["enum"])

        # Cross-check all example presets against top-level & per-material schema properties
        allowed_top = set(schema["properties"].keys())
        for preset_file in sorted((REPO_ROOT / "ue5" / "examples").glob("preset_*.json")):
            preset = json.loads(preset_file.read_text(encoding="utf-8"))
            self.assertTrue(
                set(preset.keys()).issubset(allowed_top),
                f"Unexpected top-level key in {preset_file.name}: {set(preset.keys()) - allowed_top}",
            )
            for mi_name, mi_spec in preset["materials"].items():
                role = ue5_mod.normalize_master_role(mi_spec["master"])
                spec_def = schema["$defs"][role_to_def[role]]
                for param_group in ("textures", "scalars", "vectors"):
                    group_node = _resolve_ref(schema, spec_def["properties"][param_group])
                    allowed_params = set(group_node["properties"].keys())
                    actual_params = set(mi_spec.get(param_group, {}).keys())
                    self.assertTrue(
                        actual_params.issubset(allowed_params),
                        f"{preset_file.name}:{mi_name}.{param_group} has unknown keys {actual_params - allowed_params}",
                    )

    def test_outline_config_schema_matches_blender_builder_defaults(self) -> None:
        schema_path = REPO_ROOT / "schemas" / "outline_config.schema.json"
        self.assertTrue(schema_path.is_file(), "Missing schemas/outline_config.schema.json")
        raw = schema_path.read_bytes()
        self.assertNotIn(b"\r\n", raw, "outline_config.schema.json must use LF line endings")
        schema = json.loads(raw.decode("utf-8"))

        self.assertEqual(schema.get("$schema"), "https://json-schema.org/draft/2020-12/schema")
        props = schema["properties"]
        expected_keys = set(blender_mod.DEFAULT_OUTLINE_CONFIG.keys())
        self.assertTrue(
            expected_keys.issubset(set(props.keys())),
            f"outline_config.schema.json missing keys: {expected_keys - set(props.keys())}",
        )
        self.assertEqual(props["width_unit"]["enum"], ["cm", "m"])

        island_props = set(props["exclude_small_islands"]["properties"].keys())
        expected_island_keys = set(blender_mod.DEFAULT_OUTLINE_CONFIG["exclude_small_islands"].keys())
        self.assertEqual(island_props, expected_island_keys)

        # Cross-check ue5/examples/outline_config.json against schema properties
        ex_path = REPO_ROOT / "ue5" / "examples" / "outline_config.json"
        ex_cfg = json.loads(ex_path.read_text(encoding="utf-8"))
        self.assertTrue(set(ex_cfg.keys()).issubset(set(props.keys())))
        self.assertIn(ex_cfg["width_unit"], props["width_unit"]["enum"])


class TestDiscoverabilityDocsAndSkill(unittest.TestCase):
    def test_agent_and_troubleshooting_files_exist_lf_and_valid_frontmatter(self) -> None:
        required_docs = [
            REPO_ROOT / "llms.txt",
            REPO_ROOT / "AGENTS.md",
            REPO_ROOT / "SECURITY.md",
            REPO_ROOT / "README.ja.md",
            REPO_ROOT / "skills" / "crossshade-ue5" / "SKILL.md",
            REPO_ROOT / "docs" / "troubleshooting.md",
            REPO_ROOT / "docs" / "vrchat-booth-guide.ja.md",
        ]
        for doc_path in required_docs:
            self.assertTrue(doc_path.is_file(), f"Missing discoverability file: {doc_path}")
            raw = doc_path.read_bytes()
            self.assertGreater(len(raw.strip()), 0, f"Empty file: {doc_path}")
            self.assertNotIn(b"\r\n", raw, f"CRLF line endings found in {doc_path}")

        # Validate SKILL.md YAML frontmatter and portability (no hardcoded Windows drive letters)
        skill_path = REPO_ROOT / "skills" / "crossshade-ue5" / "SKILL.md"
        skill_text = skill_path.read_text(encoding="utf-8")
        fm, body = _parse_yaml_frontmatter(skill_text)
        self.assertEqual(fm.get("name"), "crossshade-ue5")
        self.assertTrue(fm.get("description", "").strip(), "SKILL.md frontmatter must have a non-empty description")
        self.assertTrue(body.strip(), "SKILL.md must have non-empty body instructions")

        drive_pattern = re.compile(r"[A-Za-z]:\\")
        for doc_path in required_docs:
            text = doc_path.read_text(encoding="utf-8")
            self.assertIsNone(
                drive_pattern.search(text),
                f"Hardcoded Windows drive path found in portable repo file {doc_path}",
            )


if __name__ == "__main__":
    unittest.main()
