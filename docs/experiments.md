# Running the protocol experiments

Build the four executables and install the optional agent requirements using the [README](../README.md). Run from the repository root. Omit the executable suffix on Linux. Rebuilding can change a binary hash, so preserve binaries needed for older records.

## Reproduce and shrink a failure

Run each command separately. The first deliberately produces a mismatch and exits with status 1. Use a fresh filename for each recording.

```sh
python -m embeddedfuzz --target build/fault-3.exe --hex "45 46 01 01 00 00 AA BB CC DD" --save artifacts/trailing.json
python -m embeddedfuzz.analysis --target build/fault-3.exe artifacts/trailing.json
```

The challenge accepts a PING with surplus bytes. The analyzer checks the executable hash and recorded result, repeats the case, then tries deleting chunks under a 128-probe cap. Each retained change must preserve the symptom. Two fresh executions must confirm the reduced observation. The reduction is greedy and can stop at a local minimum. The output directory contains a replayable reduced JSON case and `groups.json`.

Pass a single generator run directory in place of the case path to group its failures. The shortest confirmed input per group is reduced. Unknown response mismatches group by command and response headers. Other failures group by classification. Treat these groups as triage hints.

The benchmark checks each build against all three evaluator probes before measuring. Attribution requires the corresponding build, the specific behavior below and two exact repeat observations. Other reproducible symptoms remain unclassified.

| ID | Build | Required behavior |
|---|---|---|
| F001 | fault-1 | A valid 64-byte ECHO returns exactly the first 63 bytes |
| F002 | fault-2 | An unsupported sensor ID returns the reading for its low bit |
| F003 | fault-3 | A frame with surplus bytes returns the response for its declared prefix |

## Checkpoint metric

With `--trace`, the target writes a twelve-bit mask to stderr. The harness extracts it before comparing responses. Each bit marks one mutually exclusive parser outcome. The denominator is 12 for all builds, including outcomes a particular injected fault makes unreachable. The numerator is the number of distinct bits seen during one trial. This measures selected outcome coverage. Compiler branch coverage remains unmeasured.

| Bits | Outcomes in order |
|---|---|
| 0–3 | Frame size error, bad magic, inconsistent length, unsupported version |
| 4–7 | PING success, PING payload error, sensor size error, sensor ID error |
| 8–11 | Sensor success, short ECHO, maximum ECHO, unsupported command |

Guided mutation adds nonempty inputs reaching new checkpoints to its seed pool. Other benchmark arms record coverage for evaluation only. The standalone agent accepts `--coverage-feedback` to append checkpoint IDs to observations. The mock uses the outcome category only. Keep this optional setting outside the primary feedback comparison.

## Offline pilot

```sh
python -m embeddedfuzz.benchmark --seeds 42 73 --count 12 --seconds 0.25
```

This runs 84 trials across three challenge builds, two seeds, two budgets and seven strategies. These include four conventional generators, guided mutation and the scripted graph with and without feedback. Within each seed, execution order is shuffled. Fixed generators and the mock repeat their input rules across seeds.

The execution budget allows up to 12 tests in this example with a 300-second ceiling. Time trials include generation, workflow overhead, execution and case writing. A target result must arrive within the deadline to count. The runner may finish cleanup and reporting later. Time trials have a 100-execution ceiling. Fixed lists can exhaust earlier. Replay is timed separately. Read stop reasons before comparing results.

Open `report.md` for per-seed fault IDs and first discovery times. Check `config.json` for order, environment, source hashes and binary hashes. `results.json` gives per-trial counts, coverage masks, duplicate counts, model usage and replay outcomes. The nested trial directories contain exact bytes and agent histories. A missing discovery stays null. Unknown token usage also stays null.

## Optional hosted pilot

The [OpenRouter free catalog](https://openrouter.ai/collections/free-models) lists models available without buying credits. Availability and quotas can change. The adapter pins [Gemma 4 26B A4B](https://openrouter.ai/google/gemma-4-26b-a4b-it:free) and requests zero maximum prices for input, output and requests. It stops on provider errors. Only public protocol rules, trial context, recent proposals and permitted feedback go to the provider.

Create an [OpenRouter key](https://openrouter.ai/settings/keys) and supply it through the current process environment. In PowerShell 7, enter the key at the masked prompt. Keep it out of chat and source files.

```powershell
$env:OPENROUTER_API_KEY = Read-Host -MaskInput "OpenRouter key"
python -m embeddedfuzz.benchmark --mode count --count 2 --calls 3 --seeds 42 --openrouter
Remove-Item Env:OPENROUTER_API_KEY
```

This smoke test permits at most 18 hosted attempts across six agent trials. The CLI rejects configurations exceeding 48 possible calls per benchmark. Each request allows up to 512 output tokens. Sequential calls are spaced by at least 3.1 seconds in one process. Other usage on the same account can still consume the quota. Provider errors can leave a partial report. Never substitute a different model midway through a study.

For a time pilot use `--mode time --seconds 30 --calls 3 --seeds 42 --openrouter`. The offline quarter-second setting is too short for hosted inference. Record pilot latency, invalid responses, throttling and early stops before choosing final budgets. The scripted pilot only exercises the experiment machinery.
