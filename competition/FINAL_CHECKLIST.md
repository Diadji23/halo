# Final checklist (before submission)

- [x] Trajectories prepared on 8 Dec (dry run, nothing published): the 9 Claude Code sessions of the project and their
      subagent and tool-result files (`~/.claude/projects/-home-papadiadji-halo-competition/`, memory folder excluded)
      copied outside the repo and redacted with `toolinj/redact_trajectories.py`: the HF token printed on 2 Dec (2
      occurrences, revoked the same day), 42 credential parts of presigned S3 URLs and 60 occurrences of the personal
      e-mail. trufflehog (Docker image, `--no-verification`): 16 hits before and after, all false positives (sha256 image
      digests, session UUIDs, base64 blobs, a `jdbc:mysql://localhost` example). Manual pattern search after redaction:
      0 HF, OpenRouter, `sk-`, GitHub, AWS or Modal proxy tokens; the demo token never appears. Left on purpose: the
      Modal workspace name in demo URLs (no credential).
      Codex sessions added the same day: the 4 `rollout-*.jsonl` of `~/snap/codex/34/sessions/` (all with cwd
      `halo-private`), redacted with the same script: 3 `hf_` and 2 `sk-` matches, all inside base64 blobs (encrypted
      reasoning), replaced anyway; JSON still valid. trufflehog after: 3 more false positives inside the same blobs
      (NpmToken, Box) and a `jdbc:mysql://localhost` example; manual search: 0 tokens. Layout:
      `trajectories/claude-code/` (15 JSONL with subagents) and `trajectories/codex/` (4 JSONL).
      Archive: 18.5 MB (56 MB unpacked), too big to commit (10 MB limit), so it goes to HF.
- [x] Eval verified on Halo's vLLM image (`public.ecr.aws/whitecircle/halo:vllm-0.32.0`): smoke and final eval no. 1 of
      the base and S2 ran on it on 2 Dec (E1); every number for submission comes from that image.
- [x] Transcripts of the final evals and val v3 (4 runs, 69 MB) uploaded on 2 Dec to the private HF dataset
      `Diadji25/toolinj-eval-transcripts` after a trufflehog 3.100.1 scan (no verified secret).
