"""`factory` command line."""

from __future__ import annotations

import argparse
import getpass
import os
import shutil
import sys
import tempfile
from pathlib import Path

from . import cases, localai, me, vault, vcardout, warehouse
from .config import Config, inside_git_repo
from .normalize import normalize_handles
from .sources import PARSERS, TREE_SOURCES, ios_backup


# ------------------------------------------------------------------ output --

def print_rows(cursor, max_cell: int = 70) -> None:
    columns = [d[0] for d in cursor.description]
    rows = [
        ["" if v is None else str(v).replace("\n", " ⏎ ") for v in row] for row in cursor.fetchall()
    ]
    rows = [[v if len(v) <= max_cell else v[: max_cell - 1] + "…" for v in row] for row in rows]
    widths = [max(len(c), *(len(r[i]) for r in rows)) if rows else len(c) for i, c in enumerate(columns)]
    print("  ".join(c.ljust(w) for c, w in zip(columns, widths)))
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print("  ".join(v.ljust(w) for v, w in zip(row, widths)))
    print(f"({len(rows)} row{'s' if len(rows) != 1 else ''})")


# ---------------------------------------------------------------- commands --

def cmd_init(cfg: Config, args) -> None:
    cfg.init()
    warehouse.connect(cfg).close()
    print(f"Factory ready at {cfg.home} (timezone {cfg.timezone}, region {cfg.region})")


def cmd_device_add(cfg: Config, args) -> None:
    cfg.devices[args.id] = {
        "platform": args.platform,
        "label": args.label or args.id,
        "own_handles": normalize_handles(args.number, cfg.region),
    }
    cfg.save()
    print(f"Device '{args.id}' saved.")


def cmd_device_list(cfg: Config, args) -> None:
    for device_id, d in sorted(cfg.devices.items()):
        print(f"{device_id:16} {d['platform']:8} {d['label']}  own={', '.join(d['own_handles']) or '-'}")


def cmd_places_install(cfg: Config, args) -> None:
    """Fetch the public list of towns so coordinates can be named. Nothing personal is sent."""
    from . import places

    folder = Path(args.folder).expanduser() if args.folder else places.fetch(cfg)
    con = warehouse.connect(cfg)
    n = places.load(con, folder)
    warehouse.build(con, cfg)
    print(f"{n} places loaded. Locations now carry a town and state.")


def cmd_note_add(cfg: Config, args) -> None:
    cfg.data.setdefault("notes", []).append(" ".join(args.text.split()))
    cfg.save()
    print(f"Note {len(cfg.data['notes'])} saved. The local model sees it with every question.")


def cmd_note_list(cfg: Config, args) -> None:
    for i, note in enumerate(cfg.data.get("notes") or [], 1):
        print(f"{i}. {note}")


def cmd_note_remove(cfg: Config, args) -> None:
    notes = cfg.data.get("notes") or []
    if not 1 <= args.number <= len(notes):
        raise SystemExit(f"There is no note {args.number}.")
    del notes[args.number - 1]
    cfg.save()
    print("Note removed.")


def _counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{n} {label}" for label, n in counts.items() if n) or "nothing"


def _ingest_snapshot(cfg: Config, con, snap: vault.Snapshot) -> dict[str, int]:
    parser = PARSERS[snap.source_type]
    scratch = cfg.home / "tmp"
    scratch.mkdir(mode=0o700, exist_ok=True)
    device = {
        **cfg.device(snap.device_id),
        "timezone": cfg.timezone,
        "home": cfg.home,
        # Where files unpacked from inside an export go (derived data, safe to delete).
        "extract_dir": cfg.home / "extracted" / snap.device_id / snap.sha256[:12],
    }
    observations = parser(snap.file, device, cfg.region, scratch)
    return warehouse.load_snapshot(con, cfg, snap, observations)


def _vault_encrypted_ios_backup(cfg: Config, args, src: Path):
    """Decrypt into a private staging folder, vault the result, drop the staging copy.

    The password is typed by the owner at their own keyboard. It is never
    accepted as a command-line argument, written to disk or logged.
    """
    already = f"{args.device}:ios-backup:{ios_backup.fingerprint(src)[:16]}"
    for snap in vault.iter_snapshots(cfg):
        if snap.snapshot_id == already:
            return snap, False
    if not sys.stdin.isatty():
        raise SystemExit(
            "This backup is encrypted. Run this command in your own terminal so you can type its password."
        )
    password = getpass.getpass("iPhone backup password (not shown, not stored): ")
    (cfg.home / "tmp").mkdir(mode=0o700, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=cfg.home / "tmp", prefix="ios-decrypt-"))
    try:
        print("Unlocking the backup (this takes a little while)...", flush=True)
        n = ios_backup.decrypt(src, password, staging, include_photos=args.include_photos)
        print(f"Decrypted {n} files; placing them in the vault...", flush=True)
        return vault.register_tree(
            cfg, args.device, "ios-backup", ios_backup.plain_entries(staging),
            fingerprint=ios_backup.fingerprint(src),
        )
    finally:
        del password
        shutil.rmtree(staging, ignore_errors=True)


