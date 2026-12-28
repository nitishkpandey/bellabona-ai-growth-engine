import pytest

from engines.lead_engine.export import safe_cell


@pytest.mark.parametrize(
    "value",
    [
        "=1+1",
        "+49 911",
        "-2",
        "@SUM(A1)",
        "  =1+1",
        "\t=1",
        "\r=1",
        "\n=1",
        "＝1+1",
        "＋1",
        "－1",
        "＠x",
        "\u00a0=1",
        "\ufeff=1",
    ],
)
def test_formula_cells_become_text(value):
    assert safe_cell(value) == "'" + value


@pytest.mark.parametrize("value", ["DATEV eG", "", "a=b", 42, 17.5])
def test_ordinary_cells_are_untouched(value):
    assert safe_cell(value) == value
