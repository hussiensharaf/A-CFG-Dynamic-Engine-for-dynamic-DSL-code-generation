"""
User-defined functions:

    FUNCTION tax(price FLOAT, rate FLOAT) RETURNS FLOAT AS price * (1 + rate);
    SELECT tax(price, 0.14) AS total FROM {csv:orders.csv};

A function is a typed, named expression over its parameters. Definitions come
before the SELECT (like AREA definitions). A call is expanded at compile time:
the arguments take the place of the parameters in the body, so the rest of the
engine only ever sees ordinary expressions. The declared types are enforced:
arguments are converted to their parameter's type and the result to the
return type (a "cast" node in the expression tree).

Types: INT, FLOAT, STRING. A body may use the parameters, numbers, "strings",
arithmetic and calls to functions defined earlier in the same query.
"""

from dataclasses import dataclass

from app.core.query_utils import _arith_expr_display_name

TYPES = ("INT", "FLOAT", "STRING")


class FunctionError(ValueError):
    """A function definition or call that cannot be accepted."""


@dataclass(frozen=True)
class UserFunction:
    name: str
    params: tuple  # ((name, TYPE), ...)
    returns: str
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
            "only use its parameters."
        )


def define(name: str, params: list, returns: str, body) -> UserFunction:
    """Validate a definition. `params` is [(name, type_name), ...]."""
    typed, seen = [], {}
    for pname, ptype in params:
        if pname in seen:
            raise FunctionError(f"Function '{name}' has two parameters called '{pname}'.")
        seen[pname] = normalise_type(ptype)
        typed.append((pname, seen[pname]))
    returns = normalise_type(returns)
    _check_names(body, seen, name)
    body_type = infer_type(body, seen)
    if body_type is not None and (body_type == "STRING") != (returns == "STRING"):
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
    if arg_type is None:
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
        wanted = ", ".join(f"{n} {t}" for n, t in function.params)
        raise FunctionError(
            f"Function '{name}' takes {len(function.params)} argument(s) "
            f"({wanted}), but {len(arguments)} were given."
        )
    values = {}
    for position, ((pname, ptype), argument) in enumerate(zip(function.params, arguments), 1):
        arg_type = infer_type(argument, {})
        _accepts(arg_type, ptype, argument, name, position)
        values[pname] = argument if arg_type == ptype else _cast(argument, ptype)
    label = "_".join([name] + [_arith_expr_display_name(a) for a in arguments])
    return _cast(_substitute(function.body, values), function.returns, label)
