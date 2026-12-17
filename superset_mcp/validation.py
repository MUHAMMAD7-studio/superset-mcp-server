"""Checks for values that end up inside a SQL expression.

Superset runs the expression against the warehouse when it validates it, so
we block the obvious ways of turning one expression into a second statement.
This is a safety net, not a SQL parser: the Superset user should still have
read-only access to the datasets it is allowed to see.
"""

MAX_EXPRESSION_LENGTH = 2000

FORBIDDEN_SEQUENCES = (";", "--", "/*", "*/", "\x00")

FORBIDDEN_KEYWORDS = (
    "pg_sleep",
    "sleep(",
    "benchmark(",
    "load_file(",
    "dblink(",
    "xp_cmdshell",
    "into outfile",
    "into dumpfile",
)


def check_expression(expression: str) -> str:
    """Return the expression unchanged, or raise ValueError if it looks unsafe."""
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("expression must be a non-empty string")

    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise ValueError(
            f"expression must be at most {MAX_EXPRESSION_LENGTH} characters"
        )

    lowered = expression.lower()

    for sequence in FORBIDDEN_SEQUENCES:
        if sequence in lowered:
            raise ValueError(
                f"expression contains a forbidden sequence: {sequence!r}. "
                "Send a single condition such as \"region = 'EMEA'\"."
            )

    for keyword in FORBIDDEN_KEYWORDS:
        if keyword in lowered:
            raise ValueError(f"expression uses a forbidden function: {keyword}")

    return expression
