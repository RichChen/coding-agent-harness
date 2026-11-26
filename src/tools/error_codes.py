"""Structured tool error codes shared by host and container paths (G1: I-06/I-15/I-30/I-33).

The host file tools and the container RPC programs (``FILE_CODE``, ``SEARCH_CODE``)
must report the same ``error_kind`` for the same failure. Container programs fail
by raising inside harness-owned code, so their last exception line is a stable
contract that ``classify_rpc_failure`` maps back to these codes.

Failure classification v2 (2026-11-26): ``error_kind`` values differ from fix15 and
earlier batches, whose Docker file-tool failures were all ``nonzero_exit``.
"""
from __future__ import annotations

import re

PATH_DENIED = "path_denied"
NOT_FOUND = "not_found"
NOT_A_DIRECTORY = "not_a_directory"
IS_A_DIRECTORY = "is_a_directory"
FILE_TOO_LARGE = "file_too_large"
DIR_ENTRY_LIMIT = "dir_entry_limit"
SEARCH_NOT_FOUND = "search_not_found"
SEARCH_NOT_UNIQUE = "search_not_unique"
DECODE_ERROR = "decode_error"
PERMISSION_DENIED = "permission_denied"
POLICY_BLOCK = "policy_block"

FILE_ERROR_CODES = frozenset({PATH_DENIED, NOT_FOUND, NOT_A_DIRECTORY, IS_A_DIRECTORY, FILE_TOO_LARGE,
                              DIR_ENTRY_LIMIT, SEARCH_NOT_FOUND, SEARCH_NOT_UNIQUE, DECODE_ERROR,
                              PERMISSION_DENIED})
# Codes whose message gets a stable ``code=<kind>; `` prefix (I-06).
STRUCTURED_CODES = FILE_ERROR_CODES | {POLICY_BLOCK}
# The only codes counted as policy_blocks (I-15/I-33): command policy and sandbox path policy.
POLICY_CODES = frozenset({POLICY_BLOCK, PATH_DENIED})

CLASSIFICATION_VERSION = "v2"

_EXCEPTION_CODES = {
    "FileNotFoundError": NOT_FOUND,
    "NotADirectoryError": NOT_A_DIRECTORY,
    "IsADirectoryError": IS_A_DIRECTORY,
    "UnicodeDecodeError": DECODE_ERROR,
    "PermissionError": PERMISSION_DENIED,
}
# ValueError messages raised by FILE_CODE / SEARCH_CODE / search_workspace.
_MESSAGE_CODES = {
    "path denied": PATH_DENIED,
    "file size limit": FILE_TOO_LARGE,
    "directory entry limit": DIR_ENTRY_LIMIT,
    "search string not found": SEARCH_NOT_FOUND,
    "search must be unique": SEARCH_NOT_UNIQUE,
}
_EXCEPTION_LINE = re.compile(r"^(?P<type>[A-Za-z_][\w.]*(?:Error|Exception)): ?(?P<message>.*)$", re.MULTILINE)


def classify_exception(exc: BaseException) -> str | None:
    """Code for an exception raised by a host file tool, or None when it has no semantic code."""
    code = _EXCEPTION_CODES.get(type(exc).__name__)
    if code is None and isinstance(exc, ValueError):
        code = _MESSAGE_CODES.get(str(exc))
    return code


def classify_rpc_failure(stderr: str) -> tuple[str, str] | None:
    """(code, message) from a harness RPC program's stderr, or None when unrecognized.

    Only for harness-owned programs; a run_command traceback is the agent's own code.
    """
    if not stderr:
        return None
    for line in reversed(stderr.splitlines()):
        if line.strip() in _MESSAGE_CODES:  # SystemExit("path denied") prints the bare message
            return _MESSAGE_CODES[line.strip()], line.strip()
        match = _EXCEPTION_LINE.match(line)
        if match:
            kind, message = match["type"].rsplit(".", 1)[-1], match["message"].strip()
            code = _EXCEPTION_CODES.get(kind)
            if code is None and kind == "ValueError":
                code = _MESSAGE_CODES.get(message)
            return (code, message or kind) if code else None
    return None


def with_code(code: str | None, error: str | None) -> str | None:
    """Prefix ``code=<kind>; `` once, so host and container messages share one stable shape."""
    if code not in STRUCTURED_CODES or not error or error.startswith("code="):
        return error
    return f"code={code}; {error}"
