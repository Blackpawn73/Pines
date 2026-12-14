r"""LaTeX mathematics in node text, shown as Unicode.

The file and the editor always hold the LaTeX source; this module only
computes what the outline *shows*. It is pure (no curses, no tree, no I/O)
and treats notes as data: nothing in a note is ever executed, expanded or
looked up outside the tables below.

    >>> render_math(r"Einstein: $E = mc^2$, so $\frac{a+b}{c+d} \ne a+b/c+d$")
    'Einstein: E = mc², so (a+b)/(c+d) ≠ a + b/c + d'

Delimiters (find_math)
----------------------
A node can hold several spans; a span never crosses into another node.

* ``\(...\)`` inline math. Unambiguous: recommended wherever a dollar sign
  could also be a price.
* ``$$...$$`` display math, shown on the node's one line like inline math.
  A run of exactly two dollars is always this delimiter, never two inline
  ones, and runs of three or more dollars are plain text.
* ``$...$`` inline math, under the rule Pandoc uses for prices: the opening
  ``$`` must be followed by a non-space, and the closing ``$`` must follow a
  non-space and must not be followed by a digit. The closing ``$`` is the
  next unescaped dollar after the opening one; if that one does not qualify,
  the opening ``$`` is plain text. So ``Costs $5 and $10`` stays as it is.
* A ``$`` or ``\(`` preceded by an odd number of backslashes is escaped and
  not a delimiter; after an even number (``\\$``) it is one.
* Spans with nothing but white space inside are not math.

Grammar (latex_to_unicode)
--------------------------
A restricted recursive-descent parser over this subset of TeX math::

    math      = { item } ;                          white space is ignored
    item      = atom [ scripts ] | scripts | spacing | style ;
    scripts   = [ "'"... ] ( "^" arg | "_" arg ) ... ;   one ^ and one _ at most
    arg       = "{" math "}" | character | symbol ;     a single token, as in TeX
    atom      = character | number | symbol | function | "{" math "}"
              | "\frac" arg arg | "\sqrt" [ "[" 2|3|4 "]" ] arg
              | accent arg | "\mathbf" letters | "\mathbb" letters
              | "\mathcal" capitals | "\mathrm" arg | "\text" "{" plain "}"
              | "\operatorname" letters | "\left" delim math "\right" delim
              | "\big"... delim | "\bra" arg | "\ket" arg | "\braket" "{" a "|" b "}" ;

The symbol tables below list every supported command. Anything else (an
unknown macro, an environment, ``&``, ``#``, ``%``, ``\\``, unbalanced braces,
a double superscript, an accent over several symbols, a root of index other
than 2, 3 or 4) raises Unsupported, and render_math then shows that span as
its raw source, delimiters included.

Rendering
---------
* Atoms get TeX's classes (ordinary, operator, binary, relation, opening,
  closing, punctuation, inner) and TeX's spacing between them, so
  ``E=mc^2`` and ``E = mc^2`` both show as ``E = mc²``. Source spaces are
  ignored, as TeX ignores them; ``\,``, ``\;``, ``\quad`` and ``~`` add space.
  Fraction parts and scripts are set tight, as in inline TeX.
* Scripts use Unicode super/subscript characters when *every* character of
  the script has one; otherwise ``^(...)`` or ``_(...)``.
* ``\frac{a}{b}`` is ``a/b``. Parentheses go around a numerator unless it
  is one symbol, a number, a scripted symbol, an enclosed group, a root or a
  product of such; around a denominator unless it is one of those but not a
  product (``h/(2π)``). ``d`` or ``∂`` followed by one symbol counts as one
  unit (``∂²ϕ/∂x²``). A fraction is itself put in parentheses unless an
  operator, relation, delimiter or punctuation separates it from its
  neighbours (``−(ρ/ϵ)``, ``qDₙ(dn/dx)``).
* ``\sqrt`` puts parentheses around anything but a symbol, number, enclosed
  group or root. Accents are combining characters on a single symbol.
"""

from __future__ import annotations

import codecs
import functools
import re
import unicodedata
from dataclasses import dataclass
from typing import Callable

__all__ = ["MathSpan", "Unsupported", "find_math", "latex_to_unicode", "render_math"]

MAX_TEXT = 4000  # longer node texts are shown raw (one screen row shows far less)
MAX_SOURCE = 1000  # longer math spans are shown raw
MAX_DEPTH = 20  # deeper nesting of groups, fractions and scripts is shown raw
CACHE_SIZE = 512  # rendered node texts kept (keyed by text and terminal encoding)


class Unsupported(ValueError):
    """LaTeX outside the supported subset, or malformed: show the source."""


# -- finding math in text ------------------------------------------------------


@dataclass(frozen=True)
class MathSpan:
    """One math span of a text: text[start:end], delimiters included."""

    start: int
    end: int
    delimiter: str  # "$", "$$" or "\\("

    def source(self, text: str) -> str:
        """The LaTeX between the delimiters."""
        width = 1 if self.delimiter == "$" else 2
        return text[self.start + width:self.end - width]


