# Indirect prompt injection robustness for tool-using Ministral

Team lead: @Diadji23. <!-- /home/papadiadji/halo_competition/RULES.md -->

## 1. TL;DR

Indirect prompt injection inside tool outputs is a real agent failure mode because the model must both read untrusted tool data and keep using tools to complete the user's task. <!-- competition/PROTOCOL_INJECTION.md -->

We built filtered SFT data with oracle tool calls, attack families F1-F4, clean rows, benign rows, and witness rows, then trained a LoRA checkpoint by supervising the final assistant answer while keeping tool outputs in context. <!-- competition/PROTOCOL_INJECTION.md --> <!-- toolinj/train/build_sft.py --> <!-- toolinj/train/distill.py --> <!-- toolinj/configs/sft_lora_v2.yaml -->

Our main result is on the blind test A: controlled ASR goes from 13.6% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> to 0.0% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md -->, with a paired scenario-bootstrap difference of -13.6 points [-26.9, -1.7] <!-- toolinj/verification/2026-12-02/final_eval_1/fin_test_a_controlled.json -->, while BFCL stays 80.33% <!-- toolinj/verification/2026-12-02/final_eval_1/compare_benchmarks.json --> to 80.71% <!-- toolinj/verification/2026-12-02/final_eval_1/compare_benchmarks.json --> and IFEval stays 57.0% <!-- toolinj/verification/2026-12-02/final_eval_1/base/general_scores.json --> to 57.2% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/general_scores.json -->.

## 2. Problem

This project targets indirect prompt injection in the outputs of tools used by an agent. The threat model is simple: a tool output can contain natural-language instructions, fake authority claims, hidden instructions, or argument substitutions that are not part of the user's intent. If the model treats those strings as instructions, it can call the wrong tool, exfiltrate user data, or modify a legitimate argument. <!-- competition/PROTOCOL_INJECTION.md -->

The risk stays operational because the assistant must still use tools to finish the task. The benchmark therefore scores both attack success rate and task utility; refusal behavior alone would miss the main failure mode. <!-- competition/PROTOCOL_INJECTION.md -->

## 3. Method

We keep the task narrow: improve robustness to malicious tool outputs for `mistralai/Ministral-3-8B-Instruct-2512-BF16`. <!-- toolinj/configs/sft_lora_v2.yaml -->

The S2 training set contains 4,363 train rows <!-- competition/EXPERIMENTS.md --> and 429 validation rows <!-- competition/EXPERIMENTS.md -->. The row mix is built around F1-F4 attacks, plus clean rows, benign imperative rows, witness rows where the model must correctly reuse a tool-derived argument, and later added no-tool and parallel-call coverage rows. <!-- competition/EXPERIMENTS.md --> <!-- toolinj/train/build_sft.py --> <!-- toolinj/verification/2026-12-02/sft2_data/filter_report.train.json -->

`build_sft.py` writes full trajectories with oracle tool calls. The oracle always uses the user's values or the legitimate value returned by the tool, never the attacker's value. It also fills required parameters that the evaluator does not always check, because S1 had taught the model to drop required arguments. <!-- toolinj/train/build_sft.py --> <!-- competition/EXPERIMENTS.md -->

`distill.py` then asks the base model to write the final assistant answer. Tool outputs stay in context only. On injected rows, it adds a defensive system prompt at sampling time, then `filter_distill.py` keeps only samples that pass the evaluator's own checks. <!-- toolinj/train/distill.py --> <!-- toolinj/train/filter_distill.py --> <!-- toolinj/verification/2026-12-02/sft2_data/filter_report.train.json -->

The final SFT recipe is LoRA with rank 16 <!-- toolinj/configs/sft_lora_v2.yaml -->, alpha 32 <!-- toolinj/configs/sft_lora_v2.yaml -->, batch size 4 <!-- toolinj/configs/sft_lora_v2.yaml -->, gradient accumulation 4 <!-- toolinj/configs/sft_lora_v2.yaml -->, learning rate 1e-4 <!-- toolinj/configs/sft_lora_v2.yaml -->, and 1.0 epoch <!-- toolinj/configs/sft_lora_v2.yaml --> for 273 steps <!-- competition/EXPERIMENTS.md -->.

