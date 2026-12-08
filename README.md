# Atlas

**Your phones' history, layered onto an Earth you can spin, fly over and replay.**

Atlas takes the raw exports of your own phones (iPhone backups, Android SMS
and call-log backups, contacts, Google Maps Timeline, photo folders) and turns
them into one deduplicated, queryable database. Then it shows that database
back to you as a place: a night-side globe lit by everywhere you have been,
trips you can replay in 3D along the route you actually took, the people you
talk to, and storylines read from your records by a language model running on
your own machine. Nothing personal ever leaves it.

Under the hood it is the *Personal Data Factory*: a vault of untouched
exports, a DuckDB warehouse derived from it, and the `factory` command line.

## Why I built this

I started this to back up the past work I have done, **with evidence**. Years
of jobs for clients lived only in text threads, call logs and the GPS in my
photos, and I wanted to be able to say: this is what I did, for whom, on which
days, and here are the messages, calls and trips that show it.

The direct inspiration was an episode of *Talk Python to Me*,
[#299, "Personal search engine with Datasette and Dogsheep"](https://talkpython.fm/episodes/show/299/personal-search-engine-with-datasette-and-dogsheep),
where Simon Willison describes building a personal data warehouse by pulling
in his own accounts (social media, GitHub, photos, location check-ins and
more) with his [Dogsheep](https://dogsheep.github.io/) tools. That episode is
where it clicked for me that the data on a phone is mostly just SQLite
databases: back up an iPhone to a computer and your messages, contacts, call
history and photo library are sitting there as ordinary database files you
can open and query.

The other half of the inspiration was
[God's Eye View](https://github.com/bilawalsidhu/gods-eye-view), Bilawal
Sidhu's browser globe that fuses live public data onto a photorealistic
Earth. It started me on a train of thought: what would it be like to take my
own paths, moments and years of communication, and lay them onto an
interactive Earth you can move around, so that a life becomes something
tangible you can actually look at? That idea was profound to me, and so was
the result. The first time the app worked, I was instantly mesmerized.

## What it has handled so far

Atlas has been built and tested against my own data from **three Android
phones and an iPhone**:

- **Texts**: SMS, MMS and RCS from Android (SMS Backup & Restore exports),
  iMessage and SMS from the iPhone backup, merged so a conversation seen on
  two phones is stored once
- **Call history** from every phone
- **GPS**: Google Maps Timeline exports, the location inside photos, and
  iPhone workout routes
- **Photos** with their capture times and places
- **Contacts**, used to work out who is who across numbers and emails
- **Recordings**, in a limited way: voicemails (Android Visual Voicemail
  and the iPhone's) and any folder of audio files

None of that data is in this repository. It never leaves the machine it was
ingested on.

## Try it: build the demo database

You do not need a phone to try Atlas. The repo can build a complete,
**entirely fictional** life and open the app on it.

You need Python 3.11 or newer and a browser. `ffmpeg` is optional: with it the
app plays voicemail audio, and the demo's videos are real short clips instead
of placeholders.

```bash
git clone https://github.com/BigMoonTech/atlas.git
cd atlas
scripts/demo.sh
```

The first run creates a virtual environment in `.venv`, builds the demo
database (about ten seconds) in `~/.local/share/atlas-demo`, and opens Atlas
at <http://127.0.0.1:8799>. Later runs reuse the database and start straight
away.

```bash
scripts/demo.sh --rebuild   # throw the demo away and build it again
scripts/demo.sh --build     # build only, do not open the app
ATLAS_DEMO_HOME=/somewhere/else ATLAS_PORT=9000 scripts/demo.sh
```

Or do the same steps by hand:

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dashboard]'
.venv/bin/python scripts/demo_world.py ~/atlas-demo     # any folder outside the repo
.venv/bin/factory --home ~/atlas-demo dashboard --open --port 8799
```

The build refuses to write inside a git repository (so real data can never
end up next to the code by accident); point it at a folder outside your
checkout.

**What is in it.** Meet **Morgan Avery**, an IT contractor in the fictional
town of Exampleville, Colorado: eighteen months across two phones, about
20,000 messages, 1,300 calls, 90 voicemails, 1,300 photos, 60,000 location
points, thirty-odd people, seven clients and twelve trips. Every record is
written in the format a real export uses (SMS Backup & Restore XML, an iPhone
backup folder, vCards, Google Timeline JSON, photos with GPS in their EXIF)
and goes through the same parsers your own data would. Phone numbers are all
555-01xx, emails are example.com, and the people, businesses and towns are
invented. How it is generated is described in [The demo world](#the-demo-world).

## How it works

```
 iPhone backup ─┐                ┌────────┐   ┌────────┐   ┌────────┐
 Android #1 ────┤                │  stg   │ ► │  core  │ ► │  mart  │ ► Atlas,
 Android #2 ────┼─► VAULT ─────► │ as-is  │   │ deduped│   │ views  │   CLI, SQL
 Android #3 ────┤  (immutable    └────────┘   └────────┘   └────────┘
 Timeline, .vcf ┘   raw copies)  └──────── warehouse.duckdb ────────┘
```

- **Vault**: every export is copied in untouched, checksummed and never edited.
- **Warehouse**: a single DuckDB file, entirely derived. Delete it and
  `factory rebuild` recreates it from the vault.
- **Code here, data elsewhere**: this repo holds no personal data. Everything
  lives in `$FACTORY_HOME` (default `~/.local/share/personal-data-factory`),
  and `factory init` refuses to use a directory inside a git repo.

Design and reasoning: [docs/architecture.md](docs/architecture.md).
Getting data off each phone: [docs/extraction.md](docs/extraction.md).

## Still being built

Atlas works today, but it is not finished. I am still adding routes, scripts
and dashboard features to bring in more data sources (notes, calendar, Health
and other app databases are already vaulted from the iPhone backup but not yet
parsed).

The big one on the list is **sync**: plug your phone in, grant access once,
and Atlas pulls everything new on its own, with no exports to make and no
files to copy by hand.

## Setup with your own data

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev,dashboard]'
.venv/bin/factory init
```

## Use

```bash
# 1. Tell it about each phone (its own number keeps "me" out of group chats)
factory device add iphone --platform ios     --number +1XXXXXXXXXX --number me@example.com
factory device add pixel  --platform android --number +1XXXXXXXXXX

# 2. Ingest exports (copied into the vault, then loaded)
factory ingest ios-backup          /path/to/iphone-backup   --device iphone   # whole backup folder
factory ingest android-smsbr-xml   /path/to/sms-2026.xml    --device pixel
factory ingest android-smsbr-calls /path/to/calls-2026.xml  --device pixel
factory ingest android-visualvoicemail /path/to/VisualVoiceMail --device pixel
factory ingest folder              /path/to/Recordings      --device pixel    # any folder of files
factory ingest vcard               /path/to/contacts.vcf    --device pixel

# 3. Check coverage before trusting anything
factory audit

# 4. Ask questions
factory timeline --who dana --since 2026-01-01 --grain week
factory search "server" --who kai
factory sql "SELECT person, day, received, sent FROM mart.person_day ORDER BY day DESC LIMIT 20"
```

Ingesting is idempotent: the same file twice is a no-op, and the same message
seen on two phones (migrated history) is stored once, with `seen_on` listing
both.

## Dashboard and local AI

```bash
factory dashboard --open          # local web app on http://127.0.0.1:8765
scripts/install-launcher.sh       # adds a "Personal Data Factory" icon to the app menu
factory ai status                 # which local model is in use
factory ai exam --report exam.md  # test the model on invented days with known answers
factory ai exam --base-url http://127.0.0.1:8002/v1    # ...or another model server on this machine
factory ai compare STORY --base-url http://127.0.0.1:8002/v1   # two models on your own days; counts only
factory ai ask "When did I replace the office printer?" --who dana
```

The dashboard and the AI commands talk only to this machine. The model is an
OpenAI-compatible server on 127.0.0.1 (set `local_ai.base_url` / `local_ai.model`
in `$FACTORY_HOME/config.json` to change it); any non-local address is refused.
The dashboard loads no fonts, scripts, map tiles or anything else from the network.

## Where you were

Locations come from four places and land in one table (`mart.location`):

- **Google Maps Timeline.** Export it on each phone (Android: Settings >
  Location > Location services > Timeline > Export Timeline data), copy the
  file over and run `factory ingest google-timeline Timeline.json --device <id>`.
- **GPS inside Android photos**, read when a folder such as `DCIM` is ingested.
- **The iPhone photo library's GPS.**
- **iPhone workout routes** (Health), from an encrypted backup.

`mart.day_place` answers "where was I on this day"; the dashboard's day view
and the Ask box both use it. To turn coordinates into a town and state, load
the public GeoNames list once:

```bash
factory places install
```

That downloads two reference files (about 10 MB) into your data folder. The
lookup then runs on this machine; no coordinate is ever sent anywhere.

## Telling it what the records cannot show

Some facts are not in any export: that two numbers are the same person, or that
a number is a business line that forwards somewhere else. Say so once and the
local model gets it with every question:

```bash
factory note add "The number ending 0190 is the Example Supply Co front desk, not a person."
factory note list
factory note remove 1
```

Notes live in `config.json` in your data folder, never in this repo.

## Which contacts are you

Each phone leaves its own number out of its export, but it does not know your
other numbers. On one phone, a thread with a friend and your second phone looks
like a group of two, and what you sent from the second phone looks like someone
else's words. Your own contact card shows up among the people like anybody's.

The factory therefore keeps one answer to "which numbers and addresses are
mine": the numbers given with `factory device add --number`, every other number
and address on a contact card that holds one of them (your own card), and
anything you mark yourself. With that:

- a thread seen as "them and my other number" is the thread with them, and what
  your other number sent, you sent;
- a note to yourself stays a thread with yourself;
- your own card is shown as **You** in People and in the story builder, and
  cannot be picked as a person a story is about: you are in every story already.

```bash
factory me                      # counts only: how many numbers and addresses are you
factory me --show               # the list itself (prints names and numbers: for you)
factory me add old@example.com  # a number, an email, or part of one contact's name
factory me remove 0111          # "this is not me", even if it sits on my card
```

`add` and `remove` rebuild the warehouse so threads regroup at once. In the app,
a person's page has **This is me** / **This is not me**. The app shows the
change immediately, but it may not write the warehouse, so threads regroup the
next time you run `factory build`. What you mark is kept in
`settings/me.json` in your data folder.

## The app: Atlas

`factory dashboard` (or the Docker container) opens **Atlas**, a view of a life
rather than of a database:

- **Home**: the night side of the Earth with every place on record as a light,
  what this calendar day held in other years, and recent journeys.
- **Journeys**: every trip and outing, found from Timeline history, workout
  routes and the GPS in photos, with no model involved. Open one and it is
  replayed in 3D: the camera follows the route over satellite terrain, stops
  are named, photos stand where they were taken, and each message and call
  surfaces at the moment it happened. A single day replays the same way.
- **Memories**: every located photo on the globe. Fly in and they rise.
- **Storylines**: events read from the records by the local model, with dates
  and stated confidence (below). Each storyline can also be travelled through:
  its events hang on one filament of light you can take hold of and pull,
  cards unfold as they arrive and fold away as they leave, photos taken on an
  event's dates sit on its card, and the scenery moves from open space to the
  Earth, to a tree in moonlight, to the lattice beyond. A People view shows
  the same events as small picture tiles on one thread per person.
  **Start a new story** on that page asks a few questions and begins the
  reading (below).

The planet is public data, fetched by the browser from Esri (imagery, labels),
NASA (night lights) and a public terrain archive. Those hosts learn which area
is on screen and nothing else; everything of yours is served from this machine
only, and the page's content-security policy allows no other destination.
The **Settings** page turns the online layers off again (journeys then replay
on a flat map drawn locally and no outside host is contacted), and saves an
optional Mapbox public token for sharper imagery. Nothing needs a file edited:
choices are stored in `settings/app.json` in your data folder.

Storylines and Ask need a language model on this machine: any
OpenAI-compatible server on `127.0.0.1` (vLLM, llama.cpp, Ollama). Everything
else in Atlas works without one. `LOCAL_AI_MODEL=/path/to/weights
scripts/local-ai.sh up` starts vLLM in Docker on `127.0.0.1:8000`; `down` frees
the GPU memory.

## Storylines: what happened with them, and when

A storyline (`factory story`, also reachable as `factory case`) answers a question like "which jobs did I do for this client, on which
dates, and how sure are the records?" You name the people and, if you like, the
jobs you remember. The model on this machine then reads every day you were in
contact with them, next to where your phone was that day.

```bash
factory story add office-it --lens work --title "IT work for the Example office" --who dana --who kai \
    --since 2026-01-01 --about "Dana runs the office. I do their IT as a contractor."
factory story remember office-it "Set up a new office computer on site."
factory story run office-it          # safe to interrupt; a rerun only redoes what changed
factory story show office-it         # dates, categories and grades only; add --show for the stories
factory story confirm office-it 1 yes "That was the Monday."   # or press the buttons on the event in the app
factory story estimate office-it --since 2026-01-01   # how many days that is and how long reading will take
factory story regrade office-it      # apply the likelihood rules again; no model is asked, no story is rewritten
factory story export office-it ~/jobs.csv
```

A storyline is read through a lens. The default, `--lens life`, records anything
that happened with these people: get-togethers, trips, help given and received,
plans, money, celebrations, hard conversations. `--lens work` is narrower: jobs
done for a client, for when the question is what to bill.

### Starting one in the app

**Start a new story** on the Storylines page asks one question at a time:

1. **What kind of story?** Work, Life, Travel, Relationships, Health,
   Exploration or Moments.
2. **Who is in it?** Pick people from your records. Travel and Exploration
   also take **Just me**: nobody is named and the story is read from where you
   went. Moments also takes **Everyone**: every thread you have written in.
   Your own card is marked **You** and is not picked: you are in every story
   already (see "Which contacts are you").
3. **One question that depends on the kind.** What counts as a trip, what to
   look for in a relationship, whose health, which jobs you remember, which
   moments.
4. **How far back?** Each period shows how many days it holds and how long
   reading them will take, worked out from a count of your records and the
   pace of earlier readings on this machine. A read of twenty minutes or more
   is called long, two hours or more very long. There is no upper limit: each
   day is read in its own request, so a longer period takes longer but is
   never too much for the model at once.
5. **A name**, then **Begin reading**.

Which question comes next is decided by a fixed script
(`src/datafactory/storybuilder.py`), never by a model. A kind is not a new
engine: it picks the lens, adds one sentence telling the model what counts as
an event (the storyline's focus), and, for Travel and Exploration, lets every
day spent away from home count on its own. In those two kinds a trip on record
is the event itself, so a trip nobody wrote about is not held down for being
unspoken; who came along stays an open question on the card.

While a story is read the page shows a thread with one point per day; a point
lights when its day has been read, brighter when something was found. The
reading can be stopped at any moment and carried on later: nothing already
read is read twice. One storyline is read at a time. Only counts and dates
reach that page.

Storylines made in the app are saved in `settings/storylines/` in your data
folder (the app may not write `config.json`); the terminal sees them like any
other. `factory story add` takes the same kinds: `--kind travel`, and `--solo`
for a story about you alone.

### Moments: every positive conversation

A **Moments** story is picked by how conversations felt, not by what was done.
"Which moments?" offers good news, warmth, laughter and the hard ones
(arguments, worry, bad news, apologies); the first three are the default, which
is the story "Every positive conversation". With **Everyone** it reads every
thread you have written in. Threads you never answered (codes, receipts,
advertisements) and notes to yourself are left out.

It is read differently from the other kinds, and says so on every card:

- **Once a day, nothing after.** Each day is one request to the model. Every
  moment it finds is its own event; nothing is grouped and no second request
  reviews it. A year of everybody's conversations is about as many requests as
  it has days.
- **At most eight moments a day**, the ones that stand out most. Routine
  politeness and automated messages are not moments, whatever their wording.
- **A rubric of its own.** Likelihood starts from how plainly the reader found
  the feeling in the words (stated, the natural reading, or a guess) and moves
  with how much of the conversation carries it. A moment read once never ranks
  Almost certain: only your own yes does that. The evidence grade counts
  lines: A is four or more with both of you speaking, B at least two, C one.
- **Stopping keeps the story so far.** Stop a long reading and the days read
  are already a story you can open; carrying on reads only the rest.

From a terminal: `factory story add bright --kind moments --everyone`.

How it works, and why it can be trusted about as far as it says:

1. **One evidence bundle per day.** Movements from the location history,
   messages, calls, voicemails and photo times, each line numbered.
2. **Findings.** The model lists the work each day shows and must cite line
   numbers. A citation to a line that does not exist is dropped and counted
   against it.
3. **Episodes.** Findings are grouped into jobs that can span days (asked on
   Sunday, done on Monday, invoiced on Thursday).
4. **Review.** A second pass tries to knock each job down using only its cited
   lines, and writes the account with a citation after every sentence. Add
   other local models under `local_ai.reviewers` in `config.json` for an
   independent second opinion; any disagreement lowers the grade.
5. **Grade.** A fixed rubric, not the model's opinion of itself, makes two
   separate statements: how **likely** it is that the work happened (in the
   estimative words of ICD 203, from "almost certain" to "almost no chance"),
   and how strong the **evidence base** is (A: three or more kinds of record
   agree; B: two; C: one). Location history that shows a trip on the work date
   raises an on-site job; location history that shows you at home lowers it; no
   location history is reported as a gap, not held against it.
   Location history only ever backs up what was said or written: a trip with
   no message or call about it is rated very unlikely, a call with nothing
   written about it stays unlikely, and a reviewer's doubt is a ceiling that
   nothing else lifts.
6. **Your word.** The buttons on each event in the app, or `factory story
   confirm`, record whether it really happened. Your verdict outranks
   everything above, survives reruns, and is kept with your settings
   (`settings/verdicts/`), apart from anything a run writes.

7. **Reshuffle.** When events are grouped wrongly, say so in the notes on your
   verdicts ("this call was part of event 12", "this was the second visit,
   for the other computer"). **Suggest a reshuffle** on the storyline's page
   (or `factory story reshuffle ID`) has the local model read every event with
   your verdicts and notes and propose merges, splits, moves and renames. You
   see each change before anything happens and tick the ones you want. Only
   the events a change touches are written again, with your notes as evidence
   lines marked as your own word; a Yes follows its event; every other event
   is left exactly as it was. The last reshuffle can always be undone, and a
   later `story run` keeps your arrangement (`settings/arrangements/`).

Nothing a run writes is thrown away: before `episodes.json` is replaced, the
one being replaced goes into the storyline's `history/` folder.

The score behind the likelihood word is a rubric, not a measured probability.
It can become one once enough jobs carry your verdict.

Everything a case produces is stored under `analysis/cases/` in your data
folder. The **Storylines** page in the app is where it is read.

## The demo world

`scripts/demo.sh` is a wrapper around `python scripts/demo_world.py <folder>`,
which builds the demo factory in about ten seconds, deterministically, from
files in this repo:

- `scripts/demoworld/plan.py` lays out the calendar: where Morgan is each
  hour, which client jobs happen when, trips, birthdays, the move-in, the
  new iPhone that joins the Android in January 2026. It is frozen in
  `scripts/demoworld/corpus/plan.json`, which doubles as the **answer key**:
  `factory ai exam` asks a model questions about these days and checks the
  answers against it.
- `scripts/demoworld/corpus/` holds the message threads, voicemail
  transcripts and photo captions, written scene by scene from that plan. None
  of it comes from real records.
- `scripts/demoworld/exports.py` writes all of it out as real export formats
  (SMS Backup & Restore XML, an iPhone backup folder with `sms.db`, vCards,
  Google Timeline JSON, photos with EXIF GPS), then ingests them with the
  normal `factory` commands.

For a small, quick sketch (one month, a handful of people) there is also
`python scripts/demo_home.py <folder>`, which the tests use.

Both refuse to build inside a git repository, like `factory init`: point
them at a folder outside the checkout.

## Encrypted iPhone backups

Call history and Health data only exist in an encrypted backup.
Ingest one the same way; you are asked for the backup password at your own
keyboard, and it is never stored:

```bash
factory ingest ios-backup ~/path/to/encrypted-backup --device iphone
```

Needs `pip install -e '.[ios-encrypted]'`. The keychain is never decrypted, and
the photo library is skipped unless you pass `--include-photos`.

## What is deliberately left out

From any iPhone backup, encrypted or not, these never enter the vault:

- saved passwords (the keychain)
- browser data: Safari and Chrome history, open tabs, cookies, website data and settings
- Wi-Fi data: known networks and Wi-Fi settings

Safari bookmarks are the one browser file that is kept. The rule lives in
`excluded()` in `src/datafactory/sources/ios_backup.py`.

## Status

| Piece | State |
|---|---|
| Vault, warehouse, dedup, people resolution, CLI | Working |
| iPhone: whole local backup (messages, contacts, voicemail, files) | Working on a real iOS 27 backup |
| iPhone: photo library with capture dates and GPS | Working on real data |
| iPhone: encrypted backups and call history | Working on a real encrypted iOS 27 backup |
| Android: SMS / MMS / RCS (SMS Backup & Restore XML) | Working on a real 24 GB export |
| Android: embedded attachments unpacked and linked to messages | Working on real data |
| Android: call log, Visual Voicemail folder, plain folders | Working on real data |
| Contacts (vCard) | Working |
| Locations: Google Timeline, photo GPS, workout routes, place names | Working on real data (Android Timeline export; the iPhone layout is tested on synthetic files only) |
| Local AI: ask, and a scrubbed probe for people who may not see the data | Working against a local vLLM server |
| Dashboard | See `src/datafactory/dashboard` |
| Notes, calendar, Health, Safari bookmarks and other app databases | Vaulted and catalogued, not parsed |
| Cases: dated, graded episodes of work for a set of people | Working; run on real data with the local model |
| Journey and day replay in 3D, with an offline flat-map fallback | Working |

Folder sources are hard-linked into the vault, so vaulting a 240 GB backup
uses no extra disk and leaves the original where it is. Attachments unpacked
from inside an export live in `$FACTORY_HOME/extracted` and can be regenerated.

## Tests

```bash
.venv/bin/pytest
```

Tests use fictional data only: 555-01xx numbers and example.com addresses.

## License

[MIT](LICENSE)
