import re
import sys
import ply.lex as plylex
import ply.yacc as plyyacc
from app.compiler.lex import *
from app.compiler.yacc import *

lexer = plylex.lex(reflags=re.IGNORECASE)
parser = plyyacc.yacc()


def _load_standard_components():
    """Compile the standard components (app.core.standard_components) with
    the parser itself and keep them for every later query."""
    import app.compiler.yacc as yacc_module
    from app.core import standard_components

    lexer.lineno = 1
    lexer.input(standard_components.SOURCE)
    lexer.lineno = 1
    parser.parse(standard_components.SOURCE, lexer=lexer)
    yacc_module.STANDARD_FUNCTIONS = dict(parser.functions)


_load_standard_components()

if __name__ == "__main__":
    if len(sys.argv) == 0 or sys.argv[0] == "yacc":
        while True:
            s = input("query> ")
            if not s:
                break
            s = s.lower()
            result = parser.parse(s)

    elif sys.argv[0] == "lex":
        while True:
            s = input("query> ")
            if not s:
                break
            s = s.lower()
            lexer.input(s)
            print("=======Tokens=======")
            while True:
                tok = lexer.token()
                if not tok:
                    break
                print("\t", tok.value, "\t:\t", tok.type, sep="")
            print("====================")