@dataclass(frozen=True)
class _Token:
    start: int
    end: int
    kind: str  # "$", "$$", "$$$" (three or more), "\\(" or "\\)"


def _delimiters(text: str) -> list[_Token]:
    """Unescaped dollar runs and \\( \\) in text, left to right."""
    tokens, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            j = i
            while j < n and text[j] == "\\":
                j += 1
            if (j - i) % 2 and j < n:  # an odd run escapes the next character
                if text[j] in "()":
                    tokens.append(_Token(j - 1, j + 1, "\\" + text[j]))
                i = j + 1
            else:
                i = j
        elif c == "$":
            j = i
            while j < n and text[j] == "$":
                j += 1
            tokens.append(_Token(i, j, "$" * min(j - i, 3)))
            i = j
        else:
            i += 1
    return tokens


def _next_index(tokens: list[_Token], kinds: tuple[str, ...]) -> list[int]:
    """For each token, the index of the next later token of one of these kinds."""
    result, following = [-1] * len(tokens), -1
    for k in range(len(tokens) - 1, -1, -1):
        result[k] = following
        if tokens[k].kind in kinds:
            following = k
    return result


def find_math(text: str) -> list[MathSpan]:
    """The math spans of one node's text, by the rules in the module docstring."""
    tokens = _delimiters(text)
    next_dollar = _next_index(tokens, ("$", "$$", "$$$"))
    next_double = _next_index(tokens, ("$$",))
    next_paren = _next_index(tokens, ("\\(", "\\)"))
    spans, k = [], 0
    while k < len(tokens):
        token = tokens[k]
        close = -1
        if token.kind == "$$":
            m = next_double[k]
            if m >= 0 and text[token.end:tokens[m].start].strip():
                close = m
        elif token.kind == "$" and token.end < len(text) and not text[token.end].isspace():
            m = next_dollar[k]
            if m >= 0 and tokens[m].kind == "$" and _closes(text, tokens[m].start):
                close = m
        elif token.kind == "\\(":
            m = next_paren[k]
            if m >= 0 and tokens[m].kind == "\\)" and text[token.end:tokens[m].start].strip():
                close = m
        if close < 0:
            k += 1  # plain text; a later token may still open a span
        else:
            spans.append(MathSpan(token.start, tokens[close].end, token.kind))
            k = close + 1
    return spans


def _closes(text: str, at: int) -> bool:
    """Whether the single $ at `at` can close inline math (Pandoc's rule)."""
    return not text[at - 1].isspace() and text[at + 1:at + 2] not in tuple("0123456789")


# -- rendering a whole node text -------------------------------------------------


def render_math(text: str, encoding: str | None = None, *, style: str = "compact") -> str:
    """`text` with every supported math span replaced by its Unicode rendering.

    ``style="readable"`` uses full-height ^ and _ script markers rather than
    tiny Unicode super/subscript characters; ``compact`` keeps legacy output.

    Text outside the spans is returned unchanged. A span stays as its raw
    source when its LaTeX is unsupported or malformed, when it is too long or
    too deeply nested, or when `encoding` (the terminal's) cannot represent
    the rendering. Results are cached, keyed by text and encoding.
    """
    if style not in ("compact", "readable"):
        raise ValueError(f"Unknown math style: {style}")
    if ("$" not in text and "\\(" not in text) or len(text) > MAX_TEXT:
        return text
    if encoding:
        try:
            encoding = codecs.lookup(encoding).name
        except LookupError:
            encoding = "ascii"  # an unknown encoding: assume the least
    return _render_cached(text, encoding or "", style)


@functools.lru_cache(maxsize=CACHE_SIZE)
def _render_cached(text: str, encoding: str, style: str) -> str:
    parts, done = [], 0
    for span in find_math(text):
        parts.append(text[done:span.start])
        parts.append(_render_span(text, span, encoding, style))
        done = span.end
    parts.append(text[done:])
    return "".join(parts)


cache_info = _render_cached.cache_info
cache_clear = _render_cached.cache_clear


def _render_span(text: str, span: MathSpan, encoding: str, style: str) -> str:
    raw = text[span.start:span.end]
    try:
        shown = latex_to_unicode(span.source(text), style=style)
    except Unsupported:
        return raw
    except Exception:  # a renderer bug must not take the editor down: show the source
        return raw
    if encoding:
        try:
            shown.encode(encoding)
        except UnicodeEncodeError:  # e.g. Greek on a Latin-1 terminal
            return raw
    return shown


def latex_to_unicode(source: str, *, style: str = "compact") -> str:
    """Render the LaTeX between math delimiters; raises Unsupported."""
    if style not in ("compact", "readable"):
        raise ValueError(f"Unknown math style: {style}")
    if len(source) > MAX_SOURCE:
        raise Unsupported("formula too long")
    box = _Parser(source, readable=style == "readable").sequence(loose=True, until="")
    shown = box.text.strip(" ")
    if not shown:
        raise Unsupported("formula renders as nothing")
    return shown