def cmd_ingest(cfg: Config, args) -> None:
    cfg.device(args.device)
    src = Path(args.path).expanduser()
    if args.type in TREE_SOURCES:
        if not src.is_dir():
            raise SystemExit(f"{args.type} expects a folder: {src}")
        if args.type == "ios-backup" and ios_backup.is_encrypted(src):
            snap, is_new = _vault_encrypted_ios_backup(cfg, args, src)
        else:
            snap, is_new = vault.register_tree(cfg, args.device, args.type, TREE_SOURCES[args.type](src))
    else:
        snap, is_new = vault.register(cfg, args.device, args.type, src)
    con = warehouse.connect(cfg)
    counts = _ingest_snapshot(cfg, con, snap)
    state = "new snapshot" if is_new else "already in vault, reloaded"
    print(f"{snap.snapshot_id}: {state}; staged {_counts(counts)}")
    if not args.no_build:
        warehouse.build(con, cfg)
        print("Warehouse rebuilt.")


def cmd_build(cfg: Config, args) -> None:
    warehouse.build(warehouse.connect(cfg), cfg)
    print("Warehouse rebuilt.")


def cmd_rebuild(cfg: Config, args) -> None:
    """Throw the warehouse away and re-derive it from the vault."""
    for path in (cfg.db_path, cfg.db_path.with_name(cfg.db_path.name + ".wal")):
        path.unlink(missing_ok=True)
    shutil.rmtree(cfg.home / "tmp", ignore_errors=True)
    con = warehouse.connect(cfg)
    for snap in vault.iter_snapshots(cfg):
        print(f"{snap.snapshot_id}: {_counts(_ingest_snapshot(cfg, con, snap))}")
    warehouse.build(con, cfg)
    print("Warehouse rebuilt from vault.")


def cmd_audit(cfg: Config, args) -> None:
    """How complete is each source? Trust nothing until this looks right."""
    con = warehouse.connect(cfg)
    print("\n== Snapshots ==")
    print_rows(con.execute(
        """
        SELECT s.device_id, s.source_type, s.n_messages AS messages, s.n_contacts AS contacts,
               s.n_calls AS calls, s.n_voicemails AS voicemails, s.n_files AS files,
               s.n_photos AS photos, s.n_attachments AS attachments,
               CAST(min(o.sent_at) AS DATE) AS earliest_msg, CAST(max(o.sent_at) AS DATE) AS latest_msg,
               count(o.direction) FILTER (WHERE o.direction = 'in')  AS received,
               count(o.direction) FILTER (WHERE o.direction = 'out') AS sent
        FROM meta.snapshot s LEFT JOIN stg.message_obs o USING (snapshot_id)
        GROUP BY ALL ORDER BY s.device_id, s.source_type
        """
    ))
    print("\n== Warehouse ==")
    print_rows(con.execute(
        """
        SELECT (SELECT count(*) FROM stg.message_obs)   AS observations,
               (SELECT count(*) FROM core.message)      AS unique_messages,
               (SELECT count(*) FROM core.conversation) AS conversations,
               (SELECT count(*) FROM core.person)       AS people,
               (SELECT count(*) FROM core.call)         AS calls,
               (SELECT count(*) FROM core.voicemail)    AS voicemails,
               (SELECT count(*) FROM core.file)         AS files,
               (SELECT count(*) FROM core.photo)        AS photos,
               (SELECT count(*) FROM core.attachment)   AS attachments
        """
    ))
    print("\n== One-sided months (possible missing sent messages, e.g. RCS) ==")
    print_rows(con.execute(
        """
        SELECT m.conversation, strftime(date_trunc('month', m.sent_at), '%Y-%m') AS month,
               count(*) FILTER (WHERE direction = 'in')  AS received,
               count(*) FILTER (WHERE direction = 'out') AS sent,
               array_to_string(m.seen_on, ',') AS devices
        FROM mart.message m
        WHERE m.conversation_kind = 'direct' AND m.kind = 'message'
        GROUP BY ALL
        HAVING count(*) FILTER (WHERE direction = 'in') >= ?
           AND count(*) FILTER (WHERE direction = 'out') = 0
        ORDER BY received DESC LIMIT 40
        """,
        [args.min_received],
    ))


def _who_filter(who: str | None) -> tuple[str, list]:
    if not who:
        return "TRUE", []
    return (
        """m.conversation_key IN (
               SELECT conversation_key FROM mart.conversation_party
               WHERE party_name ILIKE '%' || ? || '%' OR handle ILIKE '%' || ? || '%')""",
        [who, who],
    )


