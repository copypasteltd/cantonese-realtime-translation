"""Narrow lexical check, NOT a native parser/compiler/type checker.

Find physical newlines or EOF inside ordinary quoted literals, ignoring comments
and explicitly multiline/verbatim literals. String-interpolation expressions are
not interpreted. Successful scan is only absence of these lexical signs.
"""
from __future__ import annotations


def check_literals(text: str, suffix: str):
    if suffix not in {".cs", ".swift", ".kt"}:
        return []
    issues = []
    state = "code"
    opening_line = line = 1
    quote = '"'
    index = 0
    block_depth = 0
    while index < len(text):
        char = text[index]
        pair = text[index:index + 2]
        triple = text[index:index + 3]
        if state == "line_comment":
            if char in "\r\n":
                state = "code"
        elif state == "block_comment":
            if pair == "/*" and suffix in {".swift", ".kt"}:
                block_depth += 1; index += 2; continue
            if pair == "*/":
                block_depth -= 1; index += 2
                if block_depth == 0:
                    state = "code"
                continue
        elif state == "multiline":
            if triple == '"""':
                state = "code"; index += 3; continue
        elif state == "verbatim":
            if pair == '""':
                index += 2; continue
            if char == '"':
                state = "code"
        elif state in {"string", "char"}:
            if char in "\r\n":
                issues.append({"line": opening_line, "code": "physical_newline_in_regular_literal"})
                # Recover at this line; report is diagnostic rather than a second parser.
                state = "code"
            elif char == "\\":
                if index + 1 < len(text) and text[index + 1] not in "\r\n":
                    index += 2; continue
            elif char == quote:
                state = "code"
        else:
            if pair == "//":
                state = "line_comment"; index += 2; continue
            if pair == "/*":
                state = "block_comment"; block_depth = 1; index += 2; continue
            if triple == '"""':
                state = "multiline"; index += 3; continue
            if suffix == ".cs" and char == '@' and text[index + 1:index + 2] == '"':
                state = "verbatim"; index += 2; continue
            if char == '"' or (char == "'" and suffix in {".cs", ".kt"}):
                state = "string" if char == '"' else "char"
                quote = char; opening_line = line
        if char == "\n":
            line += 1
        index += 1
    if state in {"string", "char"}:
        issues.append({"line": opening_line, "code": "unclosed_regular_literal"})
    return issues
