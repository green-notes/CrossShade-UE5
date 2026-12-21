#!/usr/bin/env python3
"""Audit cooked UE 5.4 Windows materials for inline PCD3D_SM5-only shader compliance (stdlib only).

Verifies that a cooked Unreal Engine 5.4 Windows output satisfies CrossShade-UE5's shipping
inline-SM5 deployment invariants:
  1. Every cooked Master Material `.uexp` (`M_*.uexp` by default) embeds `PCD3D_SM5` bytecode
     and contains ZERO `PCD3D_SM6` references.
  2. Every cooked Material Instance `.uexp` (`MI_*.uexp` by default) contains NEITHER
     `PCD3D_SM5` NOR `PCD3D_SM6` (zero static-switch shader permutations).
  3. Zero `ShaderArchive-*.ushaderbytecode` files exist under `--cooked-root` (when supplied),
     confirming `bShareMaterialShaderCode=False`.

Usage:
    python tools/audit_cooked_sm5.py \
        --materials-dir Saved/Cooked/Windows/MyProject/Content/MyChar/Materials \
        --cooked-root Saved/Cooked/Windows/MyProject

    # Or audit an entire cooked root recursively with JSON output:
    python tools/audit_cooked_sm5.py \
        --cooked-root Saved/Cooked/Windows/MyProject \
        --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

MARKER_SM5 = b"PCD3D_SM5"
MARKER_SM6 = b"PCD3D_SM6"


def _classify_asset(stem: str, master_prefix: str, mi_prefix: str) -> Optional[str]:
    """Classify a `.uexp` filename stem as 'master', 'instance', or None.

    Checks the longer prefix first so overlapping prefixes (e.g. 'Mat' vs 'MatInst') resolve
    to the more specific role unambiguously.
    """
    candidates = [("master", master_prefix), ("instance", mi_prefix)]
    candidates.sort(key=lambda item: len(item[1]), reverse=True)
    for role, prefix in candidates:
        if prefix and stem.startswith(prefix):
            return role
    return None


def _rel_display(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.as_posix()


def audit_cooked_directory(
    *,
    materials_dir: Path,
    cooked_root: Optional[Path] = None,
    master_prefix: str = "M_",
    mi_prefix: str = "MI_",
) -> Dict[str, Any]:
    """Inspect cooked `.uexp` materials and optional `--cooked-root` for SM5-only inline compliance."""
    mat_dir = Path(materials_dir)
    root_dir = Path(cooked_root) if cooked_root is not None else None

    failures: List[str] = []
    masters: List[Dict[str, Any]] = []
    instances: List[Dict[str, Any]] = []
    ignored_uexp: List[str] = []
    shader_archives: List[str] = []

    if not mat_dir.is_dir():
        failures.append(f"Materials directory does not exist or is not a directory: {mat_dir}")
    if root_dir is not None and not root_dir.is_dir():
        failures.append(f"Cooked root directory does not exist or is not a directory: {root_dir}")

    if mat_dir.is_dir():
        uexp_files = sorted(
            (p for p in mat_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".uexp"),
            key=lambda p: p.as_posix().lower(),
        )
        for uexp in uexp_files:
            role = _classify_asset(uexp.stem, master_prefix, mi_prefix)
            rel_name = _rel_display(uexp, mat_dir)
            if role is None:
                ignored_uexp.append(rel_name)
                continue

            data = uexp.read_bytes()
            size_bytes = len(data)
            sm5_count = data.count(MARKER_SM5)
            sm6_count = data.count(MARKER_SM6)
            item_failures: List[str] = []

            if role == "master":
                if sm5_count == 0:
                    item_failures.append(
                        f"Master '{rel_name}' is missing inline PCD3D_SM5 bytecode "
                        f"(check bShareMaterialShaderCode=False and D3D12TargetedShaderFormats)"
                    )
                if sm6_count > 0:
                    item_failures.append(
                        f"Master '{rel_name}' contains PCD3D_SM6 bytecode ({sm6_count} match(es)); "
                        f"remove PCD3D_SM6 from WindowsTargetSettings"
                    )
                masters.append(
                    {
                        "name": uexp.name,
                        "relative_path": rel_name,
                        "role": "master",
                        "size_bytes": size_bytes,
                        "size_kb": round(size_bytes / 1024.0, 2),
                        "sm5_count": sm5_count,
                        "sm6_count": sm6_count,
                        "passed": len(item_failures) == 0,
                        "failures": item_failures,
                    }
                )
            else:
                if sm5_count > 0 or sm6_count > 0:
                    item_failures.append(
                        f"Material Instance '{rel_name}' embeds shader bytecode "
                        f"(SM5={sm5_count}, SM6={sm6_count}); eliminate StaticSwitchParameters"
                    )
                instances.append(
                    {
                        "name": uexp.name,
                        "relative_path": rel_name,
                        "role": "instance",
                        "size_bytes": size_bytes,
                        "size_kb": round(size_bytes / 1024.0, 2),
                        "sm5_count": sm5_count,
                        "sm6_count": sm6_count,
                        "passed": len(item_failures) == 0,
                        "failures": item_failures,
                    }
                )
            failures.extend(item_failures)

        if not masters and not instances:
            failures.append(
                f"No cooked material .uexp files matching master prefix {master_prefix!r} "
                f"or MI prefix {mi_prefix!r} found under {mat_dir}"
            )

    if root_dir is not None and root_dir.is_dir():
        for fpath in sorted(root_dir.rglob("*"), key=lambda p: p.as_posix().lower()):
            if not fpath.is_file():
                continue
            lname = fpath.name.lower()
            if lname.startswith("shaderarchive-") and lname.endswith(".ushaderbytecode"):
                rel_arch = _rel_display(fpath, root_dir)
                shader_archives.append(rel_arch)
                failures.append(
                    f"Shared ShaderArchive detected under cooked root: {rel_arch} "
                    f"(set bShareMaterialShaderCode=False)"
                )

    passed = len(failures) == 0
    return {
        "status": "PASS" if passed else "FAIL",
        "passed": passed,
        "materials_dir": str(mat_dir),
        "cooked_root": str(root_dir) if root_dir is not None else None,
        "master_prefix": master_prefix,
        "mi_prefix": mi_prefix,
        "masters": masters,
        "instances": instances,
        "ignored_uexp_count": len(ignored_uexp),
        "shader_archives": shader_archives,
        "summary": {
            "master_count": len(masters),
            "instance_count": len(instances),
            "master_total_bytes": sum(m["size_bytes"] for m in masters),
            "instance_total_bytes": sum(m["size_bytes"] for m in instances),
            "shader_archive_count": len(shader_archives),
            "failure_count": len(failures),
        },
        "failures": failures,
    }


def format_report_table(report: Dict[str, Any]) -> str:
    """Format an audit report dict as a crisp plain-ASCII terminal summary table."""
    lines: List[str] = []
    lines.append(f"CrossShade-UE5 Cooked SM5 Audit: {report['status']}")
    lines.append(f"Materials Dir : {report['materials_dir']}")
    if report["cooked_root"] is not None:
        lines.append(f"Cooked Root   : {report['cooked_root']}")

    rows = report["masters"] + report["instances"]
    if rows:
        name_w = max(len("Asset"), *(len(r["relative_path"]) for r in rows))
        header = (
            f"{'Asset':<{name_w}}  {'Role':<8}  {'Size (KB)':>9}  "
            f"{'SM5':>3}  {'SM6':>3}  {'Status':<6}"
        )
        sep = "-" * len(header)
        lines.append("")
        lines.append(header)
        lines.append(sep)
        for r in rows:
            status_str = "PASS" if r["passed"] else "FAIL"
            lines.append(
                f"{r['relative_path']:<{name_w}}  {r['role']:<8}  {r['size_kb']:>9.2f}  "
                f"{r['sm5_count']:>3d}  {r['sm6_count']:>3d}  {status_str:<6}"
            )
        lines.append(sep)

    summary = report["summary"]
    master_kb = summary["master_total_bytes"] / 1024.0
    mi_kb = summary["instance_total_bytes"] / 1024.0
    lines.append(
        f"Summary: {summary['master_count']} Master(s) ({master_kb:.2f} KB), "
        f"{summary['instance_count']} Material Instance(s) ({mi_kb:.2f} KB)"
    )
    if report["cooked_root"] is not None:
        arch_status = "PASS" if summary["shader_archive_count"] == 0 else "FAIL"
        lines.append(
            f"ShaderArchives under cooked root: {summary['shader_archive_count']} ({arch_status})"
        )

    if report["failures"]:
        lines.append("")
        lines.append("Failures:")
        for msg in report["failures"]:
            lines.append(f"  - {msg}")

    return "\n".join(lines)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Audit a cooked UE 5.4 Windows directory to verify inline PCD3D_SM5-only Master "
            "Materials, zero-shader Material Instances, and zero ShaderArchive files."
        )
    )
    parser.add_argument(
        "--materials-dir",
        type=Path,
        default=None,
        help="Cooked materials directory to scan recursively for .uexp assets (defaults to --cooked-root).",
    )
    parser.add_argument(
        "--cooked-root",
        type=Path,
        default=None,
        help="Optional cooked project root to scan recursively for ShaderArchive-*.ushaderbytecode files.",
    )
    parser.add_argument(
        "--master-prefix",
        default="M_",
        help="Filename prefix identifying Master Material .uexp files (default: M_).",
    )
    parser.add_argument(
        "--mi-prefix",
        default="MI_",
        help="Filename prefix identifying Material Instance .uexp files (default: MI_).",
    )
    parser.add_argument(
        "--json",
        dest="emit_json",
        action="store_true",
        help="Emit machine-readable JSON audit report to stdout.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    materials_dir = args.materials_dir if args.materials_dir is not None else args.cooked_root
    if materials_dir is None:
        print(
            "Error: specify --materials-dir and/or --cooked-root.",
            file=sys.stderr,
        )
        return 1

    report = audit_cooked_directory(
        materials_dir=materials_dir,
        cooked_root=args.cooked_root,
        master_prefix=args.master_prefix,
        mi_prefix=args.mi_prefix,
    )
    if args.emit_json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report_table(report))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
