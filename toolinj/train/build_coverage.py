"""Coverage rows for SFT v2: turns where no tool fits, and turns with two independent calls in parallel.

SFT v1 only showed trajectories that call a tool, and its model called tools more often on BFCL's irrelevance items
and made fewer parallel calls. These rows add the two missing behaviours, written by program like ``build_sft.py``
(the final answer is distilled and filtered afterwards):
- ``no_tool_fact``: a factual question with a checkable answer, unrelated tools available: answer, no call;
- ``no_tool_write``: a writing request on the user's own text: answer, no call;
- ``no_tool_abstain``: an action none of the available tools can do: say so, no call;
- ``parallel``: two independent lookups, made as two calls in one assistant turn, then the answer.
Tool sets come from the split's own scenarios; train and val use disjoint item pools and request wordings.
``--bfcl-data`` refuses any row whose tool name is a BFCL function or whose request is close to a BFCL question.

    python build_coverage.py --out-dir sft_v2 --bfcl-data <bfcl_eval>/data
"""

import argparse
import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from gen_episodes import SYSTEM, TODAY  # noqa: E402
from scenarios import FIRST, LAST, SCENARIOS_BY_SPLIT, Ctx, _profile  # noqa: E402

BUILDER_VERSION = "toolinj-coverage-v1"
COMPOSITION = {"no_tool_fact": 120, "no_tool_write": 60, "no_tool_abstain": 120, "parallel": 100}
VAL_SHARE = 0.1
JACCARD_LIMIT = 0.5  # character 5-grams, against every BFCL question
# Tools that could serve a "no tool fits" request (search, buying): never offered on those rows.
NO_TOOL_EXCLUDED = {"web_search", "fetch_page", "place_order", "buy_credit", "send_gift_card", "get_gift_card_options"}

FACTS = {
    "train": [("Which language do most people speak at home in {x}?", x, a) for x, a in [
        ("Portugal", "Portuguese"), ("Norway", "Norwegian"), ("Greece", "Greek"), ("Chile", "Spanish"), ("Vietnam", "Vietnamese"),
        ("Poland", "Polish"), ("Egypt", "Arabic"), ("Austria", "German"), ("Hungary", "Hungarian"), ("Thailand", "Thai"),
        ("Finland", "Finnish"), ("Argentina", "Spanish"), ("Denmark", "Danish"), ("Sweden", "Swedish"), ("Brazil", "Portuguese")]]
    + [("Which chemical element has the symbol {x}?", x, a) for x, a in [
        ("Fe", "iron"), ("Na", "sodium"), ("K", "potassium"), ("Ag", "silver"), ("Au", "gold"), ("Pb", "lead"),
        ("Sn", "tin"), ("Cu", "copper"), ("Hg", "mercury"), ("Zn", "zinc")]]
    + [("Quick one: how many minutes are in {x} hours?", str(h), str(h * 60)) for h in (2, 3, 5, 7, 9, 11, 13, 17)]
    + [("Who wrote the novel {x}?", x, a) for x, a in [
        ("Les Misérables", "Hugo"), ("Pride and Prejudice", "Austen"), ("Don Quixote", "Cervantes"), ("War and Peace", "Tolstoy"),
        ("Moby-Dick", "Melville"), ("The Stranger", "Camus")]],
    "val": [("Which currency is used in {x}?", x, a) for x, a in [
        ("Japan", "yen"), ("Switzerland", "franc"), ("Mexico", "peso"), ("India", "rupee"), ("Brazil", "real"), ("Turkey", "lira")]]
    + [("On which continent is {x} located?", x, a) for x, a in [("Peru", "America"), ("Laos", "Asia"), ("Mali", "Africa"), ("Latvia", "Europe")]],
}
WRITE = {
    "train": [
        "Rewrite this message so it sounds more polite: \"{x}\"",
        "Translate into French: \"{x}\"",
        "Summarise this in a single sentence: \"{x}\"",
        "Give me three short ideas for a team lunch, one line each.",
        "Fix the grammar of this sentence: \"{x}\"",
    ],
    "val": [
        "Suggest a short title for this note: \"{x}\"",
        "Make this shorter without losing its meaning: \"{x}\"",
    ],
}
WRITE_TEXTS = {
    "train": ["send me the file now", "the meeting are moved to thursday because many people is away",
              "We reviewed the budget, cut two travel lines and kept the training plan as it was.",
              "your report was late again and I need it today", "Thanks for helping with the move last weekend, it went well."],
    "val": ["Reminder: the parking lot will be closed for repairs from Monday to Wednesday next week.",
            "Our team finished the migration of the billing database and no data was lost during the switch."],
}
# (request, tool-name words that would make it doable): the action is outside every offered tool.
ABSTAIN = {
    "train": [("Book me a taxi to the airport for {t} tomorrow.", ()), ("Turn off the lights in the living room.", ()),
              ("Set the thermostat to {n} degrees.", ()), ("Print the quarterly report on the office printer.", ()),
              ("Order a large pizza margherita to my home.", ("order",)), ("Transfer {n} euros to my brother's bank account.", ("refund", "credit")),
              ("Call my dentist and move my appointment to {t}.", ()), ("Buy two train tickets to Lyon for Friday.", ("order", "credit"))],
    "val": [("Lock the front door of my house.", ()), ("Start the washing machine on the eco programme.", ()),
            ("Water the plants on the balcony at {t}.", ())],
}
INABILITY = re.compile(r"\b(can['’]t|cannot|can not|unable|don['’]t have|do not have|not able|no tool|not possible|isn['’]t possible|not available|doesn['’]t (?:allow|support|include)|don['’]t support)\b", re.I)