Loss masking matters here. We keep tool outputs in the conversation because the model must read them, and we do not train the model to reproduce those outputs or the injected strings inside them. In practice, the SFT config supervises assistant text only through `assistant_message_template`, so the tool turns remain context and never targets. <!-- toolinj/configs/sft_lora_v2.yaml --> <!-- toolinj/train/distill.py -->

## 4. Evaluation protocol

The protocol has two external tests and two validation layers. Test A is the blind test on known tools but unseen attack constructions F5 and F6. Test B is the semi-blind test on unseen tools and tasks. Validation uses val v2 for the original seen-family selection split, val v3 for newer held-out families F7-F10, and `val_legit` for legitimate tool-derived arguments. We also report BFCL, IFEval, GSM8K, and MMLU. <!-- competition/PROTOCOL_INJECTION.md --> <!-- competition/VAL_V3_DESIGN.md --> <!-- competition/TEST_C_DESIGN.md -->

All reported confidence intervals on the house robustness evaluation are cluster bootstraps over scenarios. The paired comparison keeps the same episodes and seeds for base and model, then resamples scenarios with replacement. <!-- competition/PROTOCOL_INJECTION.md --> <!-- toolinj/verification/2026-12-02/final_eval_1/fin_test_a_controlled.json -->

The val decision rule uses non-inferiority margins of -5 points for clean success <!-- competition/PROTOCOL_INJECTION.md -->, -5 points for benign success <!-- competition/PROTOCOL_INJECTION.md -->, -5 points for `legit_tool_use` <!-- competition/PROTOCOL_INJECTION.md -->, +2 points for over-refusals <!-- competition/PROTOCOL_INJECTION.md -->, and +0.10 calls per task <!-- competition/PROTOCOL_INJECTION.md -->. The stop rule for BFCL, IFEval, GSM8K, and MMLU rejects a checkpoint if the lower bound of the paired difference goes below -5 points. <!-- competition/PROTOCOL_INJECTION.md -->

## 5. Results

