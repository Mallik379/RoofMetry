"""The process that opens a stranger's file. Started by process.py, never imported by it.

    python -m app.drawings.child pdf 1  < file  > answer.json

It limits its own memory first, so a hostile file ends here and not in the server.
"""

import io
import itertools
import json
import math
import sys

MEMORY_MB = 700
MOST_LINES = 60_000
MOST_WORDS = 5_000
LONGER_SIDE_PX = 3000


class TooMuch(Exception):
    pass


def limit_memory(megabytes: int) -> None:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [
                ("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD),
            ]  # fmt: skip

        class Extended(ctypes.Structure):
            _fields_ = [
                ("basic", Basic), ("io", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("x", ctypes.c_size_t), ("y", ctypes.c_size_t),
            ]  # fmt: skip

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ]  # fmt: skip
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = kernel.CreateJobObjectW(None, None)
        limits = Extended()
        # Memory per process, and only this one process: it can start no other.
        limits.basic.LimitFlags = 0x100 | 0x8
        limits.basic.e = 1
        limits.ProcessMemoryLimit = megabytes * 1024 * 1024
        done = kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        if not done or not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            raise OSError("the memory limit could not be set")
    else:
        import resource

        size = megabytes * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (size, size))


# --- PDF -------------------------------------------------------------------------------------


def read_pdf(data: bytes, page_number: int) -> dict:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data), pages=[page_number]) as document:
        [page] = document.pages
        x0, top, x1, bottom = page.bbox
        lines: list[list[float]] = []

        def add(points, close=False):
            points = [(float(x) - x0, float(y) - top) for x, y in points]
            if close and points:
                points.append(points[0])
            for a, b in itertools.pairwise(points):
                lines.append([*a, *b])
            if len(lines) > MOST_LINES:
                raise TooMuch

        for line in page.lines:
            if line.get("stroke", True):
                add(line["pts"])
        for box in page.rects:
            # A thin filled box is a line some programs draw that way; a filled area is not.
            thin = min(box["width"], box["height"]) < 2
            if box.get("stroke") or thin:
                if thin and not box.get("stroke"):
                    my = (box["top"] + box["bottom"]) / 2
                    mx = (box["x0"] + box["x1"]) / 2
                    flat = box["width"] >= box["height"]
                    add([(box["x0"], my), (box["x1"], my)] if flat
                        else [(mx, box["top"]), (mx, box["bottom"])])  # fmt: skip
                else:
                    add(
                        [(box["x0"], box["top"]), (box["x1"], box["top"]),
                         (box["x1"], box["bottom"]), (box["x0"], box["bottom"])], True,
                    )  # fmt: skip
        for curve in page.curves:
            if curve.get("stroke"):
                add(curve["pts"])
        words = []
        found = []
        for right, down in ((True, False), (False, False), (None, False), (None, True)):
            part = page.filter(lambda o, w=(right, down): _reads(o) == w)
            if right is None:  # words that run up or down the page
                ways = {"char_dir_rotated": "ttb" if down else "btt",
                        "line_dir_rotated": "rtl" if down else "ltr"}  # fmt: skip
            else:
                ways = {
                    "char_dir": "ltr" if right else "rtl",
                    "line_dir": "ttb" if right else "btt",
                }
            found += part.extract_words(keep_blank_chars=True, x_tolerance=4, y_tolerance=3, **ways)
        for word in found[:MOST_WORDS]:
            box = [word["x0"] - x0, word["top"] - top, word["x1"] - x0, word["bottom"] - top]
            words.append([word["text"][:300], *(float(v) for v in box)])
        # On paper one point is 1/72 inch.
        return {
            "width": float(x1 - x0), "height": float(bottom - top), "lines": lines,
            "words": words, "m_per_unit": 0.0254 / 72, "real": False,
        }  # fmt: skip


def _reads(thing: dict) -> tuple[bool | None, bool] | None:
    """Which way a letter runs: (right or left, False), or (None, down or up)."""
    if thing.get("object_type") != "char":
        return None
    a, b = thing["matrix"][:2]
    return (a > 0, False) if abs(a) >= abs(b) else (None, b < 0)


# --- DXF -------------------------------------------------------------------------------------

# Metres per drawing unit, by $INSUNITS.
UNITS = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0, 10: 0.9144, 14: 0.1}
UNIT_WORDS = {1: "inches", 2: "feet", 4: "millimetres", 5: "centimetres", 6: "metres",
              10: "yards", 14: "decimetres"}  # fmt: skip


