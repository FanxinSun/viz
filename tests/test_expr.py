import time
import unittest

import numpy as np

import common  # noqa: F401

from vizkit import expr
from vizkit.errors import ExprError
from vizkit.expr import Namespace, evaluate, evaluate_scalar, names_used, parse

P = Namespace("P", {"skim": {"data": {"events": 1200, "tags": [3, 4, 5]}, "rows": 1200}, "raw": {"rows": 1500}})
V = Namespace("V", {"a": 5.0, "arr": np.array([1.0, 2.0, 3.0, 4.0]), "n": 3}, unknown={"broken": "extract failed"})
U = Namespace("U", {"a": 0.5, "arr": np.array([0.1, 0.1, 0.1, 0.1])})


def ev(text):
    return evaluate(text, P, V, U)


class AcceptedTests(unittest.TestCase):
    def test_the_two_examples_of_the_spec(self):
        self.assertEqual(ev("P['skim']['data']['events']"), 1200)
        self.assertEqual(ev("V['a'] / 2"), 2.5)

    def test_arithmetic_and_precedence(self):
        self.assertEqual(ev("1 + 2 * 3"), 7)
        self.assertEqual(ev("(1 + 2) * 3"), 9)
        self.assertEqual(ev("2 ** 3 ** 2"), 512.0)
        self.assertEqual(ev("-3 + +5"), 2)
        self.assertEqual(ev("7 % 4"), 3)
        self.assertEqual(ev("1 / 4"), 0.25)
        self.assertEqual(ev("1.5e-3 * 1000"), 1.5)

    def test_namespaces_and_integer_keys(self):
        self.assertEqual(ev("P['raw']['rows'] - P['skim']['rows']"), 300)
        self.assertEqual(ev("P['skim']['data']['tags'][1]"), 4)
        self.assertEqual(ev("P['skim']['data']['tags'][-1]"), 5)
        self.assertEqual(ev("U['a'] * 2"), 1.0)
        self.assertEqual(ev("V['arr'][2]"), 3.0)

    def test_arrays_work_elementwise(self):
        np.testing.assert_allclose(ev("V['arr'] * 2 + 1"), [3, 5, 7, 9])
        np.testing.assert_allclose(ev("V['arr'] ** 2"), [1, 4, 9, 16])
        np.testing.assert_allclose(ev("-V['arr']"), [-1, -2, -3, -4])

    def test_lists_and_tuples(self):
        self.assertEqual(ev("[1, 2, 3]"), [1, 2, 3])
        self.assertEqual(ev("(1, 2)"), (1, 2))
        self.assertEqual(ev("sum([1, 2, 3])"), 6.0)
        self.assertEqual(ev("[1, 2, 3][1]"), 2)

    def test_the_nine_functions(self):
        self.assertEqual(ev("abs(-2)"), 2)
        np.testing.assert_allclose(ev("abs(V['arr'] - 2.5)"), [1.5, 0.5, 0.5, 1.5])
        self.assertEqual(ev("min(3, 1, 2)"), 1.0)
        self.assertEqual(ev("max(V['arr'])"), 4.0)
        self.assertEqual(ev("sqrt(16)"), 4.0)
        self.assertAlmostEqual(ev("exp(1)"), 2.718281828459045)
        self.assertAlmostEqual(ev("log(2.718281828459045)"), 1.0)
        self.assertAlmostEqual(ev("log10(1000)"), 3.0)
        self.assertEqual(ev("sum(V['arr'])"), 10.0)
        self.assertEqual(ev("mean(V['arr'])"), 2.5)
        self.assertEqual(ev("mean(1, 2, 6)"), 3.0)
        np.testing.assert_allclose(ev("sqrt(V['arr'])"), [1, 2 ** 0.5, 3 ** 0.5, 2])

    def test_names_used(self):
        self.assertEqual(names_used("V['a'] + U['b'] * P['skim']['rows']"), {"P": {"skim"}, "V": {"a"}, "U": {"b"}})
        self.assertEqual(names_used("3.0"), {"P": set(), "V": set(), "U": set()})
        self.assertEqual(names_used("sum([V['x'], V['y']]) / V['x']")["V"], {"x", "y"})

    def test_evaluate_scalar(self):
        self.assertEqual(evaluate_scalar("V['a'] * 2", P, V, U), 10.0)
        self.assertIsInstance(evaluate_scalar("P['raw']['rows']", P, V, U), float)
        self.assertEqual(evaluate_scalar("sum(V['arr'])", P, V, U), 10.0)


