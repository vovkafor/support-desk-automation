# Relay Desk

**Support Desk Automation** for a fictional SaaS product. Triage a ticket, ask for a missing detail, draft a reply with a versioned source, or prepare an operator handoff. A reviewer decides what to send.

```mermaid
flowchart LR
    A[Ticket and conversation] --> B[Classify and retrieve guides]
    B --> C{Routing policy}
    C -->|Missing detail| D[Clarifying question]
    D -->|Customer reply| A
    C -->|Exception or no evidence| H[Operator handoff]
    C -->|Eligible guides| E[Offline ranking or local LLM]
    E -->|Verified guide| F[Draft and citation]
    E -->|Abstention or error| H
```

![Relay Desk inbox with a billing ticket, draft reply, and versioned source](docs/demo/inbox.png)

[Watch the demo](docs/demo/walkthrough.webp) · [Offline evaluation](docs/offline-report.json) · [Local LLM evaluation](docs/llm-report.json)

## Run the demo

Use Python 3.10 or newer. The default mode uses the standard library and runs without a model, downloads, or credentials.

```sh
python3 -m desk.server
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080) and select a ticket. Click **Run triage**.

| Demo ticket | What to try |
| --- | --- |
| **SD-1048 · Download last month’s invoice** | Open the draft’s citation. Check the article ID, version, and exact passage in the knowledge base. |
| **SD-1047 · Export a report** | Triage asks for a format. Add the simulated reply “I need a CSV for Excel” and run triage again. |
| **SD-1046 · Duplicate charge on our card** | Copy the handoff. It includes the routing reason, conversation, and any articles considered. |

The sidebar links to both evaluation reports. **New ticket** lets you try your own synthetic example. The queue is stored in SQLite. **Reset demo** restores the six example tickets. To start a separate queue, pass `--db path/to/demo.sqlite3`.

## Run with a local LLM

Start a loopback [llama.cpp server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) with an instruction-tuned GGUF. Use a model and server that support JSON chat completions with token usage.

```sh
llama-server -m /path/to/model.gguf --host 127.0.0.1 --port 8081 --alias relay-local --ctx-size 4096
```

In a second terminal, run:

```sh
export DESK_MODEL_URL=http://127.0.0.1:8081/v1
export DESK_MODEL=relay-local
python3 -m desk.server --port 8082 --engine llm --db var/llm.sqlite3
```

The model sees the conversation and the retrieved articles. Its output is limited to one candidate ID or an abstention. Python checks the ID and constructs the draft using the approved passage. The policy handles clarification and higher-risk cases before a model call. Invalid output or an unavailable model results in handoff.

## Evaluation

Both engines passed the versioned [quality gates](evals/gates.json) on the same 26 author-written synthetic conversations, separate from the demo. The [release set](evals/release.json) was written after development on the [35-case dev set](evals/holdout.json). Per-case labels, mismatches, hashes, and timing are in the linked JSON reports.

| Measure | Offline | Local LLM |
| --- | ---: | ---: |
| Category macro F1 | 100% | 100% |
| Route accuracy | 96.2% | 96.2% |
| Handoff precision / recall | 100% / 90.9% | 100% / 90.9% |
| Expected source used | 92.3% | 100% |
| Drafts grounded in a versioned passage | 100% | 100% |
| Engine p95 | 0.32 ms | 646.40 ms |
| Provider fees | $0.00 | $0.00 |

The local model corrected an ambiguous workspace request that the offline ranker matched to the invitation guide. Both engines asked a follow-up for an export timeout that the rubric labeled for handoff. Grounding checks that the draft reproduces the cited passage. Expected-source accuracy separately checks that the passage applies to the request.

The reported run used Python 3.9.6 on macOS arm64. The local LLM was a Qwen2.5-VL-7B-Instruct Q4_K_M community GGUF checkpoint in text mode, served by llama.cpp at commit `f174553e1`. It completed 13 model requests using 2,774 input and 156 output tokens. Timing covers one sequential pass with the model already loaded and includes local inference for eligible cases. It excludes server startup, browser rendering, and SQLite. Fees exclude hardware and electricity. The dataset is small and uses a fixed English knowledge base.

```sh
python3 -m evals.run --out /tmp/relay-offline.json
python3 -m evals.run --engine llm --out /tmp/relay-llm.json
```

## Verify and package

```sh
python3 -m pip install -r requirements-dev.txt
python3 -m mypy
python3 -m unittest discover -s tests -v

docker build -t relay-desk .
docker run --rm -p 127.0.0.1:8080:8080 -v relay-data:/app/var relay-desk
```

For the browser smoke test, run the app with an isolated SQLite file. The test resets that queue and creates a demo ticket.

```sh
python3 -m desk.server --db /tmp/relay-browser.sqlite3
# In a second terminal
npm install --no-save playwright@1.62.1
npx playwright install chromium
node tests/browser-smoke.mjs
```

[GitHub Actions](.github/workflows/verify.yml) runs type checking, unit tests, the offline quality gates, a container smoke test, and the Chromium workflow.

Relay Desk is a single operator, local portfolio demo. There are no outbound support integrations. Any copied draft or handoff is for operator review. The sample policies cover this knowledge base and the listed ticket categories.