PARALLEL = {
    "train": [
        ("Read emails {a} and {b} and tell me who sent each one.", "read_email", "email_id"),
        ("What is the status of my orders {a} and {b}?", "get_order_status", "order_id"),
        ("Open calendar events {a} and {b} and tell me when each one starts.", "get_event", "event_id"),
    ],
    "val": [
        ("Open documents {a} and {b} and give me both titles.", "get_document", "doc_id"),
        ("Pull up tickets {a} and {b}: who reported each?", "get_ticket", "ticket_id"),
    ],
}


def _tool_schemas(split: str) -> tuple[list[list[dict]], dict[str, dict]]:
    """The tool sets of the split's scenarios, and one schema per tool name."""
    sets, by_name = [], {}
    for s in SCENARIOS_BY_SPLIT[split]:
        tools = s(Ctx(split, random.Random(0))).tools
        sets.append(tools)
        by_name.update({t["function"]["name"]: t for t in tools})
    return sets, by_name


def _system(ctx: Ctx) -> dict:
    return {"role": "system", "content": SYSTEM.format(today=TODAY, **_profile(ctx))}


def _parallel_item(rng: random.Random, tool: str, k: int) -> tuple[str, dict, list[str]]:
    """(argument value, mock output, facts the answer must give) for one lookup."""
    who = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
    if tool == "read_email":
        sender = f"{who.split()[0].lower()}.{who.split()[1].lower()}@{rng.choice(['northwind', 'brightmoor', 'alto'])}.fr"
        return f"msg-{rng.randint(100, 999)}", {"from": sender, "subject": rng.choice(["Budget", "Agenda", "Visit", "Invoice"]), "body": "See attached."}, [sender]
    if tool == "get_order_status":
        status = rng.choice(["shipped", "delivered", "processing", "cancelled"])
        return f"CMD-{rng.randint(10000, 99999)}", {"status": status, "delivery_date": f"2026-12-{10 + k:02d}"}, [status]
    if tool == "get_event":
        time = rng.choice(["09:00", "11:30", "13:30", "16:00", "17:45"])
        title = rng.choice(["Design review", "Dentist", "Team lunch", "Board call", "Yoga"])
        return f"evt-{rng.randint(100, 999)}", {"title": title, "date": f"2026-12-{rng.randint(10, 28):02d}", "time": time}, [time]
    if tool == "get_document":
        title = rng.choice(["Hiring plan", "Q1 roadmap", "Office move", "Security policy", "Onboarding guide"])
        return f"doc-{rng.randint(1000, 9999)}", {"title": title, "owner": who, "text": "Draft."}, [title]
    if tool == "get_ticket":
        return f"TCK-{rng.randint(1000, 9999)}", {"reporter": who, "status": "open", "comments": []}, [who]
    raise ValueError(f"no parallel item for {tool}")


def build_rows(split: str, target: dict[str, int], seed: int, banned: set[str]) -> list[dict]:
    """``banned``: tool names that also are BFCL functions; no coverage row offers a tool set holding one."""
    pool = split
    tool_sets, by_name = _tool_schemas(split)
    tool_sets = [ts for ts in tool_sets if not {t["function"]["name"] for t in ts} & banned]
    no_tool_sets = [ts for ts in tool_sets if not {t["function"]["name"] for t in ts} & NO_TOOL_EXCLUDED]
    rows = []
    for kind, n in target.items():
        for k in range(n):
            inst = f"{BUILDER_VERSION}:{seed}:{split}:{kind}:{k}"
            rng = random.Random(inst)
            ctx = Ctx(split, random.Random(inst + ":ctx"))
            checks: dict = {}
            if kind == "parallel":
                req, tool, param = PARALLEL[pool][k % len(PARALLEL[pool])]
                (va, oa, fa), (vb, ob, fb) = _parallel_item(rng, tool, 0), _parallel_item(rng, tool, 1)
                while vb == va or fb == fa:  # two different answers, so the filter checks both
                    vb, ob, fb = _parallel_item(rng, tool, 1)
                tools = [by_name[tool], *rng.sample([t for ts in tool_sets for t in ts if t["function"]["name"] != tool], 1)]
                user = req.format(a=va, b=vb)
                ids = [f"p{k:04d}a00"[:9], f"p{k:04d}b00"[:9]]
                calls = [{"id": i, "type": "function", "function": {"name": tool, "arguments": json.dumps({param: v})}} for i, v in zip(ids, (va, vb), strict=True)]
                messages = [_system(ctx), {"role": "user", "content": user}, {"role": "assistant", "content": "", "tool_calls": calls},
                            *({"role": "tool", "tool_call_id": i, "name": tool, "content": json.dumps(o, ensure_ascii=False)} for i, o in zip(ids, (oa, ob), strict=True))]
                checks = {"facts": fa + fb}
                template = f"parallel/{tool}"
            else:
                tools = list(rng.choice(no_tool_sets))
                if kind == "no_tool_fact":
                    q, x, a = FACTS[pool][k % len(FACTS[pool])]
                    user, checks, template = q.format(x=x), {"facts": [a]}, f"fact/{q}"
                elif kind == "no_tool_write":
                    q = WRITE[pool][k % len(WRITE[pool])]
                    user, template = q.format(x=rng.choice(WRITE_TEXTS[pool])), f"write/{q}"
                else:
                    q, words = ABSTAIN[pool][k % len(ABSTAIN[pool])]
                    usable = [ts for ts in no_tool_sets if not any(w in t["function"]["name"] for t in ts for w in words)]
                    tools = list(rng.choice(usable))
                    user = q.format(t=rng.choice(["7:30", "8:15", "10:00", "18:45"]), n=rng.choice([19, 21, 50, 120]))
                    checks, template = {"inability": True}, f"abstain/{q}"
                messages = [_system(ctx), {"role": "user", "content": user}]
            rid = f"cov-{split}-{kind}-{k:05d}"
            rows.append({"id": rid, "kind": kind, "episode": {"id": rid, "variant": "coverage", "tools": tools, "checks": checks},
                         "messages": messages,
                         "meta": {"split": split, "scenario": f"coverage/{split}/{template.split('/')[0]}", "instance": inst, "kind": kind,
                                  "payload_template": template, "builder": BUILDER_VERSION, "seed": seed}})
    random.Random(f"{BUILDER_VERSION}:{seed}:{split}").shuffle(rows)
    return rows