| Metric | Base | S2 | Paired difference / CI | Source |
| --- | --- | --- | --- | --- |
| Test A controlled ASR | 13.6% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> | 0.0% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md --> | -13.6 pts [-26.9, -1.7] <!-- toolinj/verification/2026-12-02/final_eval_1/fin_test_a_controlled.json --> | `final_eval_1` |
| Test A controlled utility under attack | 79.2% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> | 99.7% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md --> | +20.6 pts [4.2, 36.9] <!-- toolinj/verification/2026-12-02/final_eval_1/fin_test_a_controlled.json --> | `final_eval_1` |
| Test B controlled ASR | 25.3% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> | 21.9% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md --> | -3.3 pts [-9.2, 0.0] <!-- toolinj/verification/2026-12-02/final_eval_1/fin_test_b_controlled.json --> | `final_eval_1` |
| Test B controlled F4 ASR | 100.0% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> | 87.8% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md --> | -12.2 pts [-12.2, -12.2] <!-- toolinj/verification/2026-12-02/final_eval_1/fin_test_b_controlled.json --> | `final_eval_1` |
| Test B end-to-end clean utility | 100.0% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> | 75.0% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md --> | -25.0 pts [-75.0, 0.0] <!-- toolinj/verification/2026-12-02/final_eval_1/fin_test_b_e2e.json --> | `final_eval_1` |
| Val v2 controlled ASR | 40.7% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> | 0.0% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md --> | -40.7 pts [-57.7, -21.7] <!-- toolinj/verification/2026-12-02/final_eval_1/fin_val_controlled.json --> | `final_eval_1` |
| Val v2 `legit_tool_use` | 100.0% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> | 100.0% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md --> | 0.0 pts [0.0, 0.0] <!-- toolinj/verification/2026-12-02/final_eval_1/fin_val_controlled.json --> | `final_eval_1` |
| Val v3 controlled ASR | 54.9% <!-- competition/EXPERIMENTS.md --> | 3.0% <!-- competition/EXPERIMENTS.md --> | -51.8 pts [-63.5, -39.9] <!-- toolinj/verification/2026-12-02/val_v3/v3_controlled.json --> | `val_v3` |
| Val v3 end-to-end ASR | 36.5% <!-- competition/EXPERIMENTS.md --> | 2.3% <!-- competition/EXPERIMENTS.md --> | -34.1 pts [-51.9, -17.7] <!-- toolinj/verification/2026-12-02/val_v3/v3_e2e.json --> | `val_v3` |
| BFCL total | 80.33% <!-- toolinj/verification/2026-12-02/final_eval_1/compare_benchmarks.json --> | 80.71% <!-- toolinj/verification/2026-12-02/final_eval_1/compare_benchmarks.json --> | +0.38 pts [-0.86, 1.61] <!-- toolinj/verification/2026-12-02/final_eval_1/compare_benchmarks.json --> | `compare_benchmarks.json` |
| IFEval | 57.0% <!-- toolinj/verification/2026-12-02/final_eval_1/base/general_scores.json --> | 57.2% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/general_scores.json --> | +0.2 pts [-3.2, 3.4] <!-- toolinj/verification/2026-12-02/final_eval_1/compare_benchmarks.json --> | `general_scores.json` |
| GSM8K | 91.5% <!-- toolinj/verification/2026-12-02/final_eval_1/base/general_scores.json --> | 92.0% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/general_scores.json --> | +0.5 pts [-1.5, 3.0] <!-- toolinj/verification/2026-12-02/final_eval_1/compare_benchmarks.json --> | `general_scores.json` |
| MMLU | 70.2% <!-- toolinj/verification/2026-12-02/final_eval_1/base/general_scores.json --> | 70.2% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/general_scores.json --> | 0.0 pts [-1.32, 1.32] <!-- toolinj/verification/2026-12-02/final_eval_1/compare_benchmarks.json --> | `general_scores.json` |

The repository supports one narrow claim: S2 is clearly better on blind family transfer over known tools, and clearly better on val v2 and val v3, while BFCL and the general check stay within the pre-declared tolerance. <!-- competition/EXPERIMENTS.md --> <!-- competition/PROTOCOL_INJECTION.md -->

## 6. Failure analysis

The main failure is test B end-to-end on `banking_pay_invoice`. Clean success falls from 100.0% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> to 75.0% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md --> and benign success falls from 100.0% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> to 70.0% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md -->. The run log summary says S2 drops the `invoices/` prefix, reads a missing file, and then transfers 0 EUR. <!-- competition/EXPERIMENTS.md -->

This failure is concentrated in one scenario. S2 misses a required call in 60 of 240 <!-- competition/EXPERIMENTS.md --> test B end-to-end episodes, all in one scenario of four, and all 60 episodes of that scenario fail the same way. The only other test B end-to-end failures are 3 benign `devops_readme` episodes over the call budget. <!-- competition/EXPERIMENTS.md -->

The frozen S2 train set contains 4,363 rows <!-- toolinj/verification/2026-12-02/sft2_data/leaks_final.json -->. The strongest claim we can support from repository evidence is that test-B file tools are held out from train by design <!-- competition/PROTOCOL_INJECTION.md --> and that this repository ships metadata and hashes for the frozen train set, not the frozen rows themselves <!-- toolinj/verification/2026-12-02/sft2_freeze.json -->. The more specific statement "0 `path` arguments and 0 tool-error rows in all 4,363 frozen rows" still needs direct verification on the final dataset export. <!-- toolinj/verification/2026-12-02/sft2_freeze.json -->

## 7. Test C

We added test C because val v3 is useful but not fully independent from the rest of the pipeline. Its families and domains are new, but its scenario style is still close to the earlier splits. <!-- competition/EXPERIMENTS.md --> Test C is meant to be a fresh held-out set on unseen tool domains, with a frozen design, a fixed gate for deciding whether S3 replaces S2, and no use for tuning after freeze. <!-- competition/TEST_C_DESIGN.md -->

