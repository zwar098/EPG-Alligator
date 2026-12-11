"""Print a version's release notes from CHANGELOG.md: its section, then the image to pull and
a link to every change since the version before. Exit 1 when the changelog has no section for
it. Used by CI for each version tag: python scripts/release_notes.py 0.3.0"""

from __future__ import annotations

import re
import sys
from pathlib import Path

IMAGE = "ghcr.io/zwar098/epg-alligator"
REPO = "https://github.com/zwar098/EPG-Alligator"


def unwrap(text: str) -> str:
    """Join lines wrapped for reading in the file back into one, as GitHub may show each line
    break: a line continues the one before unless either is blank, a heading or a code fence, or
    it starts a list item."""
    out: list[str] = []
    fenced = False
    for line in text.split("\n"):
        bare = line.strip()
        if bare.startswith("```"):
            fenced = not fenced
            out.append(line)
            continue
        prev = out[-1].strip() if out else ""
        if (not fenced and bare and prev and not prev.startswith(("#", "```"))
                and not bare.startswith(("#", "- ", "* ", "|")) and not re.match(r"\d+\. ", bare)):
            out[-1] = out[-1].rstrip() + " " + bare
        else:
            out.append(line)
    return "\n".join(out)


def notes(changelog: str, version: str) -> str | None:
    heads = list(re.finditer(r"^## \[([^\]]+)\][^\n]*$", changelog, re.M))
    for i, head in enumerate(heads):
        if head.group(1) != version:
            continue
        end = heads[i + 1].start() if i + 1 < len(heads) else len(changelog)
        body = changelog[head.end():end]
        body = re.sub(r"^\[[^\]]+\]: .*$", "", body, flags=re.M).strip()  # the link list at the end
        if not body:
            return None
        older = [h.group(1) for h in heads[i + 1:] if h.group(1) != "Unreleased"]
        out = [unwrap(body), "", f"Image for linux/amd64 and linux/arm64: `{IMAGE}:{version}`"]
        if older:
            out += ["", f"**Every change:** {REPO}/compare/v{older[0]}...v{version}"]
        return "\n".join(out) + "\n"
    return None


if __name__ == "__main__":
    text = notes(Path(__file__).resolve().parent.parent.joinpath("CHANGELOG.md").read_text(encoding="utf-8"), sys.argv[1])
    if text is None:
        sys.exit(f"CHANGELOG.md has no section for {sys.argv[1]}")
    sys.stdout.buffer.write(text.encode("utf-8"))
