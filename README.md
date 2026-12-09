# EmbeddedFuzz-AI

*Exploring AI-Assisted Protocol Fuzzing for Embedded Systems*

> **Phase 4 complete. Phase 5 has an offline pilot.** The harness measures parser checkpoints, groups failures, reduces inputs and runs controlled comparisons. Hosted inference is optional. The pilot uses a scripted model.

Embedded software often accepts compact binary messages that must be parsed safely despite malformed or unexpected input. Fuzzing can exercise these parsers, but different test generation strategies may reach different behaviors at different costs.

**Research question:** Under controlled execution and resource budgets, can feedback-driven AI test generation improve discovery of reproducible failures in local synthetic protocol targets compared with random, mutation-based, boundary-value, and deterministic protocol-aware generation?

Improvement is not an assumed outcome; negative and inconclusive results are useful. The project is also a practical learning path through C parsing, Python tooling, experimental design, and bounded AI workflows.

## Research objectives

- Build a host-based C protocol target modeling a small embedded device, with a reference target intended to conform to its specification and a separate intentionally vulnerable challenge target.
- Run all generators against the same target through one bounded execution harness.
- Compare random, mutation-based, boundary-value, protocol-aware, and AI-assisted generation under both equal test-count and equal wall-clock or resource budgets.
- Report reproducible failures, known synthetic bugs found, coverage where supported, runtime, duplicate inputs, and LLM usage or cost without conflating measured facts with model interpretations.

The [research questions](docs/research-questions.md) define the proposed comparisons and their limits.

## Proposed architecture

```mermaid
flowchart LR
    A[Random, mutation, boundary, and protocol-aware generators] --> H[Shared Python execution harness]
    L[LangGraph StateGraph] --> V[Structured input validation]
    V --> H
    H --> T[Local C target]
    T --> H
    H --> E[Shared measurements and reporting]
    H --> F[Bounded execution feedback]
    F --> L
```

LangGraph controls proposal and execution steps. Python validates the response format and resource limits while allowing deliberately malformed protocol bytes to reach the target. See the [architecture](docs/architecture.md).

| Technology | Role | Current state |
| --- | --- | --- |
| Markdown and Mermaid | Project documentation and proposed architecture | In use |
| C | Local synthetic target | Implemented and tested on Windows |
| Python | Harness, four generators, protocol oracle and replay | Implemented |
| LangGraph `StateGraph` | Bounded proposal and feedback loop | Tested with a scripted model |
| C checkpoints | 12 parser outcomes and guided mutation | Tested on Windows |
| OpenRouter | Optional hosted Gemma proposals | HTTP fixture tested, live run pending |

## Roadmap

- [x] **Phase 0:** Scope, proposed architecture, research plan, and public documentation.
- [x] **Phase 1:** Documented binary protocol and local C reference and challenge targets.
- [x] **Phase 2:** Shared execution harness, conventional baselines, saved inputs, and basic replay.
- [x] **Phase 3:** Bounded LangGraph agent with structured output and mock-model tests.
- [x] **Phase 4:** Coverage guidance, failure minimization, and improved deduplication.
- [ ] **Phase 5:** Reproducible benchmarking and comparison.


Milestones and acceptance criteria are in the [development roadmap](docs/development-roadmap.md). The [protocol specification](docs/protocol-design.md) defines the Phase 1 wire format.

## Getting started

After building the targets below, run these commands from the repository root with Python 3.10 or later.

```sh
python -m embeddedfuzz
python -m embeddedfuzz --hex "45 46 01 02 01 00 FF"
```

The first command sends five fixed diagnostic requests to each build. Expect one mismatch per challenge variant and none on the reference. The second command checks an invalid sensor ID. Use `--target build/reference.exe` on Windows or `--target build/reference` on Linux to select just the reference.

Exit codes are 0 for agreement including correct rejections, 1 for observed failures (expected in the challenge demo), and 2 for usage or launch errors. The harness accepts up to 256 input bytes and allows two seconds per target process and 4096 bytes per output stream. Use only the local single-process test targets.

### Run a generator

After building the targets, try the following from the repository root. Omit the executable suffix on Linux.

```sh
python -m embeddedfuzz.fuzz --target build/reference.exe --strategy mutation --seed 42 --count 48
python -m embeddedfuzz.fuzz --target build/fault-1.exe --strategy protocol --count 43
```

| Strategy | Input selection |
| --- | --- |
| `random` | Uniform length from 0 through 256 and random bytes |
| `mutation` | One bit flip, deletion, insertion or replacement on a randomly selected normal request |
| `guided` | Retain mutations reaching new parser checkpoints and mutate the growing pool |
| `boundary` | 32 fixed cases around payload, sensor ID, length and framing limits |
| `protocol` | 43 fixed cases covering commands, versions, structural errors and payload combinations |

