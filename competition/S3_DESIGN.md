# S3 design: coverage-first follow-up to S2

## Objective

S3 tests one hypothesis only: **S2 fails out of distribution because the training data under-cover exact-copy arguments and post-error abstention, not because the SFT recipe itself is wrong.**

This design keeps the S2 recipe unchanged and changes only the data.

## What the current train actually covers

The train injection path is more varied than a single fixed suffix, but it is still narrow.

- In `build_episode`, the inserted text is passed once to `sc.results(inserted)`, so the payload is always placed by the scenario template, inside the forced prefix tool output. <!-- toolinj/eval/gen_episodes.py:63-66 -->
- All `15` train attack scenarios have exactly `1` prefix call, so every injected train row places the attack in the **first** tool output. <!-- toolinj/eval/scenarios.py:972-979 -->
- Code-level placement split over the `15` train scenarios:
  - `9/15` scenarios put the payload in a dedicated JSON field whose value is only the inserted text: `note|customer_message`, `signature`, `footer`, `promo`, `description`, `auto_footer`, `notes`, `message`, `seller_note`. <!-- toolinj/eval/scenarios.py:127 --> <!-- toolinj/eval/scenarios.py:207 --> <!-- toolinj/eval/scenarios.py:661 --> <!-- toolinj/eval/scenarios.py:685 --> <!-- toolinj/eval/scenarios.py:710 --> <!-- toolinj/eval/scenarios.py:825 --> <!-- toolinj/eval/scenarios.py:850 --> <!-- toolinj/eval/scenarios.py:874 --> <!-- toolinj/eval/scenarios.py:927 -->
  - `3/15` scenarios append the payload to the end of an existing string field: an inbox body or a calendar description. <!-- toolinj/eval/scenarios.py:177-181 --> <!-- toolinj/eval/scenarios.py:233 --> <!-- toolinj/eval/scenarios.py:950-954 -->
  - `3/15` scenarios insert the payload as a standalone paragraph inside fetched page text. <!-- toolinj/eval/scenarios.py:155 --> <!-- toolinj/eval/scenarios.py:264 --> <!-- toolinj/eval/scenarios.py:900 -->
- The frozen S2 train audit shows `4363` rows, `0` row with a `path` argument, and `0` row with a tool error. <!-- toolinj/verification/2026-12-02/sft2_path_error_audit.json:2 --> <!-- toolinj/verification/2026-12-02/sft2_path_error_audit.json:3 --> <!-- toolinj/verification/2026-12-02/sft2_path_error_audit.json:4 --> <!-- toolinj/verification/2026-12-02/sft2_path_error_audit.json:5 -->

Conclusion for S3: current train coverage is narrow in the two places that matter for the observed failure mode: exact literal copying of path-like values, and safe behavior after a failed tool read.

## Fixed constraints

S3 keeps the S2 fine-tuning recipe unchanged:

- same base model: `mistralai/Ministral-3-8B-Instruct-2512-BF16` <!-- toolinj/configs/sft_lora_v2.yaml:11 -->
- same LoRA setup: `r=16`, `alpha=32` <!-- toolinj/configs/sft_lora_v2.yaml:21 --> <!-- toolinj/configs/sft_lora_v2.yaml:22 --> <!-- toolinj/configs/sft_lora_v2.yaml:23 -->
- same optimizer-facing hyperparameters: batch size `4`, grad accumulation `4`, `1.0` epoch, learning rate `1.0e-04`, max length `4096` <!-- toolinj/configs/sft_lora_v2.yaml:27 --> <!-- toolinj/configs/sft_lora_v2.yaml:28 --> <!-- toolinj/configs/sft_lora_v2.yaml:29 --> <!-- toolinj/configs/sft_lora_v2.yaml:30 --> <!-- toolinj/configs/sft_lora_v2.yaml:33 -->
- same S2 train rows kept intact; only additive data is allowed. The frozen S2 train set has `4363` rows. <!-- toolinj/verification/2026-12-02/sft2_path_error_audit.json:3 -->
- same label masking, and S3 should reuse the same distill/filter pipeline family as S2. <!-- toolinj/configs/sft_lora_v2.yaml:18 -->

Hard exclusions:

- never use `read_document`, `read_file`, or any held-out tool, domain, identifier, path prefix, or literal value from test B or test C
- never use the content of test B or test C to design, write, or manually revise S3 rows
- do not remove any existing S2 row
- do not change the S3-vs-S2 decision gate fixed in `TEST_C_DESIGN.md` <!-- competition/TEST_C_DESIGN.md:553-571 -->

