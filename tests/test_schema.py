import copy
import unittest

import common  # noqa: F401

from vizkit import schemas
from vizkit.errors import ValidationError

GOOD_PARAM = {
    "id": "calib_offset",
    "name": "calibration offset",
    "form": "scalar",
    "how": {"reader": "json", "source": "scalars.json", "value": "calib_offset.value"},
    "expectation": {"kind": "reference", "source": "spec", "set_on": "2026-11-10"},
    "significance": {"nsigma": 3},
    "action_hints": ["check the pedestal"],
}


def errors_of(name, data, file="the/file.yaml"):
    try:
        schemas.validate(name, data, file)
    except ValidationError as exc:
        return str(exc)
    return None


class WatchSchemaTests(unittest.TestCase):
    def test_good_item_passes(self):
        self.assertIsNone(errors_of("watch", [GOOD_PARAM]))

    def test_missing_required_field_names_file_item_and_field(self):
        bad = copy.deepcopy(GOOD_PARAM)
        del bad["form"]
        msg = errors_of("watch", [GOOD_PARAM, bad], "viz/watch.yaml")
        self.assertIn("viz/watch.yaml", msg)
        self.assertIn("item 'calib_offset'", msg)
        self.assertIn("'form' is a required property", msg)

    def test_bad_id_names_the_field(self):
        bad = copy.deepcopy(GOOD_PARAM)
        bad["id"] = "has space"
        msg = errors_of("watch", [bad])
        self.assertIn("field 'id'", msg)
        self.assertIn("has space", msg)

    def test_nested_field_path(self):
        bad = copy.deepcopy(GOOD_PARAM)
        bad["expectation"]["kind"] = 5
        msg = errors_of("watch", [bad])
        self.assertIn("field 'expectation.kind'", msg)

    def test_unknown_field_is_rejected(self):
        bad = copy.deepcopy(GOOD_PARAM)
        bad["signficance"] = {"nsigma": 3}
        self.assertIn("signficance", errors_of("watch", [bad]))

    def test_item_without_an_id_is_named_by_position(self):
        bad = copy.deepcopy(GOOD_PARAM)
        del bad["id"]
        self.assertIn("item #0", errors_of("watch", [bad]))

    def test_significance_keys(self):
        bad = copy.deepcopy(GOOD_PARAM)
        bad["significance"] = {"nsigma": -1}
        self.assertIn("field 'significance.nsigma'", errors_of("watch", [bad]))
        bad["significance"] = {"any_change": False}
        self.assertIn("significance.any_change", errors_of("watch", [bad]))
        bad["significance"] = {"sigma": 3}
        self.assertIn("significance", errors_of("watch", [bad]))
        ok = copy.deepcopy(GOOD_PARAM)
        ok["significance"] = None
        self.assertIsNone(errors_of("watch", [ok]))

    def test_not_a_list(self):
        self.assertIn("is not of type 'array'", errors_of("watch", {"id": "x"}))

    def test_many_errors_are_capped(self):
        msg = errors_of("watch", [{"id": "a%d" % i} for i in range(30)])
        self.assertIn("more error(s)", msg)


class ProductsSchemaTests(unittest.TestCase):
    GOOD = {"id": "raw", "stage": "acquisition", "role": "input", "path": "raw.csv", "format": "csv",
            "expected": {"exists": True, "rows": 10, "columns": ["a", "b"]}}

    def test_good(self):
        self.assertIsNone(errors_of("products", [self.GOOD]))

    def test_bad_role(self):
        bad = dict(self.GOOD, role="output")
        msg = errors_of("products", [bad])
        self.assertIn("item 'raw'", msg)
        self.assertIn("field 'role'", msg)

    def test_bad_expected(self):
        bad = dict(self.GOOD, expected={"rows": -1})
        self.assertIn("field 'expected.rows'", errors_of("products", [bad]))
        bad = dict(self.GOOD, expected={"colums": []})
        self.assertIn("expected", errors_of("products", [bad]))


class IterationsSchemaTests(unittest.TestCase):
    GOOD = {"id": "it1", "opened": "2026-11-10T09:00:00", "closed": None, "step": None, "question": None,
            "hypothesis": "first measurement", "targets": [], "config_files": [], "config_digest": None,
            "code_digest": None, "inputs": {}, "executor": None, "reason": None, "snapshot_sha256": None,
            "baseline": False, "baseline_history": []}

    def test_good(self):
        self.assertIsNone(errors_of("iterations", [self.GOOD]))

    def test_missing_field(self):
        bad = dict(self.GOOD)
        del bad["targets"]
        msg = errors_of("iterations", [bad], "viz/ledger/iterations.yaml")
        self.assertIn("viz/ledger/iterations.yaml", msg)
        self.assertIn("item 'it1'", msg)
        self.assertIn("'targets' is a required property", msg)

    def test_bad_id(self):
        bad = dict(self.GOOD, id=".hidden")
        self.assertIn("field 'id'", errors_of("iterations", [bad]))


