"""FUNCTION name(param TYPE, ...) RETURNS TYPE AS expression;"""

import pytest

from app.etl.controllers import compile_to_python, execute_python_code


@pytest.fixture
def csv(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "p.csv").write_text(
        "name,price,qty,rate\nann,10.0,2,0.5\nbob,20.5,3,0.25\ncy,3.75,4,0.0\n"
    )
    (tmp_path / "q.csv").write_text("name,bonus\nann,1\nbob,2\n")


def run(query):
    code = compile_to_python(query)
    assert code.is_success(), code.unwrap_error()
    result = execute_python_code(code.unwrap())
    assert result.is_success(), result.unwrap_error().message
    return result.unwrap()


def compile_error(query):
    result = compile_to_python(query)
    assert not result.is_success(), "expected a compile error"
    return str(result.unwrap_error())


TAX = "FUNCTION tax(price FLOAT, rate FLOAT) RETURNS FLOAT AS price * (1 + rate);\n"


def test_define_and_call_in_select(csv):
    frame = run(TAX + "SELECT name, tax(price, rate) AS total FROM {csv:p.csv};")
    assert frame["total"].tolist() == [15.0, 25.625, 3.75]


def test_unnamed_call_is_named_after_the_call(csv):
    frame = run(TAX + "SELECT tax(price, 0.5) FROM {csv:p.csv};")
    assert list(frame.columns) == ["tax_price_0_5"]


def test_call_in_where_order_by_and_group_by(csv):
    f = "FUNCTION dbl(x INT) RETURNS INT AS x * 2;\n"
    assert run(f + "SELECT name FROM {csv:p.csv} WHERE dbl(qty) > 5;")["name"].tolist() == ["bob", "cy"]
    assert run(f + "SELECT name FROM {csv:p.csv} ORDER BY dbl(qty) DESC;")["name"].tolist() == ["cy", "bob", "ann"]
    assert run(f + "SELECT sum(qty) FROM {csv:p.csv} GROUP BY dbl(qty);")["sum_qty"].tolist() == [2, 3, 4]


def test_functions_can_call_earlier_functions_and_each_other_in_the_query(csv):
    query = (
        TAX
        + "FUNCTION cost(price FLOAT, qty INT, rate FLOAT) RETURNS FLOAT AS tax(price, rate) * qty;\n"
        + "SELECT cost(price, qty, rate) AS c FROM {csv:p.csv};"
    )
    assert run(query)["c"].tolist() == [30.0, 76.875, 15.0]


def test_arguments_can_be_expressions_and_calls(csv):
    query = TAX + "SELECT tax(price + 1, rate * 2) AS t, tax(tax(price, 0.0), 0.0) AS u FROM {csv:p.csv};"
    frame = run(query)
    assert frame["t"].tolist() == [22.0, 32.25, 4.75]
    assert frame["u"].tolist() == [10.0, 20.5, 3.75]


def test_call_inside_arithmetic(csv):
    frame = run(TAX + "SELECT tax(price, rate) * 2 + 1 AS x FROM {csv:p.csv};")
    assert frame["x"].tolist() == [31.0, 52.25, 8.5]


def test_zero_parameter_function(csv):
    frame = run("FUNCTION vat() RETURNS FLOAT AS 0.14;\nSELECT price * (1 + vat()) AS g FROM {csv:p.csv};")
    assert frame["g"].round(3).tolist() == [11.4, 23.37, 4.275]


def test_return_type_int_truncates_and_float_converts(csv):
    frame = run(
        "FUNCTION whole(x FLOAT) RETURNS INT AS x;\n"
        "FUNCTION real(x INT) RETURNS FLOAT AS x;\n"
        "SELECT whole(price) AS w, real(qty) AS r FROM {csv:p.csv};"
    )
    assert frame["w"].tolist() == [10, 20, 3]
    assert frame["w"].dtype.kind == "i"
    assert frame["r"].dtype.kind == "f"


def test_integer_division_result_is_declared_float_or_truncated(csv):
    frame = run(
        "FUNCTION half(x INT) RETURNS FLOAT AS x / 2;\n"
        "FUNCTION half_floor(x INT) RETURNS INT AS x / 2;\n"
        "SELECT half(qty) AS h, half_floor(qty) AS f FROM {csv:p.csv};"
    )
    assert frame["h"].tolist() == [1.0, 1.5, 2.0]
    assert frame["f"].tolist() == [1, 1, 2]


