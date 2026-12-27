"""
User-defined functions, in two spellings:

    FUNCTION tax(price FLOAT, rate FLOAT) RETURNS FLOAT AS price * (1 + rate);
    DEFINE COMPONENT tax(price, rate) AS price * (1 + rate);
    SELECT tax(price, 0.14) AS total FROM {csv:orders.csv};

A function is a named expression over its parameters. Definitions come
before the SELECT (like AREA definitions). A call is expanded at compile time:
the arguments take the place of the parameters in the body, so the rest of the
engine only ever sees ordinary expressions.

FUNCTION is the strict form: every parameter has a type and RETURNS is
required. DEFINE COMPONENT accepts the same typed form but lets types and
RETURNS be left out: a parameter without a type takes whatever it is given
and a component without RETURNS returns the body's own type. Wherever a type
is declared it is enforced: arguments are converted to their parameter's type
and the result to the return type (a "cast" node in the expression tree; its
`to` is None when no return type was declared).

Types: INT, FLOAT, STRING. A body may use the parameters, numbers, "strings",
arithmetic, the built-in math functions (app.core.math_functions) and calls
to functions defined earlier in the same query. Constants a formula needs are
passed in as parameters.
"""

from dataclasses import dataclass

from app.core import math_functions
from app.core.query_utils import _arith_expr_display_name

TYPES = ("INT", "FLOAT", "STRING")


class FunctionError(ValueError):
    """A function definition or call that cannot be accepted."""


@dataclass(frozen=True)
class UserFunction:
    name: str
    params: tuple  # ((name, TYPE or None), ...)
    returns: object  # TYPE, or None when not declared
    body: object  # expression tree, parameters appear as column names


def normalise_type(name: str) -> str:
    kind = name.upper()
    if kind not in TYPES:
        raise FunctionError(
            f"Unknown type '{name}'. Use one of: {', '.join(TYPES)}."
        )
    return kind


def _is_quoted(value) -> bool:
    return isinstance(value, str) and value.startswith('"') and value.endswith('"')


def _is_column(value) -> bool:
    return isinstance(value, str) and not _is_quoted(value)


def infer_type(expr, known: dict):
    """INT / FLOAT / STRING, or None when it depends on a column's data.
    `known` maps parameter names to their declared type."""
    if isinstance(expr, dict):
        if expr["type"] == "cast":
            return expr["to"]
        op = expr["type"]
        left, right = infer_type(expr["left"], known), infer_type(expr["right"], known)
        if op == "fn":
            name = expr["name"].upper()
            if "STRING" in (left, right):
                raise FunctionError(f"{name} needs numbers, but it was given text.")
            if expr["name"] in ("exp", "ln", "sqrt") or "FLOAT" in (left, right):
                return "FLOAT"
            return "INT" if left == right == "INT" or (right is None and left == "INT") else None
        if "STRING" in (left, right):
            if op != "+" or left in ("INT", "FLOAT") or right in ("INT", "FLOAT"):
                raise FunctionError(
                    f"Text can only be joined with + to other text; '{op}' "
                    "cannot be used with a STRING value."
                )
            return "STRING"
        if op == "/" or "FLOAT" in (left, right):
            return "FLOAT"
        return "INT" if left == right == "INT" else None
    if _is_quoted(expr):
        return "STRING"
    if isinstance(expr, str):
        return known.get(expr)  # a parameter has a type, a column does not
    if isinstance(expr, bool):
        return None
    if isinstance(expr, int):
        return "INT"
    if isinstance(expr, float):
        return "FLOAT"
    return None


def _check_names(expr, params: dict, function: str):
    if isinstance(expr, dict):
        for key in ("left", "right"):
            _check_names(expr[key], params, function)
    elif _is_column(expr) and expr not in params:
        raise FunctionError(
            f"Function '{function}' uses '{expr}', which is not one of its "
            f"parameters ({', '.join(params) or 'none'}). A function body can "
            "only use its parameters: pass columns and constants in as "
            "parameters."
        )


def define(name: str, params: list, returns, body, component: bool = False) -> UserFunction:
    """Validate a definition. `params` is [(name, type_name or None), ...] and
    `returns` a type name or None. FUNCTION (component=False) needs every type;
    DEFINE COMPONENT (component=True) may leave them out."""
    if math_functions.is_builtin(name):
        raise FunctionError(
            f"'{name}' is a built-in math function and cannot be redefined. "
            "Choose another name."
        )
    typed, seen = [], {}
    for pname, ptype in params:
        if pname in seen:
            raise FunctionError(f"Function '{name}' has two parameters called '{pname}'.")
        if ptype is None and not component:
            raise FunctionError(
                f"Parameter '{pname}' of '{name}' needs a type, for example "
                f"'{pname} FLOAT'. (DEFINE COMPONENT lets you leave types out.)"
            )
        seen[pname] = None if ptype is None else normalise_type(ptype)
        typed.append((pname, seen[pname]))
    if returns is None and not component:
        raise FunctionError(
            f"Function '{name}' needs RETURNS <type> before AS. "
            "(DEFINE COMPONENT lets you leave it out.)"
        )
    returns = None if returns is None else normalise_type(returns)
    _check_names(body, seen, name)
    body_type = infer_type(body, seen)
    if (
        returns is not None
        and body_type is not None
        and (body_type == "STRING") != (returns == "STRING")
    ):
        raise FunctionError(
            f"Function '{name}' says it returns {returns}, but its body "
            f"produces {body_type}."
        )
    return UserFunction(name, tuple(typed), returns, body)


def _substitute(expr, values: dict):
    if isinstance(expr, dict):
        copy = dict(expr)
        copy["left"] = _substitute(expr["left"], values)
        copy["right"] = _substitute(expr["right"], values)
        return copy
    if _is_column(expr) and expr in values:
        return values[expr]
    return expr


def _cast(expr, to: str, label=None):
    node = {"type": "cast", "to": to, "left": expr, "right": None}
    if label:
        node["label"] = label
    return node


def _accepts(arg_type, param_type, argument, name, position) -> None:
    if arg_type is None or param_type is None:
        return
    if (arg_type == "STRING") != (param_type == "STRING"):
        raise FunctionError(
            f"Argument {position} of '{name}' must be {param_type}, "
            f"but got {arg_type}."
        )
    if param_type == "INT" and isinstance(argument, float) and not argument.is_integer():
        raise FunctionError(
            f"Argument {position} of '{name}' must be a whole number (INT), "
            f"but got {argument}."
        )


def call(function: UserFunction, arguments: list):
    """The expression tree for `function(arguments)`."""
    name = function.name
    if len(arguments) != len(function.params):
        wanted = ", ".join(f"{n} {t}" if t else n for n, t in function.params)
        raise FunctionError(
            f"Function '{name}' takes {len(function.params)} argument(s) "
            f"({wanted}), but {len(arguments)} were given."
        )
    values = {}
    for position, ((pname, ptype), argument) in enumerate(zip(function.params, arguments), 1):
        arg_type = infer_type(argument, {})
        _accepts(arg_type, ptype, argument, name, position)
        untouched = ptype is None or arg_type == ptype
        values[pname] = argument if untouched else _cast(argument, ptype)
    label = "_".join([name] + [_arith_expr_display_name(a) for a in arguments])
    return _cast(_substitute(function.body, values), function.returns, label)
