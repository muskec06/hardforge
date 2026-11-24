"""Minimal, lossless-enough S-expression parser/serializer for KiCad files
(.kicad_sch, .kicad_pcb, .net in kicadsexpr format)."""
from __future__ import annotations

from typing import Iterator, Union

Atom = str
SExpr = Union[Atom, list]


class Sym(str):
    """Unquoted symbol (vs. quoted string)."""


def tokenize(text: str) -> Iterator[str | tuple[str, str]]:
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n":
            i += 1
        elif c in "()":
            yield c
            i += 1
        elif c == '"':
            j, buf = i + 1, []
            while j < n and text[j] != '"':
                if text[j] == "\\" and j + 1 < n:
                    nxt = text[j + 1]
                    buf.append({"n": "\n", "t": "\t", '"': '"', "\\": "\\"}.get(nxt, nxt))
                    j += 2
                else:
                    buf.append(text[j])
                    j += 1
            yield ("str", "".join(buf))
            i = j + 1
        else:
            j = i
            while j < n and text[j] not in ' \t\r\n()"':
                j += 1
            yield ("sym", text[i:j])
            i = j


def parse(text: str) -> SExpr:
    stack: list[list] = [[]]
    for tok in tokenize(text):
        if tok == "(":
            stack.append([])
        elif tok == ")":
            if len(stack) < 2:
                raise ValueError("unbalanced ')'")
            done = stack.pop()
            stack[-1].append(done)
        else:
            kind, val = tok
            stack[-1].append(Sym(val) if kind == "sym" else val)
    if len(stack) != 1:
        raise ValueError("unbalanced '('")
    top = stack[0]
    return top[0] if len(top) == 1 else top


def dumps(expr: SExpr, indent: int = 0) -> str:
    pad = "  " * indent
    if not isinstance(expr, list):
        if isinstance(expr, Sym):
            return str(expr)
        if isinstance(expr, (int, float)) and not isinstance(expr, bool):
            return str(expr)
        s = str(expr).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{s}"'
    if all(not isinstance(e, list) for e in expr):
        return pad + "(" + " ".join(dumps(e) for e in expr) + ")"
    head = [e for e in expr if not isinstance(e, list)]
    out = pad + "(" + " ".join(dumps(e) for e in head)
    for e in expr:
        if isinstance(e, list):
            out += "\n" + dumps(e, indent + 1)
    return out + "\n" + pad + ")"


# ---- helpers ------------------------------------------------------------
def head(e: SExpr) -> str | None:
    return str(e[0]) if isinstance(e, list) and e else None


def children(e: SExpr, name: str) -> list[list]:
    return [c for c in e[1:] if isinstance(c, list) and head(c) == name] if isinstance(e, list) else []


def child(e: SExpr, name: str) -> list | None:
    c = children(e, name)
    return c[0] if c else None


def value(e: SExpr, name: str, default: str = "") -> str:
    c = child(e, name)
    return str(c[1]) if c is not None and len(c) > 1 else default
