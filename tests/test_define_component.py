"""DEFINE COMPONENT, the built-in math functions, `--` comments, IN / NOT IN
and the standard components PV_OUTPUT / WIND_SPEED_AT / WIND_15M."""

import math

import numpy as np
import pytest

from app.etl.controllers import compile_to_python, execute_python_code


@pytest.fixture
def csv(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "p.csv").write_text(
        "id,name,region,price,qty\n"
        "1,ann,north,10.0,2\n2,bob,south,20.5,3\n3,cy,east,3.75,4\n"
        "4,dee,north,-4.0,1\n5,eli,west,,5\n"
    )
    (tmp_path / "wx.csv").write_text(
        "id,irr,t,aai,u,v,z0\n"
        "1,800,30,0.5,3,4,0.03\n2,0,20,0,0,0,0.03\n3,1000,45,2,5,0,0.1\n4,500,10,-1,0,2,0.03\n"
    )
    (tmp_path / "c.csv").write_text("id,city\n1,Cairo\n2,Giza\n")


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


# --------------------------------------------------------------- DEFINE COMPONENT


def test_untyped_component(csv):
    frame = run(
        "DEFINE COMPONENT double(x) AS x * 2;\n"
        "SELECT id, double(price) AS d FROM {csv:p.csv} WHERE id < 3;"
    )
    assert frame["d"].tolist() == [20.0, 41.0]


def test_untyped_component_keeps_the_type_of_its_argument(csv):
    frame = run("DEFINE COMPONENT double(x) AS x * 2;\nSELECT double(qty) AS d FROM {csv:p.csv};")
    assert frame["d"].tolist() == [4, 6, 8, 2, 10]
    assert str(frame["d"].dtype).startswith("int")


def test_typed_component_with_returns(csv):
    frame = run(
        "DEFINE COMPONENT whole(x FLOAT) RETURNS INT AS x;\n"
        "SELECT whole(price) AS w FROM {csv:p.csv} WHERE id < 4;"
    )
    assert frame["w"].tolist() == [10, 20, 3]


def test_types_can_be_mixed_typed_and_untyped(csv):
    frame = run(
        "DEFINE COMPONENT scale(x, factor FLOAT) AS x * factor;\n"
        "SELECT scale(qty, 0.5) AS s FROM {csv:p.csv} WHERE id < 3;"
    )
    assert frame["s"].tolist() == [1.0, 1.5]


def test_typed_parameters_are_still_checked_in_a_component():
    message = compile_error(
        "DEFINE COMPONENT f(x FLOAT) AS x * 2;\nSELECT f(\"abc\") FROM {csv:p.csv};"
    )
    assert "Argument 1 of 'f' must be FLOAT, but got STRING." in message


def test_wrong_argument_count_lists_untyped_parameters_by_name():
    message = compile_error(
        "DEFINE COMPONENT f(a, b FLOAT) AS a + b;\nSELECT f(1) FROM {csv:p.csv};"
    )
    assert "Function 'f' takes 2 argument(s) (a, b FLOAT), but 1 were given." in message


def test_component_without_parameters(csv):
    frame = run("DEFINE COMPONENT answer() AS 42;\nSELECT id, answer() AS a FROM {csv:p.csv} LIMIT 2;")
    assert frame["a"].tolist() == [42, 42]


def test_keyword_is_case_insensitive(csv):
    frame = run("define component f(x) as x + 1;\nselect f(qty) as r from {csv:p.csv} limit 1;")
    assert frame["r"].tolist() == [3]


def test_components_can_call_earlier_components(csv):
    frame = run(
        "DEFINE COMPONENT inc(x) AS x + 1;\n"
        "DEFINE COMPONENT inc2(x) AS inc(inc(x));\n"
        "SELECT inc2(qty) AS r FROM {csv:p.csv} LIMIT 2;"
    )
    assert frame["r"].tolist() == [4, 5]


def test_component_and_function_and_area_definitions_mix(csv):
    frame = run(
        "FUNCTION f(x FLOAT) RETURNS FLOAT AS x * 2;\n"
        "DEFINE COMPONENT g(x) AS f(x) + 1;\n"
        "SELECT g(price) AS r FROM {csv:p.csv} LIMIT 1;"
    )
    assert frame["r"].tolist() == [21.0]