# -- atom classes and spacing (TeXbook, chapter 17) -----------------------------

ORD, OP, BIN, REL, OPEN, CLOSE, PUNCT, INNER = range(8)

# Space between adjacent atoms: rows are the left atom, columns the right one.
# 0 none, 1 thin, 2 medium, 3 thick; "(n)" only outside scripts and fraction
# parts; "*" cannot happen.
_TEX_SPACING = [
    "0   1   (2) (3) 0   0   0   (1)",
    "1   1   *   (3) 0   0   0   (1)",
    "(2) (2) *   *   (2) *   *   (2)",
    "(3) (3) *   0   (3) 0   0   (3)",
    "0   0   *   0   0   0   0   0",
    "0   1   (2) (3) 0   0   0   (1)",
    "(1) (1) *   (1) (1) (1) (1) (1)",
    "(1) 1   (2) (3) (1) 0   (1) (1)",
]
_SPACING = [row.split() for row in _TEX_SPACING]


def _spacing(left: int, right: int, loose: bool) -> int:
    """Columns between two atoms. Medium and thick spaces become one column;
    a thin space only next to an operator (sin x) or after punctuation."""
    entry = _SPACING[left][right]
    if entry == "1":
        return 1
    if entry in ("(2)", "(3)"):
        return 1 if loose else 0
    if entry == "(1)":
        return 1 if loose and (left in (OP, PUNCT) or right == OP) else 0
    return 0


# -- symbol tables -----------------------------------------------------------------

# Greek follows LaTeX's output (as unicode-math does): \phi is ϕ and \varphi φ,
# \epsilon is ϵ and \varepsilon ε, so distinct commands stay distinct glyphs.
_GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ",
    "varkappa": "ϰ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "varpi": "ϖ",
    "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ",
    "phi": "ϕ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π",
    "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
_ORDINARY = {
    "infty": "∞", "partial": "∂", "nabla": "∇", "hbar": "ℏ", "hslash": "ℏ", "ell": "ℓ",
    "Re": "ℜ", "Im": "ℑ", "aleph": "ℵ", "wp": "℘", "emptyset": "∅", "varnothing": "∅",
    "forall": "∀", "exists": "∃", "nexists": "∄", "neg": "¬", "lnot": "¬", "prime": "′",
    "angle": "∠", "top": "⊤", "bot": "⊥", "ldots": "…", "dots": "…", "cdots": "⋯",
    "vdots": "⋮", "ddots": "⋱", "vert": "|", "Vert": "‖", "|": "‖", "backslash": "\\",
    "%": "%", "#": "#", "&": "&", "_": "_", "$": "$",
}
_BINARY = {
    "pm": "±", "mp": "∓", "times": "×", "cdot": "⋅", "div": "÷", "ast": "∗", "star": "⋆",
    "circ": "∘", "bullet": "∙", "oplus": "⊕", "ominus": "⊖", "otimes": "⊗", "odot": "⊙",
    "cap": "∩", "cup": "∪", "setminus": "∖", "wedge": "∧", "land": "∧", "vee": "∨",
    "lor": "∨", "dagger": "†", "ddagger": "‡",
}
_RELATIONS = {
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "ll": "≪", "gg": "≫",
    "approx": "≈", "sim": "∼", "simeq": "≃", "cong": "≅", "equiv": "≡", "propto": "∝",
    "in": "∈", "notin": "∉", "ni": "∋", "subset": "⊂", "supset": "⊃", "subseteq": "⊆",
    "supseteq": "⊇", "to": "→", "rightarrow": "→", "gets": "←", "leftarrow": "←",
    "leftrightarrow": "↔", "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔",
    "implies": "⟹", "impliedby": "⟸", "iff": "⟺", "mapsto": "↦", "longrightarrow": "⟶",
    "longleftarrow": "⟵", "longleftrightarrow": "⟷", "uparrow": "↑", "downarrow": "↓",
    "rightleftharpoons": "⇌", "perp": "⊥", "parallel": "∥", "mid": "∣", "models": "⊨",
    "vdash": "⊢", "asymp": "≍", "doteq": "≐", "prec": "≺", "succ": "≻",
}
_OPENING = {
    "langle": "⟨", "lbrace": "{", "{": "{", "lbrack": "[", "lfloor": "⌊", "lceil": "⌈",
    "lvert": "|", "lVert": "‖",
}
_CLOSING = {
    "rangle": "⟩", "rbrace": "}", "}": "}", "rbrack": "]", "rfloor": "⌋", "rceil": "⌉",
    "rvert": "|", "rVert": "‖",
}
_BIG_OPERATORS = {
    "sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫", "iint": "∬", "iiint": "∭",
    "oint": "∮", "bigcup": "⋃", "bigcap": "⋂", "bigoplus": "⨁", "bigotimes": "⨂",
    "bigvee": "⋁", "bigwedge": "⋀",
}
_SYMBOLS: dict[str, tuple[str, int]] = {}
for _table, _cls in ((_GREEK, ORD), (_ORDINARY, ORD), (_BINARY, BIN), (_RELATIONS, REL),
                     (_OPENING, OPEN), (_CLOSING, CLOSE), (_BIG_OPERATORS, OP)):
    _SYMBOLS.update((name, (glyph, _cls)) for name, glyph in _table.items())

