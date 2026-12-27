"""validate_predicate_tree: the tier check an adversarial review asked for (#870).

Every other rule of the validator is a property:
``integration_tests.fuzz.test_predicate_rule_properties``.
"""

from django.test import SimpleTestCase

from world.predicates.validation import validate_predicate_tree


class MalformedTreeTests(SimpleTestCase):
    def _assert_one_error(self, rule: object, fragment: str) -> None:
        errors = validate_predicate_tree(rule)
        self.assertTrue(errors, "expected validation errors, got none")
        self.assertIn(fragment, "\n".join(errors))

    def test_unknown_tier_value_rejected(self) -> None:
        # Adversarial-review regression: _tier_rank raises KeyError on any
        # value outside _TIER_ORDER (even a case mismatch), which would
        # crash every later availability check — reject at author time.
        self._assert_one_error(
            {"leaf": "min_org_reputation", "params": {"org": "Guild", "tier": "Honored"}},
            "must be one of",
        )
        self._assert_one_error(
            {"leaf": "min_society_standing", "params": {"society": "S", "tier": "bogus"}},
            "must be one of",
        )