def test_unnamed_call_of_an_untyped_component_is_named_after_the_call(csv):
    frame = run("DEFINE COMPONENT inc(x) AS x + 1;\nSELECT inc(qty) FROM {csv:p.csv} LIMIT 1;")
    assert list(frame.columns) == ["inc_qty"]


def test_a_component_in_where_and_order_by(csv):
    frame = run(
        "DEFINE COMPONENT inc(x) AS x + 1;\n"
        "SELECT id FROM {csv:p.csv} WHERE inc(qty) > 3 ORDER BY inc(qty) DESC;"
    )
    assert frame["id"].tolist() == [5, 3, 2]


def test_function_still_requires_types_and_returns():
    assert "needs a type" in compile_error(
        "FUNCTION f(x) RETURNS FLOAT AS x;\nSELECT f(1) FROM {csv:p.csv};"
    )
    assert "needs RETURNS" in compile_error(
        "FUNCTION f(x FLOAT) AS x;\nSELECT f(1) FROM {csv:p.csv};"
    )


def test_a_body_may_not_use_a_name_that_is_not_a_parameter():
    message = compile_error("DEFINE COMPONENT f(x) AS x * k;\nSELECT f(1) FROM {csv:p.csv};")
    assert "uses 'k', which is not one of its parameters (x)" in message
    assert "pass columns and constants in as parameters" in message


def test_define_something_else_is_rejected_clearly():
    message = compile_error("DEFINE WIDGET f(x) AS x;\nSELECT 1 FROM {csv:p.csv};")
    assert "DEFINE COMPONENT" in message


def test_a_component_cannot_reuse_a_builtin_name():
    message = compile_error("DEFINE COMPONENT exp(x) AS x;\nSELECT 1 FROM {csv:p.csv};")
    assert "built-in math function" in message


def test_defining_twice_in_one_query_is_an_error():
    message = compile_error(
        "DEFINE COMPONENT f(x) AS x;\nDEFINE COMPONENT f(x) AS x + 1;\nSELECT f(1) FROM {csv:p.csv};"
    )
    assert "Function 'f' is defined twice." in message


def test_unknown_function_message_points_at_define_component():
    message = compile_error("SELECT nope(qty) FROM {csv:p.csv};")
    assert "Unknown function 'nope'" in message
    assert "DEFINE COMPONENT" in message


def test_a_definition_does_not_leak_into_the_next_query(csv):
    run("DEFINE COMPONENT f(x) AS x + 1;\nSELECT f(qty) FROM {csv:p.csv};")
    assert "Unknown function 'f'" in compile_error("SELECT f(qty) FROM {csv:p.csv};")


# ----------------------------------------------------------------- math functions


def test_math_functions(csv):
    frame = run(
        "SELECT id, EXP(0) AS e0, LN(1) AS l1, SQRT(qty * qty) AS s, ABS(price) AS a "
        "FROM {csv:p.csv} WHERE id < 5;"
    )
    assert frame["e0"].tolist() == [1.0] * 4
    assert frame["l1"].tolist() == [0.0] * 4
    assert frame["s"].tolist() == [2.0, 3.0, 4.0, 1.0]
    assert frame["a"].tolist() == [10.0, 20.5, 3.75, 4.0]


def test_exp_and_ln_are_inverse(csv):
    frame = run("SELECT LN(EXP(price)) AS r FROM {csv:p.csv} WHERE id < 4;")
    assert np.allclose(frame["r"], [10.0, 20.5, 3.75])


def test_math_function_names_are_case_insensitive(csv):
    assert run("SELECT sqrt(4) AS a, Sqrt(9) AS b FROM {csv:p.csv} LIMIT 1;").iloc[0].tolist() == [2.0, 3.0]


def test_two_argument_max_and_min(csv):
    frame = run(
        "SELECT id, MAX(0.0, price) AS hi, MIN(price, 5.0) AS lo FROM {csv:p.csv} WHERE id < 5;"
    )
    assert frame["hi"].tolist() == [10.0, 20.5, 3.75, 0.0]
    assert frame["lo"].tolist() == [5.0, 5.0, 3.75, -4.0]


def test_max_and_min_with_one_column_are_still_aggregations(csv):
    frame = run("SELECT max(price), min(qty) FROM {csv:p.csv};")
    assert frame["max_price"].tolist() == [20.5]
    assert frame["min_qty"].tolist() == [1]


