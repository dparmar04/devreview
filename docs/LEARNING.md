# Learning tracker

You only get the skill if you can prove it. A row is DONE when its proof exists, not when the agent says so.

## Skill proof table
| Skill | Proof required | Phase | Done? |
|---|---|---|---|
| Git internals (history, diff, blame) | Fixture test for introducing-commit finder passing; you explain SZZ aloud | 1 | |
| Golden datasets and label noise | Dataset committed + noise rate in `docs/DATASET_AUDIT.md` | 1 | |
| Calling an LLM safely | Fake-client tests, live test excluded from verify, spend cap works | 2 | |
| Evals (metrics) | `docs/BASELINE.md` with recall, false alarms, cost per bug caught | 2 | |
| Regression testing for AI | Gate fails on a deliberate regression (show output) | 3 | |
| LLM-as-judge validation | Agreement % recorded in `docs/METRICS.md` | 3 | |
| Security basics | You can name what bandit, pip-audit, secret scan and prompt-injection tests each catch | 0-2 | |
| Tracing | Link to a trace where you found a real bug | 5 | |
| RAG (repo context) | Backtest before/after with a measured difference | 7 | |
| Cost engineering (routing, caching) | Cost per bug caught before/after | 8 | |

## Rules
1. **Every change needs a number.** If a change cannot be measured, you do not yet understand it.
2. **Check yourself questions** come after every task. Answer in your own words; if you cannot, ask again.
3. **Weekly explain-back:** explain one component to a friend (or record 3 minutes) with no notes. What you cannot explain goes in the re-learn list below.
4. **Failures log:** one line per bug or surprise and its real cause. This is where real learning shows up.

## Failures log
| Date | What broke | Real cause | What I learned |
|---|---|---|---|

## Re-learn list
-

## Glossary (plain English; the agent adds new terms here)
- **Virtual environment:** a private toolbox folder of Python libraries for one project, so projects cannot break each other's versions. `.venv` here.
- **Package:** a folder of Python code you can `import` by name. `devreview` is one.
- **Test:** a small program that checks one fact automatically and fails loudly when the fact stops being true.
- **Smoke test:** the smallest test that proves the thing turns on at all (name borrowed from "does it smoke when powered up").
- **Editable install:** installing your own package so it points at the source files; edits take effect with no reinstall.
- **Dependency:** another package your code needs in order to run. Listed in `pyproject.toml`, and only allowed if listed in `docs/ALLOWED_DEPS.txt`.
- **Eval:** a test suite for AI. Instead of pass/fail you measure how often it is right.
- **Golden dataset / ground truth:** examples where the correct answer is known, used as the answer key.
- **Recall:** of all real bugs, the share the reviewer caught. Like a smoke alarm that rings for real fires.
- **False alarm:** the reviewer flags something on code with no known bug. The smoke alarm ringing at toast.
- **Precision:** of everything it flagged, the share that was a real bug.
- **SZZ:** a classic method that finds the commit that introduced a bug by looking at who last touched the lines a fix removed.
- **Label noise:** wrong answers inside the answer key. It limits how much any score can be trusted.
- **Regression:** something that used to work (or score well) getting worse after a change.
- **Token:** a chunk of text (about three quarters of a word) that an LLM reads or writes; you pay per token.
- **Prompt injection:** hidden instructions inside the data an AI reads ("ignore your rules") that try to hijack it.
- **Hallucination:** an AI stating invented things confidently, such as fake functions, packages or test results.
- **Slopsquatting:** attackers publish malware under package names AI tools tend to invent; installing them runs the attacker's code.
- **Pre-push hook:** a script git runs before `git push`; if it fails, the push stops.
- **CI:** a robot that re-runs all checks on a clean machine whenever you open a pull request.
- **Branch protection:** GitHub settings that physically stop pushes to `main` unless checks pass and a human approves.
- **LLM-as-judge:** a second AI grades the first AI's work. Useless until checked against human grades.
- **Cache (record and replay):** saving an answer so the same question later costs nothing and gives the same result.
- **Exponential backoff:** waiting a bit longer after each failed attempt (e.g. 2s, 4s, 8s) instead of immediately bombarding a busy server.
- **Test double / Fake:** a lightweight simulated version of a component (like `FakeLLM`) used in unit tests to make them fast, reliable, and completely offline.
- **Schema / Strict parsing:** a strict rulebook defining required fields and data types (like TypeScript/Zod), plus validation checks that reject malformed or incomplete AI responses instead of guessing.
- **True positive / False positive / True negative / False negative:** the 4 outcomes of a detector (like a smoke alarm): **True positive** = real fire, alarm rings (bug caught); **False positive** = burned toast, alarm rings (false alarm on clean code); **True negative** = safe kitchen, alarm stays quiet (clean code passed); **False negative** = real fire, alarm stays silent (missed bug).
- **Run log / Snapshot (`runs/<timestamp>.json`):** a saved JSON receipt of one backtest run (model, settings, token cost, summary metrics, and every case result) so future changes can be compared fairly.
- **Baseline:** the first honest score of a simple, un-tuned version of the system, used as the starting line that every later improvement must beat.
- **Error bar / Confidence interval:** how blurry a percentage is due to small sample size. With only 12 cases, a single flip changes the score by 8.3%, so small changes can be pure luck.
- **Hash / Cache key (SHA-256):** a fixed-length digital fingerprint built from input data (here: model ID, prompt, and diff). Change one character and the fingerprint changes completely, invalidating old cached answers.
- **Paired comparison:** grading two versions (baseline vs candidate) on the exact same test cases and matching each case by ID, so differences reflect real behavior changes rather than easier/harder test sets.
- **Flipped case:** a case whose pass/fail result changed between two runs (for example, `Caught -> Missed` regression or `Missed -> Caught` improvement), even when overall averages look unchanged.
- *Coming in later phases:* **RAG** (the AI looks up relevant material and reads it before answering), **BM25** (classic keyword search), **vector search / pgvector** (search by meaning, using a database add-on), **re-ranking** (a final pass that puts the best results first), **router** (easy tasks to a cheap model, hard ones to a strong one), **LoRA** (a cheap way to adapt a small model to your task), **MCP** (a standard way to give an AI tools), **tracing** (a flight recorder for every AI call).
