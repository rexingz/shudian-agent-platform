# -*- coding: utf-8 -*-
"""终端 UI：ANSI 颜色、面板、流式输出、表格、状态行。不依赖第三方库（prompt_toolkit 仅用于输入）。"""
from __future__ import annotations

import os
import shutil
import sys
import time
import unicodedata

# ----------------------------------------------------------------------------
# 终端初始化
# ----------------------------------------------------------------------------
def init_terminal() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if os.name == "nt":
        try:
            import ctypes

            k = ctypes.windll.kernel32
            h = k.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if k.GetConsoleMode(h, ctypes.byref(mode)):
                k.SetConsoleMode(h, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        except Exception:
            os.system("")


class C:
    RESET = "\x1b[0m"
    BOLD = "\x1b[1m"
    DIM = "\x1b[2m"
    ITALIC = "\x1b[3m"
    UNDER = "\x1b[4m"
    RED = "\x1b[31m"
    GREEN = "\x1b[32m"
    YELLOW = "\x1b[33m"
    BLUE = "\x1b[34m"
    MAGENTA = "\x1b[35m"
    CYAN = "\x1b[36m"
    WHITE = "\x1b[37m"
    GRAY = "\x1b[90m"
    BRED = "\x1b[91m"
    BGREEN = "\x1b[92m"
    BYELLOW = "\x1b[93m"
    BBLUE = "\x1b[94m"
    BMAGENTA = "\x1b[95m"
    BCYAN = "\x1b[96m"
    BWHITE = "\x1b[97m"
    BG_DARK = "\x1b[48;5;236m"
    BG_CODE = "\x1b[48;5;235m"


WIDTH = 78


def term_width() -> int:
    try:
        return max(60, min(120, shutil.get_terminal_size((100, 30)).columns))
    except Exception:
        return 100


def dwidth(s: str) -> int:
    """显示宽度：中文/全角算 2。"""
    w = 0
    for ch in s:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            w += 2
        elif unicodedata.combining(ch):
            w += 0
        else:
            w += 1
    return w


def pad(s: str, width: int) -> str:
    d = width - dwidth(s)
    return s + " " * max(0, d)


def trunc(s: str, width: int) -> str:
    if dwidth(s) <= width:
        return s
    out, w = "", 0
    for ch in s:
        cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if w + cw > width - 1:
            break
        out += ch
        w += cw
    return out + "…"


def hr(ch="─", color=C.GRAY, width: int | None = None) -> str:
    return f"{color}{ch * (width or min(WIDTH, term_width()))}{C.RESET}"


def clear_line() -> None:
    sys.stdout.write("\r\x1b[2K")
    sys.stdout.flush()


def banner(cfg) -> None:
    w = min(WIDTH + 10, term_width())
    title = f" {cfg.data['platform_name']}  v{cfg.data['version']} "
    sub = "数电 · Verilog · Quartus · ModelSim · 本地千问代码模型 "
    print()
    print(f"{C.BCYAN}╔{'═' * (w - 2)}╗{C.RESET}")
    print(f"{C.BCYAN}║{C.RESET}{C.BOLD}{pad(title, w - 2)}{C.RESET}{C.BCYAN}║{C.RESET}")
    print(f"{C.BCYAN}║{C.RESET}{C.GRAY}{pad(sub, w - 2)}{C.RESET}{C.BCYAN}║{C.RESET}")
    print(f"{C.BCYAN}╚{'═' * (w - 2)}╝{C.RESET}")
    print(f"{C.GRAY}  输入 / 查看帮助    Ctrl+C 中断生成    Ctrl+D 退出{C.RESET}")
    print()


def info(msg: str) -> None:
    print(f"{C.CYAN}ℹ{C.RESET} {msg}")


def ok(msg: str) -> None:
    print(f"{C.BGREEN}✔{C.RESET} {msg}")


def warn(msg: str) -> None:
    print(f"{C.BYELLOW}⚠{C.RESET} {msg}")


def err(msg: str) -> None:
    print(f"{C.BRED}✘{C.RESET} {msg}", file=sys.stderr)


def dim(msg: str) -> None:
    print(f"{C.GRAY}{msg}{C.RESET}")


def panel_title(title: str, color: str = C.BCYAN, width: int | None = None) -> None:
    w = width or min(WIDTH, term_width())
    line = "─" * max(2, w - dwidth(title) - 4)
    print(f"\n{color}╭─ {C.BOLD}{title}{C.RESET}{color} {line}╮{C.RESET}")


def panel_close(footer: str = "", color: str = C.BCYAN, width: int | None = None) -> None:
    w = width or min(WIDTH, term_width())
    if footer:
        line = "─" * max(2, w - dwidth(footer) - 4)
        print(f"{color}╰─ {C.GRAY}{footer}{C.RESET}{color} {line}╯{C.RESET}")
    else:
        print(f"{color}╰{'─' * (w - 2)}╯{C.RESET}")


# ----------------------------------------------------------------------------
# 流式打印器：边收边打，代码块 / 标题做轻量高亮
# ----------------------------------------------------------------------------
class StreamPrinter:
    """把流式 token 输出到终端，带代码块状态机。"""

    def __init__(self, show_spinner: bool = False, prefix: str = "  "):
        self.buf: list[str] = []
        self.in_code = False
        self.code_lang = ""
        self.line_buf = ""
        self.prefix = prefix
        self.spinner = Spinner("思考中") if show_spinner else None
        self.started = False
        self.t0 = time.time()

    def start(self) -> None:
        if self.spinner:
            self.spinner.start()

    def _emit_line(self, line: str) -> None:
        if self.in_code:
            print(f"{C.BG_CODE}{C.WHITE}{line}{C.RESET}")
        else:
            print(self._style(line))

    def _style(self, line: str) -> str:
        if line.startswith("```"):
            return f"{C.GRAY}{line}{C.RESET}"
        if line.startswith("#"):
            return f"{C.BOLD}{C.BCYAN}{line}{C.RESET}"
        if line.startswith(("【", "步骤", "##")):
            return f"{C.BOLD}{C.BYELLOW}{line}{C.RESET}"
        return line

    def feed(self, text: str) -> None:
        if not text:
            return
        if self.spinner and not self.started:
            self.spinner.stop()
            self.started = True
        self.buf.append(text)
        self.line_buf += text
        while "\n" in self.line_buf:
            line, self.line_buf = self.line_buf.split("\n", 1)
            if line.strip().startswith("```"):
                if self.in_code:
                    self.in_code = False
                else:
                    self.in_code = True
            self._emit_line(line)
            sys.stdout.flush()

    def finish(self) -> str:
        if self.spinner:
            self.spinner.stop()
        if self.line_buf:
            self._emit_line(self.line_buf)
            self.line_buf = ""
        text = "".join(self.buf)
        if not self.started:
            # 没有流式输出
            print(self._style(text))
        sys.stdout.flush()
        return text


class Spinner:
    FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def __init__(self, label: str = "处理中"):
        self.label = label
        self._stop = False
        self._thread = None

    def _enabled(self) -> bool:
        try:
            return sys.stdout.isatty()
        except Exception:
            return False

    def _run(self) -> None:
        import threading

        i = 0
        while not self._stop:
            sys.stdout.write(f"\r{C.CYAN}{self.FRAMES[i % len(self.FRAMES)]}{C.RESET} {self.label}… ")
            sys.stdout.flush()
            i += 1
            time.sleep(0.08)

    def start(self) -> None:
        import threading

        if not self._enabled():
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop = True
        if self._thread:
            self._thread.join(timeout=0.5)
            sys.stdout.write("\r\x1b[2K")
            sys.stdout.flush()


# ----------------------------------------------------------------------------
# 简单表格
# ----------------------------------------------------------------------------
def table(headers: list[str], rows: list[list[str]], color: str = C.BCYAN) -> None:
    widths = [dwidth(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            if i < len(widths):
                widths[i] = max(widths[i], dwidth(cell))
    print(f"{color}  " + "  ".join(pad(h, widths[i]) for i, h in enumerate(headers)) + C.RESET)
    print(f"{C.GRAY}  " + "  ".join("─" * w for w in widths) + C.RESET)
    for row in rows:
        print("  " + "  ".join(pad(c, widths[i]) for i, c in enumerate(row)))


def wrap(text: str, width: int | None = None, indent: str = "") -> str:
    """按显示宽度换行（中文安全）。"""
    limit = (width or min(WIDTH, term_width())) - dwidth(indent)
    lines: list[str] = []
    for raw in text.splitlines():
        if dwidth(raw) <= limit:
            lines.append(raw)
            continue
        cur, w = "", 0
        for ch in raw:
            cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
            if w + cw > limit:
                lines.append(cur)
                cur, w = "", 0
            cur += ch
            w += cw
        lines.append(cur)
    return "\n".join(indent + l for l in lines)
