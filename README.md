# Relay Desk · Support Desk Automation

**English** · [Українська](README.uk.md) · [Русский](README.ru.md)

**Turn a support ticket into a cited draft, a clarifying question, or a handoff an operator can act on.**

[**Interactive demo →**](https://vovkafor.github.io/routine-studio/showcase/?project=support-desk-automation&lang=en) · [Video walkthrough](docs/media/walkthrough.webm) · [Run locally](#run-locally)

## Why I built it

I wanted to automate the first few minutes of reading a support ticket: identify the issue, find the relevant policy and decide whether anything is missing. I built three explicit paths so an operator gets a usable draft when the answer is supported and a clear handoff when judgment is needed.

| **26/26** | **13/13** | **3 routes** |
| --- | --- | --- |
| Ticket routing after fixes | Expected sources | Draft, clarify, hand off |

[![Support inbox with a draft response and the knowledge base passage used](docs/demo/inbox.png)](https://vovkafor.github.io/routine-studio/showcase/?project=support-desk-automation&lang=en)

[Measurement evidence](docs/offline-report.json)

## Results at a glance

![Offline routing decisions](docs/portfolio-evidence.en.svg)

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

## Project walkthrough

[Video walkthrough](docs/media/walkthrough.webm) · [Interactive demo](https://vovkafor.github.io/routine-studio/showcase/?project=support-desk-automation&lang=en)

## Run locally

Python 3.10+. Open http://127.0.0.1:8080. Start with the six synthetic tickets, inspect an original source, and edit and save a draft. For full model inference, configure the loopback chat endpoint from the engineering guide.

```sh
python3 -m desk.server
```

## Reproduce the checks

```sh
python3 -m unittest discover -s tests -v
python3 -m evals.run --out /tmp/relay-report.json
```

## How to interpret the results

The model can select an approved article ID or abstain. It cannot send replies. Higher-risk cases go to an operator. SQLite keeps the original suggestion and edited reply separately and checks revisions before saving.

[Technical guide](docs/engineering.md)
