# Architecture

## What this is for

One place where everything my phones know can be queried together, starting
with messages and contacts from an iPhone and two Android phones. The first
concrete use is rebuilding a work history ("when did I do which project for
whom") from text conversations.

## Principles

1. **Raw data is sacred, everything else is disposable.** Exports are copied
   into an append-only vault and never modified. The warehouse is derived and
   can be rebuilt at any time. A parser bug therefore costs a rebuild, never
   data.
   What the owner has ruled out (saved passwords, browser data other than
   bookmarks, Wi-Fi data) is filtered out before it reaches the vault.
2. **Sources differ, the model does not.** Each source gets a small parser
   whose only job is to emit a common observation shape. Dedup, people,
   conversations and reports are written once and never mention iOS or
   Android.
3. **Completeness is measured, not assumed.** Phone exports have known holes
   (see below). `factory audit` reports coverage per source and flags
   suspicious gaps so an answer is never quietly based on partial history.
4. **Personal data never enters git.** Code lives here; data lives in
   `$FACTORY_HOME`, outside any repo, with owner-only permissions.
5. **Analysis stays local by default.** Message content is not sent to a cloud
   service as part of the pipeline. Any model-based classification is meant to
   run on this machine.

## Layers

| Layer | Where | Contents |
|---|---|---|
| Vault | `$FACTORY_HOME/vault/<device>/<stamp>_<sha>/` | The export file exactly as received, plus a manifest (sha256, source type, time). |
| `stg` | DuckDB | One row per observation per snapshot. Handles are normalised here; nothing is deduplicated. |
| `core` | DuckDB | `message`, `conversation`, `conversation_participant`, `person`, `person_handle`, `own_handle`. Deduplicated, source-agnostic. |
| `mart` | DuckDB | Views meant for questions: `mart.message`, `mart.conversation_party`, `mart.person_day`. |

`core` and `mart` are plain SQL files in `src/datafactory/sql/models/`, run in
filename order.

## Key design decisions

### DuckDB as the warehouse

The workload is analytical: scan every message, bucket by time, aggregate by
person. DuckDB is built for that, stays a single local file, and can read
SQLite, JSON and Parquet directly, which keeps loaders short. SQLite would
also work at this size; DuckDB was chosen for analytics ergonomics and room to
grow into larger sources (location history, photos metadata, health exports).
The canonical tables can be exported to SQLite or Parquet at any time.

### Handles, people, conversations

- A **handle** is one way to reach someone: an E.164 phone number, a
  lowercased email, a short code. `normalize.py` is the single place that
  decides, so `(202) 555-0143` on one phone and `+12025550143` on another are
  the same handle.
- A **person** is a set of handles. Contact cards that share any handle are
  merged (union-find). Cards are never merged on name alone. A phone number
  and an iMessage email become one person as soon as any contact card on any
  device lists both.
- A **conversation** is identified by its set of participants (excluding me),
  not by a per-phone thread id. The same people on a different phone or over a
  different service are the same conversation.
- **Me** is a set of handles too (`datafactory/me.py`): the numbers given for
  each phone, the rest of any contact card that holds one of them, and what the
  owner marks, minus what they mark as not theirs. A parser only knows its own
  phone's number, so `stg` keeps each phone's account of a thread as it is, and
  the resolution happens once, in `core`: `warehouse.build` writes the handles
  to `core.own_handle`, and the view `core.message_seen` takes them out of the
  participants (unless nobody else is left: a note to oneself) and turns what
  one of them sent into a message the owner sent. Everything downstream reads
  that view's keys, so a thread one phone saw as "them and my other number"
  and the other phone saw as "them" is one conversation, and the same message
  seen from both sides deduplicates. With no own handles known the view is
  `stg.message_obs` unchanged.

### Cross-device dedup

History that migrated from an old phone to a new one shows up in both
exports. Two observations are the same message when conversation, direction,
second-of-send and body all match; an occurrence counter keeps genuine repeats
apart. Each message records `seen_on` (which devices) and `n_observations`.

Known limit: the same message captured by two different *apps* with different
timestamps (for example sent time vs delivery time) would not collapse. That
has not come up in the supported sources; the audit counts would reveal it.

### Snapshots, not sync

Each ingest is a full export. Re-exporting a phone next month and ingesting
the new file is the incremental update: overlap deduplicates away. This is
simpler and more robust than tracking per-device high-water marks.

## What the phones will and will not give up

Checked in November 2026; items marked *unverified* still need a real device
test.

**iPhone.** A local (USB) backup contains `sms.db`, which holds iMessage, SMS
and RCS together, plus the address book. This is the richest and most
complete source. Encrypted backups include more (call history, for one).
Recent iOS stores message text in a binary `attributedBody` column; the parser
decodes it. *Unverified:* whether the Ubuntu-packaged `libimobiledevice` can
back up a current iOS release, and whether "Messages in iCloud" leaves the
full history in a local backup.

**Android.** An unrooted phone does not let `adb` read messages directly: the
shell lacks `READ_SMS`. Reading them requires an app that holds that
permission. Two workable options:

- *SMS Backup & Restore* (Play Store, closed source, widely used): exports
  SMS, MMS and call logs to XML. Supported today.
- *adbsms* (open source): a small relay app that lets `adb` query the message
  store. Better for automation, but a one-person project shipping debug-signed
  builds. A possible later source.

Both read the same system message store, so both share one blind spot:
**Google Messages keeps RCS chats in private storage.** The backup app's own
FAQ says sent RCS messages are missing from backups while received RCS, SMS
and MMS are present. For a work-history question that matters: it can make a
conversation look one-sided. The audit's "one-sided months" report exists to
catch exactly this. Samsung Messages is reportedly handled better.

If the audit shows real RCS gaps, the options to evaluate, in order:

1. Accept it: incoming messages plus timestamps usually still date a project.
2. Recover the other side from the iPhone if the same conversations exist there.
3. Pull history through the Messages-for-web pairing protocol (the approach
   the open-source `mautrix-gmessages` bridge uses). *Unverified.*
4. Root. Not recommended for a daily phone.

## Privacy boundary

Personal content never leaves this machine. In practice:

- Anyone helping with the code (a collaborator, a support request, a hosted
  tool) works from counts, schemas and masked shapes, never from rows.
- Reading is done by a model on this machine (`datafactory.localai`), reached
  only over the loopback interface.
- `factory ai probe` is the one sanctioned way for such a helper to learn
  something that requires looking at rows: the local model sees them, is told
  not to quote, and its reply is scrubbed of names, emails and numbers before
  it is printed.
- The dashboard binds to 127.0.0.1. The only outside requests are the public
  map layers (imagery, terrain, night lights), which can be switched off.

## Cases

`datafactory.cases` sits on top of the marts and never writes to the
warehouse: its output lives in `$FACTORY_HOME/analysis/cases/<id>/` so that a
`factory rebuild` cannot throw away hours of model time. Each stage (day
findings, grouping, review, matching to remembered jobs) is cached by a hash of
exactly what the model was shown, so a rerun costs nothing where nothing
changed.

Two rules shape it. First, the model only ever proposes: every statement must
cite numbered evidence lines, citations are checked in code, and the confidence
shown to the owner comes from a fixed rubric over hard facts (review verdicts,
kinds of record that agree, whether location history shows a trip). Second,
likelihood and strength of evidence are reported separately, following ICD
203, and a missing record is reported as a gap rather than scored as doubt.

A storyline is read through a lens. `work` and `life` use every stage. `tone`
(the Moments kind) reads for how a conversation felt and uses only the first:
each finding is its own event, nothing is grouped, and no review follows. Its
confidence comes from a rubric of its own (`cases.grade_moment`): how plainly
the reader said the words state the feeling, and how many lines, from one side
or both, carry it. Because every day is whole in itself, a Moments reading that
is stopped writes the story so far (`"partial": true`). A storyline's scope is
its people, or, for Moments, `"everyone": true`: every thread the owner has
written in, excluding notes to themself. Such storylines keep their own
measured pace in `analysis/rates.json` under `by`.

The dashboard reads these files through `/api/cases` and `/api/case`. The day
replay reads `/api/day/track`, an engine-neutral "day document" (timed track
points, stops, moves, contact events) that a 3D renderer can consume later;
see `docs/gods-eye-view.md`.

## Roadmap

1. **Real data in.** Run the three phones through `docs/extraction.md`, ingest,
   and fix whatever the real exports reveal. Read the audit.
2. **iPhone acquisition.** `factory pull ios`: drive the backup, decrypt, and
   lift `sms.db`, the address book and call history straight into the vault.
3. **Work-history mart.** Done as cases (above): dated episodes with
   supporting evidence and a stated confidence.
4. **More sources.** Call logs, attachments, then anything else worth having
   (photos metadata, calendar, location, email).
5. **A browsing UI** if the CLI and SQL stop being enough.

## Sources consulted

- SMS Backup & Restore FAQ: https://www.synctech.com.au/sms-backup-restore/sms-faqs/
- adbsms: https://github.com/gonodono/adbsms
- libimobiledevice backup walkthrough: https://mtask.github.io/2023/07/16/libimobiledevice.html
- iphone_backup_decrypt: https://github.com/jsharkey13/iphone_backup_decrypt
- iMessage database notes: https://jachimo.github.io/research/imessage-chatdb-reference
