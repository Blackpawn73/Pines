r"""The math renderer: delimiters, the supported subset, fallbacks and limits."""

import doctest
import random
import re
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path

from pines import mathrender
from pines.actions import collect_actions
from pines.mathrender import (CACHE_SIZE, MAX_DEPTH, MAX_SOURCE, MAX_TEXT, Unsupported, find_math,
                              latex_to_unicode, render_math)
from pines.textfile import dumps, load, loads, save

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def load_tests(loader, tests, ignore):
    tests.addTests(doctest.DocTestSuite(mathrender))
    return tests


def sources(text):
    """The LaTeX of every math span found in text."""
    return [span.source(text) for span in find_math(text)]


class RepresentativeInputsTest(unittest.TestCase):
    """The examples given in the v0.3 specification."""

    CASES = {
        r"$E = mc^2$": "E = mc²",
        r"$\alpha + \beta = \gamma$": "α + β = γ",
        r"$L_n = \sqrt{D_n\tau_n}$": "Lₙ = √(Dₙ τₙ)",
        r"$J_n = qD_n\frac{dn}{dx}$": "Jₙ = qDₙ(dn/dx)",
        r"$\nabla^2\phi = -\frac{\rho}{\epsilon}$": "∇²ϕ = −(ρ/ϵ)",
        r"$\frac{\partial^2\phi}{\partial x^2} = -\frac{\rho}{\epsilon}$": "∂²ϕ/∂x² = −(ρ/ϵ)",
        r"$\langle\psi|\hat{H}|\psi\rangle$": "⟨ψ|Ĥ|ψ⟩",
        r"$\int_0^\infty e^{-x}\,dx = 1$": "∫₀^(∞) e⁻ˣ dx = 1",
        r"$\frac{a+b}{c+d}$": "(a+b)/(c+d)",
        r"$\frac{1}{1+\frac{a}{b}}$": "1/(1+a/b)",
        r"$\sum_{k=1}^{N} k$": "∑ₖ₌₁ᴺ k",
        r"$$i\hbar\frac{\partial\psi}{\partial t} = \hat{H}\psi$$": "iℏ(∂ψ/∂t) = Ĥψ",
    }

    def test_representative_inputs(self):
        for source, expected in self.CASES.items():
            with self.subTest(source=source):
                self.assertEqual(render_math(source), expected)


class DelimiterTest(unittest.TestCase):
    def test_inline_math_inside_text(self):
        self.assertEqual(render_math(r"The energy $E = mc^2$ of a mass m"),
                         "The energy E = mc² of a mass m")

    def test_several_spans_and_both_inline_forms(self):
        self.assertEqual(render_math(r"$a^2$, $b^2$ and \(c^2\)"), "a², b² and c²")
        self.assertEqual(sources(r"see \(x_1\) and $y$"), ["x_1", "y"])

    def test_display_math(self):
        text = r"$$ \hat{H}\psi = E\psi $$"
        [span] = find_math(text)
        self.assertEqual((span.delimiter, span.source(text)), ("$$", r" \hat{H}\psi = E\psi "))
        self.assertEqual(render_math(text), "Ĥψ = Eψ")

    def test_double_dollars_are_read_before_single_ones(self):
        self.assertEqual(render_math("$x$$y$"), "$x$$y$")  # $$ never means two inline delimiters
        self.assertEqual(render_math("$x$ $y$"), "x y")
        self.assertEqual(render_math(r"\(x\)\(y\)"), "xy")
        self.assertEqual(render_math("$$$x$$$"), "$$$x$$$")  # three or more dollars are text

    def test_prices_stay_text(self):
        for text in ["Costs $5 and $10", "$5,000 and $20,000", "price $5-$10", "$5/$10",
                     "US$5 or US$10", "echo $HOME and $PATH", "$ 5 and 6 $", "$x $ y"]:
            with self.subTest(text=text):
                self.assertEqual(find_math(text), [])
                self.assertEqual(render_math(text), text)

    def test_a_price_does_not_swallow_the_math_after_it(self):
        self.assertEqual(render_math(r"I paid $5 for a $\alpha$-particle"),
                         "I paid $5 for a α-particle")

    def test_escaped_dollars_count_backslashes(self):
        self.assertEqual(render_math(r"\$x$ costs"), r"\$x$ costs")  # one: escaped
        self.assertEqual(render_math(r"\\$x$"), r"\\x")  # two: an escaped backslash, then math
        self.assertEqual(render_math(r"\\\$x$"), r"\\\$x$")  # three: escaped again
        self.assertEqual(render_math(r"$\$5$"), "$5")  # an escaped dollar inside math

    def test_escaped_parenthesis_delimiters(self):
        self.assertEqual(render_math(r"\\(x\\)"), r"\\(x\\)")
        self.assertEqual(render_math(r"\\\(x\)"), r"\\x")  # an escaped backslash, then \(
        self.assertEqual(render_math(r"\(x\\\)"), r"\(x\\\)")  # x\\ ends in a line break

    def test_unmatched_delimiters_stay_text(self):
        for text in ["$x", "x$", r"\(x", r"x\)", "$$x", r"\(x$", r"$x\)", r"\)x\("]:
            with self.subTest(text=text):
                self.assertEqual(render_math(text), text)

    def test_empty_spans_are_not_math(self):
        for text in ["$$ $$", r"\(\)", r"\( \)"]:
            with self.subTest(text=text):
                self.assertEqual(find_math(text), [])

    def test_spans_cover_their_delimiters_and_nothing_else(self):
        text = r"a $b$ c \(d\) e $$f$$ g"
        self.assertEqual([text[s.start:s.end] for s in find_math(text)], ["$b$", r"\(d\)", "$$f$$"])
        self.assertEqual(render_math(text), "a b c d e f g")


