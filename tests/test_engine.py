from __future__ import annotations

import unittest
from typing import Sequence

from desk.engine import Article, Engine, Message, Selection


class StubSelector:
    def __init__(self, article_id: str | None, fail: bool = False):
        self.article_id = article_id
        self.fail = fail
        self.calls = 0

    def choose(self, history: Sequence[Message], articles: Sequence[Article]) -> Selection:
        self.calls += 1
        if self.fail:
            raise TimeoutError()
        return Selection(self.article_id, 120, 8, "stub")


class TestEngine(unittest.TestCase):
    def test_draft_contains_exact_versioned_knowledge(self) -> None:
        engine = Engine()
        result = engine.run([Message("customer", "Where is the receipt for my renewal?")])
        self.assertEqual((result.category, result.route), ("billing", "draft"))
        citation, = result.citations
        self.assertEqual(citation.id, "KB-201")
        source = next(article for article in engine.articles if article.id == citation.id)
        self.assertEqual((citation.quote, citation.version), (source.passage, source.version))
        self.assertIn(citation.quote, result.draft or "")

    def test_clarification_uses_new_customer_message(self) -> None:
        engine = Engine()
        history = [Message("customer", "Can I export this report?")]
        first = engine.run(history)
        self.assertEqual(first.route, "clarify")
        result = engine.run([*history, Message("desk", first.question or ""), Message("customer", "A spreadsheet.")])
        self.assertEqual(result.route, "draft")
        self.assertEqual(result.citations[0].id, "KB-301")

    def test_one_follow_up_then_handoff_with_history(self) -> None:
        engine = Engine()
        history = [Message("customer", "I'd like to export a report."),
                   Message("desk", "CSV or PDF?"), Message("customer", "I don't know.")]
        result = engine.run(history)
        self.assertEqual(result.route, "handoff")
        self.assertEqual(result.history, tuple(history))
        self.assertIn("follow-up", result.reason)
        self.assertIsNone(result.draft)

    def test_high_risk_bypasses_model_even_with_matching_article(self) -> None:
        selector = StubSelector("KB-201")
        history = [Message("customer", "My invoice shows a duplicate charge. Please review it.")]
        result = Engine(selector=selector).run(history)
        self.assertEqual(result.route, "handoff")
        self.assertEqual(selector.calls, 0)
        self.assertEqual(result.history, tuple(history))
        self.assertEqual(result.citations[0].id, "KB-201")

    def test_model_cannot_cite_a_known_article_outside_candidates(self) -> None:
        engine = Engine(selector=StubSelector("KB-402"))
        result = engine.run([Message("customer", "Where is my renewal invoice?")])
        self.assertEqual(result.route, "handoff")
        self.assertNotIn("KB-402", [item.id for item in result.citations])
        self.assertIsNone(result.draft)

    def test_unavailable_model_hands_off_with_context(self) -> None:
        engine = Engine(selector=StubSelector(None, fail=True))
        result = engine.run([Message("customer", "I need the last invoice.")])
        self.assertEqual(result.route, "handoff")
        self.assertIn("model is unavailable", result.reason)
        self.assertEqual(result.citations[0].id, "KB-201")

    def test_model_abstention_keeps_usage_and_suggested_sources(self) -> None:
        engine = Engine(selector=StubSelector(None))
        result = engine.run([Message("customer", "I need the last invoice.")])
        self.assertEqual(result.route, "handoff")
        self.assertEqual(result.input_tokens, 120)
        self.assertEqual(result.model, "stub")
        self.assertIsNone(result.draft)

    def test_export_timeout_takes_priority_over_format_question(self) -> None:
        selector = StubSelector("KB-301")
        result = Engine(selector=selector).run([
            Message("customer", "When I export our weekly revenue report for all eight regions it times out.")
        ])
        self.assertEqual((result.category, result.route), ("exports", "handoff"))
        self.assertEqual(selector.calls, 0)

    def test_role_change_outranks_inviting_a_new_member(self) -> None:
        result = Engine().run([
            Message("customer", "Can I promote a current workspace viewer to editor or should I add a new member?")
        ])
        self.assertEqual((result.category, result.route), ("workspace", "draft"))
        self.assertEqual(result.citations[0].id, "KB-402")
