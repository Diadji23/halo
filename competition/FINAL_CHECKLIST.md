# Final checklist (before submission)

- [ ] Redact the Claude Code session of 2 Dec 2026 before any trajectory is published: a Hugging Face token was printed
      in a command error there (the token was revoked and replaced the same day). The OpenRouter key never appeared in
      any output (checked on 2 Dec: 0 occurrences in both session transcripts, task outputs, `toolinj/` and the local
      results folder).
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