class ForbiddenTests(unittest.TestCase):
    def rejects(self, text, *needles):
        with self.assertRaises(ExprError, msg=text) as cm:
            parse(text)
        for needle in needles:
            self.assertIn(needle, str(cm.exception), msg=text)

    def test_attributes(self):
        self.rejects("V['a'].real", "Attribute")
        self.rejects("().__class__", "Attribute")

    def test_calls_of_anything_else(self):
        self.rejects("__import__('os')", "__import__")
        self.rejects("open('x')", "open")
        self.rejects("os.system('true')", "Attribute")
        self.rejects("round(1.5)", "round")
        self.rejects("float(V['a'])", "float")
        self.rejects("V['a'](3)", "Subscript")

    def test_other_names(self):
        self.rejects("x + 1", "name 'x'")
        self.rejects("os", "name 'os'")
        self.rejects("True", "True")
        self.rejects("None", "None")
        self.rejects("abs", "name 'abs'")
        self.rejects("sum + 1", "name 'sum'")

    def test_bare_namespaces(self):
        self.rejects("V", "must be subscripted")
        self.rejects("sum(P)", "must be subscripted")
        self.rejects("V + 1", "must be subscripted")

    def test_lambda_comprehension_and_friends(self):
        self.rejects("lambda: 1", "Lambda")
        self.rejects("[x for x in [1, 2]]", "ListComp")
        self.rejects("{x for x in [1]}", "SetComp")
        self.rejects("(x for x in [1])", "GeneratorExp")
        self.rejects("{1: 2}", "Dict")
        self.rejects("{1, 2}", "Set")
        self.rejects("f'{1}'", "JoinedStr")
        self.rejects("1 if True else 2", "IfExp")
        self.rejects("1 < 2", "Compare")
        self.rejects("1 and 2", "BoolOp")
        self.rejects("not 1", "Not")
        self.rejects("~1", "Invert")
        self.rejects("[*V['arr']]", "Starred")
        self.rejects("(x := 1)", "NamedExpr")

    def test_other_operators(self):
        self.rejects("7 // 2", "FloorDiv")
        self.rejects("1 | 2", "BitOr")
        self.rejects("1 & 2", "BitAnd")
        self.rejects("1 << 2", "LShift")
        self.rejects("V['arr'] @ V['arr']", "MatMult")

    def test_constants_other_than_numbers(self):
        self.rejects("'abc'", "numeric")
        self.rejects("1 + 'a'", "numeric")
        self.rejects("b'x'", "numeric")
        self.rejects("1j", "numeric")

    def test_subscripts(self):
        self.rejects("V[V['a']]", "constant string key", "Subscript")
        self.rejects("V['arr'][0:2]", "Slice")
        self.rejects("V[1.5]", "constant string key", "Constant")
        self.rejects("V['a', 'b']", "Tuple")
        self.rejects("V[0]", "constant string key")
        self.rejects("V['arr'][1.5]", "constant string or integer")
        self.rejects("V['arr'][True]", "constant string or integer")
        self.rejects("P['a']['b']['c'][x]", "constant string or integer", "Name")

    def test_call_arguments(self):
        self.rejects("max(1, key=3)", "keyword")
        self.rejects("max(*[1, 2])", "Starred")
        self.rejects("sum()", "needs an argument")

    def test_syntax_and_empty(self):
        self.rejects("import os", "syntax error")
        self.rejects("1 +", "syntax error")
        self.rejects("x = 1", "syntax error")
        self.rejects("", "non-empty")
        self.rejects("   ", "non-empty")
        with self.assertRaises(ExprError):
            parse(None)  # type: ignore[arg-type]

    def test_the_message_names_the_column(self):
        with self.assertRaisesRegex(ExprError, "at column 5"):
            parse("1 + (2 < 3)")


class EvaluationErrorTests(unittest.TestCase):
    def fails(self, text, needle=None):
        with self.assertRaises(ExprError, msg=text) as cm:
            ev(text)
        if needle:
            self.assertIn(needle, str(cm.exception), msg=text)

    def test_arithmetic_failures_are_expression_errors(self):
        self.fails("1 / 0", "ZeroDivisionError")
        self.fails("5 % 0", "ZeroDivisionError")
        self.fails("sqrt(-1)", "ValueError")
        self.fails("log(0)", "ValueError")
        self.fails("(-8) ** 0.5", "ValueError")  # not a complex number
        self.fails("exp(1000)", "OverflowError")

    def test_a_power_tower_cannot_hang_the_build(self):
        start = time.time()
        self.fails("10 ** 10 ** 10", "OverflowError")
        self.fails("9 ** 9 ** 9 ** 9", "OverflowError")
        self.assertLess(time.time() - start, 1.0)

    def test_missing_and_unknown_entries(self):
        self.fails("V['nope']", "no such entry")
        self.fails("P['nope']['rows']", "no such entry")
        self.fails("V['broken'] + 1", "unknown: extract failed")
        self.fails("P['skim']['data']['missing']", "KeyError")
        self.fails("P['skim']['data']['tags'][7]", "IndexError")
        self.fails("V['a'][0]", "TypeError")

    def test_evaluate_scalar_demands_a_finite_number(self):
        for text in ("V['arr']", "[1, 2]", "V['arr'] / 0"):
            with self.assertRaises(ExprError, msg=text):
                evaluate_scalar(text, P, V, U)
        with self.assertRaisesRegex(ExprError, "non-finite"):
            evaluate_scalar("sqrt(V['arr'] - 10)[0]", P, V, U)
        with self.assertRaisesRegex(ExprError, "did not give a number"):
            evaluate_scalar("P['skim']['data']", P, V, U)

    def test_function_arity(self):
        self.fails("abs(1, 2)", "exactly one")
        self.fails("sqrt(1, 2)", "exactly one")

    def test_the_parse_cache_does_not_hide_errors(self):
        for _ in range(3):
            with self.assertRaises(ExprError):
                parse("x")


class NamespaceTests(unittest.TestCase):
    def test_messages(self):
        ns = Namespace("V", {"a": 1}, unknown={"b": "no product"})
        self.assertEqual(ns["a"], 1)
        with self.assertRaisesRegex(ExprError, "V\\['b'\\] is unknown: no product"):
            ns["b"]
        with self.assertRaisesRegex(ExprError, "known: a"):
            ns["c"]
        self.assertIn("a", ns)
        self.assertNotIn("b", ns)


if __name__ == "__main__":
    unittest.main()
