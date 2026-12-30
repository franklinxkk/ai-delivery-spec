"""Small standard-library CLI helpers; no business decisions or dependencies."""
from __future__ import annotations
import os
from pathlib import Path
import shlex
import sys


QUERY_TRUTH_HELP = (
    "退出码 0 只表示已写出切片。先看 closure.status，partial 时按 closure.gaps 查缺口。"
    "即使为 complete，closure.unverified_external_refs 仍需查原件。"
)


def validation_environment() -> dict[str, str]:
    """Keep local tool discovery, system libraries and temporary storage available to validators."""
    names = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL",
             "LC_CTYPE", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")
    env = {name: os.environ[name] for name in names if name in os.environ}
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def output_conflicts(output: Path, *sources: Path | None) -> bool:
    """Return whether a proposed output would replace a supplied source file."""
    target = output.resolve()
    for source in sources:
        if source is None:
            continue
        if target == source.resolve():
            return True
        if target.exists() and source.exists() and target.samefile(source):
            return True
    return False


class InputReadError(OSError):
    """A recoverable artifact input failure, distinct from a product finding."""

    def __init__(self, path: Path, code: str, detail: str):
        self.path = path.resolve()
        self.code = code
        self.detail = detail
        super().__init__(f"{self.path}: {detail}")


def read_utf8_input(path: Path) -> str:
    """Read a text artifact without guessing encodings or converting originals."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise InputReadError(path, "GATE-INPUT-READ", str(exc)) from exc
    binary_suffixes = {".docx", ".docm", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".pdf", ".zip"}
    if path.suffix.casefold() in binary_suffixes or raw.startswith((b"PK\x03\x04", b"%PDF-", b"\xd0\xcf\x11\xe0")):
        raise InputReadError(path, "GATE-INPUT-FORMAT", "Binary/office input is not a supported text artifact")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise InputReadError(path, "GATE-INPUT-ENCODING", f"Not UTF-8 text (byte offset {exc.start})") from exc
    if "\x00" in text:
        raise InputReadError(path, "GATE-INPUT-ENCODING", "NUL bytes indicate binary or non-UTF-8 text")
    # Match Path.read_text's universal-newline behavior used by existing hashes.
    return text.replace("\r\n", "\n").replace("\r", "\n")


def shell_command(parts) -> str:
    values = [str(value) for value in parts]
    if os.name == "nt":
        return "& " + " ".join("'" + value.replace("'", "''") + "'" for value in values)
    return shlex.join(values)


def dependency_message(missing: str, english: bool = False) -> str:
    command = shell_command([sys.executable, "-m", "pip", "install", "-r", Path(__file__).resolve().parent / "requirements.txt"])
    return (f"Missing runtime dependency {missing}. Run: " if english else f"缺少运行依赖 {missing}。请在当前解释器安装：") + command


def input_error_detail(exc, line_offset: int = 0) -> str:
    mark = getattr(exc, "problem_mark", None)
    if mark:
        return f"YAML syntax: line {mark.line + 1 + line_offset}, column {mark.column + 1}"
    return str(exc)


def run_cli(main) -> int:
    try:
        return main()
    except Exception as exc:
        # Do not hide implementation defects behind an input diagnosis.
        if not isinstance(exc, (OSError, UnicodeError, ValueError)) and not type(exc).__module__.startswith("yaml"):
            raise
        inputs = " ".join(sys.argv[1:])
        english = "en-US" in sys.argv
        label = "Input could not be read/validated" if english else "输入无法读取或校验"
        next_step = "Check the named path, UTF-8 encoding and syntax, then rerun; no output was accepted." if english else "检查所示路径、UTF-8 编码及语法后重跑；本次未形成有效产物。"
        detail = input_error_detail(exc)
        print(f"BLOCKED INPUT-ERROR: {label}: {inputs}\n{detail}\n{next_step}", file=sys.stderr)
        return 2
