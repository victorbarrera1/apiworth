"""Render docs/demo.gif by running real apiworth commands on a synthetic chat history.

Usage:  pip install pillow && python scripts/demo_gif.py

The history is built by scripts/demo_exports.py (six months of a fictional person
using ChatGPT, Claude, Gemini, Claude Code and Codex). Nothing here is real data.
"""

from __future__ import annotations

import importlib.util
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

MODULE = "apiworth"
DEMO = [
    ("apiworth exports --since 2026-09-01", 8000),
    ("apiworth prices", 3500),
]
WIDTH, HEIGHT = 1180, 780
MARGIN, LINE, SIZE = 22, 21, 15
BG, FG, PROMPT, GREY = (24, 26, 33), (230, 232, 238), (126, 211, 133), (140, 146, 160)
RED, YELLOW, GREEN, CYAN = (240, 113, 120), (229, 192, 123), (126, 211, 133), (120, 200, 230)
FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/Library/Fonts/Menlo.ttc",
    "C:/Windows/Fonts/consola.ttf",
]
ROOT = Path(__file__).resolve().parent.parent


def font() -> ImageFont.FreeTypeFont:
    for path in FONTS:
        if Path(path).exists():
            return ImageFont.truetype(path, SIZE)
    return ImageFont.load_default()


def build_exports(dest: Path) -> None:
    spec = importlib.util.spec_from_file_location("demo_exports", ROOT / "scripts" / "demo_exports.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.build(dest / "exports")


def run(cwd: Path, command: str) -> list[str]:
    args = shlex.split(command)
    args = [sys.executable, "-m", MODULE, *args[1:]]
    env = {**os.environ, "NO_COLOR": "1", "COLUMNS": "110", "PYTHONPATH": str(ROOT / "src")}
    env.pop("FORCE_COLOR", None)
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, env=env, encoding="utf-8")
    return (result.stdout + result.stderr).rstrip("\n").splitlines()


COLOR_RULES = [
    (lambda s: s.startswith("apiworth ·"), GREEN),
    (lambda s: "◀" in s, YELLOW),
    (lambda s: "save you" in s, GREEN),
    (lambda s: "close:" in s or "cheaper than the API" in s, YELLOW),
    (lambda s: s.startswith(("ChatGPT", "Claude", "Gemini", "The same")), FG),
    (lambda s: s.startswith(("  month", "Estimates", "  Most", "  ChatGPT:", "  Claude:")), GREY),
    (lambda s: s.startswith("  20"), CYAN),
]


def color(line: str) -> tuple[int, int, int]:
    for needle, col in COLOR_RULES:
        if needle(line):
            return col
    return FG


def frame(lines: list[tuple[str, tuple]], fnt, cursor: bool) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(img)
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        draw.ellipse((MARGIN + i * 22, 12, MARGIN + i * 22 + 12, 24), fill=c)
    visible = lines[: (HEIGHT - 50) // LINE]
    y = 44
    for text, col in visible:
        if text.startswith("$ "):
            draw.text((MARGIN, y), "$", font=fnt, fill=PROMPT)
            draw.text((MARGIN + 20, y), text[2:], font=fnt, fill=FG)
        else:
            draw.text((MARGIN, y), text, font=fnt, fill=col)
        y += LINE
    if cursor and visible:
        last = visible[-1][0]
        x = MARGIN + (fnt.getlength(last[2:]) + 20 if last.startswith("$ ") else 0)
        draw.rectangle((x + 2, y - LINE + 3, x + 11, y - 3), fill=GREY)
    return img


def main(commands: list[str]) -> None:
    fnt = font()
    frames: list[Image.Image] = []
    durations: list[int] = []
    screen: list[tuple[str, tuple]] = []

    def add(cursor: bool, ms: int) -> None:
        frames.append(frame(screen, fnt, cursor))
        durations.append(ms)

    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        build_exports(cwd)
        for command, pause in commands:
            output = run(cwd, command)
            screen.append(("$ ", FG))
            add(True, 500)
            for i in range(2, len(command) + 1, 3):
                screen[-1] = ("$ " + command[:i], FG)
                add(True, 45)
            screen[-1] = ("$ " + command, FG)
            add(True, 400)
            for start in range(0, len(output), 4):  # reveal the output a few lines at a time
                screen.extend((line, color(line)) for line in output[start : start + 4])
                add(False, 90)
            screen.append(("", FG))
            add(False, pause)
            screen.clear()
    screen.append(("$ ", FG))
    add(True, 1200)

    target = ROOT / "docs" / "demo.gif"
    target.parent.mkdir(exist_ok=True)
    palette = [f.quantize(colors=32, method=Image.Quantize.MEDIANCUT) for f in frames]
    palette[0].save(target, save_all=True, append_images=palette[1:], duration=durations, loop=0, optimize=True)
    print(f"{target} ({target.stat().st_size // 1024} KB, {len(frames)} frames)")


if __name__ == "__main__":
    main([(c, 3500) for c in sys.argv[1:]] or DEMO)
