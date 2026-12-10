"""Write the files a Zatopek release is made of, next to a built wheel. Used by CI.

    python .github/release_files.py <folder holding the wheel> [--local]

It writes two files into that folder:

  requirements.txt  everything a release installs, each pinned to one exact version and listed
                    with the fingerprint (sha256) its download must match: the dependencies from
                    requirements.lock, plus the Zatopek wheel itself
  version.txt       the version number, which installed copies read to learn about a new release

With --local, requirements.txt points at the wheel in that folder and not at its place on
GitHub, so the install scripts can be tested before the release exists.
"""
import hashlib
import sys
from pathlib import Path

RELEASES = "https://github.com/jakewagner/zatopek/releases/download"


def main(argv: list[str]) -> int:
    local = "--local" in argv
    folders = [arg for arg in argv if not arg.startswith("--")]
    if len(folders) != 1:
        print(__doc__)
        return 2
    folder = Path(folders[0]).resolve()
    wheels = sorted(folder.glob("zatopek-*.whl"))
    if len(wheels) != 1:
        print(f"expected exactly one zatopek wheel in {folder}, found {len(wheels)}")
        return 1
    wheel = wheels[0]
    version = wheel.name.split("-")[1]
    fingerprint = hashlib.sha256(wheel.read_bytes()).hexdigest()
    where = wheel.as_uri() if local else f"{RELEASES}/v{version}/{wheel.name}"

    lock = (Path(__file__).resolve().parent.parent / "requirements.lock").read_text(encoding="utf-8")
    pinned = "\n".join(line for line in lock.splitlines() if not line.startswith("#")).strip()
    text = (f"# Zatopek {version}: everything this release installs, pinned and fingerprinted.\n"
            f"# Install it with: pip install --require-hashes --only-binary :all: -r requirements.txt\n"
            f"zatopek @ {where} \\\n    --hash=sha256:{fingerprint}\n{pinned}\n")
    (folder / "requirements.txt").write_text(text, encoding="utf-8", newline="\n")
    (folder / "version.txt").write_text(version + "\n", encoding="utf-8", newline="\n")
    print(f"zatopek {version}: wrote requirements.txt and version.txt in {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