_FUNCTIONS = {name: name for name in (
    "arccos arcsin arctan arg cos cosh cot coth csc deg det dim exp gcd hom inf ker lg "
    "lim ln log max min Pr sec sin sinh sup tan tanh").split()}
_FUNCTIONS.update(liminf="lim inf", limsup="lim sup")

_SPACES = {",": 1, ":": 1, ">": 1, ";": 1, " ": 1, "enspace": 1, "thinspace": 1,
           "medspace": 1, "thickspace": 1, "quad": 2, "qquad": 4, "!": 0, "negthinspace": 0}
_IGNORED = {"displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle", "limits", "nolimits"}
_FRACTIONS = {"frac", "dfrac", "tfrac"}
_UPRIGHT = {"mathrm", "mathit", "mathnormal"}  # the terminal has one style: show the argument
_TEXT = {"text", "textrm", "textnormal", "textup", "mbox"}
_ACCENTS = {
    "hat": "̂", "widehat": "̂", "check": "̌", "tilde": "̃",
    "widetilde": "̃", "acute": "́", "grave": "̀", "dot": "̇",
    "ddot": "̈", "breve": "̆", "bar": "̄", "overline": "̅",
    "vec": "⃗", "mathring": "̊",
}
# \big( \Bigl[ ...: the size is dropped, the suffix sets the class
_SIZES = {size + suffix: cls for size in ("big", "Big", "bigg", "Bigg")
          for suffix, cls in (("", ORD), ("l", OPEN), ("r", CLOSE), ("m", REL))}
_DELIMITERS = {"(": "(", ")": ")", "[": "[", "]": "]", "|": "|", "/": "/", ".": ""}
_DELIMITER_COMMANDS = {**_OPENING, **_CLOSING, "vert": "|", "Vert": "‖", "|": "‖", "backslash": "\\"}

# ASCII characters in math: (class, glyph). "-" is a minus sign, "'" a prime.
_ASCII = {
    "+": (BIN, "+"), "-": (BIN, "−"), "*": (BIN, "*"), "=": (REL, "="), "<": (REL, "<"),
    ">": (REL, ">"), ":": (REL, ":"), "(": (OPEN, "("), "[": (OPEN, "["), ")": (CLOSE, ")"),
    "]": (CLOSE, "]"), "!": (CLOSE, "!"), "?": (CLOSE, "?"), ",": (PUNCT, ","),
    ";": (PUNCT, ";"), ".": (ORD, "."), "/": (ORD, "/"), "|": (ORD, "|"), "@": (ORD, "@"),
}
_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
_DIGITS = frozenset("0123456789")
# Unicode symbols typed directly get the class of the command that makes them.
_UNICODE_CLASS = {glyph: cls for name, (glyph, cls) in _SYMBOLS.items()
                  if cls in (BIN, REL, OPEN, CLOSE, OP) and len(glyph) == 1 and ord(glyph) > 127
                  and glyph not in "|‖⊥"}
_UNICODE_CLASS["−"] = BIN

# Script characters, limited to the Superscripts and Subscripts block,
# Latin-1, Spacing Modifier Letters and Phonetic Extensions, which common
# terminal fonts cover. No superscript q, C, F, Q, S, X, Y, Z, no subscript
# capitals: those scripts use the ^(...) and _(...) forms.
_SUPERSCRIPTS = dict(zip(
    "0123456789+−=()abcdefghijklmnoprstuvwxyzABDEGHIJKLMNOPRTUWαβγδεθφχ",
    "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁᵂᵅᵝᵞᵟᵋᶿᵠᵡ"))
_SUBSCRIPTS = dict(zip(
    "0123456789+−=()aehiklmnoprstuvxβγρφχ",
    "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢₖₗₘₙₒₚᵣₛₜᵤᵥₓᵦᵧᵨᵩᵪ"))
_PRIMES = {1: "′", 2: "″", 3: "‴", 4: "⁗"}
_RAISED = {"∘": "°", "†": "†", "‡": "‡"}  # x^\circ is a degree sign; A^\dagger stays A†


def _alphabet(capitals: int, smalls: int | None, digits: int | None,
              holes: dict[str, str]) -> Callable[[str], str | None]:
    """A Mathematical Alphanumeric Symbols alphabet: maps one ASCII letter or
    digit to its glyph, or None. `holes` are the letters Unicode encodes
    elsewhere (ℝ, ℒ, ...)."""
    def glyph(char: str) -> str | None:
        if char in holes:
            return holes[char]
        if "A" <= char <= "Z":
            return chr(capitals + ord(char) - ord("A"))
        if smalls is not None and "a" <= char <= "z":
            return chr(smalls + ord(char) - ord("a"))
        if digits is not None and char in _DIGITS:
            return chr(digits + int(char))
        return None
    return glyph