def test_aggregations_on_bracketed_and_dotted_columns_are_unchanged(csv):
    frame = run("SELECT max([qty]), min(s.qty) FROM {csv:p.csv} AS s;")
    assert frame.iloc[0].tolist() == [5, 1]


def test_scalar_max_with_dotted_columns_in_a_join(csv):
    frame = run(
        "SELECT s.id, MAX(s.qty, 3) AS m FROM {csv:p.csv} AS s "
        "JOIN {csv:c.csv} AS c ON s.id = c.id;"
    )
    assert frame["m"].tolist() == [3, 3]


def test_ln_of_a_non_positive_number_and_sqrt_of_a_negative_are_missing_not_errors(csv):
    frame = run("SELECT id, LN(price) AS l, SQRT(price) AS s FROM {csv:p.csv} WHERE id IN (1, 4);")
    assert frame["l"].isna().tolist() == [False, True]
    assert frame["s"].isna().tolist() == [False, True]


def test_math_functions_on_text_give_a_clear_error(csv):
    code = compile_to_python("SELECT SQRT(name) AS s FROM {csv:p.csv};")
    # the compiler can see the column's type only when it runs
    result = execute_python_code(code.unwrap())
    assert not result.is_success()
    assert "SQRT needs numbers" in result.unwrap_error().message


def test_math_function_with_a_text_literal_is_a_compile_error():
    assert "needs numbers" in compile_error('DEFINE COMPONENT f(x) AS SQRT("a");\nSELECT 1 FROM {csv:p.csv};')


def test_wrong_number_of_arguments():
    assert "EXP takes 1 argument, but 2 were given." in compile_error("SELECT EXP(1, 2) FROM {csv:p.csv};")
    assert "MAX takes 2 arguments, but 3 were given." in compile_error(
        "SELECT MAX(1, 2, 3) FROM {csv:p.csv};"
    )
    assert "SQRT takes 1 argument, but 0 were given." in compile_error("SELECT SQRT() FROM {csv:p.csv};")


def test_sum_with_two_values_is_rejected_with_a_reason():
    assert "only MAX and MIN accept two values" in compile_error(
        "SELECT sum(qty, 2) FROM {csv:p.csv};"
    )


def test_math_functions_in_where_and_nested_arithmetic(csv):
    frame = run("SELECT id FROM {csv:p.csv} WHERE SQRT(qty) * 2 >= 4 ORDER BY id;")
    assert frame["id"].tolist() == [3, 5]


def test_unnamed_math_call_is_named_after_it(csv):
    assert list(run("SELECT SQRT(qty) FROM {csv:p.csv} LIMIT 1;").columns) == ["sqrt_qty"]
    assert list(run("SELECT MAX(0, price) FROM {csv:p.csv} LIMIT 1;").columns) == ["max_0_price"]


def test_math_function_next_to_arithmetic_keeps_precedence(csv):
    frame = run("SELECT (SQRT(qty) + 1) * 2 AS r FROM {csv:p.csv} WHERE id = 3;")
    assert frame["r"].tolist() == [6.0]


# ------------------------------------------------------------------- -- comments


def test_line_comment_at_the_start_and_after_a_statement(csv):
    frame = run(
        "-- the first rows\n"
        "SELECT id FROM {csv:p.csv} -- everything\n"
        "WHERE id < 3; -- done"
    )
    assert frame["id"].tolist() == [1, 2]


def test_line_comment_between_definitions_and_select(csv):
    frame = run(
        "-- a helper\nDEFINE COMPONENT inc(x) AS x + 1; -- adds one\n"
        "SELECT inc(qty) AS r FROM {csv:p.csv} LIMIT 1;"
    )
    assert frame["r"].tolist() == [3]


def test_a_double_dash_inside_a_string_or_a_path_is_not_a_comment(csv, tmp_path):
    (tmp_path / "a--b.csv").write_text("x,label\n1,a--b\n")
    frame = run('SELECT x FROM {csv:a--b.csv} WHERE label = "a--b";')
    assert frame["x"].tolist() == [1]


def test_a_query_that_is_only_a_line_comment_compiles_to_nothing():
    assert compile_to_python("-- nothing here").unwrap() == ""