def _range_filter(args) -> tuple[str, list]:
    clauses, params = [], []
    if args.since:
        clauses.append("m.sent_at >= CAST(? AS TIMESTAMPTZ)")
        params.append(args.since)
    if args.until:
        clauses.append("m.sent_at < CAST(? AS TIMESTAMPTZ) + INTERVAL 1 DAY")
        params.append(args.until)
    return " AND ".join(clauses) or "TRUE", params


def cmd_timeline(cfg: Config, args) -> None:
    """When was I talking with someone? Activity per day/week/month."""
    who_sql, who_params = _who_filter(args.who)
    range_sql, range_params = _range_filter(args)
    kinds = "('direct', 'group')" if args.groups else "('direct')"
    con = warehouse.connect(cfg)
    print_rows(con.execute(
        f"""
        SELECT CAST(date_trunc('{args.grain}', m.sent_at) AS DATE) AS period,
               m.conversation,
               count(*) FILTER (WHERE m.direction = 'in')  AS received,
               count(*) FILTER (WHERE m.direction = 'out') AS sent,
               strftime(min(m.sent_at), '%Y-%m-%d %H:%M') AS first_message,
               strftime(max(m.sent_at), '%Y-%m-%d %H:%M') AS last_message
        FROM mart.message m
        WHERE m.kind = 'message' AND m.conversation_kind IN {kinds}
          AND {who_sql} AND {range_sql}
        GROUP BY ALL ORDER BY period, m.conversation
        """,
        who_params + range_params,
    ))


def cmd_search(cfg: Config, args) -> None:
    """Find messages containing some text, optionally with one person."""
    who_sql, who_params = _who_filter(args.who)
    range_sql, range_params = _range_filter(args)
    con = warehouse.connect(cfg)
    print_rows(con.execute(
        f"""
        SELECT strftime(m.sent_at, '%Y-%m-%d %H:%M') AS sent, m.conversation, m.sender_name AS "from", m.body
        FROM mart.message m
        WHERE m.body ILIKE '%' || ? || '%' AND {who_sql} AND {range_sql}
        ORDER BY m.sent_at LIMIT ?
        """,
        [args.text, *who_params, *range_params, args.limit],
    ), max_cell=args.width)


def cmd_ai_status(cfg: Config, args) -> None:
    conf = localai.settings(cfg)
    try:
        listed = localai.models(cfg)
    except localai.LocalAIError as exc:
        raise SystemExit(str(exc)) from None
    print(f"Local model server: {conf['base_url']}")
    for m in listed:
        print(f"  {m['id']}  (context {m.get('max_model_len', '?')} tokens)")
    print(f"Using: {localai.model_name(cfg)}")


def _other_model(args) -> dict | None:
    return {"base_url": args.base_url, "model": args.model} if args.base_url else None


def _speed(result: dict) -> str:
    used = result["usage"]
    return (f"{result['seconds']:.0f} s in all, {used.get('completion_tokens', 0)} tokens written "
            f"({result['tokens_per_second']} per second), {used.get('repairs', 0)} replies sent back for repair")


def cmd_ai_exam(cfg: Config, args) -> None:
    """Sit a model through invented days whose right reading is known. Nothing personal is read."""
    from . import exam

    if args.paper:
        print(exam.report())
        return
    try:
        result = exam.sit(cfg, _other_model(args), parallel=args.parallel, repeat=args.repeat)
    except localai.LocalAIError as exc:
        raise SystemExit(str(exc)) from None
    if args.report:
        args.report.write_text(exam.report(result))
        print(f"Report written to {args.report}")
    print(f"Model: {result['model']}")
    for a in result["answers"]:
        print(f"  {'pass' if not a['wrong'] else 'FAIL'}  {a['seconds']:>5.1f} s  {a['name']}"
              + (f": {'; '.join(a['wrong'])}" if a["wrong"] else ""))
        if args.show and a["finding"]:
            for e in a["finding"]["events"]:
                print(f"          {e['stage']:<11} {e['where']:<11} {e['category']:<24} {','.join(e['evidence'])}  {e['what'][:90]}")
    print(f"{result['passed']} of {result['days']} days read correctly; {result['unusable']} unusable answers.")
    print(_speed(result))


def cmd_ai_compare(cfg: Config, args) -> None:
    """Read some of a storyline's days again with another model. Prints counts only."""
    from . import exam

    try:
        r = exam.agree(cfg, args.id, _other_model(args), days=args.days, parallel=args.parallel)
    except localai.LocalAIError as exc:
        raise SystemExit(str(exc)) from None
    print(f"{r['days']} days read first by {r['first']}, now by {r['second']} ({r['unusable']} unusable answers)")
    print(f"  both found something: {r['both_work']}   both found nothing: {r['both_quiet']}")
    print(f"  only {r['first']}: {r['only_first']}   only {r['second']}: {r['only_second']}")
    if r["both_work"]:
        print(f"  of the {r['both_work']} days where both found something: same done/not-done {r['same_done']}, "
              f"a category in common {r['same_categories']}, a cited line in common {r['shared_lines']}")
    print(f"  line ids the second model invented: {r['made_up_ids']}")
    print(_speed(r))