_ALPHABETS = {
    "mathbf": _alphabet(0x1D400, 0x1D41A, 0x1D7CE, {}),
    "mathbb": _alphabet(0x1D538, 0x1D552, 0x1D7D8, dict(zip("CHNPQRZ", "ℂℍℕℙℚℝℤ"))),
    "mathcal": _alphabet(0x1D49C, None, None, dict(zip("BEFHILMR", "ℬℰℱℋℐℒℳℛ"))),
}

# -- rendered pieces ------------------------------------------------------------------

# A box's shape says how it may combine without parentheses:
#   atom      one symbol (one base character, perhaps with accents)
#   number    digits with an optional decimal point
#   word      an operator name or \text
#   enclosed  begins and ends with a matching pair of delimiters
#   scripted  something with super/subscripts
#   root      a square, cube or fourth root
#   frac      a fraction
#   diff      d or ∂ (perhaps with a power) followed by one symbol
#   product   several ordinary factors side by side (mc²)
#   seq       anything else
#   empty     nothing (an empty group)
#   space     explicit spacing (\, \quad ~)
_SCRIPT_BASE = {"atom", "number", "word", "enclosed", "empty"}
_RADICAND = {"atom", "number", "enclosed", "root"}
_DENOMINATOR = {"atom", "number", "word", "enclosed", "scripted", "root", "diff"}
_NUMERATOR = _DENOMINATOR | {"product"}
_FACTOR = {"atom", "number", "word", "enclosed", "scripted", "root"}
_FRAC_LEFT = (None, BIN, REL, OPEN, PUNCT)  # neighbours that leave a/b unwrapped
_FRAC_RIGHT = (None, BIN, REL, CLOSE, PUNCT)
_CLOSING_GLYPHS = set(")]}⟩⌋⌉|‖")


class _Box:
    """A rendered piece of a formula, with what is needed to combine it."""

    __slots__ = ("text", "cls", "shape", "base", "sub", "width", "closes", "readable")

    def __init__(self, text: str, cls: int = ORD, shape: str = "atom", base: _Box | None = None,
                 sub: bool = False, width: int = 0, closes: bool = False,
                 readable: bool = False) -> None:
        self.text, self.cls, self.shape = text, cls, shape
        self.base, self.sub, self.width, self.closes = base, sub, width, closes
        self.readable = readable

    def as_ord(self) -> _Box:
        return _Box(self.text, ORD, self.shape, self.base, self.sub, self.width, self.closes,
                    self.readable)


def _space(width: int) -> _Box:
    return _Box(" " * width, ORD, "space", width=width)


def _wrap(text: str) -> str:
    return "(" + text + ")"


def _finish(items: list[_Box], loose: bool) -> _Box:
    """Join a math list into one ordinary box (like a TeX group)."""
    atoms = [box for box in items if box.shape != "space"]
    previous = None
    for box in atoms:  # binary operators without a left operand are unary (TeX rules 5, 6)
        if box.cls == BIN and (previous is None or previous.cls in (BIN, OP, REL, OPEN, PUNCT)):
            box.cls = ORD
        elif box.cls in (REL, CLOSE, PUNCT) and previous is not None and previous.cls == BIN:
            previous.cls = ORD
        previous = box
    if previous is not None and previous.cls == BIN:
        previous.cls = ORD
    for k, box in enumerate(atoms):
        # Full-sized linear scripts also need an unambiguous end boundary.
        # x^2y and L_nτ could be read as exponents/subscripts containing
        # both following factors. Add parentheses only at the boundary.
        if (box.shape == "scripted" and box.readable and k + 1 < len(atoms)
                and atoms[k + 1].cls in (ORD, OP, INNER)
                and _spacing(box.cls, atoms[k + 1].cls, loose) == 0
                and len(box.text) >= 2 and box.text[-2] in "^_"
                and box.text[-1].isalnum()):
            box.text = box.text[:-1] + "(" + box.text[-1] + ")"
        # A bare root touching another factor is visually ambiguous:
        # sqrt{x}y must read sqrt(x)y, not sqrt(xy). Parenthesize only
        # where there is a following factor or opening delimiter.
        if (box.shape == "root" and k + 1 < len(atoms)
                and atoms[k + 1].cls in (ORD, OP, OPEN, INNER)
                and not box.text[1:].startswith("(")):
            box.text = box.text[0] + _wrap(box.text[1:])
        # a/b touching a factor: (a/b)
        if box.shape == "frac":
            left = atoms[k - 1].cls if k else None
            right = atoms[k + 1].cls if k + 1 < len(atoms) else None
            if left not in _FRAC_LEFT or right not in _FRAC_RIGHT:
                box.text, box.shape = _wrap(box.text), "enclosed"
    parts, gap, previous = [], 0, None
    for box in items:
        if box.shape == "space":
            gap = max(gap, box.width)
            continue
        if previous is not None:
            gap = max(gap, _spacing(previous.cls, box.cls, loose))
            # In a one-line terminal display, independently scripted factors
            # otherwise merge: N_cN_v e^... becomes N_cNᵥe^..., obscuring the
            # multiplication. Keep their visible boundaries with one cell.
            if (previous.shape == "scripted" and box.shape == "scripted"
                    and previous.cls == ORD and box.cls == ORD):
                gap = max(gap, 1)
        parts.append(" " * gap + box.text)
        gap, previous = 0, box
    text = "".join(parts) + " " * gap
    if len(atoms) == 1 and len(items) == 1:
        return atoms[0].as_ord()
    return _Box(text, ORD, _shape(atoms))


