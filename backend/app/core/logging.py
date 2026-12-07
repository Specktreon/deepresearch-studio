import logging
import sys


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    if getattr(root, "_drs_configured", False):
        root.setLevel(level.upper())
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(level.upper())
    # Quiet noisy libraries.
    for name in ("httpx", "httpcore", "urllib3", "trafilatura", "htmldate", "ddgs", "primp"):
        logging.getLogger(name).setLevel(logging.WARNING)
    root._drs_configured = True  # type: ignore[attr-defined]