- [ ] Switch `Diadji25/toolinj-eval-transcripts` to public at submission (user's decision of 2 Dec).
- [x] S2 published on 3 Dec as PRIVATE HF model repos: merged model `Diadji25/ministral-3-8b-toolinj-s2-merged` and LoRA
      adapter `Diadji25/ministral-3-8b-toolinj-s2-lora` (separate repos, minimal model cards; shard, adapter and tokenizer
      SHA-256 checked against `sft2_freeze.json` before upload).
- [ ] Decide at submission whether to switch the two S2 model repos to public (not done; user's decision).
- [x] S3 LoRA adapter published on 7 Dec as PRIVATE HF model repo `Diadji25/ministral-3-8b-toolinj-s3-lora` (minimal
      model card; adapter SHA-256 a96c3832… matches the training output).
- [x] S3 merged model published on 7 Dec as PRIVATE HF model repo `Diadji25/ministral-3-8b-toolinj-s3-merged`: the 4
      shards, tokenizer and configs (11 files) re-read on HF match `toolinj/verification/2026-12-07/sft3/checkpoint_hashes.json`
      (SHA-256 and size); model card with the recipe values of `sft_lora_v3.yaml`.
- [ ] Decide at submission whether to switch the S3 model repos to public (user's decision). S2 repos stay published.
- [x] Model cards checked on 7 Dec against the versioned configs (`sft_lora_v2.yaml`, `sft_lora_v3.yaml`): the S2
      adapter card said "r 8 / alpha 16", corrected to r 16 / alpha 32; all four cards now list the recipe values and
      the S2 cards say S2 was superseded by S3. README files only; weight hashes on HF unchanged (re-read after update).

- [x] Git history scanned again on 11 Dec (all 852 commits, every local and remote branch): trufflehog 3.100.1 `git`
      (`--no-verification`): 11 hits, all false positives (`uv.lock` and upstream hashes, a `jdbc:mysql://localhost`
      example, a `user:s3cret@127.0.0.1` test URL). Manual regex search of every diff and of the 4 `.gz` blobs: 0 HF,
      OpenRouter, `sk-`, GitHub, AWS or Modal tokens (only variable names and `ak-...` placeholders in upstream docs);
      `DEMO_TOKEN` appears only as a variable name, never with a value. The personal e-mail's local part appears in file
      content as the Modal workspace name in the demo URLs (`demo/deploy_space.py`); accepted by the user.
- [x] WRITEUP.md §6 corrected on 11 Dec (stop F4 rows: 1 of 28 at 2 samples, 2 of 28 at 8, as in `distill_runs.md`);
      private Space `Diadji25/toolinj-writeup` rebuilt and uploaded, still private.

## Left before submission (as of 8 Dec)

- [x] Trajectories redone on 11 Dec: fresh copy of the 12 Claude Code sessions (6 subagent logs, 6 tool-result
      files; memory folder excluded) and the 4 Codex sessions; `redact_trajectories.py` with the personal e-mail (full
      and local part): 5 `hf_` (the token revoked on 2 Dec and base64 blobs), 2 `sk-`, 50 presigned-URL parts, 297
      e-mail occurrences; then 379 real third-party addresses (contributors' and services' e-mails from a `git log`)
      replaced by `[REDACTED_EMAIL]`, synthetic eval addresses kept. trufflehog 3.100.1 (`filesystem
      --no-verification`): 48 hits before, 50 after, all false positives (session UUIDs, digests, hashes, base64
      blobs, `jdbc:mysql://localhost`). Manual search after: 0 HF, OpenRouter, `sk-`, GitHub, AWS, Modal tokens,
      0 personal e-mail, 0 demo token value. `trajectories.tar.gz` 20.6 MB (62 MB unpacked). The session that made
      the snapshot ends at the snapshot.
- [x] Archive uploaded on 11 Dec to the PRIVATE dataset `Diadji25/toolinj-agent-trajectories` with a short card;
      URL in `trajectories`.
- [x] `submission.yaml` refilled on 11 Dec from the current official template (`halo/competition`, Dec 13 PT
      cutoff text): every field except `finetune.post`, `partner.video`, `run.config` (the eval command takes no
      config) and the optimization section; `final_review: false`. Still to do: `finetune.post`, then
      `final_review: true` in the last commit.
- [x] `SUBMISSION.md` filled on 11 Dec from the official template, same numbers as the manifest.
- [x] Write-up page built on 8 Dec as the PRIVATE static Space `Diadji25/toolinj-writeup` by
      `python toolinj/publish_writeup.py --out <dir> --upload`: WRITEUP.md rendered to index.html with markdown-it-py, the
      figure served by absolute URL from the Space's own host (same origin, so it loads while the Space is private), repo links absolute to `github.com/Diadji23/halo` at branch `work`, and every HF
      link whose repo is not public replaced by "public link at submission" (5 repos on 8 Dec). Anonymous access: 401.
- [ ] At submission, after the HF repos and the public fork are public: rerun the script with `--branch <branch of the
      public fork>`, upload, switch the Space to public, check the page and the figure without login, put the URL in
      `writeup`.
- [ ] Post on X with the write-up link; put the URL in `finetune.post`.
- [x] Token-free eval command on 11 Dec: `scripts/eval_local.sh` (Halo vLLM image, docker from the host, no token, no
      install, outputs in /tmp) is `run.command` and `eval_command`; Modal stays as an option on the same pipeline.
      Judge simulation (clean checkout, no secret, empty cache): S3 scores equal, base within its interval
      (`toolinj/verification/2026-12-11/judge_sim/compare.md`, EXPERIMENTS J1-judge). `run.config` stays empty: the
      template asks for the config of `run.command`, and the eval takes none (the training config is `finetune.recipe`).
- [x] Eval image pinned on 11 Dec to `vllm-0.32.0-1.3.0` (release of `base_commit`); judge simulation on it: S3 equal,
      base headline metrics equal to J1 (EXPERIMENTS J2). Run contexts documented in SUBMISSION.md. Not tested on a real
      GPU host: the docker branch (checked with a stub).
- [x] Cards updated on 11 Dec (S2 merged and LoRA, S3 merged and LoRA, S3 SFT data, eval transcripts,
      trajectories, demo Space; demo text also in `demo/deploy_space.py`): "Produced with Halo for White Circle's Halo
      Competition, track `ft-mistral`", with the write-up link. All repos still private.
- [ ] Switch to public (user's decision, exact list prepared on 11 Dec), then rerun `publish_writeup.py`:
      models `Diadji25/ministral-3-8b-toolinj-s2-merged`, `Diadji25/ministral-3-8b-toolinj-s2-lora`,
      `Diadji25/ministral-3-8b-toolinj-s3-merged`, `Diadji25/ministral-3-8b-toolinj-s3-lora`;
      datasets `Diadji25/ministral-3-8b-toolinj-s3-sft-data`, `Diadji25/toolinj-eval-transcripts`,
      `Diadji25/toolinj-agent-trajectories`; Spaces `Diadji25/invoice-injection-demo`, `Diadji25/toolinj-writeup`
      (last, after the rebuild).
- [ ] Push the final code to the public fork (`public`), identical to the last state of `origin/work`, before
      the cutoff, Dec 13, 11:59 PM PT (Dec 14, 7:59 AM UTC, 8:59 AM CET); push nothing afterwards.
