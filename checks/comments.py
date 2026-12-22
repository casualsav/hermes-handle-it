"""Refuse comments that restate the code, tell its history, divide a file, keep old code or excuse a problem.

usage: python3 checks/comments.py    -> each bad comment and what to do about it, exit 1 if there are any

Python is read in full, docstrings included. In the other languages only whole-line comments are read, since telling a
trailing one from a quoted mark takes a parser.
"""
import ast
import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOR_TOOLS = re.compile(r"!|\s*(noqa|type:|pragma|fmt:|ruff:|pylint:|shellcheck )")
LINK = re.compile(r"https?://")
BANNER = re.compile(r"([-=*~#_])\1{2,}")
EXCUSE = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b|(?i:\b(work-?arounds?|work(s|ing)? around|for now|temporar(y|ily)(?! (file|folder|director))|hacky|"
                    r"quick fix|band-?aid)\b)")
HISTORY = re.compile(r"(?i)\b(it|this|that|these|they|we|which|there) used to\b|\b(no longer|previously|formerly)\b|"
                     r"\b(was|were|been) (added|changed|moved|removed|renamed|replaced|rewritten)\b|"
                     r"\b(as requested|(in|per) the (brief|owner|review))\b|\b(ask|issue|PR|task|ticket) ?#?\d+\b")
MARKS = {".sh": "#", ".yml": "#", ".yaml": "#", ".js": "//"}
STOPWORDS = set("a an and are as at be by each every for from in into is it its of on or per that the then this to we "
                "with get set".split())

ADVICE = {
    "excuse": "it excuses a problem. Fix the cause so the comment has nothing to explain; if the cause is in someone "
              "else's code, link to the report of it",
    "history": "it tells what changed or who asked. That goes in the commit message; keep only what is true of the code",
    "banner": "it is a divider. If the file needs sections, give each its own function or file",
    "dead code": "it is commented-out code. Delete it; git keeps the old version",
    "restates": "it repeats the code beside it. Delete it, or rename what it had to explain",
}


def is_code(text):
    try:
        body = ast.parse(text.strip()).body
    except SyntaxError:
        return False
    for node in body:
        if isinstance(node, ast.AnnAssign) and node.value is None:   # "note: something" parses as an annotation
            continue
        if not isinstance(node, ast.Expr):   # "return early" and "continue" parse too: words alone are prose
            return isinstance(node, (ast.Import, ast.ImportFrom)) or re.search(r"[^\w\s]", text) is not None
        if isinstance(node.value, ast.Call) and re.search(r"\w\(", text):   # prose puts a space before a bracket
            return True
    return False


def restates(text, code):
    words = [w for w in re.findall(r"[a-z]+", text.lower()) if w not in STOPWORDS]
    names = [n.lower() for n in re.findall(r"[A-Z]?[a-z]+|[A-Z]+", code)]
    if not words or re.search(r"\d", text):
        return False
    return all(any(w == n or min(len(w), len(n)) >= 4 and (w.startswith(n) or n.startswith(w)) for n in names)
               for w in words)


def python_comments(source):
    """(line, comment, the code it sits on) for each comment, joining the lines of one block; code is None in a docstring."""
    lines = source.splitlines()
    blocks = []
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type != tokenize.COMMENT or FOR_TOOLS.match(tok.string[1:]):
            continue
        row, before, text = tok.start[0], tok.line[:tok.start[1]], tok.string[1:]
        if not before.strip() and blocks and blocks[-1][3] and blocks[-1][1] == row - 1:
            blocks[-1][1:3] = [row, blocks[-1][2] + "\n" + text]
        else:
            blocks.append([row, row, text, not before.strip(), before])
    for first, last, text, own_line, before in blocks:
        yield first, text, (lines[last] if last < len(lines) else "") if own_line else before
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node, clean=False)
            if doc:
                yield node.body[0].lineno, doc, None


def whole_line_comments(source, mark):
    lines = source.splitlines()
    for i, line in enumerate(lines):
        text = line.strip()
        if text.startswith(mark) and not FOR_TOOLS.match(text[len(mark):]):
            yield i + 1, text[len(mark):], lines[i + 1] if i + 1 < len(lines) else ""


def fault(text, code, python=True):
    """The kind of bad comment this is, or None."""
    if EXCUSE.search(text) and not LINK.search(text):
        return "excuse"
    if HISTORY.search(text):
        return "history"
    if code is None:
        return None
    if BANNER.search(text):
        return "banner"
    if python and any(is_code(line) for line in text.splitlines()):
        return "dead code"
    return "restates" if restates(text, code) else None


def scan(name, source):
    python = name.endswith(".py")
    for line, text, code in python_comments(source) if python else whole_line_comments(source, MARKS[Path(name).suffix]):
        kind = fault(text, code, python)
        if kind:
            yield line, kind, " ".join(text.split())[:90]


def main():
    listed = subprocess.run(["git", "ls-files", "-z", "-co", "--exclude-standard", "*.py", *(f"*{s}" for s in MARKS)], cwd=ROOT, check=True,
                            capture_output=True, text=True).stdout.split("\0")
    names = [n for n in listed if n and (ROOT / n).exists()]
    if not names:
        sys.exit("comment check: git lists no source files, so nothing was checked")
    bad = [(n, *f) for n in names for f in scan(n, (ROOT / n).read_text(encoding="utf-8"))]
    for name, line, kind, text in bad:
        print(f"{name}:{line}: {kind}: \"{text}\"\n    {ADVICE[kind]}.")
    print(f"comment check: {len(bad)} bad in {len(names)} files")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