def cmd_ai_ask(cfg: Config, args) -> None:
    """Ask a question about your own records. The answer is printed here, for you."""
    con = warehouse.connect(cfg)
    try:
        result = localai.answer(cfg, con, args.question, args.who, args.since, args.until)
    except localai.LocalAIError as exc:
        raise SystemExit(str(exc)) from None
    print(result["answer"])
    print(f"\n(read {result['records_used']} records, on this machine)")


def cmd_ai_probe(cfg: Config, args) -> None:
    """For someone who may not see the data: ask the local model about it."""
    con = warehouse.connect(cfg)
    try:
        print(localai.probe(cfg, con, args.sql, args.question))
    except localai.LocalAIError as exc:
        raise SystemExit(str(exc)) from None


def cmd_me(cfg: Config, args) -> None:
    """Which numbers and addresses are the owner's own. Counts only, unless --show."""
    con = warehouse.connect(cfg)
    if args.sub in ("add", "remove"):
        try:
            which = me.find(con, cfg, args.who)
        except LookupError as exc:
            raise SystemExit(str(exc)) from None
        if not which:
            raise SystemExit("That is not a number, an email or a name in the contacts.")
        me.say(cfg, which, args.sub == "add")
        before = con.execute("SELECT count(*) FROM core.conversation").fetchone()[0]
        warehouse.build(con, cfg)
        after = con.execute("SELECT count(*) FROM core.conversation").fetchone()[0]
        print(f"{len(which)} number{'s' if len(which) != 1 else ''} or address{'es' if len(which) != 1 else ''} "
              f"{'marked as yours' if args.sub == 'add' else 'marked as not yours'}. "
              f"Warehouse rebuilt: {before} conversations before, {after} now.")
    mine = sorted(me.handles(con, cfg))
    cards = con.execute(
        """SELECT p.display_name, list(ph.handle ORDER BY ph.handle) FROM core.person p JOIN core.person_handle ph USING (person_id)
           WHERE p.person_id IN (SELECT person_id FROM core.person_handle WHERE handle IN (SELECT unnest(?)))
           GROUP BY ALL ORDER BY 1""", [mine]).fetchall() if mine else []
    seen = con.execute(
        """SELECT count(DISTINCT conversation_key), count(*) FROM stg.message_obs
           WHERE list_has_any(participants, ?) OR sender IN (SELECT unnest(?))""", [mine, mine]).fetchone() if mine else (0, 0)
    s = lambda n: "" if n == 1 else "s"  # noqa: E731
    print(f"You: {len(mine)} number{s(len(mine))} and addresses, {len(cards)} contact card{s(len(cards))} among them "
          f"({len(me.of_phones(cfg))} given for your phones, {len(me.saved(cfg)['handles'])} marked by you, "
          f"{len(me.saved(cfg)['not'])} marked as not you).")
    print(f"On some phone they show up as another party in {seen[1]} message record{s(seen[1])} across {seen[0]} "
          f"thread{s(seen[0])}; the warehouse reads those as yours.")
    if me.waiting(con, cfg):
        print("A change is waiting: run `factory build` to regroup the threads.")
    if getattr(args, "show", False):
        carded = {h for _, handles in cards for h in handles}
        for name, handles in cards:
            print(f"    {name}: {', '.join(handles)}")
        for handle in mine:
            if handle not in carded:
                print(f"    {handle}")


def cmd_contacts_export(cfg: Config, args) -> None:
    out = args.out.expanduser().resolve()
    if inside_git_repo(out.parent):
        raise SystemExit("That folder is inside a git repository. Contacts are personal data: write the file elsewhere.")
    con = warehouse.connect(cfg)
    report = vcardout.export(cfg, con, args.pick or [], args.new or [], out)
    for row in report:
        people = row["people"]
        numbers = sum(len(handles) for _, handles in people)
        note = f" (saved as {row['as']})" if row["as"] and args.show else ""
        print(f"{row['request']}: {len(people)} {'person' if len(people) == 1 else 'people'}, {numbers} numbers or emails{note}")
        if args.show:
            for name, handles in people:
                print(f"    {name}: {', '.join(handles)}")
    cards = len({tuple(handles) for row in report for _, handles in row["people"]})
    print(f"Wrote {cards} card{'s' if cards != 1 else ''} to {out}")


def _case_table(result: dict, show: bool) -> None:
    for n, (row, episode) in enumerate(zip(cases.outline(result), result["episodes"]), 1):
        yours = f"  you said: {row['owner']}" if row["owner"] else ""
        print(f"{n:>3}  {row['dates']:<34} {row['category']:<24} {row['mode']:<8} {row['likelihood']:<19} "
              f"evidence {row['grade']}  {row['evidence']:>3} records  {row['hours']:>7} h  {row['remembered']}{yours}")
        if show:
            print(f"     {episode['title']}\n     {episode['story']}\n")