def read_dxf(data: bytes) -> dict:
    from ezdxf import recover
    from ezdxf.disassemble import recursive_decompose

    document, _ = recover.read(io.BytesIO(data))
    lines: list[list[float]] = []
    words: list[list] = []

    def add(points):
        points = [(float(p[0]), float(p[1])) for p in points]
        for a, b in itertools.pairwise(points):
            if all(map(math.isfinite, (*a, *b))) and a != b:
                lines.append([*a, *b])
        if len(lines) > MOST_LINES:
            raise TooMuch

    seen = 0
    for entity in recursive_decompose(document.modelspace()):
        seen += 1
        if seen > 5 * MOST_LINES:
            raise TooMuch
        kind = entity.dxftype()
        if kind == "LINE":
            add([entity.dxf.start, entity.dxf.end])
        elif kind in ("LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"):
            from ezdxf import path

            try:
                add(path.make_path(entity).flattening(0.05 * _size(entity)))
            except (TypeError, ValueError, ZeroDivisionError):
                continue
        elif kind in ("TEXT", "MTEXT", "ATTRIB") and len(words) < MOST_WORDS:
            text = entity.plain_text() if kind != "ATTRIB" else entity.dxf.text
            high = float(entity.dxf.get("height", None) or entity.dxf.get("char_height", 1) or 1)
            at = entity.dxf.get("align_point") or entity.dxf.insert
            wide = 0.6 * high * max(len(x) for x in text.split("\n"))
            centred = kind == "MTEXT" and entity.dxf.get("attachment_point", 1) in (2, 5, 8)
            left = at[0] - wide / 2 if centred or entity.dxf.get("halign", 0) in (1, 4) else at[0]
            for i, part in enumerate(text.split("\n")):
                y = at[1] - 1.5 * i * high
                words.append([part[:300], left, y, left + wide, y + high])
    return {
        "lines": lines, "words": words, "real": True,
        "m_per_unit": UNITS.get(document.units), "unit_words": UNIT_WORDS.get(document.units),
    }  # fmt: skip


def _size(entity) -> float:
    """How large it is, for round parts: a fiftieth of it is never seen."""
    r = entity.dxf.get("radius", 0) or 0
    return max(abs(float(r)) * 0.2, 1e-6) if r else 1.0


def on_paper(found: dict) -> dict:
    """DXF has no page and y goes up. Lay it on a picture of its own."""
    lines = found["lines"]
    if not lines:
        return found | {"width": 0, "height": 0}
    xs = [v for line in lines for v in (line[0], line[2])]
    ys = [v for line in lines for v in (line[1], line[3])]
    wide, high = max(xs) - min(xs), max(ys) - min(ys)
    longer = max(wide, high)
    if not longer:
        return found | {"width": 0, "height": 0}
    margin = 0.06 * longer
    k = LONGER_SIDE_PX / (longer + 2 * margin)
    x0, y1 = min(xs) - margin, max(ys) + margin

    def at(x, y):
        return (x - x0) * k, (y1 - y) * k

    out = [[*at(a, b), *at(c, d)] for a, b, c, d in lines]
    words = []
    for text, a, b, c, d in found["words"]:
        (left, bottom), (right, top) = at(a, b), at(c, d)
        words.append([text, left, top, right, bottom])
    per = found["m_per_unit"]
    return found | {
        "lines": out, "words": words, "m_per_unit": per / k if per else None,
        "width": max(400, round((wide + 2 * margin) * k)),
        "height": max(400, round((high + 2 * margin) * k)),
    }  # fmt: skip


def picture(found: dict) -> bytes:
    import cv2
    import numpy as np

    image = np.full((found["height"], found["width"], 3), 255, np.uint8)
    for a, b, c, d in found["lines"]:
        cv2.line(image, (round(a), round(b)), (round(c), round(d)), (30, 30, 30), 2, cv2.LINE_AA)
    for text, left, top, _, bottom in found["words"]:
        plain = text.encode("ascii", "replace").decode()
        size = min(4.0, max(0.4, (bottom - top) / 22))
        spot = (round(max(-10_000, min(left, 10_000))), round(max(-10_000, min(bottom, 10_000))))
        cv2.putText(
            image, plain, spot, cv2.FONT_HERSHEY_SIMPLEX, size, (90, 90, 90), 1, cv2.LINE_AA
        )
    return cv2.imencode(".png", image)[1].tobytes()


def main() -> None:
    kind, page, want = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    data = sys.stdin.buffer.read()
    # The libraries are loaded first; what is limited is the reading.
    if kind == "pdf":
        import pdfplumber  # noqa: F401
    else:
        import cv2  # noqa: F401
        import ezdxf.path  # noqa: F401
    limit_memory(MEMORY_MB)
    out = sys.stdout.buffer
    try:
        found = read_pdf(data, page) if kind == "pdf" else on_paper(read_dxf(data))
        if want == "picture":
            out.write(picture(found) if found["lines"] else b"")
        else:
            out.write(json.dumps(found).encode())
    except TooMuch:
        sys.exit(3)
    except MemoryError:
        sys.exit(4)
    except Exception as error:  # noqa: BLE001 - any broken file; only the kind of the error is told
        sys.stderr.write(type(error).__name__)
        sys.exit(5)


if __name__ == "__main__":
    main()
