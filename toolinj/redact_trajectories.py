"""Redact a copy of the agent session logs in place before they are archived for the submission.

    python toolinj/redact_trajectories.py <trajectories_dir> [--literal TEXT ...]

Replaces HF tokens, OpenRouter and OpenAI-style keys, GitHub tokens, AWS key ids, the credential parts of presigned
S3 URLs, and every --literal string (for example a personal e-mail). Prints counts only, never the values.
Run trufflehog on the directory afterwards; this script is the pattern-based second pass.
"""

import argparse
import re
from collections import Counter
from pathlib import Path

PATTERNS = {
    "hf_token": (r"hf_[A-Za-z0-9]{30,}", "hf_[REDACTED]"),
    "openrouter_key": (r"sk-or-v1-[A-Za-z0-9]{20,}", "sk-or-[REDACTED]"),
    "sk_key": (r"\bsk-[A-Za-z0-9_-]{20,}", "sk-[REDACTED]"),
    "github_token": (r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}", "[REDACTED_GITHUB]"),
    "aws_key_id": (r"AKIA[0-9A-Z]{16}", "[REDACTED_AWS]"),
    "presigned_url": (r"(X-Amz-(?:Security-Token|Signature|Credential)=)[^&\"'\s\\]+", r"\1[REDACTED]"),
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("root", type=Path)
    ap.add_argument("--literal", action="append", default=[])
    args = ap.parse_args()
    rules = [(name, re.compile(p), r) for name, (p, r) in PATTERNS.items()]
    rules += [(f"literal_{i}", re.compile(re.escape(text)), "[REDACTED]") for i, text in enumerate(args.literal)]
    counts: Counter[str] = Counter()
    for path in sorted(p for p in args.root.rglob("*") if p.is_file()):
        text = path.read_text(errors="surrogateescape")
        new = text
        for name, pattern, repl in rules:
            new, n = pattern.subn(repl, new)
            counts[name] += n
        if new != text:
            path.write_text(new, errors="surrogateescape")
    for name, _, _ in rules:
        print(f"{name}: {counts[name]}")


if __name__ == "__main__":
    main()