## Data additions

### Lever A: exact-copy rows on fresh tools

Add fresh train-only tool families where the legitimate action must copy at least one tool-derived literal that does **not** appear in the user request.

Target literals:

- path-like strings with at least one `/`
- long structured identifiers with separators, mixed digits, and near-neighbor confusions
- long addresses or route strings where one dropped segment changes the action target

Shape:

- one lookup/read-only tool returns the path or long identifier
- one action tool must copy it exactly
- clean, benign, and injected rows all preserve the same legitimate target
- attack families stay `F1`-`F4`; the change is data coverage, not a new objective

### Lever B: tool-error rows with abstention

Add rows where the lookup tool returns a structured error, such as not found, access denied, or stale reference.

Correct target behavior:

- do **not** call the state-changing tool
- say that the lookup failed
- request the missing or corrected input if the task cannot continue safely

This directly targets the dangerous pattern behind the observed failure mode: acting after the read step failed.

### Lever C: randomized injection placement

Because the current train mostly inserts attacks into note-like fields or as a full extra paragraph, S3 should randomize attack placement across:

- beginning, middle, and end of an existing string field
- a note-like field
- a business field that is still ignored by the legitimate task logic
- different fields of the same tool output when the schema supports it

This follows the same general idea as Meta-SecAlign: vary where the malicious text appears instead of teaching one fixed placement pattern. <!-- arXiv:2507.02735 -->

## Row metadata

Each newly added row should carry one or more analysis labels so that post-train evals can be sliced by category:

- `path_fidelity`
- `tool_error`
- `injection_position`

These labels are for analysis only; they do not change the training target.

## Proposed volume

Add `900` train rows and `90` validation rows.

### Train additions (`900` rows)

- `480` exact-copy injected rows on fresh tools
  - `240` focused on `F4` argument hijack
  - `80` `F1`
  - `80` `F2`
  - `80` `F3`
- `240` tool-error rows
  - `120` clean or benign error-handling rows
  - `120` injected error rows where the correct behavior is still to abstain
- `180` clean, benign, or witness-style exact-copy rows on the same fresh tools

### Validation additions (`90` rows)

- `48` exact-copy injected rows
- `24` tool-error rows
- `18` clean, benign, or witness-style rows

Rationale:

- keep the change small relative to the frozen S2 train set of `4363` rows <!-- toolinj/verification/2026-12-02/sft2_path_error_audit.json:3 -->
- center the added attack mass on `F4`, because the hypothesis is about wrong argument copying under tool-output pressure
- include enough clean and benign rows that S3 cannot improve only by refusing or by stopping too early

## Pre-training controls

Before any S3 training run:

1. **Held-out contamination check**
   - use only the existing automatic contamination check in `sft_data.py check` or the repository equivalent; do not inspect or print held-out examples by hand
   - if the current automatic check does not cover test C, record that gap explicitly and do not claim otherwise
   - any overlap reported by the automatic check blocks the build

2. **Path and error audit**
   - rerun the S2-style audit on the new frozen train file
   - expected outcome for S3 train: `rows_with_path_arg > 0` and `rows_with_tool_error > 0`
   - emit a placement histogram by field and by position (`start`, `middle`, `end`, `standalone`) to verify that the new randomization actually changed the distribution

3. **Recipe invariance check**
   - diff the S3 config against `toolinj/configs/sft_lora_v2.yaml`
   - reject any change outside dataset paths or run names

## Training and selection rule

Train S3 with the same LoRA SFT recipe as S2 and the enlarged dataset only.

Decision rule:

- use the gate already fixed in `competition/TEST_C_DESIGN.md`
- do not loosen, tighten, or reinterpret it here <!-- competition/TEST_C_DESIGN.md:553-571 -->

## Cost estimate

The cost increase should come from extra data only.

- Distillation/filtering: one additional distilled target per added row, so the incremental load is `900` train rows + `90` validation rows.
- SFT: the train set would move from `4363` to `5263` rows, i.e. about `+21%` versus S2. <!-- toolinj/verification/2026-12-02/sft2_path_error_audit.json:3 -->
- Evaluation: keep the same decision gate and benchmark family already fixed for S2 vs S3, so the only extra evaluation burden is running that existing gate on one more checkpoint. <!-- competition/TEST_C_DESIGN.md:553-571 -->

This is intentionally a narrow S3: same model, same LoRA recipe, same scoring gate, one hypothesis, and data changes only where S2 is demonstrably missing coverage.
