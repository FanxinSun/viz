import unittest

import common  # noqa: F401  (puts the repository on sys.path)

from vizkit import registry
from vizkit.errors import RegistryError


class Dummy:
    pass


class RegistryTests(unittest.TestCase):
    def tearDown(self):
        for key in ("t-a", "t-b"):
            registry.clear_scope(key)
        for what in ("form", "kind", "extractor"):
            registry._BUILTIN[what].pop("__fake__", None)

    def test_decorators_register_in_the_active_scope(self):
        with registry.scope("t-a"):
            registry.register_form("fx")(Dummy)

            @registry.register_kind("kx", forms=["fx"])
            def kx(form, value, spec, ctx):  # pragma: no cover
                return None

            @registry.register_extractor("ex")
            def ex(spec, form, ctx):  # pragma: no cover
                return None

        self.assertIsInstance(registry.get_form("fx", "t-a"), Dummy)
        self.assertEqual(registry.get_form("fx", "t-a").name, "fx")
        self.assertEqual(registry.get_kind("kx", "t-a").forms, ("fx",))
        self.assertIs(registry.get_extractor("ex", "t-a").func, ex)
        # invisible outside its scope
        with self.assertRaises(RegistryError):
            registry.get_form("fx", "t-b")
        with self.assertRaises(RegistryError):
            registry.get_form("fx")

    def test_duplicate_in_one_scope_is_an_error(self):
        with registry.scope("t-a"):
            registry.register_form("fx")(Dummy)
            with self.assertRaisesRegex(RegistryError, "already registered"):
                registry.register_form("fx")(Dummy)
            registry.register_extractor("ex")(lambda spec, form, ctx: None)
            with self.assertRaisesRegex(RegistryError, "already registered"):
                registry.register_extractor("ex")(lambda spec, form, ctx: None)
            registry.register_kind("kx", forms=["fx"])(lambda *a: None)
            with self.assertRaisesRegex(RegistryError, "already registered"):
                registry.register_kind("kx", forms=["fx"])(lambda *a: None)

    def test_same_name_in_two_scopes_is_fine(self):
        for key in ("t-a", "t-b"):
            with registry.scope(key):
                registry.register_form("fx")(Dummy)
        self.assertIsNot(registry.get_form("fx", "t-a"), registry.get_form("fx", "t-b"))

    def test_a_local_name_cannot_shadow_a_builtin(self):
        registry._BUILTIN["form"]["__fake__"] = Dummy()
        with registry.scope("t-a"):
            with self.assertRaisesRegex(RegistryError, "built-in"):
                registry.register_form("__fake__")(Dummy)
        with self.assertRaisesRegex(RegistryError, "built-in"):
            registry.register_form("__fake__")(Dummy)

    def test_unknown_name_lists_what_is_registered(self):
        with registry.scope("t-a"):
            registry.register_form("fx")(Dummy)
        with self.assertRaisesRegex(RegistryError, "unknown form 'nope'.*fx"):
            registry.get_form("nope", "t-a")

    def test_clear_scope_allows_a_fresh_registration(self):
        with registry.scope("t-a"):
            registry.register_form("fx")(Dummy)
        registry.clear_scope("t-a")
        with registry.scope("t-a"):
            registry.register_form("fx")(Dummy)

    def test_empty_name_is_rejected(self):
        with self.assertRaises(RegistryError):
            registry.register_form("")(Dummy)


if __name__ == "__main__":
    unittest.main()