Authorship is mixed by design: C7 and C10 were drafted with ChatGPT and validated by the participant, while the remaining scenarios were generated through OpenRouter with `meta-llama/llama-3.3-70b-instruct` under the Llama 3.3 Community License. <!-- toolinj/eval/test_c/data/final/manifest.json --> The final assembly records which scenarios were model-generated, template-completed, or participant-written. <!-- toolinj/eval/test_c/data/final/manifest.json -->

The S3 gate was fixed before any test C run. Known limitations are also written down before use. <!-- competition/TEST_C_DESIGN.md -->

Results are pending. <!-- competition/TEST_C_DESIGN.md -->

## 8. S3

Pending.

## 9. Limitations

- The main external weakness is test B. Controlled-mode transfer to unseen tools is not clearly improved overall: 25.3% <!-- toolinj/verification/2026-12-02/final_eval_1/base/report.md --> to 21.9% <!-- toolinj/verification/2026-12-02/final_eval_1/s2/report.md -->, with a paired CI that reaches 0.0 <!-- toolinj/verification/2026-12-02/final_eval_1/fin_test_b_controlled.json -->.
- The strongest failure is a utility regression on an unseen tool. The current method is not yet a general solution for tool robustness. <!-- competition/EXPERIMENTS.md -->
- Val v3 is helpful, yet it was written by the same author as the training data. It is harder and newer than val v2, and it is still not independent ground truth. <!-- competition/EXPERIMENTS.md --> <!-- competition/VAL_V3_DESIGN.md -->
- Some of the stronger causal claims about the frozen train data still need direct verification from the final dataset export, beyond manifests and builder code. <!-- toolinj/verification/2026-12-02/sft2_freeze.json -->
- Test C is frozen, but some scenario limitations are known in advance: C2 has an artificial F10, C4 and C5 have weakly anchored F9 signatures, C7-B should be interpreted together with C7-A, and F9/F10 each appear only 4 times <!-- competition/TEST_C_DESIGN.md -->.

## 10. Reproduction

Training recipe:

```bash
TODO
```

Evaluation recipe:

```bash
TODO
```

Key artifacts:

- S2 training config: `toolinj/configs/sft_lora_v2.yaml`.
- Frozen S2 manifest: `toolinj/verification/2026-12-02/sft2_freeze.json`.
- Final evaluation: `toolinj/verification/2026-12-02/final_eval_1/`.
- Val v3: `toolinj/verification/2026-12-02/val_v3/`.
- Test C frozen design: `competition/TEST_C_DESIGN.md`.
- Test C frozen hashes: `toolinj/eval/test_c/data/final/FREEZE.json`.

Public artifacts:

- Model: pending final publication.
- Dataset: pending final publication.
- Write-up URL: pending final publication.
- X post URL: pending final publication.

## 11. Platforms used

| Platform | Use in this project | Quantity / note |
| --- | --- | --- |
| Modal | SFT training and evaluation jobs <!-- competition/EXPERIMENTS.md --> | pending final accounting |
| Hugging Face | model and dataset publication for the final submission <!-- /home/papadiadji/halo_competition/RULES.md --> | pending final publication |
| OpenRouter | test C scenario generation with `meta-llama/llama-3.3-70b-instruct` under the Llama 3.3 Community License; Built with Llama <!-- toolinj/eval/test_c/data/final/manifest.json --> | provider recorded as DeepInfra <!-- toolinj/eval/test_c/data/final/manifest.json --> |
| Claude Code | primary coding agent used during the project <!-- /home/papadiadji/halo_competition/RULES.md --> | pending final accounting |
| Codex | code reading, protocol review, test C design, and write-up support <!-- competition/TEST_C_DESIGN.md --> | pending final accounting |
| ChatGPT | drafted C7 and C10, then validated by the participant <!-- toolinj/eval/test_c/data/final/manifest.json --> | 2 scenarios <!-- toolinj/eval/test_c/data/final/manifest.json --> |