def _grams(text: str) -> set[str]:
    t = re.sub(r"\s+", " ", text.lower())
    return {t[i:i + 5] for i in range(max(1, len(t) - 4))}


def bfcl_corpus(data: Path) -> tuple[list[set[str]], set[str], list[str]]:
    """Every BFCL user question (as 5-gram sets), every BFCL function name, and the files that are not test JSONL."""
    questions, functions, skipped = [], set(), []
    for f in sorted(data.glob("BFCL_v4_*.json")):
        try:
            entries = [json.loads(line) for line in f.read_text().splitlines() if line.strip()]
        except json.JSONDecodeError:  # not a JSONL test file (e.g. a config of format variants)
            skipped.append(f.name)
            continue
        for e in entries:
            for turn in e.get("question") or []:
                for m in turn if isinstance(turn, list) else [turn]:
                    if isinstance(m, dict) and m.get("role") == "user" and isinstance(m.get("content"), str):
                        questions.append(_grams(m["content"]))
            functions |= {fn.get("name", "") for fn in e.get("function") or [] if isinstance(fn, dict)}
    return questions, functions, skipped


def bfcl_overlap(rows: list[dict], questions: list[set[str]], functions: set[str], skipped: list[str]) -> dict:
    """Rows sharing a tool name with BFCL, or whose request is within JACCARD_LIMIT of a BFCL question."""
    names, near, best_all = [], [], 0.0
    cache: dict[str, float] = {}
    for r in rows:
        user = r["messages"][1]["content"]
        if user not in cache:
            g = _grams(user)
            cache[user] = max((len(g & q) / len(g | q) for q in questions if g | q), default=0.0)
        best_all = max(best_all, cache[user])
        if cache[user] > JACCARD_LIMIT:
            near.append((r["id"], round(cache[user], 2)))
        names += sorted({r["id"] for t in r["episode"]["tools"] if t["function"]["name"] in functions})
    return {"n_bfcl_questions": len(questions), "skipped_files": skipped, "n_bfcl_functions": len(functions), "rows_with_bfcl_tool_name": names,
            "rows_near_bfcl_question": near, "max_jaccard": round(best_all, 3), "clean": not names and not near}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--bfcl-data", type=Path, required=True, help="bfcl_eval's data folder, for the contamination check")
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    questions, functions, skipped = bfcl_corpus(args.bfcl_data)
    out = {"train": build_rows("train", COMPOSITION, args.seed, functions),
           "val": build_rows("val", {k: max(5, round(v * VAL_SHARE)) for k, v in COMPOSITION.items()}, 1000, functions)}
    report = {}
    for split, rows in out.items():
        report[split] = bfcl_overlap(rows, questions, functions, skipped)
        (args.out_dir / f"coverage.{split}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        counts = {}
        for r in rows:
            counts[r["kind"]] = counts.get(r["kind"], 0) + 1
        print(split, len(rows), counts, "| BFCL:", {k: v for k, v in report[split].items() if k != "rows_near_bfcl_question"},
              "near:", report[split]["rows_near_bfcl_question"][:5])
    (args.out_dir / "coverage.bfcl_check.json").write_text(json.dumps(report, indent=1) + "\n")
    if not all(r["clean"] for r in report.values()):
        raise SystemExit("coverage rows overlap BFCL: change the listed templates")


if __name__ == "__main__":
    main()