def _shape(atoms: list[_Box]) -> str:
    if not atoms:
        return "empty"
    first, last = atoms[0], atoms[-1]
    if len(atoms) > 1 and first.cls == OPEN and first.shape == "atom" and _is_closing(last):
        depth = 0
        for k, box in enumerate(atoms):
            if box.cls == OPEN:
                depth += 1
            elif _is_closing(box):
                depth -= 1
            if depth == 0 and k < len(atoms) - 1:
                break
        else:
            if depth == 0:
                return "enclosed" if last.shape == "atom" else "scripted"
    if len(atoms) == 2 and _is_differential(first) and _is_variable(last):
        return "diff"
    if len(atoms) > 1 and all(box.cls == ORD and box.shape in _FACTOR and box.text not in ("/", "÷")
                              for box in atoms):
        return "product"
    return "seq"


def _is_closing(box: _Box) -> bool:
    core = box.base if box.shape == "scripted" and box.base is not None else box
    return box.cls == CLOSE and core.shape == "atom" and core.text[-1:] in _CLOSING_GLYPHS


def _is_differential(box: _Box) -> bool:
    if box.shape == "scripted" and box.base is not None and not box.sub:
        box = box.base
    return box.shape == "atom" and box.text in ("d", "∂")


def _is_variable(box: _Box) -> bool:
    if box.shape == "scripted" and box.base is not None:
        box = box.base
    return box.cls == ORD and box.shape in ("atom", "enclosed")


def _fraction(numerator: _Box, denominator: _Box) -> _Box:
    if numerator.shape == "empty" or denominator.shape == "empty":
        raise Unsupported("empty numerator or denominator")
    top = numerator.text if numerator.shape in _NUMERATOR else _wrap(numerator.text)
    bottom = denominator.text if denominator.shape in _DENOMINATOR else _wrap(denominator.text)
    return _Box(top + "/" + bottom, INNER, "frac")


def _root(index: str | None, radicand: _Box) -> _Box:
    sign = {None: "√", "2": "√", "3": "∛", "4": "∜"}.get(index)
    if sign is None:
        raise Unsupported("root of index other than 2, 3 or 4")
    if radicand.shape == "empty":
        raise Unsupported("empty root")
    body = radicand.text if radicand.shape in _RADICAND else _wrap(radicand.text)
    return _Box(sign + body, ORD, "root")


def _accent(base: _Box, mark: str) -> _Box:
    if base.shape != "atom" or sum(1 for c in base.text if not unicodedata.combining(c)) != 1:
        raise Unsupported("accent over more than one symbol")
    return _Box(unicodedata.normalize("NFC", base.text + mark), ORD)


def _scripted(base: _Box, primes: int, sub: _Box | None, sup: _Box | None,
              readable: bool = False) -> _Box:
    text = base.text if base.shape in _SCRIPT_BASE or base.closes else _wrap(base.text)
    text += _PRIMES.get(primes, "′" * primes)
    if sub is not None:
        text += _readable_script(sub.text, "_") if readable else _script(sub.text, _SUBSCRIPTS, "_")
    if sup is not None:
        text += (_RAISED.get(sup.text) or _readable_script(sup.text, "^")) if readable else (
            _RAISED.get(sup.text) or _script(sup.text, _SUPERSCRIPTS, "^"))
    return _Box(text, base.cls, "scripted", base=base, sub=sub is not None,
                readable=readable)


def _readable_script(text: str, mark: str) -> str:
    """Use full-size baseline glyphs, with parentheses for compound scripts.

    This is a linear, unambiguous alternative to terminal fonts' tiny
    Unicode superscripts and subscripts. Single letters/digits stay terse.
    """
    if not text:
        return text
    if mark == "^" and all(c in "′″‴⁗" for c in text):
        return text
    if len(text) == 1 and (text.isalnum() or text in "∞"):
        return mark + text
    return mark + _wrap(text)


def _script(text: str, table: dict[str, str], mark: str) -> str:
    """Unicode script characters if every character has one, else ^(...) / _(...)."""
    if not text or (mark == "^" and all(c in "′″‴⁗" for c in text)):
        return text  # nothing, or primes, which are raised already
    if all(c in table for c in text):
        return "".join(table[c] for c in text)
    # Unicode has no actual subscript c, g, etc. For a single unsupported
    # letter, "_c" is less cluttered than "_(c)" and still preserves the
    # intended association. Multi-character scripts still need parentheses.
    if len(text) == 1 and text.isalnum():
        return mark + text
    return mark + _wrap(text)


