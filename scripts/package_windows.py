"""Package a trusted AppForge-generated project for Windows x64."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from generator.offline_package import build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--replace", action="store_true", help="Replace an existing ZIP only after a successful build")
    parser.add_argument("--signtool", type=Path)
    parser.add_argument("--signer-thumbprint")
    parser.add_argument("--timestamp-url")
    args = parser.parse_args()
    signing = (args.signtool, args.signer_thumbprint, args.timestamp_url)
    try:
        print(build(args.project, args.output, replace=args.replace, signing=signing if any(signing) else None))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Packaging failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