def cmd_case_add(cfg: Config, args) -> None:
    from . import storybuilder

    cases.folder(cfg, args.id)
    case = cases.known(cfg).get(args.id) or {"lens": args.lens or "life"}   # new storylines read any kind of event
    case.update({k: v for k, v in {"title": args.title, "who": args.who, "handles": args.handle, "lens": args.lens,
                                   "since": args.since, "until": args.until, "about": args.about}.items() if v})
    if args.kind:     # the same kinds the app's story builder offers, with each kind's usual answers
        spec = storybuilder.KINDS[args.kind]
        case.update({"kind": args.kind, "lens": spec["lens"]})
        for key, value in (("focus", storybuilder.focus(args.kind, {})), ("away_days", bool(spec.get("away")))):
            case.pop(key, None)
            if value:
                case[key] = value
    if args.solo:
        case["solo"] = True
    if args.everyone:
        if not cases.lens_of(case).get("single"):
            raise SystemExit("--everyone goes with --kind moments: only a story about how conversations felt takes in everybody.")
        case["everyone"] = True
    cases.store(cfg, args.id, case)
    print(f"Case '{args.id}' saved: {len(case.get('who') or [])} people named, "
          f"{len(case.get('remembered') or [])} remembered jobs.")
    try:
        print(_estimate_line(cases.estimate(cfg, args.id)))
    except Exception:   # an empty warehouse or no such people yet: the estimate is a courtesy, not a requirement
        pass


def _estimate_line(e: dict) -> str:
    span = f"{e['since'] or 'the start of your records'} to {e['until'] or 'today'}"
    if not e["active_days"]:
        return f"No day in {span} shows contact with these people."
    if not e["to_read"]:
        return f"{span}: all {e['active_days']} active days are already read. A run costs nothing more."
    return (f"{span}: {e['active_days']} active days, {e['to_read']} still to read, about {e['events_expected']} events expected. "
            f"Reading takes {cases.spell(e['total_seconds'])} (between {cases.spell(e['low_seconds'])} and "
            f"{cases.spell(e['high_seconds'])}), " + (f"going by earlier runs with {e['model']}." if e["measured"]
                                                      else "a first guess until a run has been timed on this machine."))


def cmd_case_estimate(cfg: Config, args) -> None:
    """How many days a period holds and how long reading it will take. No model is asked."""
    print(_estimate_line(cases.estimate(cfg, args.id, args.since, args.until)))


def cmd_case_remember(cfg: Config, args) -> None:
    case = cases.get(cfg, args.id)
    case.setdefault("remembered", []).append(" ".join(args.text).strip())
    cases.store(cfg, args.id, case)
    print(f"Remembered job R{len(case['remembered'])} saved.")


def cmd_case_run(cfg: Config, args) -> None:
    if not args.limit:
        try:
            print(_estimate_line(cases.estimate(cfg, args.id)), flush=True)
        except Exception:
            pass
    result = cases.run(cfg, args.id, limit=args.limit, redo=args.redo, say=lambda text: print(text, flush=True))
    print(f"\n{len(result['episodes'])} jobs written. Names and wording are left out below; "
          "open the dashboard's Storylines page, or add --show, to read them.")
    _case_table(result, args.show)
    for row in result["stats"]:
        print(f"{row['who']}: {row['conversations']} conversations on {row['active_days']} days "
              f"({row['messages']} messages, {row['calls']} calls); about work on {row['work_days']} days")
    for n, job in enumerate(result["remembered"], 1):
        print(f"R{n}: " + (f"{job['fit']} match with {len(job['episodes'])} job(s)" if job["episodes"]
                           else "not found in the records"))


def cmd_case_show(cfg: Config, args) -> None:
    cases.get(cfg, args.id)
    result = cases.load(cfg, args.id)
    if not result:
        raise SystemExit(f"Storyline '{args.id}' has not been read yet: factory story run {args.id}")
    _case_table(result, args.show)


def cmd_case_confirm(cfg: Config, args) -> None:
    result = cases.load(cfg, args.id)
    if not result or not 1 <= args.number <= len(result["episodes"]):
        raise SystemExit(f"There is no job {args.number} in case '{args.id}'. See: factory case show {args.id}")
    cases.confirm(cfg, args.id, result["episodes"][args.number - 1]["id"], args.verdict, " ".join(args.note or []))
    print(f"Job {args.number} marked '{args.verdict}'." if args.verdict != "clear" else f"Verdict on job {args.number} taken back.")


