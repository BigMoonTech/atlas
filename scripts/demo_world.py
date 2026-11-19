#!/usr/bin/env python3
"""Build a large factory of FICTIONAL data: eighteen months of one invented person's phones.

    python scripts/demo_world.py /tmp/demo-world
    factory --home /tmp/demo-world dashboard --port 8799

Where scripts/demo_home.py is a one-month sketch, this is a life: two phones
(an Android, then an iPhone beside it), about thirty people, seven clients,
eleven trips, and every kind of record the factory reads, each written in the
format the real export uses. The calendar comes from scripts/demoworld/plan.py
and is frozen in scripts/demoworld/corpus/plan.json; the message text in the
corpus was written scene by scene by a language model from that plan, with no
real data anywhere near it.

    python scripts/demo_world.py --plan      # re-freeze the plan and write the briefs (only to make a new world)
    python scripts/demo_world.py --check     # is every scene written, and is the text clean
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from demoworld import plan as planner  # noqa: E402

CORPUS = HERE / "demoworld" / "corpus"


def save_plan(plan: dict, path: Path) -> None:
    """One item per line, so a change to the plan shows up as a readable diff."""
    out = ["{"]
    keys = list(plan)
    for key in keys:
        value, comma = plan[key], "," if key != keys[-1] else ""
        if isinstance(value, list) and value and isinstance(value[0], dict):
            rows = ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in value)
            out.append(f"{json.dumps(key)}: [\n{rows}\n]{comma}")
        elif isinstance(value, dict) and key == "places":
            rows = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in value.items())
            out.append(f"{json.dumps(key)}: {{\n{rows}\n}}{comma}")
        else:
            out.append(f"{json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}{comma}")
    out.append("}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def cmd_plan() -> None:
    plan = planner.make()
    CORPUS.mkdir(parents=True, exist_ok=True)
    save_plan(plan, CORPUS / "plan.json")
    briefs = planner.briefs(plan)
    folder = HERE / "demoworld" / "briefs"
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.md"):
        old.unlink()
    briefs["voicemail"], briefs["photos"] = planner.voicemail_brief(plan), planner.photo_brief()
    for name, text in briefs.items():
        (folder / f"{name}.md").write_text(text, encoding="utf-8")
    by_thread: dict[str, int] = {}
    for s in plan["scenes"]:
        by_thread[s["thread"]] = by_thread.get(s["thread"], 0) + s["n"]
    print({k: len(v) for k, v in plan.items() if isinstance(v, list)})
    print("messages to write:", sum(by_thread.values()), "in", len(briefs), "briefs")
    print(sorted(by_thread.items(), key=lambda kv: -kv[1]))


def load() -> tuple:
    from demoworld import text

    plan = json.loads((CORPUS / "plan.json").read_text(encoding="utf-8"))
    corpus, problems = text.read(CORPUS, plan)
    return plan, corpus, problems


def cmd_check() -> int:
    """Counts and faults only: enough to see whether the corpus is whole without reading it out."""
    plan, corpus, problems = load()
    written = sum(len(lines) for lines in corpus.values())
    print(f"{len(corpus)} of {len(plan['scenes'])} scenes written, {written} messages")
    for line in problems[:60]:
        print("  " + line)
    if len(problems) > 60:
        print(f"  ... and {len(problems) - 60} more")
    return 1 if problems else 0


def build(home: Path) -> None:
    from datafactory.cli import main
    from datafactory.config import Config
    from demoworld import exports, text

    plan, corpus, _ = load()
    kit = text.Kit(plan)
    src = home.parent / (home.name + "-exports")
    paths = exports.write_all(kit, src, text.messages(kit, corpus), text.voicemail_text(CORPUS), text.captions(CORPUS))

    run = lambda *argv: main(["--home", str(home), *argv])  # noqa: E731
    run("init")
    cfg = Config.load(home)
    cfg.data["timezone"] = plan["meta"]["timezone"]
    cfg.save()
    run("device", "add", "android", "--platform", "android", "--label", "Android (work line)", "--number", kit.me_work)
    run("device", "add", "iphone", "--platform", "ios", "--label", "iPhone (personal)", "--number", kit.me)
    for source, key, device in [
        ("android-smsbr-xml", "sms_early", "android"), ("android-smsbr-xml", "sms", "android"),
        ("android-smsbr-calls", "calls", "android"), ("vcard", "vcf", "android"),
        ("android-visualvoicemail", "voicemail", "android"), ("folder", "storage", "android"),
        ("google-timeline", "timeline_android", "android"), ("google-timeline", "timeline_ios", "iphone"),
        ("ios-backup", "backup", "iphone"),
    ]:
        run("ingest", source, str(paths[key]), "--device", device, "--no-build")
    run("places", "install", "--folder", str(paths["reference"]))   # also builds the warehouse


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--plan"]:
        cmd_plan()
    elif args == ["--check"]:
        raise SystemExit(cmd_check())
    elif len(args) == 1 and not args[0].startswith("-"):
        target = Path(args[0]).expanduser().resolve()
        if target.exists() and any(target.iterdir()):
            raise SystemExit(f"{target} is not empty. Choose a new folder.")
        build(target)
        print(f"\nDemo factory ready: factory --home {target} dashboard --port 8799")
    else:
        raise SystemExit(__doc__)
