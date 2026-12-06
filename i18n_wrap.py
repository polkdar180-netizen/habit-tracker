"""Оборачивает русские строки в tr()/N_() и шаблоны ошибок (по AST, не регулярками).
Использование:  python tools/i18n_wrap.py <файл> [--ui]     (--ui: оборачивать все строки интерфейса)
Без --ui меняются только аргументы LocalizedError (ValidationError, BackupError, WeatherError, AIError).
Пропускает: docstring, сравнения, ключи словарей, аргументы startswith/replace/…, списки слов для поиска.
"""
import ast
import re
import sys

CYR = re.compile("[А-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүІіҺһ]")
ERRORS = {"ValidationError", "BackupError", "WeatherError", "AIError"}
WRAPPERS = {"tr", "N_"}
SKIP_METHODS = ("startswith", "endswith", "casefold", "lower", "replace", "split", "strip", "join", "find", "count")
SKIP_TARGETS = re.compile(r"PATTERNS|BANNED|UNITS|TOPICS|WORDS|NAMES$|LANGS")


def has_cyr(node) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and bool(CYR.search(node.value))
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.Constant) and CYR.search(v.value) for v in node.values)
    return False


def template_of(node, seg):
    """Constant/JoinedStr -> (шаблон с {0}, {1}…, [исходный код аргументов])."""
    if isinstance(node, ast.Constant):
        return node.value.replace("{", "{{").replace("}", "}}"), []
    parts, args = [], []
    for v in node.values:
        if isinstance(v, ast.Constant):
            parts.append(v.value.replace("{", "{{").replace("}", "}}"))
        else:
            code = seg(v.value)
            if code not in args:
                args.append(code)
            idx = args.index(code)
            spec = ""
            if v.format_spec is not None:
                if not all(isinstance(x, ast.Constant) for x in v.format_spec.values):
                    raise ValueError("вложенный формат")
                spec = ":" + "".join(x.value for x in v.format_spec.values)
            conv = {-1: "", 115: "!s", 114: "!r", 97: "!a"}[v.conversion]
            parts.append("{" + str(idx) + conv + spec + "}")
    return "".join(parts), args


def main(path, ui):
    src = open(path, encoding="utf-8").read()
    data = src.encode("utf-8")
    tree = ast.parse(src)
    line_start, pos = [0], 0
    for line in data.split(b"\n"):
        pos += len(line) + 1
        line_start.append(pos)
    off = lambda ln, col: line_start[ln - 1] + col
    seg = lambda n: data[off(n.lineno, n.col_offset):off(n.end_lineno, n.end_col_offset)].decode("utf-8")
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            c.parent = n
    edits, skipped = [], []

    def in_function(n):
        while n is not None:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                return True
            n = getattr(n, "parent", None)
        return False

    for n in ast.walk(tree):
        if not has_cyr(n) or isinstance(getattr(n, "parent", None), (ast.JoinedStr, ast.FormattedValue)):
            continue
        p = n.parent
        if isinstance(p, ast.Expr):                                   # docstring
            continue
        if isinstance(p, ast.Call) and isinstance(p.func, ast.Name) and p.func.id in WRAPPERS:
            continue
        # исключение (LocalizedError): заменяем только первый аргумент
        if isinstance(p, ast.Call) and isinstance(p.func, ast.Name) and p.func.id in ERRORS:
            if p.args and p.args[0] is n:
                if isinstance(n, ast.Constant):
                    continue                                   # уже шаблон (или простой текст) — не трогаем
                try:
                    tpl, args = template_of(n, seg)
                except ValueError:
                    skipped.append((n.lineno, "сложный формат")); continue
                edits.append((off(n.lineno, n.col_offset), off(n.end_lineno, n.end_col_offset),
                              ", ".join([repr(tpl)] + args)))
            continue
        if not ui:
            continue
        if isinstance(p, ast.Call) and ((isinstance(p.func, ast.Attribute) and p.func.attr in SKIP_METHODS)
                                        or (isinstance(p.func, ast.Name) and p.func.id in ("ValueError", "TypeError", "RuntimeError"))):
            continue
        st = n
        while st is not None and not isinstance(st, ast.stmt):
            st = getattr(st, "parent", None)
        if isinstance(st, (ast.Assign, ast.AnnAssign)) and isinstance(getattr(st, "parent", None), ast.Module):
            tg = st.targets[0] if isinstance(st, ast.Assign) else st.target
            if isinstance(tg, ast.Name) and SKIP_TARGETS.search(tg.id) and tg.id != "DAY_NAMES":
                continue
        # контексты, где строка — данные или логика, а не текст для пользователя
        q = n
        skip = False
        while q is not None and not isinstance(q, (ast.stmt,)):
            par = getattr(q, "parent", None)
            if isinstance(par, ast.Compare) or (isinstance(par, ast.Dict) and q in par.keys) or isinstance(par, ast.Subscript) and par.slice is q:
                skip = True
            if isinstance(par, (ast.Tuple, ast.List, ast.Set)) and isinstance(getattr(par, "parent", None), ast.Compare):
                skip = True
            q = par
        if skip:
            skipped.append((n.lineno, "логика: " + seg(n)[:40])); continue
        try:
            tpl, args = template_of(n, seg)
        except ValueError:
            skipped.append((n.lineno, "сложный формат")); continue
        fn = "tr" if in_function(n) else "N_"
        edits.append((off(n.lineno, n.col_offset), off(n.end_lineno, n.end_col_offset),
                      f"{fn}(" + ", ".join([repr(tpl)] + (args if fn == "tr" else [])) + ")"))
        if fn == "N_" and args:
            skipped.append((n.lineno, "f-строка на уровне модуля"))
    for a, b, text in sorted(edits, reverse=True):
        data = data[:a] + text.encode("utf-8") + data[b:]
    open(path, "w", encoding="utf-8").write(data.decode("utf-8"))
    print(f"{path}: изменено {len(edits)}; пропущено {len(skipped)}")
    for ln, why in skipped:
        print(f"   строка {ln}: {why}")


if __name__ == "__main__":
    main(sys.argv[1], "--ui" in sys.argv)