def cmd_case_reshuffle(cfg: Config, args) -> None:
    """Rearrange a storyline's events from the owner's verdicts and notes. Shows the plan; --apply makes it."""
    from . import reshuffle

    cases.get(cfg, args.id)
    try:
        if args.undo:
            done = reshuffle.undo(cfg, args.id)
            print(f"The reshuffle of {done['undone']} is undone. The storyline, your verdicts and notes are as they were.")
            return
        plan = reshuffle.suggest(cfg, args.id)
    except KeyError as exc:
        raise SystemExit(str(exc.args[0])) from None
    except localai.LocalAIError as exc:
        raise SystemExit(str(exc)) from None
    if plan["nothing"]:
        print(plan["nothing"])
        return
    if not plan["changes"]:
        print("The model found nothing in your notes that calls for a change.")
    words = {"merge": "merge events", "move": "move findings between events", "split": "split event", "rewrite": "rewrite event"}
    for n, change in enumerate(plan["changes"], 1):
        event = change["event"]
        print(f"  {n}. {words[change['kind']]} {', '.join(str(s['n']) for s in change['sources'])} -> "
              f"{event['start']}..{event['end']}, done on {', '.join(event['work_dates']) or 'no stated date'}, "
              f"{event['mode']}, {len(event['findings'])} findings"
              + (f" (your yes on event {change['keeps_yes']} is kept)" if change["keeps_yes"] else ""))
        if args.show:
            print(f"       {event['title']}\n       why: {change['why']}")
    for item in plan["unclear"]:
        print(f"  unclear, event {item['event']}" + (f": {item['question']}" if args.show else ""))
    if plan["dropped"]:
        print(f"  ({plan['dropped']} proposal(s) changed nothing or named findings that do not exist, and were dropped.)")
    if args.apply and plan["changes"]:
        done = reshuffle.apply(cfg, args.id, plan["changes"], say=print)
        print(f"{done['was']} events before, {done['events']} now; {done['changed']} written again. "
              f"Undo with: factory story reshuffle {args.id} --undo")
    elif plan["changes"]:
        print("Nothing has been changed. Add --apply to make these changes, or use the Storylines page to pick among them.")


def cmd_case_regrade(cfg: Config, args) -> None:
    """Apply the likelihood rules again to stories already written. No model is asked; no story changes."""
    cases.get(cfg, args.id)
    try:
        moved = cases.regrade(cfg, args.id)
    except KeyError as exc:
        raise SystemExit(str(exc.args[0])) from None
    if not moved:
        print("Every event keeps its likelihood.")
    for (before, after), n in sorted(moved.items(), key=lambda kv: -kv[1]):
        print(f"  {n} event(s): {before} -> {after}")
    print("The stories themselves are unchanged. The earlier file is kept in the storyline's history folder.")


def cmd_case_export(cfg: Config, args) -> None:
    out = args.out.expanduser().resolve()
    if inside_git_repo(out.parent):
        raise SystemExit("That folder is inside a git repository. Case notes are personal data: write the file elsewhere.")
    result = cases.load(cfg, args.id)
    if not result:
        raise SystemExit(f"Storyline '{args.id}' has not been read yet: factory story run {args.id}")
    print(f"Wrote {cases.export_csv(result, out)} jobs to {out}")


def cmd_dashboard(cfg: Config, args) -> None:
    from . import dashboard

    dashboard.serve(cfg, host=args.host, port=args.port, open_browser=args.open)


def cmd_sql(cfg: Config, args) -> None:
    print_rows(warehouse.connect(cfg).execute(args.query), max_cell=args.width)