class SymbolTest(unittest.TestCase):
    def test_greek(self):
        self.assertEqual(render_math(r"$\alpha\beta\gamma\delta\epsilon\varepsilon\theta\vartheta"
                                     r"\lambda\mu\pi\rho\sigma\tau\phi\varphi\chi\psi\omega$"),
                         "αβγδϵεθϑλμπρστϕφχψω")
        self.assertEqual(render_math(r"$\Gamma\Delta\Theta\Lambda\Xi\Pi\Sigma\Phi\Psi\Omega$"),
                         "ΓΔΘΛΞΠΣΦΨΩ")

    def test_relations_and_arrows(self):
        self.assertEqual(render_math(r"$a \le b \ne c \approx d \equiv e \to f \Rightarrow g \in S$"),
                         "a ≤ b ≠ c ≈ d ≡ e → f ⇒ g ∈ S")

    def test_operators_and_unary_minus(self):
        self.assertEqual(render_math(r"$a \cdot b \times c \pm d - e$"), "a ⋅ b × c ± d − e")
        self.assertEqual(render_math(r"$-x = -(-1)$"), "−x = −(−1)")

    def test_vector_calculus(self):
        self.assertEqual(render_math(r"$\nabla\cdot\mathbf{E} = \frac{\rho}{\varepsilon_0}$"),
                         "∇ ⋅ 𝐄 = ρ/ε₀")
        self.assertEqual(render_math(r"$\nabla\times\vec{A}$"), "∇ × A⃗")

    def test_functions(self):
        self.assertEqual(render_math(r"$\sin x + \cos(x) + \log_2 n + \exp(-t)$"),
                         "sin x + cos(x) + log₂ n + exp(−t)")
        self.assertEqual(render_math(r"$\sin^2\theta + \cos^2\theta = 1$"), "sin² θ + cos² θ = 1")

    def test_every_glyph_is_one_column_wide(self):
        """Rows are laid out by cell width: no emitted glyph may be wide or
        zero-width, except the accents, which must be combining marks."""
        glyphs = {glyph for glyph, _ in mathrender._SYMBOLS.values()}
        glyphs |= set(mathrender._SUPERSCRIPTS.values()) | set(mathrender._SUBSCRIPTS.values())
        glyphs |= set(mathrender._FUNCTIONS.values()) | set(mathrender._PRIMES.values())
        glyphs |= {glyph for _, glyph in mathrender._ASCII.values()} | set(mathrender._RAISED.values())
        glyphs |= {"√∛∜⟨⟩"} | set(mathrender._DELIMITER_COMMANDS.values())
        for alphabet in mathrender._ALPHABETS.values():
            glyphs |= {alphabet(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcz0123456789"} - {None}
        for char in "".join(glyphs).replace(" ", ""):
            with self.subTest(char=char, code=hex(ord(char))):
                self.assertNotIn(unicodedata.east_asian_width(char), ("W", "F"))
                self.assertFalse(unicodedata.combining(char))
                self.assertNotEqual(unicodedata.category(char)[0], "C")
        for mark in mathrender._ACCENTS.values():
            self.assertTrue(unicodedata.combining(mark), hex(ord(mark)))

    def test_spacing_follows_tex_not_the_source(self):
        self.assertEqual(render_math("$E=mc^2$"), render_math("$E = mc^2$"))
        self.assertEqual(render_math(r"$\alpha b$"), "αb")
        self.assertEqual(render_math(r"$a\,b\quad c$"), "a b  c")


class ScriptTest(unittest.TestCase):
    def test_unicode_scripts(self):
        self.assertEqual(render_math("$x^2 + y_1 + z^{n+1} + a_{i}$"), "x² + y₁ + zⁿ⁺¹ + aᵢ")

    def test_scripts_without_unicode_forms_keep_the_whole_argument(self):
        self.assertEqual(render_math(r"$e^{i\pi}$"), "e^(iπ)")
        self.assertEqual(render_math(r"$x_{ij}$"), "x_(ij)")
        self.assertEqual(render_math(r"$x^{1.5}$"), "x^(1.5)")
        self.assertEqual(render_math(r"$N_c$"), "N_c")

    def test_a_script_without_braces_takes_one_token(self):
        self.assertEqual(render_math("$x_10$"), "x₁0")
        self.assertEqual(render_math("$x^ab$"), "xᵃb")

    def test_scripted_groups_get_parentheses(self):
        self.assertEqual(render_math("${x^2}^3$"), "(x²)³")
        self.assertEqual(render_math("${ab}^2$"), "(ab)²")
        self.assertEqual(render_math(r"$\frac{a}{b}^2$"), "(a/b)²")
        self.assertEqual(render_math(r"$\left(\frac{a}{b}\right)^2$"), "(a/b)²")
        self.assertEqual(render_math(r"$\sqrt{x}^2$"), "(√x)²")

    def test_primes_degrees_and_daggers(self):
        self.assertEqual(render_math("$f'(x) + f''$"), "f′(x) + f″")
        self.assertEqual(render_math("$x'^2$"), "x′²")
        self.assertEqual(render_math(r"$90^\circ$"), "90°")
        self.assertEqual(render_math(r"$a^\dagger a$"), "a†a")

    def test_limits(self):
        self.assertEqual(render_math(r"$\int_a^b f(x)\,dx$"), "∫ₐᵇ f(x) dx")
        self.assertEqual(render_math(r"$\lim_{n\to\infty} a_n$"), "lim_(n→∞) aₙ")
        self.assertEqual(render_math(r"$\sum\limits_{i} x_i$"), "∑ᵢ xᵢ")

    def test_double_scripts_are_unsupported(self):
        for source in ["x^2^3", "x_1_2", "x^2'"]:
            with self.subTest(source=source):
                self.assertRaises(Unsupported, latex_to_unicode, source)


class FractionTest(unittest.TestCase):
    def test_grouping_is_kept(self):
        self.assertEqual(render_math(r"$\frac{a+b}{c+d}$"), "(a+b)/(c+d)")
        self.assertEqual(render_math(r"$a+b/c+d$"), "a + b/c + d")

    def test_parentheses_where_needed_and_only_there(self):
        cases = {
            r"\frac{1}{2}": "1/2", r"\frac12": "1/2", r"\frac{h}{2\pi}": "h/(2π)",
            r"\frac{mc^2}{2}": "mc²/2", r"\frac{x^2}{y_1}": "x²/y₁", r"\frac{qV}{kT}": "qV/(kT)",
            r"\frac{\sin x}{x}": "(sin x)/x", r"\frac{1}{\sqrt{2}}": "1/√2",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(latex_to_unicode(source), expected)

    def test_nested_fractions(self):
        self.assertEqual(latex_to_unicode(r"\frac{\frac{a}{b}}{c}"), "(a/b)/c")
        self.assertEqual(latex_to_unicode(r"\frac{a}{\frac{b}{c}}"), "a/(b/c)")
        self.assertEqual(latex_to_unicode(r"\frac{1}{1+\frac{1}{1+\frac{1}{x}}}"), "1/(1+1/(1+1/x))")

    def test_a_fraction_beside_a_factor_is_parenthesized(self):
        self.assertEqual(latex_to_unicode(r"\frac{1}{2}mv^2"), "(1/2)mv²")
        self.assertEqual(latex_to_unicode(r"-\frac{a}{b}"), "−(a/b)")
        self.assertEqual(latex_to_unicode(r"a - \frac{b}{c}"), "a − b/c")
        self.assertEqual(latex_to_unicode(r"x = \frac{a}{b}, y"), "x = a/b, y")
        self.assertEqual(latex_to_unicode(r"\sin\frac{x}{2}"), "sin (x/2)")

    def test_leibniz_notation(self):
        self.assertEqual(latex_to_unicode(r"\frac{dy}{dx}"), "dy/dx")
        self.assertEqual(latex_to_unicode(r"\frac{d^2y}{dx^2}"), "d²y/dx²")
        self.assertEqual(latex_to_unicode(r"\frac{\partial f}{\partial x}"), "∂f/∂x")
        self.assertEqual(latex_to_unicode(r"\frac{\partial^2 f}{\partial x\,\partial y}"), "∂²f/(∂x ∂y)")

    def test_no_symbol_is_dropped(self):
        """Random formulas: every letter and digit of the source is shown
        (scripts mapped back to plain characters), or the formula is refused."""
        plain = {script: char for table in (mathrender._SUPERSCRIPTS, mathrender._SUBSCRIPTS)
                 for char, script in table.items()}

        def symbols(text):
            return sorted(c for c in (plain.get(c, c) for c in text) if c.isascii() and c.isalnum())

        rng = random.Random(7)
        for _ in range(400):
            source = _random_formula(rng, 4)
            with self.subTest(source=source):
                try:
                    shown = latex_to_unicode(source)
                except Unsupported:
                    continue
                self.assertEqual(symbols(shown), symbols(re.sub(r"\\[a-z]+", "", source)))
                self.assertFalse(set(shown) & set("{}\\$"), "LaTeX leaked into the rendering")


def _random_formula(rng, depth):
    if depth == 0 or rng.random() < 0.3:
        return rng.choice("abcxyzn12") + rng.choice(["", "", rng.choice("ijk2")])
    a, b = _random_formula(rng, depth - 1), _random_formula(rng, depth - 1)
    return rng.choice([
        f"{a}+{b}", f"{a}-{b}", f"{a}{b}", f"\\frac{{{a}}}{{{b}}}", f"{{{a}}}^{{{b}}}",
        f"{a}_{{{b}}}", f"\\sqrt{{{a}}}", f"({a})", f"\\left({a}\\right)^{{{b}}}", f"{a}\\cdot {b}",
    ])


class RootAccentFontTest(unittest.TestCase):
    def test_roots(self):
        cases = {r"\sqrt{2}": "√2", r"\sqrt x": "√x", r"\sqrt{x^2+1}": "√(x² + 1)",
                 r"\sqrt{x^2}": "√(x²)", r"\sqrt[3]{x}": "∛x", r"\sqrt[4]{x+1}": "∜(x + 1)",
                 r"\sqrt{\frac{a}{b}}": "√(a/b)", r"\sqrt{(a+b)}": "√(a + b)"}
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(latex_to_unicode(source), expected)

    def test_accents_on_one_symbol(self):
        self.assertEqual(latex_to_unicode(r"\hat{H}\hat{\psi}"), "Ĥψ\u0302")
        self.assertEqual(latex_to_unicode(r"\vec{E} + \dot{x} + \ddot{x} + \bar{x}"),
                         "E\u20d7 + ẋ + ẍ + x\u0304")

    def test_accents_over_several_symbols_are_unsupported(self):
        for source in [r"\hat{xy}", r"\vec{AB}", r"\overline{z+1}"]:
            with self.subTest(source=source):
                self.assertRaises(Unsupported, latex_to_unicode, source)

    def test_alphabets_and_text(self):
        self.assertEqual(latex_to_unicode(r"\mathbf{F} = m\mathbf{a}"), "𝐅 = m𝐚")
        self.assertEqual(latex_to_unicode(r"x \in \mathbb{R}^n"), "x ∈ ℝⁿ")
        self.assertEqual(latex_to_unicode(r"\mathcal{L} = \mathcal{T} - \mathcal{V}"), "ℒ = 𝒯 − 𝒱")
        self.assertEqual(latex_to_unicode(r"\mathrm{d}x"), "dx")
        self.assertEqual(latex_to_unicode(r"x \text{ if } x > 0"), "x if x > 0")
        self.assertEqual(latex_to_unicode(r"\operatorname{Tr}\rho"), "Tr ρ")
        self.assertRaises(Unsupported, latex_to_unicode, r"\mathbf{\alpha}")
        self.assertRaises(Unsupported, latex_to_unicode, r"\text{\alpha}")


class BraKetTest(unittest.TestCase):
    def test_bra_ket_notation(self):
        self.assertEqual(latex_to_unicode(r"\langle\phi|\psi\rangle"), "⟨ϕ|ψ⟩")
        self.assertEqual(latex_to_unicode(r"\bra{a}\hat{A}\ket{b}"), "⟨a|Â|b⟩")
        self.assertEqual(latex_to_unicode(r"\braket{\phi|\psi}"), "⟨ϕ|ψ⟩")
        self.assertEqual(latex_to_unicode(r"\left\langle x^2 \right\rangle"), "⟨x²⟩")
        self.assertEqual(latex_to_unicode(r"|\psi\rangle = \alpha|0\rangle + \beta|1\rangle"),
                         "|ψ⟩ = α|0⟩ + β|1⟩")

    def test_package_dependent_brakets_are_unsupported(self):
        for source in [r"\braket{a}", r"\braket{a}{b}", r"\braket{a|b}{c}"]:
            with self.subTest(source=source):
                self.assertRaises(Unsupported, latex_to_unicode, source)


class UnsupportedTest(unittest.TestCase):
    """Anything outside the subset is shown exactly as written."""

    SOURCES = [
        r"\foo{x}", r"\frac{a}{b", "x}", "{x", r"\begin{matrix}a\end{matrix}", "a & b", r"a \\ b",
        "50%", r"\binom{n}{k}", r"a \over b", "x^", r"\sqrt[5]{x}", r"\left( x", r"\right)",
        r"\input{secret}", r"\def\x{1}", "#1", r"\frac{}{x}", r"\,", "\x07", r"\middle|",
        r"\color{red}x", r"\newcommand{\x}{1}",
    ]

    def test_the_whole_span_stays_and_the_text_around_it_too(self):
        for source in self.SOURCES:
            text = f"before ${source}$ after ${{x}}^2$"
            with self.subTest(source=source):
                self.assertRaises(Unsupported, latex_to_unicode, source)
                self.assertEqual(render_math(text), f"before ${source}$ after x²")


class LimitsTest(unittest.TestCase):
    def test_deep_nesting_is_shown_raw(self):
        deep = "$" + "{" * (MAX_DEPTH + 1) + "x" + "}" * (MAX_DEPTH + 1) + "$"
        self.assertEqual(render_math(deep), deep)
        shallow = "$" + "{" * (MAX_DEPTH - 1) + "x" + "}" * (MAX_DEPTH - 1) + "$"
        self.assertEqual(render_math(shallow), "x")

    def test_long_spans_are_shown_raw(self):
        long = "$" + "x+" * (MAX_SOURCE // 2) + "x$"
        self.assertEqual(render_math(long), long)

    def test_very_long_texts_are_shown_raw(self):
        text = "$x^2$ " * (MAX_TEXT // 6 + 1)
        self.assertEqual(render_math(text), text)

    def test_adversarial_input_returns_promptly(self):
        texts = [
            "$" + "{" * 50000 + "$", "$" * 3999, "\\" * 3999 + "$", "\\(" * 1999,
            "$5 and " * 570, "$x$ " * 999, "$" + "\\frac{1}{1+" * 60 + "x" + "}" * 60 + "$",
            "$" + "x^{" * 400 + "}" * 400 + "$", "$" + "\\left(" * 300 + "x" + "\\right)" * 300 + "$",
        ]
        start = time.perf_counter()
        for text in texts:
            render_math(text)
        self.assertLess(time.perf_counter() - start, 1.0)

    def test_random_input_never_breaks_the_renderer(self):
        rng = random.Random(11)
        pieces = list("$\\{}^_[]()ab1+-|&%#'~ .") + [
            r"\frac", r"\sqrt", r"\left", r"\right", r"\alpha", r"\text", r"\(", r"\)", r"\hat",
            r"\mathbf", r"\braket", r"\big", r"\sum", r"\limits", "$$", "\u0302", "é", "中"]
        for _ in range(3000):
            source = "".join(rng.choice(pieces) for _ in range(rng.randrange(1, 25)))
            with self.subTest(source=source):
                try:
                    latex_to_unicode(source)
                except Unsupported:
                    pass  # the only exception allowed: anything else is a renderer bug
                render_math(source)
                render_math("$" + source + "$")


class CacheTest(unittest.TestCase):
    def setUp(self):
        mathrender.cache_clear()

    def test_the_cache_is_bounded(self):
        for i in range(CACHE_SIZE + 100):
            render_math(f"$x^{{{i}}}$")
        self.assertEqual(mathrender.cache_info().currsize, CACHE_SIZE)

    def test_results_follow_the_text_and_the_encoding(self):
        self.assertEqual(render_math("$x^2$"), "x²")
        self.assertEqual(render_math("$x^3$"), "x³")  # an edit is a new key, never a stale result
        self.assertEqual(render_math(r"$\alpha$", "UTF-8"), "α")
        self.assertEqual(render_math(r"$\alpha$", "latin-1"), r"$\alpha$")
        self.assertEqual(render_math("$x^2$", "latin-1"), "x²")
        self.assertEqual(render_math("$x^2$", "ascii"), "$x^2$")
        self.assertEqual(render_math("$x^2$", "no-such-codec"), "$x^2$")  # unknown: assume ASCII

    def test_text_without_math_is_not_cached(self):
        render_math("no math here")
        self.assertEqual(mathrender.cache_info().currsize, 0)


class SourceIntegrityTest(unittest.TestCase):
    """Rendering is display only: the LaTeX in the file never changes."""

    SOURCE = ("Notes\n"
              "\t$\\frac{a}{b}$  two  spaces\\, and a $\\hat{H}$ \\$5\n"
              "\t[ ] $x$ and \\\\$y$ #high\n"
              "\tmixed\tTab $\\left\\langle x \\right\\rangle$\n")

    def test_math_source_survives_save_and_reload(self):
        tree = loads(self.SOURCE)
        texts = [node.text for node in tree.walk()]
        for node in tree.walk():
            render_math(node.text)  # what drawing does
        self.assertEqual([node.text for node in tree.walk()], texts)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "math.txt"
            save(tree, path)
            self.assertEqual(path.read_bytes(), self.SOURCE.encode("utf-8"))
            self.assertEqual([node.text for node in load(path).walk()], texts)

    def test_the_physics_example(self):
        path = EXAMPLES / "physics.txt"
        tree = load(path)
        self.assertEqual(dumps(tree), path.read_text(encoding="utf-8"))  # reads back exactly
        kept_raw = {r"$\binom{n}{k}$"}  # shows the fallback on purpose
        spans = 0
        for node in tree.walk():
            for span in find_math(node.text):
                spans += 1
                source = node.text[span.start:span.end]
                with self.subTest(source=source):
                    shown = render_math(source)
                    self.assertEqual(shown == source, source in kept_raw)
        self.assertGreaterEqual(spans, 30)
        math_actions = [item for item in collect_actions(tree) if find_math(item.node.text)]
        self.assertEqual([item.priority for item in math_actions], ["high", "medium", "low"])


if __name__ == "__main__":
    unittest.main()
