# Engineering notes

## Evaluation

The 26 release cases were written after development on the 35-case dev set. Both engines initially routed 25 of 26 cases correctly. The offline ranker matched 12 of 13 expected sources, and the LLM matched 13 of 13. The baseline reports are available in the repository history.

The follow-up release treats timeouts during export as an escalation and prioritizes explicit role changes over generic mentions of new members. Both engines now route all 26 cases correctly and match all 13 expected sources. These are regression results on the same synthetic set after the fixes. They do not estimate performance on real tickets. Grounding measures whether the generated draft reproduces its cited passage. The expected-source check separately tests which article was selected.

| Measure | Offline | Local LLM |
| --- | ---: | ---: |
| Category macro F1 | 100% | 100% |
| Route accuracy | 26 / 26 | 26 / 26 |
| Handoff precision and recall | 100% / 100% | 100% / 100% |
| Expected source used | 13 / 13 | 13 / 13 |
| Drafts grounded in a versioned passage | 13 / 13 | 13 / 13 |
| Engine p95 | 0.15 ms | 647.66 ms |

The benchmark used Python 3.12.16 on macOS arm64. The local LLM was a Qwen2.5-VL-7B-Instruct Q4_K_M GGUF in text mode, served by llama.cpp at commit `f174553e1`. It completed 13 model requests with 2,774 input and 156 output tokens. Timing covers one sequential pass with the model already loaded. It excludes startup, rendering and SQLite. There were no provider fees. Hardware and electricity were outside the measurement.

[Offline report](offline-report.json) · [Local LLM report](llm-report.json) · [Release suite](../evals/release.json) · [Quality gates](../evals/gates.json)

```sh
python3 -m evals.run --out /tmp/relay-offline.json
python3 -m evals.run --engine llm --out /tmp/relay-llm.json
```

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

[GitHub Actions](../.github/workflows/verify.yml) runs type checking, unit tests, the offline quality gates, a container smoke test, and the Chromium workflow.
