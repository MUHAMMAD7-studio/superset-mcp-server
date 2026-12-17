import pytest

from superset_mcp.validation import check_expression


def test_plain_condition_is_allowed():
    assert check_expression("region = 'EMEA' AND revenue > 1000")


@pytest.mark.parametrize(
    "expression",
    [
        "1 = 1; DROP TABLE users",
        "1 = 1 -- comment",
        "1 = 1 /* comment */",
        "pg_sleep(10) IS NOT NULL",
        "",
        "   ",
    ],
)
def test_dangerous_expressions_are_rejected(expression):
    with pytest.raises(ValueError):
        check_expression(expression)


def test_long_expression_is_rejected():
    with pytest.raises(ValueError):
        check_expression("a" * 2001)
