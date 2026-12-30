"""The test roofs of the API-5 table, drawn at 0.05 m per pixel with pitch 6/12.

Coordinates are given in metres here and turned into pixels. Each roof can be turned,
mirrored, and have its corners listed in the opposite order.
"""

import math

M_PER_PX = 0.05

# Corners in metres (x to the right, y down) and sections as lists of corner ids.
GABLE = {
    "corners": {
        "c1": (0, 0),
        "c2": (10, 0),
        "c3": (10, 4),
        "c4": (0, 4),
        "c5": (10, 8),
        "c6": (0, 8),
    },
    "sections": {"A": ["c1", "c2", "c3", "c4"], "B": ["c4", "c3", "c5", "c6"]},
    "low_edges": {"A": ["c1", "c2"], "B": ["c5", "c6"]},
    "plan": 80.0,
    "area": 89.44,
}

HIP = {
    "corners": {"a": (0, 0), "b": (12, 0), "c": (12, 8), "d": (0, 8), "r1": (4, 4), "r2": (8, 4)},
    "sections": {
        "N": ["a", "b", "r2", "r1"],
        "S": ["d", "r1", "r2", "c"],
        "W": ["a", "r1", "d"],
        "E": ["b", "c", "r2"],
    },
    "low_edges": {"N": ["a", "b"], "S": ["c", "d"], "W": ["a", "d"], "E": ["b", "c"]},
    "plan": 96.0,
    "area": 107.33,
}

# Main gable 12 × 8 m (ridge along y = 4), and a 4 m wide wing standing out 4 m from
# the middle of the south eave. The wing's ridge runs 2 m into the main roof.
WING = {
    "corners": {
        "n1": (0, 0),
        "n2": (12, 0),
        "r_e": (12, 4),
        "r_w": (0, 4),
        "s_e": (12, 8),
        "v_e": (8, 8),
        "w_top": (6, 6),
        "v_w": (4, 8),
        "s_w": (0, 8),
        "w_sw": (4, 12),
        "w_s": (6, 12),
        "w_se": (8, 12),
    },
    "sections": {
        "N": ["n1", "n2", "r_e", "r_w"],
        "S": ["r_w", "r_e", "s_e", "v_e", "w_top", "v_w", "s_w"],
        "WW": ["v_w", "w_top", "w_s", "w_sw"],
        "WE": ["w_top", "v_e", "w_se", "w_s"],
    },
    "low_edges": {
        "N": ["n1", "n2"],
        "S": ["s_e", "v_e"],
        "WW": ["v_w", "w_sw"],
        "WE": ["v_e", "w_se"],
    },
    "plan": 112.0,
    "area": 125.22,
}

# An L-shaped house, 8 m deep in both legs, with a hip at every end.
L_HIP = {
    "corners": {
        "nw": (0, 0),
        "ne": (16, 0),
        "e": (16, 8),
        "in": (8, 8),
        "s": (8, 16),
        "sw": (0, 16),
        "r0": (4, 4),
        "r_e": (12, 4),
        "r_s": (4, 12),
    },
    "sections": {
        "N": ["nw", "ne", "r_e", "r0"],
        "E": ["ne", "e", "r_e"],
        "SI": ["e", "in", "r0", "r_e"],
        "EI": ["in", "s", "r_s", "r0"],
        "S": ["s", "sw", "r_s"],
        "W": ["sw", "nw", "r0", "r_s"],
    },
    "low_edges": {
        "N": ["nw", "ne"],
        "E": ["ne", "e"],
        "SI": ["e", "in"],
        "EI": ["in", "s"],
        "S": ["s", "sw"],
        "W": ["sw", "nw"],
    },
    "plan": 192.0,
    "area": 214.66,
}

ROOFS = {"gable": GABLE, "hip": HIP, "wing": WING}


def outline(
    roof: dict,
    turn_deg: float = 0.0,
    mirror: bool = False,
    reverse: bool = False,
    pitch12: float | None = 6,
    waste_pct: float = 10,
) -> dict:
    """The roof as an Outline dict, with two known lengths of 10 m at right angles."""
    angle = math.radians(turn_deg)
    cos, sin = math.cos(angle), math.sin(angle)

    def to_px(x_m: float, y_m: float) -> dict:
        x, y = x_m / M_PER_PX, y_m / M_PER_PX
        if mirror:
            x = -x
        x, y = x * cos - y * sin, x * sin + y * cos
        return {"x": 1000 + x, "y": 1000 + y}

    corners = {cid: to_px(*xy) for cid, xy in roof["corners"].items()}
    sections = []
    for label, ids in roof["sections"].items():
        ids = list(reversed(ids)) if reverse else list(ids)
        sections.append(
            {
                "id": f"s{label}",
                "label": label,
                "corners": ids,
                "pitch12": pitch12,
                "low_edge": roof["low_edges"][label],
                "downhill_deg": None,
            }
        )
    references = [
        {"id": "r1", "a": to_px(-2, 20), "b": to_px(8, 20), "length_m": 10.0},
        {"id": "r2", "a": to_px(-4, 0), "b": to_px(-4, 10), "length_m": 10.0},
    ]
    return {
        "references": references,
        "corners": corners,
        "sections": sections,
        "edge_notes": {},
        "waste_pct": waste_pct,
        "draft": None,
    }
