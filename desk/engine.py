"""Route a support conversation and build a traceable draft from approved text."""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, Protocol, Sequence

DATA = Path(__file__).with_name("data")
Category = Literal["access", "billing", "exports", "workspace", "other"]
Route = Literal["draft", "clarify", "handoff"]
CATEGORIES: tuple[Category, ...] = ("access", "billing", "exports", "workspace", "other")
POLICY_VERSION = "2026-12-01.3"


@dataclass(frozen=True)
class Article:
    id: str
    category: Category
    title: str
    section: str
    terms: list[str]
    passage: str
    version: str


@dataclass(frozen=True)
class Message:
    role: Literal["customer", "desk"]
    text: str


@dataclass(frozen=True)
class Citation:
    id: str
    version: str
    title: str
    quote: str

    @classmethod
    def from_article(cls, article: Article) -> Citation:
        return cls(article.id, article.version, article.title, article.passage)


@dataclass(frozen=True)
class Candidate:
    id: str
    title: str
    score: int


@dataclass(frozen=True)
class Selection:
    article_id: str | None
    input_tokens: int
    output_tokens: int
    model: str


class Selector(Protocol):
    def choose(self, history: Sequence[Message], articles: Sequence[Article]) -> Selection: ...


@dataclass(frozen=True)
class Result:
    category: Category
    route: Route
    reason: str
    policy: str
    mode: str
    draft: str | None
    question: str | None
    handoff_summary: str | None
    citations: tuple[Citation, ...]
    candidates: tuple[Candidate, ...]
    history: tuple[Message, ...]
    latency_ms: float
    input_tokens: int
    output_tokens: int
    model: str | None

    def payload(self) -> dict[str, object]:
        return asdict(self)


def load_articles() -> tuple[Article, ...]:
    return tuple(Article(**item) for item in json.loads((DATA / "knowledge.json").read_text(encoding="utf-8")))


def words(text: str) -> str:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    irregular = {"invoices": "invoice", "permissions": "permission", "teammates": "teammate",
                 "charged": "charge", "charges": "charge",
                 "invited": "invite", "inviting": "invite", "exporting": "export"}
    return " ".join(irregular.get(token, token[:-1] if len(token) > 3 and
                                  token.endswith("s") and not token.endswith("ss") else token)
                    for token in tokens)


def contains(normalized: str, phrase: str) -> bool:
    return f" {words(phrase)} " in f" {normalized} "


def term_score(text: str, terms: Sequence[str]) -> int:
    matched = {words(term) for term in terms if contains(text, term)}
    if not matched:
        return 0
    strongest = max(3 + 3 * phrase.count(" ") for phrase in matched)
    return strongest + min(len(matched) - 1, 3)


# Policy gates run before the model and can never be overridden by its output.
RISK: tuple[tuple[Category, str, str], ...] = (
    ("access", r"compromis|unauthori.ed (?:login|sign.in|access)|(?:someone|stranger).{0,45}(?:account|logged in)|"
     r"(?:no|without|lost|never saved|don.t have).{0,25}(?:recovery|backup) code",
     "Account ownership or recovery needs verification."),
    ("access", r"(?:already|several times|multiple times|twice|three times).{0,32}(?:spam|reset link|reset email)|"
     r"(?:password reset|reset link|reset email).{0,80}already checked spam",
     "The usual account recovery steps have already been tried."),
    ("billing", r"refund|chargeback|duplicat.{0,12}(?:charge|payment|debit)|charg(?:e|ed).{0,28}twice|"
     r"(?:two|second).{0,14}(?:payments?|charges?|debits?)|unauthori.ed (?:payment|charge)|"
     r"(?:charged|billed|debited).{0,20}(?:again|both times)|(?:card|payment).{0,18}(?:declined|rejected)",
     "A billing specialist needs to review the transaction."),
    ("workspace", r"(?:transfer|change).{0,25}owner(?:ship)?|delete.{0,15}workspace|remove.{0,20}(?:owner|admin)",
     "Workspace ownership or deletion needs operator review."),
    ("exports", r"(?:csv|pdf|export|download).{0,30}(?:fail|blank|empty|broken|missing rows|tim(?:e|es|ed) out|404|500)|"
     r"(?:error|fail|blank|empty).{0,20}(?:csv|pdf|export|download)|"
     r"\b(?:export|download)\w*.{0,80}\b(?:tim(?:e|es|ed)[ -]out|timeout)\b",
     "The export failure needs investigation."),
)
EXPORT_TERMS = ("export", "download report", "report download", "report file", "take a report")
CSV_TERMS = ("csv", "spreadsheet", "excel", "raw rows", "table data", "raw data", "comma separated")
PDF_TERMS = ("pdf", "print", "printable", "page layout", "snapshot")
AMBIGUOUS = "Which format do you need: CSV for the report’s rows, or PDF for its page layout?"
UNKNOWN = "Could you tell us what you were trying to do and what stopped you?"
ROLE_CHANGE = re.compile(
    r"\b(?:promote|demote|downgrade|upgrade) (?:[a-z0-9]+ ){0,4}(?:viewer|editor|member|admin)\b"
)