class EyeSchemaTests(unittest.TestCase):
    GOOD = {"param": "noise_level", "iteration": "it2", "verdict": "worse", "by": "user", "seen_computed": False,
            "figure": None, "note": None, "at": "2026-11-10T09:00:00"}

    def test_good(self):
        self.assertIsNone(errors_of("eye", [self.GOOD]))

    def test_bad_verdict(self):
        bad = dict(self.GOOD, verdict="fine")
        self.assertIn("field 'verdict'", errors_of("eye", [bad]))


class SnapshotSchemaTests(unittest.TestCase):
    PARAM = {"form": "scalar", "value": {"value": 1.0, "unc": 0.1}, "within": True, "d": 0.5, "verdict": "as_expected",
             "reason": "within_first", "detail": "", "change": None, "prev_iteration": None, "eye": []}

    def snap(self, **param_over):
        return {"iteration": "it1", "built_at": "2026-11-10T09:00:00", "tools_version": "0.1.0", "project": "p",
                "config_digest": "x", "code_digest": "y", "inputs": {"raw": "abc"},
                "parameters": {"calib_offset": dict(self.PARAM, **param_over)}}

    def test_good_including_infinite_distance_and_change(self):
        self.assertIsNone(errors_of("snapshot", self.snap()))
        change = {"significant": True, "statistic": "inf", "stat_kind": "z", "direction": 1}
        self.assertIsNone(errors_of("snapshot", self.snap(d="inf", change=change)))

    def test_parameter_errors_name_the_parameter_and_field(self):
        msg = errors_of("snapshot", self.snap(verdict="great"), "viz/out/snapshots/it1.json")
        self.assertIn("viz/out/snapshots/it1.json", msg)
        self.assertIn("parameter 'calib_offset'", msg)
        self.assertIn("field 'verdict'", msg)

    def test_negative_distance_and_bad_direction(self):
        self.assertIn("field 'd'", errors_of("snapshot", self.snap(d=-1)))
        change = {"significant": True, "statistic": 1.0, "stat_kind": "z", "direction": 2}
        self.assertIn("direction", errors_of("snapshot", self.snap(change=change)))

    def test_top_level_field_missing(self):
        snap = self.snap()
        del snap["inputs"]
        self.assertIn("'inputs' is a required property", errors_of("snapshot", snap))


class ProjectSchemaTests(unittest.TestCase):
    def test_good_and_bad(self):
        self.assertIsNone(errors_of("project", {"name": "x", "products_root": "work", "code_paths": ["a.py"]}))
        self.assertIn("products_root", errors_of("project", {"products_root": 3}))
        self.assertIn("surprise", errors_of("project", {"surprise": 1}))


class SeriesSchemaTests(unittest.TestCase):
    def test_known_roles_and_entities_pass_and_unknown_role_is_rejected(self):
        good = {"roles": {"now": {"slot": 1, "marker": "o"}, "reference": {"color": "black", "marker": "s"}},
                "entities": {"curve_a": {"slot": 2, "linestyle": "--"}}}
        self.assertIsNone(errors_of("series", good))
        bad = {"roles": {"data": {"slot": 1}}}
        self.assertIn("data", errors_of("series", bad))
        with_xlabel = copy.deepcopy(GOOD_PARAM)
        with_xlabel["view"] = {"logy": False, "xlabel": "dipion mass (GeV)"}
        self.assertIsNone(errors_of("watch", [with_xlabel]))
        bad_xlabel = copy.deepcopy(GOOD_PARAM)
        bad_xlabel["view"] = {"xlabel": ""}
        self.assertIn("view.xlabel", errors_of("watch", [bad_xlabel]))


class AllSchemasLoad(unittest.TestCase):
    def test_every_schema_is_a_valid_draft_2020_12_schema(self):
        for name in schemas.SCHEMA_NAMES:
            self.assertEqual(schemas.load_schema(name)["$schema"], "https://json-schema.org/draft/2020-12/schema")


if __name__ == "__main__":
    unittest.main()
