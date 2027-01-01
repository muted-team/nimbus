import unittest
from unittest.mock import patch

from modules import campaign


class CampaignReportingTest(unittest.TestCase):
    def finish(self, posts):
        state = campaign._initial_state()
        state.update(posts_per_account=2, paused_accounts=["one"] if posts == 1 else [])
        with (patch.object(campaign, "_state", state), patch.object(campaign, "_pulse"),
              patch.object(campaign, "_save_report"), patch.object(campaign.eventlog, "say") as say):
            campaign._record_result("one", bool(posts), posts, "")
            campaign._finish("публикация завершена")
            return say.call_args.args, campaign._report(state["results"])

    def test_partial_is_warning_but_not_retryable(self):
        (message, level), report = self.finish(1)
        self.assertEqual(level, "warn")
        self.assertIn("полностью 0, частично 1, не пролито 0", message)
        self.assertEqual(report["failed"], [])
        self.assertEqual(report["published"], ["one"])

    def test_full_and_zero(self):
        self.assertEqual(self.finish(2)[0][1], "ok")
        (message, level), report = self.finish(0)
        self.assertEqual(level, "warn")
        self.assertIn("не пролито 1", message)
        self.assertEqual(report["failed"], ["one"])
