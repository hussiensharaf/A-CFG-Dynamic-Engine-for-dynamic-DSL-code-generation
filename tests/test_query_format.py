"""
The Compile button re-indents the query. That must never change what the
query means - in particular not the content of a {type:path} datasource.
"""

import pytest

from app.core.result_monad import Success
from app.etl.controllers import compile_to_python
from app.gui.vertical_tab_view.query_format import format_query

LITERALS = [
    "{csv:data/order by/select.csv}",
    "{csv:/home/u/My Files/and or/data.csv}",
    "{csv:C:\\data\\group by\\from where.csv}",
    "{gee:my-proj|[a/b, c/d]|2024-01-01|2024-01-31|31.2|30.0|1000}",
    "{gee:p|a/b|2024-01-01|2024-01-31|0|0|0|AREA((31.2,30.0),(31.3,30.0),(31.3,30.1))}",
]


@pytest.mark.parametrize("literal", LITERALS)
def test_datasource_literal_is_left_exactly_as_written(literal):
    assert literal in format_query(f"select * from {literal};")


def test_string_literal_is_left_exactly_as_written():
    query = 'select * from {csv:a.csv} where [name] == "  order by  and {x} ";'
    assert '"  order by  and {x} "' in format_query(query)


@pytest.mark.parametrize(
    "query",
    [
        "select * from {csv:data/order by/select.csv} where age == 30;",
        "select * from {csv:/My Files/and or/data.csv};",
        '/* "{" in a comment */ select * from {csv:a and b.csv};',
        "select [order], sum([amount]) from {csv:a.csv} group by [order];",
        "select * from {csv:a.csv} where age > 3 and age < 9 order by age desc limit 2;",
    ],
)
def test_formatting_does_not_change_the_compiled_code(query):
    original = compile_to_python(query)
    formatted = compile_to_python(format_query(query))
    assert isinstance(original, Success) and isinstance(formatted, Success)
    assert formatted.unwrap() == original.unwrap()


def test_query_is_still_tidied():
    assert format_query("select * from {csv:a.csv} where age == 1;") == (
        "select *\nfrom {csv:a.csv}\nwhere age == 1;"
    )


@pytest.mark.parametrize(
    "definitions",
    [
        "AREA delta = ((31,30.9),(31.2,30.9),(31.2,31.1));",
        "/* the fields */\nAREA a = CIRCLE((31.2, 30.1), 500);\nAREA b = ((31,30),(32,30),(32,31));",
    ],
)
def test_area_definitions_are_left_as_written(definitions):
    query = (
        definitions
        + " select * from {gee:p|a/b|2024-01-01|2024-01-31|AREA(a)} where [x] > 1;"
    )
    formatted = format_query(query)
    assert formatted.startswith(definitions + "\nselect *\nfrom {gee:")
    assert format_query(formatted) == formatted


def test_function_definitions_are_left_as_written():
    definitions = (
        "FUNCTION tax(price FLOAT, rate FLOAT) RETURNS FLOAT AS price * (1 + rate);\n"
        "AREA farm = ((31.2,30.0),(31.3,30.0),(31.3,30.1));"
    )
    query = definitions + "\nSELECT tax(price, 0.14) AS t FROM {csv:a.csv} WHERE price > 1 AND qty < 5;"
    formatted = format_query(query)
    assert formatted.startswith(definitions + "\nSELECT")
    assert "{csv:a.csv}" in formatted
    assert format_query(formatted) == formatted  # tidying twice changes nothing


def test_component_definitions_are_left_as_written():
    definitions = (
        "-- two components\n"
        "DEFINE COMPONENT shade(g, aod) AS g * EXP(-0.18 * aod);\n"
        "DEFINE COMPONENT warm(t FLOAT, k) RETURNS FLOAT AS MAX(0.0, t - k);"
    )
    query = definitions + "\nSELECT shade(a, b) AS s FROM {csv:a.csv} WHERE a > 1 AND b < 5;"
    formatted = format_query(query)
    assert formatted.startswith(definitions + "\nSELECT")
    assert format_query(formatted) == formatted


def test_a_line_comment_is_kept_and_its_quotes_do_not_confuse_the_formatter():
    query = 'SELECT a FROM {csv:a.csv} -- the "best" rows {csv:x}\nWHERE a > 1;'
    formatted = format_query(query)
    assert '-- the "best" rows {csv:x}' in formatted
    assert compile_to_python(formatted).is_success()