# ------------------------------------------------------------------ parser --

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="factory", description=__doc__)
    p.add_argument("--home", type=Path, help="data directory (default: $FACTORY_HOME)")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the data directory and empty warehouse").set_defaults(fn=cmd_init)

    device = sub.add_parser("device", help="manage source devices").add_subparsers(dest="sub", required=True)
    add = device.add_parser("add", help="register a phone")
    add.add_argument("id", help="short name, e.g. iphone, pixel, galaxy")
    add.add_argument("--platform", required=True, choices=["ios", "android"])
    add.add_argument("--label")
    add.add_argument("--number", action="append", default=[],
                     help="the phone's own number or iMessage email (repeatable)")
    add.set_defaults(fn=cmd_device_add)
    device.add_parser("list").set_defaults(fn=cmd_device_list)

    note = sub.add_parser(
        "note", help="tell the local model something the records cannot show"
    ).add_subparsers(dest="sub", required=True)
    note_add = note.add_parser("add", help="e.g. that a number is a business line")
    note_add.add_argument("text")
    note_add.set_defaults(fn=cmd_note_add)
    note.add_parser("list").set_defaults(fn=cmd_note_list)
    note_remove = note.add_parser("remove")
    note_remove.add_argument("number", type=int)
    note_remove.set_defaults(fn=cmd_note_remove)

    mine = sub.add_parser("me", help="which numbers and addresses are your own, on any phone")
    mine.add_argument("--show", action="store_true", help="list them (for you: prints names and numbers)")
    mine.set_defaults(fn=cmd_me, sub=None)
    mine_sub = mine.add_subparsers(dest="sub")
    for name, text in (("add", "this number, email or contact is me"), ("remove", "this number, email or contact is not me")):
        one = mine_sub.add_parser(name, help=text + "; rebuilds the warehouse so threads regroup")
        one.add_argument("who", help="a number, an email, or part of the name of exactly one contact")
        one.set_defaults(fn=cmd_me)

    contacts = sub.add_parser(
        "contacts", help="write chosen people out as a vCard file"
    ).add_subparsers(dest="sub", required=True)
    contacts_export = contacts.add_parser("export", help="build a .vcf to import on a phone")
    contacts_export.add_argument("out", type=Path, help="the .vcf to write (outside any git repository)")
    contacts_export.add_argument(
        "--pick", action="append", metavar="TERM[=NAME]",
        help="part of a name, or the last digits of a number; add =NAME to save the card under another name",
    )
    contacts_export.add_argument(
        "--new", action="append", metavar="NAME=NUMBER", help="a business or place that is in nobody's contacts yet"
    )
    contacts_export.add_argument("--show", action="store_true", help="list the names and numbers that matched")
    contacts_export.set_defaults(fn=cmd_contacts_export)

    case = sub.add_parser(
        "story", aliases=["case"],
        help="a storyline: the events with a set of people, read from the records with dates and confidence",
    ).add_subparsers(dest="sub", required=True)
    case_add = case.add_parser("add", help="create or update a case")
    case_add.add_argument("id", help="short id, e.g. limo-it")
    case_add.add_argument("--title")
    case_add.add_argument("--who", action="append", metavar="NAME", help="part of a contact's name (repeat)")
    case_add.add_argument("--handle", action="append", metavar="NUMBER", help="a number or email not in contacts")
    case_add.add_argument("--since", metavar="YYYY-MM-DD")
    case_add.add_argument("--until", metavar="YYYY-MM-DD")
    case_add.add_argument("--about", help="who these people are to you, in your own words")
    case_add.add_argument("--lens", choices=["life", "work"],
                          help="life: anything that happened with these people (default); work: jobs done for a client")
    case_add.add_argument("--kind", choices=["work", "life", "travel", "relationships", "health", "exploration", "moments"],
                          help="what the story is about, as in the app's story builder; it sets the lens too")
    case_add.add_argument("--solo", action="store_true",
                          help="a travel or exploration story about you alone: nobody named, read from where you went")
    case_add.add_argument("--everyone", action="store_true",
                          help="a moments story about every conversation you took part in, with nobody singled out")
    case_add.set_defaults(fn=cmd_case_add)
    case_remember = case.add_parser("remember", help="add a job you remember, to be matched against the records")
    case_remember.add_argument("id")
    case_remember.add_argument("text", nargs="+")
    case_remember.set_defaults(fn=cmd_case_remember)
    case_run = case.add_parser("run", help="read the records with the local model and write the account")
    case_run.add_argument("id")
    case_run.add_argument("--limit", type=int, help="only the most recent N active days (a trial run)")
    case_run.add_argument("--redo", action="store_true", help="ignore earlier results")
    case_run.add_argument("--show", action="store_true", help="print titles and stories too")
    case_run.set_defaults(fn=cmd_case_run)
    case_show = case.add_parser("show", help="list the jobs found")
    case_show.add_argument("id")
    case_show.add_argument("--show", action="store_true", help="print titles and stories too")
    case_show.set_defaults(fn=cmd_case_show)
    case_confirm = case.add_parser("confirm", help="say whether a job really happened; kept across reruns")
    case_confirm.add_argument("id")
    case_confirm.add_argument("number", type=int, help="the job's number in `case show`")
    case_confirm.add_argument("verdict", choices=["yes", "no", "partly", "clear"])
    case_confirm.add_argument("note", nargs="*", help="anything to add, e.g. the real date")
    case_confirm.set_defaults(fn=cmd_case_confirm)
    case_estimate = case.add_parser("estimate", help="how long reading a period will take; no model is asked")
    case_estimate.add_argument("id")
    case_estimate.add_argument("--since", metavar="YYYY-MM-DD", help="try a different start than the storyline's own")
    case_estimate.add_argument("--until", metavar="YYYY-MM-DD")
    case_estimate.set_defaults(fn=cmd_case_estimate)
    case_reshuffle = case.add_parser(
        "reshuffle", help="have the local model propose a rearrangement of the events from your verdicts and notes")
    case_reshuffle.add_argument("id")
    case_reshuffle.add_argument("--apply", action="store_true", help="make every proposed change")
    case_reshuffle.add_argument("--undo", action="store_true", help="put back the storyline as it was before the last reshuffle")
    case_reshuffle.add_argument("--show", action="store_true", help="print titles and reasons too")
    case_reshuffle.set_defaults(fn=cmd_case_reshuffle)
    case_regrade = case.add_parser("regrade", help="apply the likelihood rules again; stories are not rewritten")
    case_regrade.add_argument("id")
    case_regrade.set_defaults(fn=cmd_case_regrade)
    case_export = case.add_parser("export", help="write the jobs to a CSV for billing")
    case_export.add_argument("id")
    case_export.add_argument("out", type=Path)
    case_export.set_defaults(fn=cmd_case_export)

    places_cmd = sub.add_parser(
        "places", help="name coordinates using a public list of towns (kept on this machine)"
    ).add_subparsers(dest="sub", required=True)
    places_install = places_cmd.add_parser("install", help="download the GeoNames list once and load it")
    places_install.add_argument("--folder", help="use already-downloaded files instead of fetching them")
    places_install.set_defaults(fn=cmd_places_install)

    ingest = sub.add_parser("ingest", help="copy an export into the vault and load it")
    ingest.add_argument("type", choices=sorted(PARSERS))
    ingest.add_argument("path")
    ingest.add_argument("--device", required=True)
    ingest.add_argument("--no-build", action="store_true", help="stage only; run `factory build` later")
    ingest.add_argument("--include-photos", action="store_true",
                        help="encrypted iPhone backups only: also decrypt the photo library (large)")
    ingest.set_defaults(fn=cmd_ingest)

    sub.add_parser("build", help="rebuild core + marts from staged data").set_defaults(fn=cmd_build)
    sub.add_parser("rebuild", help="recreate the whole warehouse from the vault").set_defaults(fn=cmd_rebuild)

    audit = sub.add_parser("audit", help="coverage report per source, with gap warnings")
    audit.add_argument("--min-received", type=int, default=5)
    audit.set_defaults(fn=cmd_audit)

    def add_filters(sp):
        sp.add_argument("--who", help="name, number or email fragment")
        sp.add_argument("--since", help="YYYY-MM-DD")
        sp.add_argument("--until", help="YYYY-MM-DD (inclusive)")

    timeline = sub.add_parser("timeline", help="message activity over time")
    add_filters(timeline)
    timeline.add_argument("--grain", choices=["day", "week", "month"], default="day")
    timeline.add_argument("--groups", action="store_true", help="include group conversations")
    timeline.set_defaults(fn=cmd_timeline)

    search = sub.add_parser("search", help="find messages by text")
    search.add_argument("text")
    add_filters(search)
    search.add_argument("--limit", type=int, default=200)
    search.add_argument("--width", type=int, default=100)
    search.set_defaults(fn=cmd_search)

    ai = sub.add_parser("ai", help="use the model running on this machine").add_subparsers(dest="sub", required=True)
    ai.add_parser("status", help="show which local model is in use").set_defaults(fn=cmd_ai_status)
    def other_model(parser) -> None:
        parser.add_argument("--base-url", help="another model server on this machine, e.g. http://127.0.0.1:8002/v1")
        parser.add_argument("--model", help="the name that server gives its model (default: the first it lists)")
        parser.add_argument("--parallel", type=int, default=1, help="requests to send at once")

    ai_exam = ai.add_parser("exam", help="test a model on invented days whose right reading is known")
    other_model(ai_exam)
    ai_exam.add_argument("--repeat", type=int, default=1, help="sit the exam this many times")
    ai_exam.add_argument("--show", action="store_true", help="print what the model found (the days are invented)")
    ai_exam.add_argument("--paper", action="store_true", help="print the exam itself and the marking key; no model is asked")
    ai_exam.add_argument("--report", type=Path, help="write the exam, the key and the model's answers to this file")
    ai_exam.set_defaults(fn=cmd_ai_exam)
    ai_compare = ai.add_parser("compare", help="read a storyline's days again with another model; counts only")
    ai_compare.add_argument("id", help="the storyline")
    other_model(ai_compare)
    ai_compare.add_argument("--days", type=int, default=24)
    ai_compare.set_defaults(fn=cmd_ai_compare)
    ask = ai.add_parser("ask", help="ask a question about your own records")
    ask.add_argument("question")
    add_filters(ask)
    ask.set_defaults(fn=cmd_ai_ask)
    probe = ai.add_parser("probe", help="scrubbed answer about rows the caller may not see")
    probe.add_argument("question")
    probe.add_argument("--sql", required=True, help="rows to show the local model (never printed)")
    probe.set_defaults(fn=cmd_ai_probe)

    dash = sub.add_parser("dashboard", help="open the local web dashboard")
    dash.add_argument("--host", default="127.0.0.1")
    dash.add_argument("--port", type=int, default=8765)
    dash.add_argument("--open", action="store_true", help="open a browser window")
    dash.set_defaults(fn=cmd_dashboard)

    sql = sub.add_parser("sql", help="run any SQL against the warehouse")
    sql.add_argument("query")
    sql.add_argument("--width", type=int, default=70)
    sql.set_defaults(fn=cmd_sql)
    return p


def main(argv: list[str] | None = None) -> None:
    os.umask(0o077)  # everything this tool writes is private to the owner
    args = build_parser().parse_args(argv)
    cfg = Config.load(args.home)
    if args.fn is not cmd_init:
        cfg.require_init()
    args.fn(cfg, args)


if __name__ == "__main__":
    main()
