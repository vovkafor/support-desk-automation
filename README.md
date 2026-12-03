# Relay Desk · Support Desk Automation

**English** · [Українська](README.uk.md) · [Русский](README.ru.md)

**Turn a support ticket into a cited draft, a clarifying question, or a handoff an operator can act on.**

[**Watch the animated walkthrough →**](docs/demo/walkthrough.webp) · [Run locally](#try-it-in-a-minute) · [Evidence and limits](docs/engineering.md)

[![Support inbox with a draft response and the knowledge base passage used](docs/demo/inbox.png)](docs/demo/walkthrough.webp)

## What to look for

Open a billing question to see a draft and its source. Then select **Duplicate charge on our card**. Relay Desk passes the conversation and the escalation reason to the operator so they can pick up the case without rereading the queue.

## How it works

Ticket + conversation → routing policy → find a reference or ask for details → draft or handoff → operator review.

```mermaid
flowchart LR
    A[Ticket and history] --> B[Classify and retrieve guides]
    B --> C{Routing policy}
    C -->|Missing detail| D[Ask a follow-up]
    D -->|Customer reply| A
    C -->|Exception or no evidence| H[Operator handoff]
    C -->|Eligible guides| E[Offline ranker or local LLM]
    E -->|Verified guide| F[Draft and versioned citation]
    E -->|Abstention or failure| H
    F --> G[Operator edits and saves]
```

## Where it helps

Give support staff a consistent first pass while letting them edit the answer and keep the original evidence.

## What I verified

Both engines routed **26/26** synthetic regression cases after fixes and selected the expected source in **13/13** draft cases. These are repeat checks on that test set. The included inbox works offline.

[Offline evaluation](docs/offline-report.json) · [Local model evaluation](docs/llm-report.json)

## Try it in a minute

```sh
git clone https://github.com/vovkafor/support-desk-automation.git
cd support-desk-automation
python3 -m desk.server
```

Open [localhost:8080](http://127.0.0.1:8080). Python 3.10+ is enough. The app includes six synthetic tickets and runs without model downloads or API keys.

| Open this ticket | Try this |
| --- | --- |
| **Download last month’s invoice** | Run triage, open the cited article, then edit and save the draft. |
| **Export a report** | Run triage, add “I need a CSV for Excel” as a simulated reply, and run triage again. |
| **Duplicate charge on our card** | Copy the handoff with its reason and conversation history. |

## How it’s built

- **Model boundary.** The local LLM selects a retrieved article ID or abstains. Python validates it and assembles the draft from the approved text. Transaction exceptions and timeouts reach the operator before a model call.
- **Human review.** SQLite keeps the original suggestion and the reviewed reply separately. Revision checks prevent a stale browser tab or rerun from overwriting saved work.
- **Reproducibility.** The offline engine makes the same workflow available without inference. CI checks types, the evaluation gates, the Docker image and the browser workflow.

## What was measured

The first run exposed two concrete failure modes: an export timeout triggered a clarification, and the offline ranker picked an invitation article for a role change. Both have dedicated regression tests. After the fixes, both engines routed **26/26 synthetic regression cases** correctly and selected the expected source in **13/13** draft cases. In that run, p95 was **0.15 ms** offline and **648 ms** with local inference. [Offline report](docs/offline-report.json) · [Local LLM report](docs/llm-report.json)

This is a local, single-operator app for a fictional SaaS product. It keeps drafts in the workspace for review and has no outbound support integration.