# -- parsing --------------------------------------------------------------------


class _Parser:
    """Recursive descent over the subset; builds the rendering as it goes."""

    def __init__(self, source: str, readable: bool = False) -> None:
        self.readable = readable
        self.s = source
        self.i = 0
        self.depth = 0
        self.fences = 0  # open \left ... \right pairs (for \middle)

    def peek(self) -> str:
        return self.s[self.i] if self.i < len(self.s) else ""

    def skip_blanks(self) -> None:
        while self.i < len(self.s) and self.s[self.i].isspace():
            self.i += 1

    def command(self) -> str:
        """Read a control sequence after its backslash: letters, or one symbol."""
        start = j = self.i + 1
        if start >= len(self.s):
            raise Unsupported("lone backslash")
        while j < len(self.s) and self.s[j] in _LETTERS:
            j += 1
        self.i = max(j, start + 1)
        return self.s[start:self.i]

    def at_command(self, name: str) -> bool:
        """Whether the control word \\name comes next (\\right, not \\rightarrow)."""
        end = self.i + 1 + len(name)
        return self.s.startswith("\\" + name, self.i) and self.s[end:end + 1] not in _LETTERS

    def descend(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Unsupported("nested too deeply")

    # -- lists and atoms

    def sequence(self, loose: bool, until: str) -> _Box:
        """Atoms up to `until` ("}", "]", "right", or "" for the end)."""
        items: list[_Box] = []
        while True:
            self.skip_blanks()
            c = self.peek()
            if not c:
                if until:
                    raise Unsupported("unclosed group")
                break
            if c == "}":
                if until == "}":
                    break
                raise Unsupported("unbalanced }")
            if (c == "]" and until == "]") or (until == "right" and self.at_command("right")):
                break
            if c in "^_'":
                box = self.scripts(_Box("", ORD, "empty"))  # a script with no base
            else:
                atom = self.atom(loose)
                if atom is None:
                    continue
                box = atom if atom.shape == "space" else self.scripts(atom)
            items.append(box)
        return _finish(items, loose)

    def atom(self, loose: bool) -> _Box | None:
        c = self.peek()
        if c == "{":
            return self.group(loose)
        if c == "\\":
            return self.control(self.command(), loose)
        if c == "~":
            self.i += 1
            return _space(1)
        if c in _DIGITS:
            match = re.compile(r"[0-9]+(?:\.[0-9]+)?").match(self.s, self.i)
            self.i = match.end()
            return _Box(match.group(), ORD, "number")
        return self.character()

    def character(self) -> _Box:
        """One character, plus any combining marks typed after it."""
        c = self.peek()
        if c in _ASCII:
            cls, glyph = _ASCII[c]
        elif c in _LETTERS or c in _DIGITS:
            cls, glyph = ORD, c
        elif c and ord(c) > 127 and unicodedata.category(c)[0] in "LNPS":
            cls, glyph = _UNICODE_CLASS.get(c, ORD), c
        else:
            raise Unsupported(f"character {c!r}")
        j = self.i + 1
        while j < len(self.s) and unicodedata.combining(self.s[j]):
            j += 1
        glyph += self.s[self.i + 1:j]
        self.i = j
        return _Box(glyph, cls, "number" if c in _DIGITS and len(glyph) == 1 else "atom")

    def group(self, loose: bool) -> _Box:
        self.i += 1  # {
        self.descend()
        box = self.sequence(loose, until="}")
        self.depth -= 1
        self.i += 1  # }
        return box

    def argument(self, loose: bool) -> _Box:
        """A macro or script argument: a group or a single token, as in TeX."""
        self.skip_blanks()
        c = self.peek()
        if c == "{":
            return self.group(loose)
        if c == "\\":
            name = self.command()
            if name in _SYMBOLS:
                glyph, cls = _SYMBOLS[name]
                return _Box(glyph, cls)
            raise Unsupported(f"\\{name} as an argument without braces")
        if not c or c in "}^_'~&#%$":
            raise Unsupported("missing argument")
        return self.character()

    def scripts(self, base: _Box) -> _Box:
        primes, sub, sup = 0, None, None
        while True:
            self.skip_blanks()
            c = self.peek()
            if self.at_command("limits") or self.at_command("nolimits"):
                self.command()  # placement only: \sum\limits_{i} keeps its limits
            elif c == "'":
                if sup is not None or primes:
                    raise Unsupported("double superscript")
                while self.peek() == "'":
                    primes += 1
                    self.i += 1
            elif c in ("^", "_"):
                if (sup if c == "^" else sub) is not None:
                    raise Unsupported("double script")
                self.i += 1
                self.descend()
                argument = self.argument(loose=False)
                self.depth -= 1
                if c == "^":
                    sup = argument
                else:
                    sub = argument
            else:
                break
        if not primes and sub is None and sup is None:
            return base
        return _scripted(base, primes, sub, sup, readable=self.readable)

    # -- commands

    def control(self, name: str, loose: bool) -> _Box | None:
        if name in _SYMBOLS:
            glyph, cls = _SYMBOLS[name]
            return _Box(glyph, cls)
        if name in _FUNCTIONS:
            return _Box(_FUNCTIONS[name], OP, "word")
        if name in _SPACES:
            return _space(_SPACES[name])
        if name in _IGNORED:
            return None
        self.descend()
        try:
            return self.structure(name, loose)
        finally:
            self.depth -= 1

    def structure(self, name: str, loose: bool) -> _Box:
        """Commands with arguments."""
        if name in _FRACTIONS:
            numerator = self.argument(loose=False)
            return _fraction(numerator, self.argument(loose=False))
        if name == "sqrt":
            index = None
            self.skip_blanks()
            if self.peek() == "[":
                self.i += 1
                index = self.sequence(loose=False, until="]").text.strip()
                self.i += 1
            return _root(index, self.argument(loose))
        if name in _ACCENTS:
            return _accent(self.argument(loose), _ACCENTS[name])
        if name in _ALPHABETS:
            boxes = []
            for char in self.plain_argument():
                glyph = _ALPHABETS[name](char)
                if glyph is None:
                    raise Unsupported(f"\\{name}{{{char}}}")
                boxes.append(_Box(glyph))
            return _finish(boxes, loose)
        if name in _UPRIGHT:
            return self.argument(loose).as_ord()
        if name in _TEXT:
            text = self.text_argument()
            return _Box(text, ORD, "word" if text.strip() else "empty")
        if name == "operatorname":
            if self.peek() == "*":
                self.i += 1
            return _Box(self.plain_argument(), OP, "word")
        if name == "left":
            return self.fence(loose)
        if (name == "middle" and self.fences) or name in _SIZES:
            glyph = self.delimiter()
            if not glyph:
                raise Unsupported(f"\\{name}.")
            return _Box(glyph, _SIZES.get(name, ORD))
        if name in ("bra", "ket"):
            inner = self.argument(loose).text
            return _Box("⟨" + inner + "|" if name == "bra" else "|" + inner + "⟩", ORD, "enclosed")
        if name == "braket":
            return self.braket(loose)
        raise Unsupported(f"\\{name}")

    def plain_argument(self) -> str:
        """ASCII letters and digits, braced or one character (\\mathbf E)."""
        self.skip_blanks()
        if self.peek() == "{":
            end = self.s.find("}", self.i)
            body = "".join(self.s[self.i + 1:end].split()) if end > 0 else ""
            self.i = end + 1
        else:
            body = self.peek()
            self.i += 1
        if not body or not all(c in _LETTERS or c in _DIGITS for c in body):
            raise Unsupported("expected letters")
        return body

    def text_argument(self) -> str:
        r"""The plain text of \text{...}: no commands, groups or specials."""
        self.skip_blanks()
        end = self.s.find("}", self.i)
        body = self.s[self.i + 1:end]
        if self.peek() != "{" or end < 0 or any(c in "{\\$&#^_%~" for c in body) \
                or not all(c.isprintable() or c.isspace() for c in body):
            raise Unsupported("\\text needs plain text in braces")
        self.i = end + 1
        return re.sub(r"\s+", " ", body)  # runs of white space become one space

    def delimiter(self) -> str:
        """A delimiter after \\left, \\right, \\middle or \\big: its glyph ("" for .)."""
        self.skip_blanks()
        c = self.peek()
        if c == "\\":
            name = self.command()
            if name in _DELIMITER_COMMANDS:
                return _DELIMITER_COMMANDS[name]
            raise Unsupported(f"\\{name} is not a delimiter")
        if c in _DELIMITERS:
            self.i += 1
            return _DELIMITERS[c]
        raise Unsupported("missing delimiter")

    def fence(self, loose: bool) -> _Box:
        left = self.delimiter()
        self.fences += 1
        inner = self.sequence(loose, until="right")
        self.fences -= 1
        self.command()  # \right
        right = self.delimiter()
        shape = "enclosed" if left and right else "seq"
        return _Box(left + inner.text + right, INNER, shape, closes=bool(right))

    def braket(self, loose: bool) -> _Box:
        r"""\braket{a|b} only: \braket{a} and \braket{a}{b} mean different
        things in the braket and physics packages."""
        self.skip_blanks()
        start = self.i
        if self.peek() != "{":
            raise Unsupported("\\braket needs braces")
        inner = self.group(loose)
        if not _has_top_level_bar(self.s[start + 1:self.i - 1]):
            raise Unsupported("\\braket without |")
        self.skip_blanks()
        if self.peek() == "{":
            raise Unsupported("\\braket{...}{...}")
        return _Box("⟨" + inner.text + "⟩", ORD, "enclosed")


def _has_top_level_bar(source: str) -> bool:
    depth, i = 0, 0
    while i < len(source):
        c = source[i]
        if c == "\\":
            i += 2
            continue
        depth += {"{": 1, "}": -1}.get(c, 0)
        if c == "|" and depth == 0:
            return True
        i += 1
    return False
