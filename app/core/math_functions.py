"""
Built-in mathematical functions usable wherever an expression is allowed:

    SELECT EXP(-0.18 * aod) AS attenuation,
           MAX(0.0, temp - 25.0) AS excess,
           SQRT(u * u + v * v) AS speed
    FROM {csv:weather.csv};

    EXP(x)   e to the power x          LN(x)    natural logarithm
    SQRT(x)  square root               ABS(x)   absolute value
    MAX(a, b)  the larger of two       MIN(a, b)  the smaller of two

They are the pieces DEFINE COMPONENT bodies are built from (physics formulas
need exponentials, logarithms and roots), and they work in plain queries too.
A call becomes a {"type": "fn", "name": ..., "left": a, "right": b} node:
`right` is None for the one-argument functions, so the node has the same
shape as every other expression node and the generic tree walkers (argument
substitution, join-alias normalisation) handle it without knowing about it.

Notes:
  * LN of a value <= 0 and SQRT of a negative value give a missing value
    (NaN) for that row instead of failing the whole query.
  * MAX and MIN with two arguments are the row-by-row functions; with a
    single column, max(price) / min(price) remain the aggregations.
"""

import numpy as np
import pandas as pd

# name -> number of arguments
ARITY = {"exp": 1, "ln": 1, "sqrt": 1, "abs": 1, "max": 2, "min": 2}

NAMES = tuple(sorted(ARITY))


def is_builtin(name: str) -> bool:
    return name.lower() in ARITY


def make_call(name: str, arguments: list) -> dict:
    """The expression node for NAME(arguments); ValueError (with a message
    meant for the person writing the query) on a wrong argument count."""
    key = name.lower()
    wanted = ARITY[key]
    if len(arguments) != wanted:
        noun = "argument" if wanted == 1 else "arguments"
        raise ValueError(
            f"{key.upper()} takes {wanted} {noun}, but {len(arguments)} were given."
        )
    return {
        "type": "fn",
        "name": key,
        "left": arguments[0],
        "right": arguments[1] if wanted == 2 else None,
    }


def _number(value, name: str):
    """A column or value as numbers; a clear error for text."""
    try:
        return pd.to_numeric(value)
    except (ValueError, TypeError):
        raise ValueError(
            f"{name.upper()} needs numbers, but it was given text that is not a number."
        ) from None


def evaluate(name: str, left, right=None):
    """Apply a built-in to a column (Series) or a single value."""
    left = _number(left, name)
    with np.errstate(invalid="ignore", divide="ignore"):
        if name == "exp":
            return np.exp(left)
        if name == "ln":
            # log(0) is -inf and log(<0) is NaN; neither is a usable result
            result = np.log(left)
            return result.where(np.isfinite(result)) if isinstance(result, pd.Series) else (
                result if np.isfinite(result) else np.nan
            )
        if name == "sqrt":
            return np.sqrt(left)
        if name == "abs":
            return np.abs(left)
        right = _number(right, name)
        if name == "max":
            return np.maximum(left, right)
        if name == "min":
            return np.minimum(left, right)
    raise ValueError(f"Unknown function {name!r}")