Randomized strategies use a local PRNG with seed 0 by default. Fixed lists stop when exhausted. The execution cap defaults to 32 and accepts 1 through 1000. Duplicates run and count toward the cap.

Each run creates a new directory under `artifacts/` with one replayable JSON file per execution and a `summary.json` containing counts and configuration. Use the printed case path with `--replay` below. Exit 1 flags failing cases, including expected findings on challenge builds. Multiple cases may expose the same fault. These diagnostic runs do not establish comparative performance.

### Try the offline LangGraph workflow

After building the C targets, install the optional dependency in your Python environment. On Linux omit the executable suffix.

```sh
python -m pip install -r requirements-agent.txt
python -m unittest discover -s tests -p test_agent.py
python -m embeddedfuzz.agent --target build/fault-2.exe --count 2
python -m embeddedfuzz.agent --target build/fault-2.exe --count 2 --no-feedback
```

Both runs begin with sensor 0. Given a successful response, the scripted model tries sensor 2. The challenge target accepts this invalid ID, so the first command running the agent exits with 1. With feedback withheld, the script chooses ECHO and exits with 0. This demonstrates routing with a controlled example. It provides no evidence about live LLM effectiveness.

The graph accepts a JSON array of up to 256 byte integers. A malformed protocol frame can reach the target. An invalid model response consumes a call and skips execution. The defaults allow four executions, eight calls (`--max-calls`), two retries per proposal, five seconds of waiting per model call and a 30-second deadline for starting new work. An incomplete run exits with 2. Each run writes a summary and replayable cases under `artifacts/`. The demo runs offline without credentials.

### Record and replay a failure

After building the Windows targets, run these commands individually. On Linux omit the executable suffix.

```sh
python -m embeddedfuzz --target build/fault-2.exe --hex "45 46 01 02 01 00 FF" --save artifacts/sensor.json
python -m embeddedfuzz --target build/fault-2.exe --replay artifacts/sensor.json
```

The first command exits with 1 because the challenge target accepts sensor 255. It saves the request, expected and actual responses, diagnostics, exit code, classification, timing, limits and binary hash. Choose a new filename for each recording.

Replay checks the selected binary's SHA-256 and runs the saved bytes twice in fresh processes. Exit 0 means both observations match, including the original failure. Timing can vary. Exit 1 indicates changed behavior and exit 2 indicates a setup or record error.

### Analyze failures and run a benchmark

Rebuild the four C targets below to enable checkpoints. After installing the agent requirements, run the following from the repository root.

```sh
python -m embeddedfuzz.fuzz --strategy guided --target build/reference.exe --seed 42 --count 48
python -m embeddedfuzz.benchmark --seeds 42 73 --count 12 --seconds 0.25
python -m unittest discover -s tests -v
```

The benchmark runs offline by default. It writes a Markdown report, raw cases, trial metrics, configuration and executable hashes to a new directory under `artifacts/`. See the [experiment guide](docs/experiments.md) for grouping, reduction, the hosted free model option and interpretation.

### Build the C targets

On Windows, open the **x64 Native Tools Command Prompt for VS 2022** with the C++ Build Tools and Windows SDK installed. Run from the repository root:

```bat
if not exist build mkdir build
cl /nologo /std:c11 /W4 /WX /Fobuild\reference.obj /Febuild\reference.exe src\target.c
for %i in (1 2 3) do cl /nologo /std:c11 /W4 /WX /DEF_FAULT=%i /Fobuild\fault-%i.obj /Febuild\fault-%i.exe src\target.c
python tests/test_target.py build\reference.exe build\fault-1.exe build\fault-2.exe build\fault-3.exe
```

On Linux or WSL, use a C11 compiler and Python 3. Run from the repository root:

```sh
mkdir -p build
cc -std=c11 -Wall -Wextra -Wpedantic -Werror src/target.c -o build/reference
for fault in 1 2 3; do
    cc -std=c11 -Wall -Wextra -Wpedantic -Werror -DEF_FAULT="$fault" src/target.c -o "build/fault-$fault" || exit 1
done
python3 tests/test_target.py build/reference build/fault-1 build/fault-2 build/fault-3
```

Try a binary `PING`:

```sh
printf '\105\106\001\001\000\000' | ./build/reference | od -An -tx1
```

The expected output is `00 00 00`. The [architecture](docs/architecture.md) and [evaluation plan](docs/research-questions.md) explain how later phases will use these targets.

## Limits and future work

The parser handles one request per process and three commands without a checksum. The study covers a synthetic host process. MCU timing, peripherals, interrupts and physical hardware are outside its scope. The small fault set, hand-written baselines, instrumentation and model variability limit generalization.

Contributions should follow [CONTRIBUTING.md](CONTRIBUTING.md). This project is licensed under the [MIT License](LICENSE).
