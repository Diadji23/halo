# Final checklist (before submission)

- [ ] Redact the Claude Code session of 2 Dec 2026 before any trajectory is published: a Hugging Face token was printed
      in a command error there (the token was revoked and replaced the same day). The OpenRouter key never appeared in
      any output (checked on 2 Dec: 0 occurrences in both session transcripts, task outputs, `toolinj/` and the local
      results folder).
- [x] Eval verified on Halo's vLLM image (`public.ecr.aws/whitecircle/halo:vllm-0.32.0`): smoke and final eval no. 1 of
      the base and S2 ran on it on 2 Dec (E1); every number for submission comes from that image.
- [ ] Transcripts of the final evals (16 MB each, not in Git) uploaded to the HF dataset with the episodes.
