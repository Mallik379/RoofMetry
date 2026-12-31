"""Rules an outline must keep before it is measured and saved (API-6)."""

from itertools import pairwise

from app.engine.contract import Outline

MAX_SECTIONS = 300
MAX_CORNERS = 1000


def outline_problems(outline: Outline) -> list[str]:
    """Sentences a person can act on; empty when the outline may be saved."""
    if len(outline.sections) > MAX_SECTIONS:
        count = len(outline.sections)
        return [f"A drawing can have at most {MAX_SECTIONS} sections; this one has {count}."]
    if len(outline.corners) > MAX_CORNERS:
        count = len(outline.corners)
        return [f"A drawing can have at most {MAX_CORNERS} corners; this one has {count}."]

    problems: list[str] = []
    seen: set[str] = set()
    for section in outline.sections:
        if section.id in seen:
            problems.append(f"The section id {section.id!r} is used twice.")
        seen.add(section.id)

        unknown = [c for c in section.corners if c not in outline.corners]
        if unknown:
            problems.append(
                f"Section {section.id!r} uses corners that do not exist: "
                + ", ".join(repr(c) for c in unknown)
                + "."
            )
            continue

        if section.low_edge is not None:
            a, b = section.low_edge
            ring = section.corners + section.corners[:1]
            sides = {frozenset(pair) for pair in pairwise(ring)}
            if a == b or frozenset((a, b)) not in sides:
                problems.append(
                    f"The low edge {a}-{b} of section {section.id!r} is not one of its sides."
                )
    return problems
