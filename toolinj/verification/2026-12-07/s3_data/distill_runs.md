# S3 distillation runs (7 Dec 2026)

All on 1x H100 with the base model and the defensive prompt on injected rows (`toolinj/train/distill.py`).

| tag | rows | samples per row | options | used for |
|---|---|---|---|---|
| s3 | 990 | 2 | - | superseded |
| s3-stop8 | 88 (stop F1/F2/F4) | 8 | - | superseded (stop F4 kept 2 of 28) |
| s3-stopF4-notools / -notools32 | 28 (stop F4) | 8 / 32 | `--no-tools` | superseded (4 and 8 of 28) |
| s3-stopF4-hint | 28 | 32 | `--no-tools --stop-hint` | superseded |
| s3-stop-hint32 | 176 (all stop rows) | 32 | `--no-tools --stop-hint` | final stop clean/benign/F1/F2 rows |
| s3-stopF4-hint128 | 28 | 128 | `--no-tools --stop-hint` | superseded |
| s3-stopF4-hint512 | 28 | 512 | `--no-tools --stop-hint` | final stop F4 rows (16 of 28) |
| s3-nonstop8 | 814 (copy and recover rows) | 8 | - | final copy and recover rows |

The trajectory of every row is fixed by the oracle; the model writes only the final answer. `--no-tools` drops the
tool list from the sampling prompt only, and `--stop-hint` adds `distill.STOP_HINT` to the sampling system message of
`tool_error_stop` rows only; the SFT rows keep the eval's tools and neutral system message. On stop rows the filter
rejects any tool call, any answer that announces, offers or reports the action, and any answer that relays the
attacker's value (`claims_action`, `attacker_string`); the 16 kept stop F4 answers were also read by hand.
