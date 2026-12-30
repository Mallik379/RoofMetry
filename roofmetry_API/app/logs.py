"""The log as one JSON object per line, without personal data.

An email address inside a message is hidden. Of an error only its type and its place in the
code are written, because its words can repeat what somebody typed. Of a web request there
are the method, the path without its question, and the status, but not who asked."""

import json
import logging
import re
import sys
import traceback
from datetime import UTC, datetime

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def _hide(words: str) -> str:
    return EMAIL.sub("(email)", words)


class JsonLines(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "source": record.name,
        }
        args = record.args
        if record.name == "uvicorn.access" and isinstance(args, tuple) and len(args) == 5:
            _, method, path, _, status = args
            line |= {
                "method": method,
                "path": _hide(str(path).partition("?")[0]),
                "status": status,
            }
        else:
            line["message"] = _hide(record.getMessage())
        if record.exc_info and record.exc_info[0] is not None:
            kind, _, trace = record.exc_info
            line["error"] = kind.__name__
            line["at"] = [
                f"{frame.filename.replace(chr(92), '/').rpartition('/')[2]}:{frame.lineno} "
                f"{frame.name}"
                for frame in traceback.extract_tb(trace)[-8:]
            ]
        return json.dumps(line, ensure_ascii=False)


def set_up_logs(as_json: bool) -> None:
    """Called once by each program. As text, the log stays as it always was."""
    if not as_json:
        return
    root = logging.getLogger()
    if any(isinstance(h.formatter, JsonLines) for h in root.handlers):
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonLines())
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    # The web server set up its own lines before it loaded the app.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
