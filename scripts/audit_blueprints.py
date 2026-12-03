"""
scripts/audit_blueprints.py
---------------------------
CLI tool for auditing and repairing blueprints.
Imports audit and repair logic from generator.validation.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from generator.validation import GENERIC_NAMES, audit_blueprint, repair_blueprint
from generator.make_blueprints import ALL_DOMAINS, DOMAIN_ALIASES


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fix", action="store_true")
    parser.add_argument("--delete-bad", action="store_true")
    args = parser.parse_args()

    blueprints_dir = Path("blueprints")
    if not blueprints_dir.exists():
        print("blueprints/ directory not found.")
        sys.exit(1)

    has_fail = False
    print(f"{'File':<25} {'Status':<10} {'Issues'}")
    print("-" * 80)
    for path in sorted(blueprints_dir.glob("*.json")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"{path.name:<25} {'FAIL':<10} [JSON Load Error] {e}")
            has_fail = True
            continue

        domain = path.stem

        if args.fix:
            data = repair_blueprint(data, DOMAIN_ALIASES.get(domain, []))
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

        issues = audit_blueprint(data, domain)
        needs_regen = any("NEEDS_REGEN" in i for i in issues)

        if issues:
            status = "FAIL"
            has_fail = True
            print(f"{path.name:<25} {status:<10} {issues[0]}")
            for iss in issues[1:]:
                print(f"{'':<25} {'':<10} {iss}")

            if needs_regen and args.delete_bad:
                print(f"  -> Deleting {path.name} due to NEEDS_REGEN")
                path.unlink()
        else:
            print(f"{path.name:<25} {'OK':<10} None")

    if has_fail:
        sys.exit(1)


if __name__ == "__main__":
    main()
