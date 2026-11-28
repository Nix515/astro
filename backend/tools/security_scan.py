from __future__ import annotations

import ast
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"

SECRET_PATTERNS = (
    ("possible_api_key", re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[=:]\s*[\"'][^\"']{12,}[\"']")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
)
PY_DANGEROUS = (
    ("eval", re.compile(r"\beval\s*\(")),
    ("exec", re.compile(r"\bexec\s*\(")),
    ("shell_true", re.compile(r"shell\s*=\s*True")),
)
SQL_COMMAND = re.compile(r"^\s*(?:SELECT|INSERT|UPDATE|DELETE|REPLACE|CREATE|ALTER|DROP)\b", re.I)


def scan_python(path: Path) -> list[dict]:
    findings = []
    source = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        findings.append({"severity": "critical", "file": str(path.relative_to(ROOT)), "line": error.lineno or 1,
                         "rule": "python_syntax", "detail": error.msg})
        return findings
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in {"execute", "executemany"} or not node.args:
            continue
        statement = node.args[0]
        dynamic = isinstance(statement, (ast.JoinedStr, ast.BinOp)) or (
            isinstance(statement, ast.Call)
            and isinstance(statement.func, ast.Attribute)
            and statement.func.attr in {"format", "format_map"}
        )
        if dynamic:
            findings.append({"severity": "high", "file": str(path.relative_to(ROOT)),
                             "line": node.lineno, "rule": "dynamic_sql",
                             "detail": "SQL statement is dynamically constructed; use placeholders"})
    for line_number, line in enumerate(source.splitlines(), 1):
        for rule, pattern in PY_DANGEROUS:
            if pattern.search(line):
                findings.append({"severity": "high", "file": str(path.relative_to(ROOT)), "line": line_number,
                                 "rule": rule, "detail": "Dangerous dynamic execution detected"})
        for rule, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                findings.append({"severity": "critical", "file": str(path.relative_to(ROOT)), "line": line_number,
                                 "rule": rule, "detail": "Possible embedded secret"})
    return findings


def scan_generic(path: Path) -> list[dict]:
    findings = []
    source = path.read_text(encoding="utf-8", errors="replace")
    for line_number, line in enumerate(source.splitlines(), 1):
        for rule, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                findings.append({"severity": "critical", "file": str(path.relative_to(ROOT)), "line": line_number,
                                 "rule": rule, "detail": "Possible embedded secret"})
    return findings


def run_scan() -> list[dict]:
    findings = []
    for base in (BACKEND, FRONTEND):
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or any(part in {"build", "target", "node_modules", ".dart_tool", "__pycache__"} for part in path.parts):
                continue
            suffix = path.suffix.lower()
            if suffix == ".py":
                findings.extend(scan_python(path))
            elif suffix in {".dart", ".rs", ".js", ".ts", ".yaml", ".yml", ".env", ".toml", ".json"}:
                findings.extend(scan_generic(path))
    return findings


if __name__ == "__main__":
    from astro.store import SQLiteStore

    database = Path(sys.argv[1]) if len(sys.argv) > 1 else BACKEND / "data" / "astro.sqlite3"
    findings = run_scan()
    SQLiteStore(database).replace_code_findings(findings)
    print(f"Security scan complete: {len(findings)} finding(s)")
