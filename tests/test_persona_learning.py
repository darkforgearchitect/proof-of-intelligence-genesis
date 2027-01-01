import unittest
from poi_node.persona_learning import derive_preferences, next_followups, behavioral_context
from poi_node.deepml_delegation import delegation_plan


class PersonaLearningTests(unittest.TestCase):
    def setUp(self):
        self.entries = [{"domain": "engineering", "question_id": "engineering-01",
                         "answer": "I verify changes with tests", "source_hash": "a" * 64}]

    def test_consent(self):
        with self.assertRaises(PermissionError):
            derive_preferences(self.entries)
        with self.assertRaises(PermissionError):
            next_followups(self.entries)

    def test_preferences_are_not_verified(self):
        preference = derive_preferences(self.entries, consent=True)[0]
        self.assertEqual(preference["evidence_type"], "self_report")
        self.assertFalse(preference["verified"])
        self.assertIn("untrusted", behavioral_context([preference], consent=True))

    def test_followup(self):
        result = next_followups(self.entries, consent=True)
        self.assertEqual(result[0]["parent_question_id"], "engineering-01")
        self.assertTrue(result[0]["optional"])

    def test_delegation_does_not_execute(self):
        plan = delegation_plan("Debug Rails PostgreSQL authentication error")
        self.assertIn("database", plan["roles"])
        self.assertIn("security", plan["roles"])
        self.assertEqual(plan["execution"], "none")
        self.assertFalse(plan["human_identity_assumed"])


if __name__ == "__main__":
    unittest.main()