class Engine:
    def __init__(self, articles: Sequence[Article] | None = None, selector: Selector | None = None):
        self.articles = tuple(articles if articles is not None else load_articles())
        self.selector = selector
        self.terms = {article.id: tuple(words(term) for term in article.terms)
                      for article in self.articles}

    def run(self, history: Sequence[Message], subject: str = "") -> Result:
        started = time.perf_counter_ns()
        customer_messages = [entry.text for entry in history if entry.role == "customer"]
        subject_terms = words(subject)
        all_text = " ".join([subject_terms, *(words(text) for text in customer_messages)])
        recent = words(customer_messages[-1]) if customer_messages else ""
        risk_text = "\n".join([subject, *customer_messages]).lower().replace("’", "'")

        role_change_intent = ROLE_CHANGE.search(all_text) is not None

        def score(article: Article) -> int:
            relevance = term_score(all_text, self.terms[article.id])
            relevance += term_score(subject_terms, self.terms[article.id]) // 2
            # Specific role-change language outweighs a generic member mention.
            if article.id == "KB-402" and role_change_intent:
                relevance += 7
            return relevance

        scored = sorted(
            ((score(article), article) for article in self.articles),
            key=lambda item: (-item[0], item[1].id),
        )
        matches = [(score, article) for score, article in scored if score]
        already_asked = any(entry.role == "desk" for entry in history)
        export_intent = any(contains(all_text, term) for term in EXPORT_TERMS)
        csv_intent = any(contains(recent, term) for term in CSV_TERMS)
        pdf_intent = any(contains(recent, term) for term in PDF_TERMS)
        category: Category = matches[0][1].category if matches else "other"
        if export_intent and category in ("exports", "other"):
            category = "exports"

        def result(route: Route, reason: str, *, source: Article | None = None,
                   question: str | None = None, selection: Selection | None = None) -> Result:
            candidates = tuple(Candidate(article.id, article.title, score) for score, article in matches[:4])
            evidence = ([source] if source else
                        [article for _, article in matches if article.category == category][:2] if route == "handoff" else [])
            summary = None
            if route == "handoff" and customer_messages:
                first = customer_messages[0].strip()
                summary = first[:240] + ("…" if len(first) > 240 else "")
            return Result(
                category, route, reason, POLICY_VERSION, "llm" if self.selector else "offline",
                f"Hi,\n\n{source.passage}\n\nBest,\nOrbit Cloud Support" if source else None,
                question, summary, tuple(map(Citation.from_article, evidence)), candidates, tuple(history),
                round((time.perf_counter_ns() - started) / 1_000_000, 4),
                selection.input_tokens if selection else 0, selection.output_tokens if selection else 0,
                selection.model if selection else None,
            )

        for risk_category, pattern, reason in RISK:
            if re.search(pattern, risk_text):
                category = risk_category
                return result("handoff", reason)

        if category == "exports" and export_intent:
            # A direct answer to the clarification takes priority over the original
            # wording. If it still contains both formats, ask once then hand off.
            if not already_asked:
                csv_intent = csv_intent or any(contains(all_text, term) for term in CSV_TERMS)
                pdf_intent = pdf_intent or any(contains(all_text, term) for term in PDF_TERMS)
            if csv_intent != pdf_intent:
                format_id = "KB-301" if csv_intent else "KB-302"
                format_article = next((article for article in self.articles if article.id == format_id), None)
                if format_article:
                    matches = [(score, article) for score, article in matches if article.id == format_id]
                    if not matches:
                        return result("handoff", "The requested export guide could not be verified.")
            elif already_asked:
                return result("handoff", "The export format remains unclear after one follow-up.")
            else:
                return result("clarify", "The report format is missing or ambiguous.", question=AMBIGUOUS)

        candidates = [article for _, article in matches if article.category == category][:3]
        if not candidates:
            if already_asked:
                return result("handoff", "No verified guide after one follow-up.")
            if len(recent.split()) <= 6:
                return result("clarify", "There is too little detail to identify the issue.", question=UNKNOWN)
            return result("handoff", "No verified knowledge base article covers the request.")

        if self.selector:
            try:
                model_history = list(history)
                if subject and model_history:
                    first = model_history[0]
                    model_history[0] = Message(first.role, f"Subject: {subject}\n{first.text}")
                selection = self.selector.choose(model_history, candidates)
            except (OSError, TimeoutError, ValueError):
                return result("handoff", "The model is unavailable or returned an invalid result.")
            selected = next((article for article in candidates if article.id == selection.article_id), None)
            if not selected:
                reason = ("The model found no applicable article." if selection.article_id is None
                          else "The model proposed a source outside the retrieved set.")
                return result("handoff", reason, selection=selection)
            return result("draft", "A retrieved article supports a draft for review.", source=selected, selection=selection)
        return result("draft", "The top matching article supports a draft for review.", source=candidates[0])
