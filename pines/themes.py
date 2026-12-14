"""Theme palettes for Pines' curses interface.

Themes are data, not colour escape sequences.  ncurses cannot generally set
24-bit foreground/background colours, so the RGB values are quantized to
xterm 256-colour indices (or a small palette on limited terminals).  The
original note files contain no style information.

Preferences live outside the notebook in $XDG_CONFIG_HOME/pines/config.json.
They are optional: any unsupported terminal or unwritable config directory
falls back to ordinary monochrome curses output.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

try:
    import curses
except ImportError:  # pure theme data/configuration still work without curses
    curses = None


@dataclass(frozen=True)
class Theme:
    name: str
    background: str
    foreground: str
    muted: str
    accent: str
    selection: str
    status: str
    urgent: str
    high: str
    medium: str
    low: str
    done: str


THEMES = {
    theme.name: theme for theme in (
        Theme("Solarized Dark", "#002b36", "#93a1a1", "#657b83", "#2aa198",
              "#073642", "#073642", "#dc322f", "#b58900", "#268bd2", "#859900", "#657b83"),
        Theme("Solarized Light", "#fdf6e3", "#586e75", "#93a1a1", "#268bd2",
              "#eee8d5", "#eee8d5", "#dc322f", "#b58900", "#268bd2", "#859900", "#93a1a1"),
        Theme("Gruvbox Dark", "#282828", "#ebdbb2", "#a89984", "#b8bb26",
              "#3c3836", "#3c3836", "#fb4934", "#fabd2f", "#83a598", "#b8bb26", "#928374"),
        Theme("Nord", "#2e3440", "#d8dee9", "#9ba9bd", "#88c0d0",
              "#434c5e", "#3b4252", "#bf616a", "#ebcb8b", "#81a1c1", "#a3be8c", "#7b889e"),
        Theme("PalmLeaf", "#eee7d3", "#403c30", "#7b7869", "#526b37",
              "#dcd4bc", "#dcd4bc", "#a02e24", "#8b5b20", "#426781", "#526b37", "#878477"),
        Theme("Amber CRT", "#191710", "#d4b16a", "#967d50", "#f0cd88",
              "#383022", "#383022", "#ffb35c", "#e3bd70", "#d2a256", "#bf9957", "#8b7854"),
        Theme("Phosphor Green", "#101b14", "#9cc6a0", "#71987c", "#c1e4ae",
              "#24372a", "#24372a", "#e8af91", "#c9cc88", "#8dc7be", "#82b991", "#71987c"),
        Theme("Graphite", "#202124", "#dedede", "#93989d", "#b9c9dc",
              "#3c4043", "#3c4043", "#f49a93", "#e7c58c", "#a1c4d6", "#a7c7ae", "#93989d"),
    )
}
DEFAULT_THEME = "Solarized Dark"
MATH_STYLES = ("readable", "compact")


def settings_path() -> Path:
    """The standard user config path, independent of the current notebook."""
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base).expanduser() if base else Path.home() / ".config") / "pines" / "config.json"


def load_settings(path: Path | None) -> dict:
    if path is None:
        return {}
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    return result if isinstance(result, dict) else {}


def save_settings(path: Path | None, theme: str, math_style: str) -> bool:
    """Atomically save preferences, without ever touching any notebook file."""
    if path is None:
        return True
    if theme not in THEMES or math_style not in MATH_STYLES:
        return False
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump({"theme": theme, "math_style": math_style}, file, indent=2)
            file.write("\n")
        os.replace(tmp, path)
        return True
    except OSError:
        return False
    finally:
        if tmp is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp)


def _rgb(hex_color: str) -> tuple[int, int, int]:
    return tuple(int(hex_color[index:index + 2], 16) for index in (1, 3, 5))


def _xterm_rgb(index: int) -> tuple[int, int, int]:
    if index < 16:
        return _ANSI_RGB[index]
    if index < 232:
        number = index - 16
        steps = (0, 95, 135, 175, 215, 255)
        return (steps[number // 36], steps[(number // 6) % 6], steps[number % 6])
    level = 8 + (index - 232) * 10
    return (level, level, level)


_ANSI_RGB = (
    (0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0), (0, 0, 238),
    (205, 0, 205), (0, 205, 205), (229, 229, 229), (127, 127, 127),
    (255, 0, 0), (0, 255, 0), (255, 255, 0), (92, 92, 255),
    (255, 0, 255), (0, 255, 255), (255, 255, 255),
)


def closest_index(hex_color: str, count: int) -> int:
    """Approximate a hex colour in the terminal palette without changing its RGB entries."""
    target = _rgb(hex_color)
    choices = (range(16, 256) if count >= 256 else
               range(min(16, count)) if count >= 16 else range(min(8, count)))
    return min(choices, key=lambda ix: sum((a - b) ** 2 for a, b in zip(target, _xterm_rgb(ix))))


class ThemeEngine:
    """Translate semantic roles into curses attributes; no-colour fallback.

    This class deliberately does not call init_color() or issue raw ANSI codes.
    Reprogramming a user's global terminal palette is not acceptable here.
    """

    def __init__(self, screen, config_path: Path | None = None):
        self.screen = screen
        self.config_path = config_path
        config = load_settings(config_path)
        name = config.get("theme")
        style = config.get("math_style")
        self.name = name if isinstance(name, str) and name in THEMES else DEFAULT_THEME
        self.math_style = style if style in MATH_STYLES else "readable"
        self._attrs: dict[str, int] = {}
        self.color_enabled = False
        self.set_theme(self.name)

    @property
    def theme(self) -> Theme:
        return THEMES[self.name]

    def set_theme(self, name: str) -> None:
        if name not in THEMES:
            raise ValueError(f"Unknown Pines theme: {name}")
        self.name = name
        self._apply()

    def persist(self) -> bool:
        return save_settings(self.config_path, self.name, self.math_style)

    def attr(self, role: str = "normal") -> int:
        if self.color_enabled:
            return self._attrs.get(role, self._attrs.get("normal", 0))
        if curses is None:
            return 0
        if role in ("selected", "status"):
            return curses.A_REVERSE
        if role in ("heading", "bullet", "priority_urgent", "priority_high"):
            return curses.A_BOLD
        if role in ("hint", "dim", "done"):
            return curses.A_DIM
        return curses.A_NORMAL

    def _apply(self) -> None:
        self.color_enabled = False
        self._attrs.clear()
        if curses is None:
            return
        try:
            if not curses.has_colors():
                return
            count = curses.COLORS
            pair_limit = curses.COLOR_PAIRS
            if count < 8 or pair_limit < 12:
                return
            t = self.theme
            pairs = {
                "normal": (t.foreground, t.background),
                "bullet": (t.accent, t.background),
                "heading": (t.accent, t.background),
                "hint": (t.muted, t.background),
                "dim": (t.muted, t.background),
                "done": (t.done, t.background),
                "selected": (t.foreground, t.selection),
                "status": (t.foreground, t.status),
                "priority_urgent": (t.urgent, t.background),
                "priority_high": (t.high, t.background),
                "priority_medium": (t.medium, t.background),
                "priority_low": (t.low, t.background),
                "editor": (t.foreground, t.selection),
            }
            for i, (role, (fg, bg)) in enumerate(pairs.items(), start=1):
                if i >= pair_limit:
                    break
                curses.init_pair(i, closest_index(fg, count), closest_index(bg, count))
                self._attrs[role] = curses.color_pair(i)
            self.color_enabled = len(self._attrs) == len(pairs)
            if self.color_enabled and hasattr(self.screen, "bkgd"):
                self.screen.bkgd(" ", self._attrs["normal"])
        except (curses.error, ValueError, AttributeError):
            self.color_enabled = False
            self._attrs.clear()
