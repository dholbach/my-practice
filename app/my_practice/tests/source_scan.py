"""Helpers for the guardrail tests that read the source code as a syntax tree."""

import ast


def enclosing_functions(tree: ast.AST) -> dict[int, str]:
    """Line -> name of the function it sits in (module level: "<module>")."""
    names: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for line in range(node.lineno, (node.end_lineno or node.lineno) + 1):
                names[line] = node.name
    return names
