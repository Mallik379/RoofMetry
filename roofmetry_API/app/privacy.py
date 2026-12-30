"""Keeps addresses out of the log. The web server logs every request line, and an address
search carries the address in it."""

import logging

PRIVATE_PATHS = ("/api/address/", "/api/public/", "/api/v1/")


class HideAddresses(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # uvicorn: (client, method, path with query, http version, status)
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path, question, _ = args[2].partition("?")
            if question and path.startswith(PRIVATE_PATHS):
                record.args = (*args[:2], f"{path}?...", *args[3:])
        return True


def hide_addresses_in_access_log() -> None:
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, HideAddresses) for f in logger.filters):
        logger.addFilter(HideAddresses())
