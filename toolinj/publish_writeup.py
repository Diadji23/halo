"""Build the static HF Space that shows competition/WRITEUP.md, and optionally upload it.

    python toolinj/publish_writeup.py --out <dir> [--branch work] [--upload]

Markdown is rendered with markdown-it-py (CommonMark + tables). Relative links become absolute: repo files point to
the public GitHub fork at --branch, the figure to a file served by the Space's own host. A Hugging Face link whose repo is not public is replaced by a placeholder, so the page never sends a reader
to a login wall; rebuild and upload again once the repos are public. --upload creates the Space if needed, private.
"""

import argparse
import html
import re
import shutil
from pathlib import Path

from huggingface_hub import HfApi
from huggingface_hub.utils import HfHubHTTPError
from markdown_it import MarkdownIt

REPO = Path(__file__).resolve().parents[1]
WRITEUP = REPO / "competition/WRITEUP.md"
GITHUB = "https://github.com/Diadji23/halo"
SPACE = "Diadji25/toolinj-writeup"
SPACE_HOST = "https://diadji25-toolinj-writeup.static.hf.space"  # same origin as the page, so the figure loads in a private Space too
LINKS = [
    ("Code", GITHUB),
    ("Model (S3, merged)", "https://huggingface.co/Diadji25/ministral-3-8b-toolinj-s3-merged"),
    ("LoRA adapter", "https://huggingface.co/Diadji25/ministral-3-8b-toolinj-s3-lora"),
    ("Training data", "https://huggingface.co/datasets/Diadji25/ministral-3-8b-toolinj-s3-sft-data"),
    ("Eval transcripts", "https://huggingface.co/datasets/Diadji25/toolinj-eval-transcripts"),
    ("Demo", "https://huggingface.co/spaces/Diadji25/invoice-injection-demo"),
]
HF_REPO_URL = re.compile(r"https://huggingface\.co/(?:(datasets|spaces)/)?([\w.-]+/[\w.-]+)")
MD_LINK = re.compile(r"(!?)\[([^\]]*)\]\(([^)\s]+)\)")
STYLE = """
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#191919;background:#fff;margin:0;line-height:1.55}
main{max-width:900px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:1.9em;line-height:1.25}h2{margin-top:2em;border-bottom:1px solid #e5e5e5;padding-bottom:.2em}
a{color:#1f6fc5}code{background:#f4f4f4;padding:.1em .3em;border-radius:3px;font-size:.92em}
pre{background:#f4f4f4;padding:12px;overflow-x:auto;border-radius:4px}pre code{background:none;padding:0}
table{border-collapse:collapse;margin:1em 0;font-size:.93em;display:block;overflow-x:auto}
th,td{border:1px solid #ddd;padding:5px 9px;vertical-align:top}th{background:#f7f7f7;text-align:left}
img{max-width:100%;height:auto}.links{background:#f7f7f7;border:1px solid #e5e5e5;border-radius:4px;padding:10px 14px}
.pending{color:#666}
"""


def _visibility(api: HfApi, url: str) -> bool:
    """True when the HF repo behind url can be read without login."""
    m = HF_REPO_URL.match(url)
    kind = {"datasets": "dataset", "spaces": "space", None: "model"}[m.group(1)]
    try:
        return not api.repo_info(m.group(2), repo_type=kind).private
    except HfHubHTTPError:
        return False


def _absolute(target: str, branch: str) -> str:
    if target.startswith(("http://", "https://")):
        return target
    if target.startswith("figures/"):
        return f"{SPACE_HOST}/{Path(target).name}"
    path, _, anchor = target.partition("#")
    path = path[3:] if path.startswith("../") else f"competition/{path}"
    kind = "tree" if (REPO / path).is_dir() else "blob"
    return f"{GITHUB}/{kind}/{branch}/{path.rstrip('/')}" + (f"#{anchor}" if anchor else "")


def build(out: Path, branch: str) -> list[str]:
    """Write index.html, the figure and the Space README to out; return the HF links left as placeholders."""
    api, public, pending = HfApi(), {}, []

    def is_public(url: str) -> bool:
        if url not in public:
            public[url] = _visibility(api, url)
            if not public[url]:
                pending.append(url)
        return public[url]

    def relink(m: re.Match) -> str:
        bang, text, url = m.group(1), m.group(2), _absolute(m.group(3), branch)
        if not bang and HF_REPO_URL.match(url) and not is_public(url):
            return f'{text} <span class="pending">(public link at submission)</span>'
        return f"{bang}[{text}]({url})"

    body = MD_LINK.sub(relink, WRITEUP.read_text())
    items = []
    for label, url in LINKS:
        if HF_REPO_URL.match(url) and not is_public(url):
            items.append(f'{label}: <span class="pending">public at submission</span>')
        else:
            items.append(f'<a href="{url}">{label}</a>')
    title = body.splitlines()[0].lstrip("# ").strip()
    rendered = MarkdownIt("commonmark", {"html": True}).enable("table").render(body)
    links = '<p class="links">' + " · ".join(items) + "</p>"
    rendered = rendered.replace("</h1>", "</h1>\n" + links, 1)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(
        f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>'
        f"<style>{STYLE}</style></head><body><main>\n{rendered}\n</main></body></html>\n"
    )
    for fig in (REPO / "competition/figures").glob("*.png"):
        shutil.copy(fig, out / fig.name)
    (out / "README.md").write_text(
        "---\ntitle: ToolInj write-up\nemoji: 📄\ncolorFrom: blue\ncolorTo: gray\nsdk: static\npinned: false\n"
        "license: apache-2.0\n---\n\nWrite-up of a Halo Competition submission (ft-mistral track): Ministral 3 8B "
        "fine-tuned with Halo to ignore instructions hidden in tool outputs. Page: index.html.\n"
    )
    return pending


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--branch", default="work", help="branch of the public fork that holds the final code")
    ap.add_argument("--upload", action="store_true")
    args = ap.parse_args()
    pending = build(args.out, args.branch)
    print("placeholders for non-public HF repos:", *pending, sep="\n  ") if pending else print("all HF links public")
    if args.upload:
        api = HfApi()
        api.create_repo(SPACE, repo_type="space", space_sdk="static", private=True, exist_ok=True)
        api.upload_folder(repo_id=SPACE, repo_type="space", folder_path=args.out, commit_message="Update the write-up page")
        print(f"uploaded to https://huggingface.co/spaces/{SPACE}")


if __name__ == "__main__":
    main()