def test_block_comments_still_work(csv):
    assert run("/* c */ SELECT id FROM {csv:p.csv} LIMIT 1;")["id"].tolist() == [1]


# ----------------------------------------------------------------- IN / NOT IN


def test_in_keeps_the_original_row_order(csv):
    frame = run('SELECT id FROM {csv:p.csv} WHERE region IN ("south", "north");')
    assert frame["id"].tolist() == [1, 2, 4]


def test_not_in(csv):
    frame = run('SELECT id FROM {csv:p.csv} WHERE region NOT IN ("north", "east");')
    assert frame["id"].tolist() == [2, 5]


def test_in_with_numbers_and_with_and(csv):
    frame = run('SELECT id FROM {csv:p.csv} WHERE qty IN (1, 2, 5) AND region NOT IN ("west");')
    assert frame["id"].tolist() == [1, 4]


def test_in_with_a_single_value(csv):
    assert run('SELECT id FROM {csv:p.csv} WHERE name IN ("cy");')["id"].tolist() == [3]


def test_in_with_repeated_values_does_not_repeat_rows(csv):
    assert run("SELECT id FROM {csv:p.csv} WHERE id IN (1, 1, 2);")["id"].tolist() == [1, 2]


def test_not_in_leaves_out_missing_values_like_sql(csv):
    # row 5 has no price: it is neither IN nor NOT IN
    assert run("SELECT id FROM {csv:p.csv} WHERE price NOT IN (10.0);")["id"].tolist() == [2, 3, 4]
    assert run("SELECT id FROM {csv:p.csv} WHERE price IN (10.0);")["id"].tolist() == [1]


def test_not_in_does_not_drop_duplicate_rows(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "d.csv").write_text("k,v\na,1\na,1\nb,2\n")
    assert len(run('SELECT k, v FROM {csv:d.csv} WHERE k NOT IN ("b");')) == 2


def test_in_in_a_join(csv):
    frame = run(
        'SELECT s.id, c.city FROM {csv:p.csv} AS s JOIN {csv:c.csv} AS c ON s.id = c.id '
        'WHERE c.city IN ("Giza") AND s.region NOT IN ("west");'
    )
    assert frame["id"].tolist() == [2]


def test_in_works_in_delete_and_update(csv, tmp_path):
    run('DELETE FROM {csv:p.csv} WHERE region IN ("north", "west");')
    assert run("SELECT id FROM {csv:p.csv};")["id"].tolist() == [2, 3]
    run('UPDATE {csv:p.csv} SET qty = 0 WHERE name NOT IN ("bob");')
    assert run("SELECT qty FROM {csv:p.csv};")["qty"].tolist() == [3, 0]


def test_a_column_called_like_an_in_prefix_is_not_confused_with_the_keyword(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "i.csv").write_text("income,index\n5,1\n7,2\n")
    assert run("SELECT income FROM {csv:i.csv} WHERE index > 1;")["income"].tolist() == [7]


def test_in_with_an_empty_list_is_a_syntax_error():
    assert not compile_to_python("SELECT id FROM {csv:p.csv} WHERE id IN ();").is_success()


# ------------------------------------------------------------ standard components


def pv(irr, t, aai, area):
    cell = t + 0.03125 * irr
    return area * irr * 0.18 * (1 - 0.0045 * (cell - 25.0)) * math.exp(-0.1 * max(0.0, aai)) / 1000


def speed(u, v, z0, h):
    return math.hypot(u, v) * math.log(h / z0) / math.log(10 / z0)


def wind(u, v, z0, area, cp):
    return 0.5 * 1.225 * area * cp * speed(u, v, z0, 15.0) ** 3 / 1000


ROWS = [(800, 30, 0.5, 3, 4, 0.03), (0, 20, 0, 0, 0, 0.03), (1000, 45, 2, 5, 0, 0.1), (500, 10, -1, 0, 2, 0.03)]


def test_pv_output_matches_the_formula(csv):
    frame = run("SELECT PV_OUTPUT(irr, t, aai, 50000) AS pv FROM {csv:wx.csv};")
    expected = [pv(r[0], r[1], r[2], 50000) for r in ROWS]
    assert np.allclose(frame["pv"], expected)