def test_string_functions(csv):
    frame = run(
        'FUNCTION tag(n STRING) RETURNS STRING AS "user-" + n;\n'
        "SELECT tag(name) AS t FROM {csv:p.csv};"
    )
    assert frame["t"].tolist() == ["user-ann", "user-bob", "user-cy"]


def test_numbers_are_converted_to_text_for_a_string_parameter(csv):
    frame = run('FUNCTION tag(n STRING) RETURNS STRING AS "#" + n;\nSELECT tag(qty) AS t FROM {csv:p.csv};')
    assert frame["t"].tolist() == ["#2", "#3", "#4"]


def test_calls_work_with_join_aliases(csv):
    frame = run(
        "FUNCTION plus(a INT, b INT) RETURNS INT AS a + b;\n"
        "SELECT p.name, plus(p.qty, q.bonus) AS s FROM {csv:p.csv} AS p "
        "JOIN {csv:q.csv} AS q ON p.name = q.name;"
    )
    assert frame["s"].tolist() == [3, 5]


def test_definitions_may_mix_with_areas_and_do_not_leak_between_queries(csv):
    query = (
        "AREA farm = ((31.2,30.0),(31.3,30.0),(31.3,30.1));\n" + TAX
        + "SELECT tax(price, rate) FROM {csv:p.csv};"
    )
    assert compile_to_python(query).is_success()
    # a function from the previous query is gone
    assert "Unknown function 'tax'" in compile_error("SELECT tax(price, rate) FROM {csv:p.csv};")


def test_functions_do_not_break_columns_named_like_them(csv):
    frame = run("FUNCTION price(x INT) RETURNS INT AS x;\nSELECT price, price(qty) AS q FROM {csv:p.csv};")
    assert frame["price"].tolist() == [10.0, 20.5, 3.75]
    assert frame["q"].tolist() == [2, 3, 4]


@pytest.mark.parametrize(
    "definition, message",
    [
        ("FUNCTION f(x INT) RETURNS INT AS y;", "not one of its parameters"),
        ("FUNCTION f(x INT, x INT) RETURNS INT AS x;", "two parameters called 'x'"),
        ("FUNCTION f(x DATE) RETURNS INT AS x;", "Unknown type 'DATE'"),
        ("FUNCTION f(x INT) RETURNS TEXT AS x;", "Unknown type 'TEXT'"),
        ('FUNCTION f(x INT) RETURNS INT AS "a";', "returns INT, but its body produces STRING"),
        ("FUNCTION f(x STRING) RETURNS STRING AS x * 2;", "Text can only be joined"),
        ("FUNCTION f(x INT) RETURNS INT AS x; FUNCTION f(y INT) RETURNS INT AS y;", "defined twice"),
        ("FUNCTION f(x INT) RETURN INT AS x;", "expected RETURNS"),
        ("FUNKTION f(x INT) RETURNS INT AS x;", "expected SELECT"),
    ],
)
def test_bad_definitions_are_explained(csv, definition, message):
    assert message in compile_error(definition + "\nSELECT 1 FROM {csv:p.csv};")


@pytest.mark.parametrize(
    "call, message",
    [
        ("nope(price)", "Unknown function 'nope'"),
        ("tax(price)", "takes 2 argument(s)"),
        ("tax(price, rate, 1)", "takes 2 argument(s)"),
        ('tax(price, "x")', "Argument 2 of 'tax' must be FLOAT, but got STRING"),
        ("tax()", "takes 2 argument(s)"),
    ],
)
def test_bad_calls_are_explained(csv, call, message):
    assert message in compile_error(TAX + f"SELECT {call} FROM {{csv:p.csv}};")


def test_whole_number_parameter_rejects_a_fraction(csv):
    f = "FUNCTION dbl(x INT) RETURNS INT AS x * 2;\n"
    assert "must be a whole number" in compile_error(f + "SELECT dbl(2.5) FROM {csv:p.csv};")
    assert run(f + "SELECT dbl(2) AS d FROM {csv:p.csv};")["d"].tolist() == [4, 4, 4]


def test_a_function_cannot_call_itself_or_a_later_one(csv):
    assert "Unknown function 'f'" in compile_error(
        "FUNCTION f(x INT) RETURNS INT AS f(x);\nSELECT 1 FROM {csv:p.csv};"
    )
