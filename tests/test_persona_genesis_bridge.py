import json
import tempfile
import unittest
from pathlib import Path
from poi_node.persona_genesis_bridge import PersonaGenesisBridge


class PersonaGenesisBridgeTests(unittest.TestCase):
    def test_consent_import_revision_and_forget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "persona_private.json"
            (root / "persona_questions.json").write_text(json.dumps([
                {"id": "identity-01", "domain": "identity", "question": "How do you describe yourself?"}
            ]), encoding="utf-8")
            source.write_text(json.dumps({"consent": True, "custom": [],
                "answers": {"identity-01": {"text": "A systems thinker"}}}), encoding="utf-8")
            with PersonaGenesisBridge(root / "private") as bridge:
                with self.assertRaises(PermissionError):
                    bridge.import_questionnaire(source)
                result = bridge.import_questionnaire(source, consent=True)
                self.assertEqual(result["imported"], 1)
                self.assertFalse(result["long_term_promoted"])
                self.assertEqual(bridge.preferences("identity")[0]["answer"], "A systems thinker")
                self.assertEqual(bridge.forget(), 1)
                self.assertEqual(bridge.preferences(), [])

    def test_source_consent_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "persona_questions.json").write_text("[]", encoding="utf-8")
            source = root / "persona_private.json"
            source.write_text('{"consent":false,"answers":{}}', encoding="utf-8")
            with PersonaGenesisBridge(root / "private") as bridge:
                with self.assertRaises(PermissionError):
                    bridge.import_questionnaire(source, consent=True)


if __name__ == "__main__":
    unittest.main()
