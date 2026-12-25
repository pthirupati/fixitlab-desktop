"""Bounds for what one typed line may build in memory: the local engine serves the whole app."""

MAX_EXPANSION = 131_072          # characters in one variable value or expanded command line (Linux's MAX_ARG_STRLEN)
MAX_OUTPUT_CHARS = 1_000_000     # characters one loop or script may print
MAX_FILE_CHARS = 2_000_000       # characters in one simulated file
MAX_ITEMS = 100_000              # words from {1..N} or seq
MAX_FIELD_WIDTH = 4_096          # printf / fold / nl column widths


class ShellLimit(Exception):
    """The line asked for more than the terminal holds; the message is what bash would print."""


def bounded(text: str, limit: int = MAX_EXPANSION, message: str = "bash: argument list too long") -> str:
    if len(text) > limit:
        raise ShellLimit(message)
    return text