def test_pv_output_is_zero_at_night_and_a_negative_aerosol_index_is_ignored(csv):
    frame = run("SELECT PV_OUTPUT(irr, t, aai, 50000) AS pv FROM {csv:wx.csv};")
    assert frame["pv"].iloc[1] == 0.0
    clean = pv(500, 10, 0, 50000)
    assert frame["pv"].iloc[3] == pytest.approx(clean)


def test_pv_output_falls_with_heat_and_with_dust(csv):
    base = run("SELECT PV_OUTPUT(800, 20, 0, 1000) AS p FROM {csv:wx.csv} LIMIT 1;")["p"][0]
    hot = run("SELECT PV_OUTPUT(800, 40, 0, 1000) AS p FROM {csv:wx.csv} LIMIT 1;")["p"][0]
    dusty = run("SELECT PV_OUTPUT(800, 20, 3, 1000) AS p FROM {csv:wx.csv} LIMIT 1;")["p"][0]
    assert hot < base and dusty < base


def test_wind_speed_at_and_wind_15m_match_the_formulas(csv):
    frame = run(
        "SELECT WIND_SPEED_AT(u, v, z0, 15.0) AS s, WIND_15M(u, v, z0, 180.0, 0.42) AS w "
        "FROM {csv:wx.csv};"
    )
    assert np.allclose(frame["s"], [speed(r[3], r[4], r[5], 15.0) for r in ROWS])
    assert np.allclose(frame["w"], [wind(r[3], r[4], r[5], 180.0, 0.42) for r in ROWS])


def test_wind_at_10m_equals_the_measured_speed(csv):
    frame = run("SELECT WIND_SPEED_AT(u, v, z0, 10.0) AS s FROM {csv:wx.csv} LIMIT 1;")
    assert frame["s"][0] == pytest.approx(5.0)


def test_wind_power_grows_with_the_cube_of_the_speed(csv):
    one = run("SELECT WIND_15M(3.0, 0.0, 0.03, 180.0, 0.42) AS w FROM {csv:wx.csv} LIMIT 1;")["w"][0]
    two = run("SELECT WIND_15M(6.0, 0.0, 0.03, 180.0, 0.42) AS w FROM {csv:wx.csv} LIMIT 1;")["w"][0]
    assert two == pytest.approx(8 * one)


def test_standard_components_accept_expressions_as_arguments(csv):
    # ERA5 gives kelvin: convert in the call
    frame = run("SELECT PV_OUTPUT(irr, t + 273.15 - 273.15, aai, 50000) AS pv FROM {csv:wx.csv} LIMIT 1;")
    assert frame["pv"][0] == pytest.approx(pv(800, 30, 0.5, 50000))


def test_a_query_can_replace_a_standard_component_for_itself_only(csv):
    own = run("DEFINE COMPONENT PV_OUTPUT(g) AS g * 2;\nSELECT PV_OUTPUT(irr) AS p FROM {csv:wx.csv} LIMIT 1;")
    assert own["p"].tolist() == [1600]
    standard = run("SELECT PV_OUTPUT(irr, t, aai, 1000) AS p FROM {csv:wx.csv} LIMIT 1;")
    assert standard["p"][0] == pytest.approx(pv(800, 30, 0.5, 1000))


def test_standard_components_check_the_argument_count():
    assert "Function 'PV_OUTPUT' takes 4 argument(s)" in compile_error(
        "SELECT PV_OUTPUT(1, 2) FROM {csv:wx.csv};"
    )


def test_standard_components_are_offered_by_autocomplete():
    from app.etl.autoComplete.completion import complete

    items = [i.text for i in complete("SELECT PV", len("SELECT PV"))[1]]
    assert "PV_OUTPUT(" in items
    items = [i.text for i in complete("SELECT WIND", len("SELECT WIND"))[1]]
    assert {"WIND_15M(", "WIND_SPEED_AT("} <= set(items)


def test_standard_components_in_a_query_with_a_join_and_group(csv):
    frame = run(
        "SELECT s.id, PV_OUTPUT(w.irr, w.t, w.aai, 100) AS p "
        "FROM {csv:wx.csv} AS w JOIN {csv:p.csv} AS s ON w.id = s.id;"
    )
    assert frame["p"].tolist() == pytest.approx([pv(800, 30, 0.5, 100), pv(0, 20, 0, 100), pv(1000, 45, 2, 100), pv(500, 10, -1, 100)])
