"""Read runbooks through the allowlist and split them into sections."""

import re
from dataclasses import dataclass

from mcp_server.access import Allowlist


@dataclass(frozen=True)
class Chunk:
    runbook_id: str
    section: str
    text: str


def split_runbook(runbook_id: str, text: str) -> list[Chunk]:
    """One chunk per "## " section, each starting with the runbook's title."""
    title, *sections = re.split(r"^## ", text, flags=re.MULTILINE)
    heading = title.split("\n")[0].removeprefix("# ")
    chunks = []
    for section in sections:
        name, _, body = section.partition("\n")
        chunks.append(
            Chunk(runbook_id, name.strip(), f"{heading}\n{name}\n{body.strip()}")
        )
    return chunks


def load_chunks(allowlist: Allowlist) -> list[Chunk]:
    chunks = []
    for path in sorted(allowlist.runbooks.glob("RB-*.md")):
        # read_text refuses anything, such as a link, that leads elsewhere
        chunks += split_runbook(path.name[:6], allowlist.read_text(path))
    return chunks
