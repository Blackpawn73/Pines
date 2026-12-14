import unittest

from pines.actions import UNTAGGED, clean_text, collect_actions, priority_of
from pines.model import Status
from pines.textfile import loads


class ActionParseTest(unittest.TestCase):
    def test_priority_tags_are_case_insensitive(self):
        self.assertEqual(priority_of("send #HIGH @TUT"), "high")
        self.assertEqual(priority_of("send #none"), UNTAGGED)

    def test_clean_text_removes_priority_tags(self):
        self.assertEqual(clean_text("Send form #urgent @TUT"), "Send form @TUT")

    def test_collects_open_checkboxes_only(self):
        tree = loads("Work\n\t[ ] Send form #high\n\t[x] Done #urgent\n\t[ ] Untagged\n")
        items = collect_actions(tree)
        self.assertEqual([(item.text, item.priority) for item in items], [("Send form", "high"), ("Untagged", UNTAGGED)])
        self.assertEqual(items[0].path, ("Work",))
        self.assertIs(items[0].node.status, Status.TODO)

    def test_orders_by_priority_then_document_order(self):
        tree = loads("[ ] medium #medium\n[ ] urgent #urgent\n[ ] low #low\n[ ] high #high\n[ ] bare\n")
        self.assertEqual([item.priority for item in collect_actions(tree)], ["urgent", "high", "medium", "low", UNTAGGED])


if __name__ == "__main__":
    unittest.main()
