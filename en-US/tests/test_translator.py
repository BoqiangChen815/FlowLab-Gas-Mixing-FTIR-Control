from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import TimeoutError as FutureTimeout
import json
import unittest
from unittest.mock import patch

import translator
from app import Bridge
from controller import Controller
from translator import LANGUAGES, Translator


class FakeEdge:
    made = []

    def __init__(self, folder):
        self.alive = True
        self.calls = []
        self.waits = 0
        self.progress = 0
        self.supported = {"de": "downloadable"}
        FakeEdge.made.append(self)

    def start(self, expression):
        self.calls.append(expression)
        return expression

    def finish(self, task, timeout):
        if self.waits:
            self.waits -= 1
            raise FutureTimeout
        return True

    def call(self, expression, timeout=30):
        self.calls.append(expression)
        if expression == "progress":
            return self.progress
        if expression.startswith("languages("):
            return self.supported
        code, texts = json.loads("[" + expression[4:-1] + "]")
        return [code + ":" + text for text in texts]

    def close(self):
        self.alive = False


class TranslatorTests(unittest.TestCase):
    def setUp(self):
        FakeEdge.made = []
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.item = Translator(self.folder, FakeEdge)
        self.addCleanup(self.item.close)

    def test_nothing_starts_until_translation_is_used(self):
        self.assertEqual(self.item.saved(), "")
        self.assertEqual(self.item.status()["state"], "idle")
        self.assertEqual(FakeEdge.made, [])

    def test_cache_avoids_repeat_work_and_survives_restart(self):
        self.assertEqual(self.item.text("de", ["Set", "Stop", "Set"]), ["de:Set", "de:Stop", "de:Set"])
        self.assertEqual(FakeEdge.made[0].calls, ['run("de",["Set", "Stop"])'])
        self.item.text("de", ["Stop"])
        self.assertEqual(len(FakeEdge.made[0].calls), 1)
        again = Translator(self.folder, FakeEdge)
        self.addCleanup(again.close)
        self.assertEqual(again.text("de", ["Stop"]), ["de:Stop"])
        self.assertEqual(len(FakeEdge.made), 1)

    def test_damaged_files_are_ignored(self):
        (self.folder / "cache").mkdir()
        for content in ("{", "[]", '{"Set": 4}'):
            (self.folder / "cache/de.json").write_text(content, encoding="utf-8")
            (self.folder / "language.json").write_text(content, encoding="utf-8")
            item = Translator(self.folder, FakeEdge)
            self.addCleanup(item.close)
            self.assertEqual(item.text("de", ["Set"]), ["de:Set"])
            self.assertEqual(item.saved(), "")

    def test_rejects_unknown_languages_and_unusual_input(self):
        for code in ("", "xx", "../de", "de\"),alert(("):
            with self.assertRaises(ValueError):
                self.item.text(code, ["Set"])
            with self.assertRaises(ValueError):
                self.item.prepare(code)
        for texts in ("Set", [4], ["x" * 4001], ["x"] * 201, None):
            with self.assertRaises(ValueError):
                self.item.text("de", texts)
        self.assertEqual(FakeEdge.made, [])

    def test_text_cannot_escape_into_the_page_script(self):
        text = '"]);alert(1);run("de",["'
        self.assertEqual(self.item.text("de", [text]), ["de:" + text])

    def test_reports_download_progress_and_stall(self):
        self.item.languages()
        edge = FakeEdge.made[0]
        edge.waits, edge.progress = 2, .4
        self.item.prepare("de")
        self.assertEqual(self.item.status()["state"], "ready")
        edge.waits = 5
        with patch.object(translator, "STALL_SECONDS", -1), self.assertRaisesRegex(RuntimeError, "stalled"):
            edge.progress = 0
            self.item.prepare("de")
        self.assertFalse(edge.alive)

    def test_old_edge_has_a_clear_message(self):
        with patch.object(FakeEdge, "call", return_value=None), self.assertRaisesRegex(RuntimeError, "148"):
            self.item.languages()

    def test_restarts_edge_after_idle_and_not_after_closing(self):
        self.item.text("de", ["Set"])
        self.item._sleep()
        self.assertFalse(FakeEdge.made[0].alive)
        self.item.text("de", ["Stop"])
        self.assertEqual(len(FakeEdge.made), 2)
        self.item.close()
        with self.assertRaises(RuntimeError):
            self.item.text("de", ["New"])

    def test_language_codes_are_unique(self):
        self.assertEqual(len(LANGUAGES), len(set(LANGUAGES)))


class BridgeTests(unittest.TestCase):
    def test_remembers_choice_and_never_reaches_the_controller(self):
        with TemporaryDirectory() as folder:
            control = Controller(folder)
            bridge = Bridge(control)
            bridge._translator = Translator(Path(folder) / "translation", FakeEdge)
            with closing(control), closing(bridge._translator), patch.object(control, "command") as command:
                self.assertTrue(bridge.translate("prepare", {"language": "de"})["ok"])
                self.assertEqual(bridge.translate("saved", {})["language"], "de")
                self.assertEqual(bridge.translate("text", {"language": "de", "texts": ["Set"]})["texts"], ["de:Set"])
                self.assertFalse(bridge.translate("prepare", {"language": "xx"})["ok"])
                self.assertFalse(bridge.translate("start", {})["ok"])
                self.assertTrue(bridge.translate("off", {})["ok"])
                self.assertEqual(bridge.translate("saved", {})["language"], "")
                command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
