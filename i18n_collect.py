"""Собирает все переводимые строки из исходников (AST): tr(), N_() и шаблоны ошибок."""
import ast, glob, os, re

SRC = os.path.join(os.path.dirname(__file__), "..", "src")
ERRORS = {"ValidationError", "BackupError", "WeatherError", "AIError"}
FIELD = re.compile(r"\{([^{}]*)\}")


def collect() -> dict:
    """{msgid: [файл:строка, ...]}"""
    found = {}
    for path in sorted(glob.glob(os.path.join(SRC, "**", "*.py"), recursive=True)):
        if path.endswith(("i18n.py",)) or os.sep + "locales" + os.sep in path:
            continue
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ({"tr", "N_"} | ERRORS) and n.args:
                a = n.args[0]
                if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.strip():
                    found.setdefault(a.value, []).append(f"{os.path.basename(path)}:{n.lineno}")
    return found


def placeholders(text: str) -> list:
    """Поля подстановки: {0}, {1:.0f} -> ['0', '1'] (с учётом экранированных скобок)."""
    clean = text.replace("{{", "").replace("}}", "")
    return sorted(m.split(":")[0].split("!")[0] for m in FIELD.findall(clean))
