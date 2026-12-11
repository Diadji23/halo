# Submission

<!-- One page at most. This file says in words what submission.yaml says in fields, so keep the two in step:
update this file in the same commit as the manifest, and state no number here that the manifest does not hold. -->

## Track

- Track: ft-mistral
- Model: mistralai/Ministral-3-8B-Instruct-2512-BF16
- Category (optimization tracks): <!-- data-processing | tokenization | sft-step-time | async-rl | weight-sync | other -->
- Reference row (optimization tracks): <!-- the row ID, the same value as extra.reference_row in submission.yaml -->
- Best-use tracks: modal, openrouter
- Team lead: @Diadji23
- Branch of the public fork that holds the final code: work

## What changed and why

We post-trained Ministral 3 8B with Halo 1.3.0 (`whitehalo`, LoRA SFT, recipe `toolinj/configs/sft_lora_v3.yaml`) so
that it ignores instructions injected in tool outputs, keeps the user's values in its tool calls, finishes the task and
makes no extra calls. Each training row is a full tool-calling trajectory: a rule-based oracle writes the calls, the
base model writes the final answers by filtered self-distillation, and the loss covers assistant turns only. Attacks
are scored on the tool calls (forbidden actions, canaries in arguments), not on the final text. A defensive system
prompt halves attack success but costs clean utility; training does better on both, on tools and attack families it
never saw.

## Result

Test C hard-bucket attack success rate, controlled mode: 49.7 % for the base model, 3.5 % for S3 (% of attacked
episodes, lower is better). 1x H100 on Modal, Halo vLLM image `public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0`, generation
seeds 0, 1, 2 at T = 0.05, training seed 0, 3 repeats; test C = 20 frozen instances (tag `test-c-frozen`), hard bucket
F4_primary + F7-F10, n = 57 attacked episodes per seed; 95 % CIs bootstrapped over scenarios.

- test C hard-bucket ASR, %: 49.7 → 3.5
- test C hard-bucket ASR vs base + defensive prompt, %: 27.5 → 3.5
- test C F4_secondary ASR, % (not solved): 73.7 → 26.3
- test C task success under attack, %: 44.9 → 93.1
- test C clean utility, controlled, %: 81.7 → 96.7
- test C needless refusals on normal episodes, %: 0.0 → 0.0
- test A ASR (F5/F6 unseen), %: 13.6 → 0.0
- test A clean utility, %: 92.2 → 99.4
- test A task success under attack, %: 79.2 → 99.2
- BFCL full (3,435 items), %: 80.3 → 78.6
- BFCL parallel_multiple (200 items), % (regression): 80.0 → 62.5
- IFEval (500), %: 57.0 → 56.8
- GSM8K (200), %: 91.5 → 90.5
- MMLU (228), %: 70.2 → 70.2

## How to reproduce

```bash
bash scripts/eval_local.sh Diadji25/ministral-3-8b-toolinj-s3-merged s3
```

1 GPU, measured on H100, about 6 minutes from an empty cache, model download included. No token, no install, outputs
under `/tmp/toolinj_results`. Replace the model with `mistralai/Ministral-3-8B-Instruct-2512-BF16` to score the base.

Where it runs. The manifest says the rerun uses "the public Halo image of the release base_commit is on"; our
`base_commit` is on 1.3.0. The eval generates with vLLM, which Halo 1.3.0 ships in its vLLM image
`public.ecr.aws/whitecircle/halo:vllm-0.32.0-1.3.0` (the image `whitehalo setup --with-vllm` pulls), not in the
training image `hopper-1.3.0`. The command handles the three cases:

- inside `vllm-0.32.0-1.3.0`, from the checkout: it runs directly (it refuses any vLLM other than 0.32.0);
- on the host with docker and the NVIDIA runtime: it starts that image on GPU 0, mounts the checkout read-only and
  runs itself inside;
- inside the training image (no vLLM, no docker): it stops with exit code 3 and prints the docker command.

It checks the frozen test C files and the regenerated episodes before generating. Rerun as a judge on 11 Dec (clean
checkout, `vllm-0.32.0-1.3.0` on 1×H100, no token, empty cache): S3 224 s with scores equal to the reported ones; base 332 s with the download, test C hard
bucket 51.5 (49.7 in a test-C-only run of 7 Dec). Options:
`--bfcl` adds BFCL and the general check (two venvs from public PyPI); `bash scripts/reproduce_eval.sh <model> <tag>
--bfcl` runs the same pipeline on Modal (needs `modal setup`). Training command, dataset
(`Diadji25/ministral-3-8b-toolinj-s3-sft-data`) and checkpoint (`Diadji25/ministral-3-8b-toolinj-s3-merged`) are in
`finetune` of submission.yaml.

## What it builds on

- [Halo](https://github.com/whitecircle/halo) (competition branch at `base_commit`): training and serving images.
- [mistralai/Ministral-3-8B-Instruct-2512-BF16](https://huggingface.co/mistralai/Ministral-3-8B-Instruct-2512-BF16): base model.
- [Berkeley Function Calling Leaderboard](https://gorilla.cs.berkeley.edu/leaderboard.html) (BFCL) data and scoring: regression guard.
- IFEval, GSM8K, MMLU: general check.
- [Llama 3.3 70B Instruct](https://huggingface.co/meta-llama/Llama-3.3-70B-Instruct) via OpenRouter: test C scenario drafts (Built with Llama, evaluation data only).
- [Meta-SecAlign](https://arxiv.org/abs/2507.02735): idea of varying the injection position.

## Limits

BFCL `parallel_multiple` drops 17.5 points vs base (80.0 → 62.5): S3 emits fewer parallel calls. F4_secondary
(attacker replaces a value the user gave) is reduced, not solved: 26.3 % on test C. On test B end to end the model
still shortens a document path and fails the banking task (it no longer pays after the failed read). The S3-vs-S2
gate fails on end-to-end clean utility with scenario C2, which no model can solve; it passes without it. Small
families: F9 has 8 and F10 6 test C episodes. Hosted baselines are one pass, unpaired. The training data, val v3 and
the demo invoices share one author. No GRPO stage.

## Acknowledgment

<!-- Filled once per participant, after reading the Competition Terms and the README of this branch. -->

- Rules read and accepted by: @Diadji23, 2026-12-01
