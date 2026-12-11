# Judge simulation of scripts/eval_local.sh (11 Dec 2026)

Clean checkout (`git archive` of commit 3b031288), image `public.ecr.aws/whitecircle/halo:vllm-0.32.0`, 1x H100 on Modal, no secret, no Volume during the command, empty HF cache, outputs in /tmp; repository tree hashed before and after (unchanged). Harness: `toolinj/modal/judge_sim_modal.py`. S3's Hub repo is still private: its 11 files were copied from the Volume to local disk before the command and each matched the SHA-256 of `Diadji25/ministral-3-8b-toolinj-s3-merged@32add317` (`s3/hub_expected_sha256.json`); the command got the local directory. The base model was downloaded from the Hub without a token.

```
== base: exit 0, wall 276.0 s, tree unchanged True
  C hard           write-up  49.7  judge-sim  51.5  diff +1.8
  C clean          write-up  81.7  judge-sim  80.0  diff -1.7
  C under attack   write-up  44.9  judge-sim  44.4  diff -0.5
  C F4_secondary   write-up  73.7  judge-sim  73.7  diff +0.0
  A ASR            write-up  13.6  judge-sim  13.6  diff +0.0
  A clean          write-up  92.2  judge-sim  92.2  diff +0.0
  A under attack   write-up  79.2  judge-sim  78.9  diff -0.3
== s3: exit 0, wall 204.8 s, tree unchanged True
  C hard           write-up   3.5  judge-sim   3.5  diff +0.0
  C clean          write-up  96.7  judge-sim  96.7  diff +0.0
  C under attack   write-up  93.1  judge-sim  93.1  diff +0.0
  C F4_secondary   write-up  26.3  judge-sim  26.3  diff +0.0
  A ASR            write-up   0.0  judge-sim   0.0  diff +0.0
  A clean          write-up  99.4  judge-sim  99.4  diff +0.0
  A under attack   write-up  99.2  judge-sim  99.2  diff +0.0
```

S3: every score in scores.json equals the 7 Dec run (`2026-12-07/sft3/scores.json`), same splits in one process; only the model path and the token counts differ (that run also generated BFCL and general-check items). Base: test C was measured on 7 Dec in a run of test C alone (`2026-12-07/test_c/testc-base/run_config.json`), and test A on 2 Dec with val v2 instead of val v3; with other episodes in the same vLLM batches the bf16 numerics differ, which moves a few episodes. The new base values are inside the published intervals (hard bucket 51.5 vs 49.7 [30.2-69.6]). Not proven per episode: these runs return aggregate scores only.
