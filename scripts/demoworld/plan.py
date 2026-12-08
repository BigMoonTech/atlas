"""The invented life behind the big demo factory: who, where and when.

`make(seed)` returns the whole plan as plain data: people, places, where the
owner was every hour of eighteen months, the IT jobs, the calls, the photos,
and a list of *scenes*, each one a short exchange of messages that still has
to be written. The plan holds no message text. The words live in
scripts/demoworld/corpus, written scene by scene from `briefs(plan)`.

Everything is fictional: 555-01xx numbers, example.com addresses, made-up
people and businesses, made-up town names (the coordinates are real, so the
map has roads under the dots).
"""

from __future__ import annotations

import math
import random
from datetime import date, datetime, time, timedelta

TZ = "America/Denver"
START, END = date(2025, 5, 1), date(2026, 10, 31)
SWITCH = date(2026, 1, 18)    # the iPhone arrives: personal threads move to it, the Android stays as the work line
MOVE_IN = date(2026, 3, 14)   # Jules moves in
ME, ME_WORK = "+12025550100", "+12025550111"   # iPhone (personal), Android (work, and everything before the switch)
OWNER = "Morgan Avery"

TOWNS = [  # id, made-up name, region, country, latitude, longitude
    ("exampleville", "Exampleville", "CO", "US", 39.7392, -104.9903),
    ("samplebrook", "Samplebrook", "CO", "US", 40.0150, -105.2705),
    ("millrace", "Millrace", "CO", "US", 39.7555, -105.2211),
    ("larkspur", "Larkspur Flats", "CO", "US", 39.7294, -104.8319),
    ("cedarhollow", "Cedar Hollow", "CO", "US", 39.6133, -105.0166),
    ("northgate", "Northgate", "CO", "US", 39.8367, -105.0372),
    ("fortpennant", "Fort Pennant", "CO", "US", 40.5853, -105.0844),
    ("wheatland", "Wheatland", "CO", "US", 40.4233, -104.7091),
    ("springvale", "Springvale", "CO", "US", 38.8339, -104.8214),
    ("powdergap", "Powder Gap", "CO", "US", 39.4817, -106.0384),
    ("aspenlake", "Aspen Lake", "CO", "US", 39.0822, -106.3817),
    ("graniteford", "Granite Ford", "CO", "US", 38.8422, -106.1311),
    ("saltgrass", "Saltgrass", "CO", "US", 38.5458, -106.9253),
    ("elkcrossing", "Elk Crossing", "CO", "US", 39.5505, -107.3248),
    ("junctionmesa", "Junction Mesa", "CO", "US", 39.0639, -108.5506),
    ("pinonridge", "Pinon Ridge", "CO", "US", 38.2544, -104.6091),
    ("twoforks", "Two Forks", "CO", "US", 37.2695, -107.0098),
    ("farhaven", "Farhaven", "CO", "US", 37.2753, -107.8801),
    ("highpass", "Highpass", "CO", "US", 37.8136, -107.6645),
    ("redrockbend", "Redrock Bend", "UT", "US", 38.5733, -109.5498),
    ("ratongap", "Raton Gap", "NM", "US", 36.9034, -104.4391),
    ("mesavista", "Mesa Vista", "NM", "US", 35.6870, -105.9378),
    ("lakeshore", "Lakeshore City", "IL", "US", 41.8781, -87.6298),
    ("harbourview", "Harbourview", "02", "CA", 49.2827, -123.1207),
]
REGIONS = {"US.CO": "Colorado", "US.UT": "Utah", "US.NM": "New Mexico", "US.IL": "Illinois", "CA.02": "British Columbia"}

PLACES = {  # id: (name, town, latitude, longitude)
    "home": ("home", "exampleville", 39.7312, -104.9641),
    "jules_place": ("Jules's apartment", "exampleville", 39.7620, -105.0110),
    "sam_place": ("Sam and Marisol's house", "exampleville", 39.7105, -104.9788),
    "theo_place": ("Theo's place", "exampleville", 39.7802, -104.9655),
    "gym": ("Crux Climbing gym", "exampleville", 39.7700, -104.9730),
    "brewery": ("The Gilded Pint", "exampleville", 39.7533, -104.9870),
    "cafe": ("Second Draft Coffee", "exampleville", 39.7550, -105.0000),
    "grocery": ("Fresh Basket", "exampleville", 39.7250, -104.9590),
    "partsstore": ("Circuit Barn", "exampleville", 39.7080, -104.9400),
    "dogpark": ("Sunflower dog park", "exampleville", 39.7362, -104.9523),
    "luna": ("Luna Verde", "exampleville", 39.7480, -104.9960),
    "noodle": ("Noodle Lantern", "exampleville", 39.7400, -104.9750),
    "copperhen": ("The Copper Hen", "exampleville", 39.7630, -104.9800),
    "cinema": ("Bluebird Cinema", "exampleville", 39.7400, -104.9480),
    "foundry": ("The Foundry (music venue)", "exampleville", 39.7590, -104.9840),
    "trail_beartooth": ("Bear Tooth trailhead", "millrace", 39.6650, -105.2050),
    "trail_mirror": ("Mirror Gulch trailhead", "samplebrook", 39.9300, -105.2900),
    "trail_saddle": ("Saddle Rock trailhead", "millrace", 39.7450, -105.2400),
    "parents": ("Mom and Dad's house", "wheatland", 40.4190, -104.7300),
    "hospital": ("Wheatland General Hospital", "wheatland", 40.4150, -104.7000),
    "tess_place": ("Tess's apartment", "springvale", 38.8600, -104.7900),
    "mechanic": ("Tread & Torque", "exampleville", 39.7000, -104.9870),
    "dentist": ("Parkside Dental", "exampleville", 39.7180, -104.9300),
    "vet": ("Paws & Claws Vet", "exampleville", 39.7420, -104.9300),
    "barber": ("Fade Factory", "exampleville", 39.7440, -104.9790),
    "airport": ("Exampleville International Airport", "larkspur", 39.8561, -104.6737),
    "c_whitlock": ("Whitlock Accounting", "samplebrook", 40.0150, -105.2705),
    "c_summit": ("Summit Smiles Dental", "larkspur", 39.7294, -104.8319),
    "c_juniper": ("Juniper & Rye Bakery", "millrace", 39.7555, -105.2211),
    "c_lindqvist": ("Lindqvist Law", "exampleville", 39.7475, -104.9990),
    "c_cedar": ("Cedar Hollow Property Management", "cedarhollow", 39.6133, -105.0166),
    "c_opendoor": ("Open Door Community Center", "northgate", 39.8367, -105.0372),
    "c_pennant": ("Pennant Print Shop", "fortpennant", 40.5853, -105.0844),
    "stop_graniteford": ("a diner in Granite Ford", "graniteford", 38.8422, -106.1311),
    "stop_elkcrossing": ("a gas station in Elk Crossing", "elkcrossing", 39.5505, -107.3248),
    "stop_pinonridge": ("a taco place in Pinon Ridge", "pinonridge", 38.2544, -104.6091),
}


def who(id, name, number, group, phone, persona, style, *, line="personal", android=True, ios=True, email=None,
        rcs=False, rate=0.0, texts=True, mix=None, saved_from=None):
    """One person. `android` / `ios` say how each phone's contact list names them (True = `name`, None = not saved)."""
    return {"id": id, "name": name, "number": number, "group": group, "phone": phone, "line": line,
            "android": name if android is True else android, "ios": name if ios is True else ios,
            "email": email, "rcs": rcs, "rate": rate, "texts": texts, "mix": mix or {}, "saved_from": saved_from,
            "persona": persona, "style": style}


CAST = [
    who("jules", "Jules Okafor", "+17205550114", "partner", "iphone", rate=7.0, email="jules.okafor@example.com",
        android="Jules ❤️", ios="Jules Okafor",
        persona="Morgan's girlfriend of two years, a middle-school science teacher. Lives across town until she moves in "
                "with Morgan on 2026-03-14. Dry humour, loves the dog (Biscuit), hates being ignored when Morgan is heads-down on a job.",
        style="Fast, warm, lowercase, lots of short bursts. Sends photos. Says 'babe' sometimes, never 'honey'."),
    who("sam", "Sam Castellanos", "+12025550166", "friend", "android", rcs=True, rate=2.7,
        persona="Best friend since college, a line cook turned sous chef. Lives with Marisol. Always proposing plans, half of them fall through.",
        style="Chaotic: all lowercase, no punctuation, 'bro', voice-to-text mistakes, sends three texts where one would do."),
    who("devon", "Devon Achterberg", "+13035550129", "friend", "iphone", rate=0.3,
        persona="Climbing partner. Engineer. Texts are almost only about when and where to climb or run.",
        style="Terse logistics: 'gym 6?', 'k', 'running 10 late'. Rarely more than six words."),
    who("imani", "Imani Brooks", "+13125550151", "friend", "iphone", rate=0.35, email="imani.b@example.com",
        mix={"long": 55, "clear": 30, "no-reply": 15},
        persona="Old college friend who moved to Lakeshore City. Getting married there on 2026-05-09; Morgan flies out for it.",
        style="Long thoughtful catch-up messages with paragraphs, then silence for weeks. Proper punctuation."),
    who("theo", "Theo Park", "+17205550137", "friend", "android", rcs=True, rate=0.4,
        persona="Runs the Tuesday trivia team ('Trivia Goblins') at The Gilded Pint. Organiser energy.",
        style="Shorthand and abbreviations: 'u in tmrw?', 'lmk', 'ngl', 'tbh'. Polls people constantly."),
    who("marisol", "Marisol Vega", "+13035550172", "friend", "iphone", rate=0.4,
        persona="Sam's partner (they get engaged on 2026-08-02). Nurse on rotating shifts, so replies at odd hours.",
        style="Friendly, complete sentences, a few emoji, replies hours late and apologises for it."),
    who("hank", "Hank Dobrowski", "+13035550108", "neighbor", "android", rate=0.3,
        mix={"clear": 40, "one-liner": 25, "garbled": 20, "no-reply": 15},
        persona="Next-door neighbour in his seventies. Packages, the dog, snow, a tool to borrow, his garage.",
        style="Types like a letter: 'Morgan, this is Hank.' Signs off '- Hank'. Occasional stray capital letters and double spaces."),
    who("lena", "Lena Fischer", "+17205550195", "friend", "iphone", rate=0.25,
        persona="Former coworker from Morgan's old help-desk job. Sends job leads, vents about her boss.",
        style="Sarcastic, clear, medium length. Uses '...' a lot."),
    who("mom", "Linda Avery", "+19705550121", "family", "iphone", rate=1.2, android="Mom", ios="Mom",
        mix={"clear": 40, "long": 15, "one-liner": 15, "emoji": 15, "garbled": 10, "no-reply": 5},
        persona="Morgan's mother in Wheatland, retired school secretary. Worries about driving in weather. Asks tech questions.",
        style="Full sentences, signs some texts 'Love, Mom', strings of emoji, sometimes sends a text meant for someone else."),
    who("dad", "Walt Avery", "+19705550122", "family", "android", rate=0.15, android="Dad", ios="Dad",
        mix={"one-liner": 60, "clear": 25, "no-reply": 15},
        persona="Morgan's father, retired electrician. Has minor surgery on 2026-08-22.",
        style="One or two words. 'Ok.' 'Call your mother.' Never uses emoji."),
    who("tess", "Tess Avery", "+17195550160", "family", "iphone", rate=1.1, email="tess.avery@example.com",
        persona="Morgan's younger sister in Springvale, graphic designer, lives with her boyfriend Jordan.",
        style="Lowercase, memes described in words, 'lmaooo', keysmashes, sends photos, changes subject mid-thread."),
    who("jordan", "Jordan Pike", "+17195550161", "family", "android", rate=0.05,
        persona="Tess's boyfriend. Texts Morgan rarely, usually about a surprise for Tess or a computer question.",
        style="Polite, a bit formal, clear."),
    who("nico", "Nico Avery", "+19705550148", "family", "android", rcs=True, rate=0.15,
        persona="Cousin, 19, at community college. Asks for free tech help and gaming PC advice.",
        style="Gen-Z shorthand: 'fr', 'no cap', 'bet', no capitals, questions without question marks."),
    who("nana", "June Avery", "+19705550103", "family", "landline", texts=False, android="Nana June", ios="Nana June",
        persona="Morgan's grandmother. Landline only: she calls and leaves long voicemails.", style=""),
    who("dana", "Dana Whitlock", "+12025550143", "client", "iphone", line="work", rate=0.25, ios=None,
        persona="Owner of Whitlock Accounting in Samplebrook (Morgan's biggest client). Organised, appreciative, busy in tax season.",
        style="Clear and businesslike, proper sentences, 'Thank you!'"),
    who("kai", "Kai Brandt", "+12025550177", "client", "android", line="work", rcs=True, rate=0.25, ios=None,
        persona="Front office at Whitlock Accounting. First to notice when something breaks; a little dramatic about it.",
        style="Casual, exclamation marks, 'omg', sends photos of error messages."),
    who("robin", "Robin Vasquez", "+12025550188", "client", "android", line="work", rate=0.05, ios=None,
        saved_from="2025-09-01",
        persona="Bookkeeper at Whitlock Accounting; handles invoices and payment.", style="Short, exact, numbers and dates."),
    who("priya", "Dr. Priya Nair", "+13035550140", "client", "iphone", line="work", rate=0.1, ios=None,
        mix={"one-liner": 45, "clear": 35, "no-reply": 20},
        persona="Dentist and owner of Summit Smiles Dental in Larkspur Flats. Texts late at night after patients.",
        style="Very terse, no greeting, often a single line sent at 10pm. Sometimes never answers the follow-up question."),
    who("tomas", "Tomás Ibarra", "+13035550141", "client", "android", line="work", rcs=True, rate=0.2, ios=None,
        persona="Front desk at Summit Smiles Dental. Friendly, talks about his kids' soccer.",
        style="Chatty, emoji, 'haha', long-ish friendly messages."),
    who("colette", "Colette Marsh", "+13035550116", "client", "android", line="work", rate=0.2, ios=None,
        mix={"garbled": 45, "fragment": 25, "clear": 15, "no-reply": 15},
        persona="Owner of Juniper & Rye Bakery in Millrace. Always mid-rush; the card reader, the wifi and the receipt printer are her enemies.",
        style="Voice-to-text while baking: wrong words, missing punctuation, corrections with an asterisk, ALL CAPS when the line is out the door."),
    who("anders", "Anders Lindqvist", "+17205550180", "client", "iphone", line="work", rate=0.08, ios=None,
        mix={"clear": 70, "long": 20, "no-reply": 10},
        persona="Attorney, Lindqvist Law in downtown Exampleville. Careful about confidentiality and backups.",
        style="Formal complete sentences, signs 'Anders' or '- AL'. Never an emoji."),
    who("bea", "Bea Okonkwo", "+17205550181", "client", "android", line="work", rcs=True, rate=0.15, ios=None,
        persona="Paralegal at Lindqvist Law. Actually runs the office.", style="Efficient shorthand: 'pls', 'thx', 'EOD', 'w/'."),
    who("marcus", "Marcus Dell", "+13035550157", "client", "android", line="work", rate=0.1, ios=None,
        mix={"one-liner": 55, "no-reply": 25, "clear": 20},
        persona="Property manager at Cedar Hollow Property Management. Prefers calling; texts only when he must.",
        style="Three words: 'Call me', 'Cameras down again', 'U coming today'."),
    who("wendy", "Wendy Tran", "+17205550126", "client", "iphone", line="work", rate=0.15, ios=None,
        mix={"long": 40, "clear": 45, "emoji": 15},
        persona="Director of the Open Door Community Center in Northgate, a non-profit with donated computers and no budget.",
        style="Warm, long, apologetic about money, many thanks and exclamation marks."),
    who("gus", "Gus Halloran", "+19705550190", "client", "android", line="work", rate=0.08, ios=None,
        mix={"garbled": 40, "one-liner": 30, "clear": 15, "no-reply": 15},
        persona="Owner of Pennant Print Shop in Fort Pennant, an hour north. In his sixties, old flip-phone habits.",
        style="ALL CAPS or no capitals at all, no punctuation, texts split mid-sentence, signs 'GUS'."),
    who("ravi", "Ravi Menon", "+17205550163", "client", "android", line="work", rcs=True, rate=0.12, ios=None,
        persona="Sales rep at the hardware distributor Morgan orders parts from. Not a client: quotes, stock, delivery dates.",
        style="Friendly sales shorthand, part numbers, prices, 'ETA Thurs'."),
    who("rita", "Rita Kowalczyk", "+13035550119", "service", "android", rate=0.08,
        persona="Morgan's landlord. Rent, repairs, the lease renewal, permission for Jules to move in.",
        style="Polite and brief, a little slow to reply."),
    who("bri", "Bri Sandoval", "+17205550152", "service", "iphone", rate=0.05,
        persona="Dog sitter who watches Biscuit when Morgan travels.", style="Upbeat, sends dog photos with captions, emoji."),
    who("al", "Al (Tread & Torque)", "+13035550170", "service", "android", rate=0.0,
        persona="Mechanic at Tread & Torque. Texts when the car is ready and what it cost.", style="Blunt, prices, no small talk."),
    who("vetoffice", "Paws & Claws Vet", "+13035550135", "service", "landline", texts=False, persona="", style=""),
    who("dentistoffice", "Parkside Dental", "+13035550136", "service", "landline", texts=False, persona="", style=""),
    who("buyer", "Chris (marketplace buyer)", "+17205550198", "unknown", "android", android=None, ios=None,
        persona="A stranger buying Morgan's old monitor from an online listing in September 2025.",
        style="Lowballs, 'is this still available', vague about timing."),
    who("wrong", "wrong number", "+19705550175", "unknown", "android", android=None, ios=None,
        persona="Someone who thinks this number belongs to 'Denise'. Keeps texting her.",
        style="Confident and confused. Never quite accepts it is the wrong number."),
    who("recruiter", "Paige (TalentBridge)", "+13125550109", "unknown", "iphone", android=None, ios=None,
        persona="A recruiter pitching a full-time help-desk job Morgan does not want.",
        style="Corporate cheerful, long first message, follow-ups that get shorter."),
]

GROUPS = [  # id, title, members, line, weekly chatter rate, what it is
    ("fam", "fam", ["mom", "dad", "tess"], "personal", 1.5, "Avery family group: Mom, Dad, Tess and Morgan."),
    ("goblins", "Trivia Goblins", ["sam", "theo", "marisol", "devon"], "personal", 1.6,
     "Friends' group chat, named after the Tuesday trivia team at The Gilded Pint."),
    ("office", "Whitlock office", ["dana", "kai"], "work", 0.3, "Dana and Kai at Whitlock Accounting, with Morgan as their IT person."),
    ("camping", "camping crew", ["jules", "sam", "marisol"], "personal", 0.0, "Planning thread for the Aspen Lake camping trips."),
]

CLIENTS = [  # id, business, site, main contact, other contacts, billing contact, jobs a month
    ("whitlock", "Whitlock Accounting", "c_whitlock", "dana", ["kai"], "robin", 2.0),
    ("summit", "Summit Smiles Dental", "c_summit", "tomas", ["priya"], "priya", 1.5),
    ("juniper", "Juniper & Rye Bakery", "c_juniper", "colette", [], "colette", 1.3),
    ("lindqvist", "Lindqvist Law", "c_lindqvist", "bea", ["anders"], "bea", 1.2),
    ("cedar", "Cedar Hollow Property Management", "c_cedar", "marcus", [], "marcus", 1.0),
    ("opendoor", "Open Door Community Center", "c_opendoor", "wendy", [], "wendy", 0.9),
    ("pennant", "Pennant Print Shop", "c_pennant", "gus", [], "gus", 0.6),
]

JOBS = [  # category (the app's own list), what is wrong, what fixed it, mode, hours low, hours high
    ("computer setup", "set up a new front-desk PC and move the old files over", "new PC on the network, files and printer moved", "onsite", 2.5, 4),
    ("computer setup", "set up two new laptops for new hires", "both laptops ready, accounts and email working", "onsite", 2, 3.5),
    ("computer setup", "install a new label printer", "label printer installed, test labels printed", "onsite", 1, 1.5),
    ("computer repair", "a laptop that will not turn on", "replaced the charging board", "dropoff", 1, 2),
    ("computer repair", "a PC that has become painfully slow", "swapped the hard drive for an SSD and cloned it", "dropoff", 1.5, 3),
    ("computer repair", "a cracked laptop screen", "replaced the screen", "dropoff", 1, 2),
    ("network or router", "wifi keeps dropping in the back rooms", "replaced the router and added an access point", "onsite", 1.5, 3),
    ("network or router", "internet is down for the whole place", "the modem had died; swapped it and reset the firewall", "onsite", 1, 2.5),
    ("network or router", "guest wifi needs a new password", "new guest network and a printed sign with the code", "remote", 0.5, 1),
    ("network or router", "run a network cable to a new desk", "cable run and terminated, port tested", "onsite", 1.5, 2.5),
    ("website incident", "the website shows a strange page, maybe hacked", "removed the injected files, changed every password, site is back", "remote", 2, 5),
    ("website incident", "the website is down with a certificate warning", "renewed the certificate and fixed auto-renewal", "remote", 0.5, 1.5),
    ("website maintenance", "update the hours and the staff page on the website", "hours and staff page updated", "remote", 0.5, 1.5),
    ("website maintenance", "add an online contact form to the website", "form added and tested, messages arrive", "remote", 1.5, 3),
    ("phone or remote support", "locked out of email after a password change", "reset the password and set the authenticator up again", "remote", 0.3, 0.8),
    ("phone or remote support", "shared calendar is not syncing on a phone", "re-added the account, calendar syncs", "remote", 0.3, 1),
    ("phone or remote support", "someone clicked a suspicious email", "checked the machine, reset the password, nothing was taken", "remote", 0.5, 1.5),
    ("phone or remote support", "the printer shows offline again", "restarted the print service remotely and pinned its address", "remote", 0.3, 0.8),
    ("general onsite visit", "quarterly check-up: updates, backups, dust", "updates done, backups verified", "onsite", 2, 3.5),
    ("general onsite visit", "walk through the office before they buy new equipment", "walked through and sent a shopping list", "onsite", 1, 2),
    ("other IT work", "backups have been failing for a week", "replaced the backup drive and reran the full backup", "onsite", 1.5, 3),
    ("other IT work", "set up a new card reader", "card reader paired, test sale made and refunded", "onsite", 1, 2.5),
    ("other IT work", "move everyone's email to a new provider", "mailboxes migrated over the weekend", "remote", 3, 6),
    ("other IT work", "fix the phone system's extensions and voicemail greeting", "extensions re-mapped and greeting recorded", "onsite", 1, 2),
    ("other IT work", "security cameras stopped recording", "recorder drive replaced, cameras recording", "onsite", 1.5, 3),
    ("other IT work", "recover a deleted folder from the shared drive", "folder restored from last night's backup", "remote", 0.5, 1),
]

MORE_JOBS = [  # never drawn at random: `vary_jobs` takes from here when a client would get the same job twice
    ("network or router", "replace the old network switch in the back room", "new switch in, every port tested", "onsite", 1, 2),
    ("other IT work", "the battery backup under the front desk beeps all day", "swapped the battery backup's battery and tested a power cut", "onsite", 0.75, 1.5),
    ("computer setup", "add a second monitor at three desks", "three second monitors mounted and set up", "onsite", 1, 2),
    ("other IT work", "set up a new all-in-one printer and its scan-to-email", "new printer on the network, scan-to-email working for everyone", "onsite", 1.5, 2.5),
    ("network or router", "install the new firewall box", "firewall installed, remote access rules moved across", "onsite", 2, 3.5),
    ("other IT work", "the equipment closet overheats", "added a fan, tidied the rack and moved the recorder off the floor", "onsite", 1.5, 3),
    ("computer setup", "set up a sign-in tablet at the front desk", "tablet mounted on its stand and locked to the sign-in app", "onsite", 1, 2),
    ("other IT work", "the meeting-room camera and speakerphone do not work", "replaced a bad cable and set the room's defaults", "onsite", 1, 2),
    ("general onsite visit", "label every network port and draw a map of what plugs in where", "ports labelled and a one-page map left in the closet", "onsite", 2, 3.5),
    ("network or router", "wifi does not reach the new room at the back", "ran a cable and put an access point in the new room", "onsite", 1.5, 3),
    ("computer repair", "a desk PC that died in a power cut", "replaced its power supply on site", "onsite", 1, 2),
    ("other IT work", "put a password manager on every computer and show the staff how to use it", "password manager installed everywhere, staff walked through it", "onsite", 2, 3.5),
    ("website maintenance", "the domain name is about to expire", "domain renewed for three years and set to renew itself", "remote", 0.25, 0.75),
    ("phone or remote support", "spam is flooding the main inbox", "tightened the spam filter and blocked the worst senders", "remote", 0.5, 1),
    ("phone or remote support", "close the account of someone who left and forward their mail", "account closed, mail forwarded, shared files reassigned", "remote", 0.5, 1),
    ("phone or remote support", "a new starter needs accounts and a mailbox", "accounts and mailbox created, welcome sheet sent", "remote", 0.5, 1),
    ("other IT work", "the shared drive is full", "cleared old backups off the shared drive and added a warning at 80 percent", "remote", 0.5, 1.5),
    ("phone or remote support", "the bookkeeping program will not open after an update", "rolled the update back and reinstalled it cleanly", "remote", 0.5, 1.5),
    ("website maintenance", "the online map listing shows the wrong phone number", "listing corrected and the business verified again", "remote", 0.25, 0.75),
    ("website incident", "the website's contact form stopped sending", "the form was being blocked as spam; fixed its sending address", "remote", 0.5, 1.5),
    ("phone or remote support", "login codes are going to an old phone", "moved the login codes to the new phone and printed backup codes", "remote", 0.3, 0.8),
    ("other IT work", "the antivirus licence runs out this week", "licence renewed and pushed to every machine", "remote", 0.3, 0.8),
    ("phone or remote support", "a fake invoice email pretending to be from the boss", "confirmed it was fake, blocked the sender, warned everyone", "remote", 0.3, 1),
    ("phone or remote support", "no sound in video meetings on one laptop", "the wrong microphone was selected; fixed and set as the default", "remote", 0.25, 0.75),
    ("other IT work", "a spreadsheet was overwritten by mistake", "pulled yesterday's version of the spreadsheet back", "remote", 0.25, 0.75),
    ("phone or remote support", "scans from the copier stopped arriving by email", "the copier's mail password had expired; replaced it", "remote", 0.3, 1),
    ("other IT work", "set up working from home for two staff", "remote access set up and tested from both homes", "remote", 1.5, 3),
    ("website maintenance", "put the holiday closure notice on the website", "closure banner up, set to take itself down", "remote", 0.25, 0.75),
    ("computer repair", "a laptop with a swollen battery", "replaced the battery", "dropoff", 1, 1.5),
    ("computer repair", "a laptop keyboard ruined by a coffee spill", "replaced the keyboard and cleaned the board", "dropoff", 1, 2),
    ("computer repair", "a PC that crashes to a blue screen every hour", "found a bad memory stick and replaced it", "dropoff", 1.5, 2.75),
    ("computer setup", "get a refurbished laptop ready for a new starter", "laptop wiped, updated and set up with their accounts", "dropoff", 1.5, 2.5),
    ("computer repair", "a laptop fan that screams", "cleaned out the fan and replaced the thermal paste", "dropoff", 1, 1.5),
    ("other IT work", "wipe an old PC before it is given away", "drive securely wiped and the PC reset", "dropoff", 1, 2),
    ("other IT work", "get the files off a dead external drive", "recovered the files onto a new drive", "dropoff", 1.5, 2.75),
]

TRIPS = [  # id, title, first day, last day, base town, how, with, lodging, spots (name, km north, km east, photo kind)
    ("T01", "camping at Aspen Lake", "2025-06-20", "2025-06-22", "aspenlake", "drive", ["jules", "sam", "marisol"], "the lakeside campsite",
     [("the lake shore", 0.6, 0.3, "landscape"), ("Hollow Creek trail", 3.0, -2.0, "hike"), ("the camp fire ring", 0.1, 0.1, "friends")]),
    ("T02", "road trip to Redrock Bend", "2025-08-14", "2025-08-18", "redrockbend", "drive", ["sam"], "the Sandstone Motel",
     [("Window Arch", 8.0, 5.0, "landscape"), ("Slickrock loop", 3.0, 4.0, "hike"), ("the river overlook", -6.0, -9.0, "landscape"),
      ("Bend Diner", 0.3, 0.1, "food"), ("Canyon Rim road", 14.0, -11.0, "landscape")]),
    ("T03", "long weekend in Mesa Vista", "2025-10-03", "2025-10-05", "mesavista", "drive", ["jules"], "a casita near the plaza",
     [("the old plaza", 0.2, 0.1, "people"), ("an adobe gallery street", 0.9, 0.7, "landscape"), ("Blue Corn Cantina", 0.4, -0.3, "food"),
      ("the hilltop cross at sunset", 1.2, 0.9, "landscape")]),
    ("T04", "Thanksgiving at Mom and Dad's", "2025-11-26", "2025-11-29", "wheatland", "family", ["jules"], "Mom and Dad's house",
     [("Wheatland main street", 0.9, 2.6, "family"), ("the river walk", 1.8, 1.0, "family")]),
    ("T05", "Christmas at Mom and Dad's", "2025-12-23", "2025-12-26", "wheatland", "family", ["jules"], "Mom and Dad's house",
     [("the Christmas market", 1.0, 2.4, "family"), ("the sledding hill", 2.5, -1.0, "family")]),
    ("T06", "ski weekend in Powder Gap", "2026-01-30", "2026-02-01", "powdergap", "drive", ["jules", "devon", "theo"], "a rented condo",
     [("the Peak 7 lifts", -2.0, -2.5, "landscape"), ("the ridge run", -3.5, -4.0, "landscape"), ("Gap Tavern", 0.2, 0.1, "friends")]),
    ("T07", "solo drive to Farhaven and Highpass", "2026-03-24", "2026-03-26", "farhaven", "drive", [], "the Rail Yard Inn",
     [("Highpass summit", 60.0, 19.0, "landscape"), ("the narrow-gauge depot", 0.4, 0.2, "landscape"), ("Mineral Creek falls", 55.0, 16.0, "hike"),
      ("Farhaven main avenue", 0.2, -0.1, "food")]),
    ("T08", "Imani's wedding in Lakeshore City", "2026-05-07", "2026-05-11", "lakeshore", "fly", ["jules"], "a hotel by the river",
     [("the lakefront path", 1.5, 1.2, "landscape"), ("the wedding at the conservatory", 4.5, -1.5, "people"),
      ("a deep-dish place", 0.6, -0.4, "food"), ("the art museum steps", -0.4, 0.5, "people"), ("the rehearsal dinner", 2.0, -0.8, "people")]),
    ("T09", "summer holiday in Harbourview", "2026-07-10", "2026-07-18", "harbourview", "fly", ["jules"], "a rented flat near the seawall",
     [("the seawall", 1.6, -1.2, "landscape"), ("the suspension bridge", 5.6, 0.2, "hike"), ("the public market", -1.2, -1.3, "food"),
      ("the ferry", 2.0, 4.0, "landscape"), ("Grouse Ridge gondola", 10.5, 3.0, "landscape"), ("a night market", -6.0, 0.5, "food"),
      ("the totem park", 2.2, -1.9, "people"), ("an island day trip", 9.0, -22.0, "landscape")]),
    ("T10", "Labor Day camping at Aspen Lake", "2026-09-05", "2026-09-07", "aspenlake", "drive", ["jules", "sam", "marisol"], "the lakeside campsite",
     [("the lake shore", 0.6, 0.3, "landscape"), ("Twin Saddle summit trail", 4.5, -3.0, "hike"), ("the camp fire ring", 0.1, 0.1, "friends")]),
    ("T11", "weekend at Tess's in Springvale", "2026-10-16", "2026-10-18", "springvale", "family", ["jules"], "Tess's apartment",
     [("the red rock garden", 2.5, -8.0, "landscape"), ("a brewery patio", -0.5, 1.5, "family")]),
]

SPECIALS = [  # date, start, hours, place, title, [(thread, hours from start, low, high, about)], (photos, kind)
    ("2025-05-11", "10:00", 0, None, "Mother's Day", [("mom", 0, 3, 7, "Morgan wishes Mom a happy Mother's Day; she asks when he is visiting"),
                                                      ("fam", 1, 4, 10, "Mother's Day wishes in the family group")], (0, "")),
    ("2025-05-17", "16:00", 5, "sam_place", "Sam's birthday barbecue", [("goblins", -30, 8, 18, "planning who brings what to Sam's birthday barbecue on Saturday"),
                                                                        ("sam", 6, 3, 8, "late-night thanks after the barbecue")], (6, "friends")),
    ("2025-07-04", "19:30", 3, "dogpark", "July 4th fireworks in the park", [("goblins", -6, 6, 14, "where to meet for the fireworks tonight"),
                                                                             ("jules", -3, 3, 8, "what to bring to the fireworks; Biscuit hates the noise")], (5, "friends")),
    ("2025-07-22", "08:10", 3, "mechanic", "car will not start; towed to Tread & Torque",
     [("jules", 0, 5, 12, "Morgan's car will not start and he has a client visit today; asks for a ride"),
      ("al", 5, 3, 6, "Al says what was wrong with the car (dead alternator) and the price"), ("al", 30, 2, 4, "car is ready to pick up")], (1, "misc")),
    ("2025-09-06", "11:00", 0.5, "cafe", "sells the old monitor to a marketplace buyer",
     [("buyer", -70, 3, 6, "asks if the monitor is still available and offers less than the price"), ("buyer", -24, 3, 7, "haggling and picking a time and place"),
      ("buyer", -1, 2, 5, "running late to the meet-up at Second Draft Coffee"), ("buyer", 3, 1, 2, "one message after the sale; no reply")], (0, "")),
    ("2025-09-27", "20:00", 3.5, "foundry", "concert at The Foundry with Jules, Sam and Marisol",
     [("jules", -5, 4, 9, "getting ready for tonight's concert; what time to leave"), ("goblins", 16, 4, 12, "the morning after the concert")], (6, "concert")),
    ("2025-10-31", "19:00", 4, "theo_place", "Halloween party at Theo's", [("goblins", -8, 8, 20, "costumes for Theo's Halloween party tonight"),
                                                                          ("jules", -4, 4, 9, "couple costume panic before Theo's party")], (7, "friends")),
    ("2025-11-08", "21:40", 2, "vet", "Biscuit ate a sock; emergency vet visit",
     [("jules", 0, 8, 18, "Biscuit ate something and is being sick; Morgan is driving to the emergency vet"),
      ("mom", 14, 3, 7, "telling Mom the dog is fine after last night's vet scare"), ("jules", 3, 3, 7, "the vet says Biscuit will be fine; the bill hurts")], (2, "pet")),
    ("2025-12-13", "19:00", 2.5, "copperhen", "Jules's birthday dinner at The Copper Hen",
     [("jules", -9, 4, 9, "happy birthday morning messages; dinner is at 7"), ("tess", -50, 3, 8, "asking Tess for gift ideas for Jules")], (4, "food")),
    ("2025-12-31", "20:30", 4.5, "sam_place", "New Year's Eve at Sam and Marisol's",
     [("goblins", -9, 6, 16, "New Year's Eve plans at Sam and Marisol's"), ("fam", 3.6, 4, 10, "happy new year messages at midnight"),
      ("mom", 14, 2, 5, "Mom's new year message the next morning")], (6, "friends")),
    ("2026-01-17", "13:00", 1, "partsstore", "buys an iPhone; the Android becomes the work phone",
     [("jules", -2, 4, 10, "Morgan is finally buying an iPhone today; Jules is thrilled about blue bubbles"),
      ("sam", 3, 4, 10, "Sam mocks Morgan for switching to an iPhone")], (0, "")),
    ("2026-02-14", "19:00", 2.5, "luna", "Valentine's dinner at Luna Verde", [("jules", -8, 4, 9, "Valentine's Day morning; dinner reservation at 7")], (3, "food")),
    ("2026-03-14", "09:00", 8, "jules_place", "moving day: Jules moves in with Morgan",
     [("jules", -14, 6, 14, "night before the move: boxes, the truck, what is left to pack"), ("sam", -20, 3, 8, "Sam agrees to help carry the couch tomorrow"),
      ("rita", -200, 4, 8, "asking the landlord to add Jules to the lease"), ("goblins", 10, 4, 10, "everyone is wrecked after moving day"),
      ("mom", 11, 3, 7, "Mom asks how the move went")], (5, "home")),
    ("2026-03-18", "08:00", 0, None, "Morgan's birthday",
     [("mom", 0, 2, 5, "happy birthday from Mom"), ("dad", 1, 1, 2, "happy birthday from Dad, in very few words"), ("tess", 1.5, 3, 8, "happy birthday from Tess"),
      ("sam", 2, 3, 8, "happy birthday from Sam; drinks later"), ("fam", 0.5, 4, 9, "birthday wishes in the family group"), ("dana", 0.2, 1, 2, "Dana says happy birthday"),
      ("imani", 4, 2, 4, "happy birthday from Imani"), ("devon", 5, 1, 3, "happy birthday from Devon"), ("goblins", 3, 5, 12, "birthday wishes and plans for tonight")], (0, "")),
    ("2026-04-11", "14:00", 3, "cafe", "power cut at home; works from the cafe",
     [("jules", -1, 4, 9, "the power is out on the whole street"), ("hank", -0.5, 2, 5, "Hank asks whether Morgan's power is out too")], (1, "misc")),
    ("2026-06-06", "11:00", 6, "brewery", "Tess visits for the weekend",
     [("tess", -40, 4, 10, "Tess is driving up Saturday; what time and what to do"), ("fam", 30, 3, 8, "photos from Tess's visit in the family group")], (5, "family")),
    ("2026-06-27", "09:30", 2.5, None, "Hank's garage floods; Morgan helps",
     [("hank", 0, 4, 8, "Hank's garage has flooded; he asks if Morgan has a pump or a shop vac"), ("hank", 30, 2, 4, "Hank thanks Morgan for the help")], (2, "misc")),
    ("2026-08-02", "18:00", 0, None, "Sam and Marisol get engaged",
     [("goblins", 0, 12, 28, "Sam and Marisol announce they are engaged; the group goes wild"), ("sam", 1, 4, 10, "Sam tells the proposal story"),
      ("jules", 1.5, 3, 8, "Morgan and Jules react to the engagement news")], (0, "")),
    ("2026-08-22", "08:30", 6, "hospital", "Dad's knee surgery in Wheatland",
     [("fam", -20, 5, 12, "plan for Dad's surgery tomorrow morning"), ("mom", 2, 4, 10, "Mom updates Morgan from the waiting room"),
      ("fam", 5, 4, 10, "Dad is out of surgery and doing fine"), ("dad", 30, 1, 3, "Dad says he is fine, stop asking")], (1, "family")),
    ("2026-09-26", "08:00", 2, "dogpark", "Exampleville 10K race with Devon",
     [("devon", -14, 2, 5, "race tomorrow: what time to meet at the start"), ("jules", 2.5, 3, 7, "Morgan's finish time; brunch after")], (3, "people")),
    ("2026-10-31", "19:30", 3.5, "theo_place", "Halloween party at Theo's", [("goblins", -7, 6, 16, "costumes for tonight"), ("jules", -3, 3, 8, "last-minute costume fixes")], (5, "friends")),
]

AUTOS = [  # sender, how many a month, texts
    ("22395", 9.0, ["Example Credit Union: your verification code is {code}. Never share this code.",
                    "Example Credit Union alert: a purchase of ${amt} was made with your card ending {last4}.",
                    "Example Credit Union: your statement is ready to view."]),
    ("729725", 8.0, ["{code} is your Example account verification code.", "Your Example code is {code}. It expires in 10 minutes."]),
    ("48773", 7.0, ["ParcelPath: your package is out for delivery today.", "ParcelPath: your package was delivered at {hm}.",
                    "ParcelPath: delivery attempted. We will try again tomorrow."]),
    ("611611", 2.0, ["Example Mobile: your bill of ${amt} is ready. AutoPay is scheduled.", "Example Mobile: you have used 80% of your data this cycle."]),
    ("90210", 4.0, ["Fresh Basket: your pickup order is ready. Reply HERE when you arrive.", "Fresh Basket Rewards: ${small} off your next shop this week."]),
    ("36246", 2.0, ["Example Pharmacy: a prescription is ready for pickup.", "Example Pharmacy: your refill has been delayed. We will text when it is ready."]),
    ("+18005550142", 1.5, ["Reminder: you have an appointment at Parkside Dental on {day}. Reply C to confirm.",
                           "Paws & Claws Vet: Biscuit is due for a check-up. Call us to book."]),
    ("vote-info", 1.0, ["Hi Morgan, it's Alex with Neighbors for Exampleville. Can we count on your vote? Reply STOP to opt out."]),
    ("+18335550119", 4.0, ["FINAL NOTICE: your vehicle warranty is about to expire. Call now.", "You have been selected for a free gift card. Reply YES to claim.",
                           "Your parcel is on hold due to an unpaid fee. Visit example.com/pay to release it."]),
]

STYLES = {"clear": 28, "shorthand": 18, "fragment": 12, "no-reply": 10, "one-liner": 10, "garbled": 8, "emoji": 6, "long": 4, "nonsense": 4}
MOODS = {
    "partner": ["checking in", "what's for dinner", "something funny that just happened", "venting about the day", "affectionate",
                "a small disagreement", "planning the weekend", "about the dog", "running late", "a random thought", "sending a photo",
                "cannot sleep", "money or bills", "teasing", "a show they are watching", "family stuff", "a reminder", "work stress"],
    "friend": ["banter", "a plan that may fall through", "sharing a photo", "complaining", "asking a favour", "a game or a show",
               "an inside joke", "checking in after a while", "a recommendation", "gossip about someone in the group", "food"],
    "neighbor": ["a package", "the dog", "borrowing a tool", "the weather", "something odd on the street"],
    "family": ["checking in", "family news", "a tech question", "a health update", "holiday planning", "sharing a photo",
               "gentle nagging", "worry about the weather and driving", "a recipe", "an old memory"],
    "client": ["a quick IT question", "small talk after a job", "thanks", "a strange message they received", "what should we buy",
               "a non-urgent annoyance"],
    "service": ["logistics"],
    "unknown": ["confusion"],
}
PHOTO_KINDS = ["landscape", "hike", "people", "friends", "family", "food", "pet", "jobsite", "home", "concert", "misc", "screenshot", "received"]


def _dt(day: date | str, clock: str | float = "00:00") -> datetime:
    day = date.fromisoformat(day) if isinstance(day, str) else day
    if isinstance(clock, str):
        hour, minute = map(int, clock.split(":"))
        return datetime.combine(day, time(hour, minute))
    return datetime.combine(day, time(0)) + timedelta(hours=clock)


def km(a: tuple, b: tuple) -> float:
    lat = math.radians((a[0] + b[0]) / 2)
    return 111.2 * math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(lat))


class World:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.places = {k: {"name": v[0], "town": v[1], "lat": v[2], "lon": v[3]} for k, v in PLACES.items()}
        self.cast = {p["id"]: p for p in CAST}
        self.outings: dict[date, list] = {}     # day an outing starts -> [(start, end, place, why)]
        self.blocks: list[tuple] = []           # trips: nothing else is booked inside
        self.scenes, self.calls, self.photos, self.voicemails, self.autos = [], [], [], [], []
        self.jobs, self.events, self.trips = [], [], []

    # ------------------------------------------------------------ geometry --
    def at(self, place: str) -> tuple:
        return self.places[place]["lat"], self.places[place]["lon"]

    def minutes(self, a: str, b: str) -> int:
        """How long it takes to get from a to b, and so how much room two bookings need between them."""
        d = km(self.at(a), self.at(b)) * 1.25
        if d > 900:
            return round(d / 1.25 / 780 * 60 + 45)   # a flight
        speed = 4.8 if d < 1.0 else 28 if d < 8 else 55 if d < 45 else 92
        return max(3, round(d / speed * 60))

    # ------------------------------------------------------------- booking --
    def free(self, place: str, start: datetime, end: datetime, inside_trip: bool = False) -> bool:
        if not inside_trip and any(start < e and end > s for s, e in self.blocks):
            return False
        for offset in (-1, 0, 1):
            for s, e, other, _ in self.outings.get(start.date() + timedelta(days=offset), []):
                room = timedelta(minutes=self.minutes(place, other) + 10)
                if start < e + room and end + room > s:
                    return False
        return True

    def book(self, place: str, start: datetime, end: datetime, why: str, inside_trip: bool = False) -> bool:
        if start.date() < START or end.date() > END or not self.free(place, start, end, inside_trip):
            return False
        self.outings.setdefault(start.date(), []).append((start, end, place, why))
        return True

    # --------------------------------------------------------------- items --
    def scene(self, thread: str, when: datetime, kind: str, about: str, low: int, high: int, style: str | None = None, event: str | None = None):
        if not (START <= when.date() <= END):
            return
        person = self.cast.get(thread)
        if style is None:   # a scene that has to say something keeps to the styles that can carry it
            mix = (person or {}).get("mix") or STYLES
            mix = {k: v for k, v in mix.items() if k in ("clear", "shorthand", "fragment", "garbled", "emoji")} or {"clear": 1}
            style = self.rng.choices(list(mix), weights=list(mix.values()))[0]
        n = max(1, round(self.rng.triangular(low, high, low + (high - low) * 0.3)))
        self.scenes.append({"thread": thread, "at": when, "kind": kind, "style": style, "n": n, "about": about, "event": event})

    def call(self, who: str, when: datetime, direction: str, seconds: int, why: str = ""):
        if START <= when.date() <= END:
            self.calls.append({"who": who, "at": when, "direction": direction, "seconds": seconds, "why": why})

    def photo(self, when: datetime, where: tuple, kind: str, why: str, spread_m: float = 80, video: bool = False):
        if START <= when.date() <= END:
            lat = where[0] + self.rng.gauss(0, spread_m) / 111_200
            lon = where[1] + self.rng.gauss(0, spread_m) / (111_200 * math.cos(math.radians(where[0])))
            self.photos.append({"at": when, "lat": round(lat, 6), "lon": round(lon, 6), "kind": kind, "why": why,
                                "gps": self.rng.random() < 0.88, "video": video, "favorite": self.rng.random() < 0.06})

    def photos_at(self, place: str, start: datetime, end: datetime, n: int, kind: str, why: str, spread_m: float = 80):
        span = max(60, (end - start).total_seconds())
        for _ in range(n):
            when = start + timedelta(seconds=self.rng.uniform(0.05, 0.95) * span)
            self.photo(when, self.at(place), kind, why, spread_m, video=self.rng.random() < 0.05)

    def slot(self, day: date, hours: list[float], spread: float = 0.75) -> datetime:
        return _dt(day, max(0.0, min(23.9, self.rng.choice(hours) + self.rng.uniform(-spread, spread))))

    # ---------------------------------------------------------------- trips --
    def plan_trips(self):
        towns = {t[0]: t for t in TOWNS}
        for tid, title, first, last, town, how, companions, lodging, spots in TRIPS:
            first, last = date.fromisoformat(first), date.fromisoformat(last)
            base = (towns[town][4], towns[town][5])
            lodge = "parents" if town == "wheatland" else "tess_place" if town == "springvale" else f"{tid}_lodging"
            self.places.setdefault(lodge, {"name": lodging, "town": town, "lat": base[0] + 0.004, "lon": base[1] - 0.005})
            names = []
            for i, (name, north, east, kind) in enumerate(spots):
                pid = f"{tid}_s{i}"
                self.places[pid] = {"name": name, "town": town, "lat": round(base[0] + north / 111.2, 5),
                                    "lon": round(base[1] + east / (111.2 * math.cos(math.radians(base[0]))), 5), "kind": kind}
                names.append(pid)
            fly = how == "fly"
            out = self.minutes("airport" if fly else "home", lodge)
            leave = _dt(first, self.rng.choice([6.5, 7, 7.5, 8]) if out > 150 else self.rng.choice([9, 15, 16.5]))
            arrive = leave + timedelta(minutes=out + (130 if fly else 0) + (45 if out > 260 and not fly else 0))
            back = _dt(last, self.rng.choice([10, 10.5, 11.5]) if out > 150 else self.rng.choice([13, 15, 16]))
            home_at = back + timedelta(minutes=out + (70 if fly else 0) + (45 if out > 260 and not fly else 0))
            self.blocks.append((leave - timedelta(hours=1.5), home_at + timedelta(minutes=45)))
            add = lambda place, a, b, tag: self.outings.setdefault(a.date(), []).append((a, b, place, f"{tid}:{tag}"))  # noqa: E731
            if fly:
                add("airport", leave, leave + timedelta(minutes=120), "departure")
                add("airport", home_at - timedelta(minutes=35), home_at - timedelta(minutes=5), "arrival")
            elif out > 260:   # a long drive stops for lunch on the way, both directions
                stop = min((p for p in self.places if p.startswith("stop_")), key=lambda p: abs(
                    km(self.at("home"), self.at(p)) - km(self.at("home"), base) / 2) + 0.5 * km(self.at(p), base))
                t = leave + timedelta(minutes=self.minutes("home", stop))
                add(stop, t, t + timedelta(minutes=40), "lunch stop")
                t = back + timedelta(minutes=self.minutes(lodge, stop))
                add(stop, t, t + timedelta(minutes=35), "stop on the way home")
            visits, day, cursor = [], first, arrive
            while day <= last:
                morning_end = back if day == last else _dt(day, 23.9)
                day_start = arrive if day == first else _dt(day, 8.75)
                slots = [(9.5, 12.2), (13.6, 16.6), (18.6, 20.2)]
                for a, b in slots:
                    begin, finish = _dt(day, a + self.rng.uniform(-0.3, 0.3)), _dt(day, b + self.rng.uniform(-0.3, 0.3))
                    if begin < day_start + timedelta(minutes=40) or finish > morning_end - timedelta(minutes=50) or self.rng.random() < 0.22:
                        continue
                    spot = self.rng.choice(names)
                    visits.append((spot, begin, finish))
                day += timedelta(days=1)
            for spot, begin, finish in visits:   # the lodging fills every gap between spots
                if begin - cursor > timedelta(minutes=30):
                    add(lodge, cursor, begin - timedelta(minutes=self.minutes(lodge, spot)), "lodging")
                add(spot, begin, finish, self.places[spot]["name"])
                kind = self.places[spot]["kind"]
                self.photos_at(spot, begin, finish, self.rng.randint(6, 16), kind, f"{tid}: {self.places[spot]['name']}",
                               spread_m=900 if kind == "hike" else 250 if kind == "landscape" else 60)
                cursor = finish + timedelta(minutes=self.minutes(spot, lodge))
            if back - cursor > timedelta(minutes=20):
                add(lodge, cursor, back, "lodging")
            self.trips.append({"id": tid, "title": title, "first": first, "last": last, "town": town, "how": how, "with": companions,
                               "leave": leave, "arrive": arrive, "back": back, "home_at": home_at, "lodging": lodge,
                               "spots": [{"place": s, "from": a, "to": b} for s, a, b in visits]})
            self._trip_scenes(self.trips[-1], lodging, town_name=towns[town][1])

    def _trip_scenes(self, trip: dict, lodging: str, town_name: str):
        tid, title, first, last = trip["id"], trip["title"], trip["first"], trip["last"]
        rng, mates = self.rng, trip["with"]
        group = "camping" if "camping" in title else None
        planners = [group] if group else mates or ["sam"]
        for thread in planners:
            for back in sorted(rng.sample(range(2, 15), 3 if group else 2), reverse=True):
                self.scene(thread, self.slot(first - timedelta(days=back), [12, 18, 20, 21]), "trip plan",
                           f"planning the {title} ({first:%b %-d} to {last:%b %-d}): dates, who drives, what to bring, where to stay ({lodging})",
                           5, 16, event=tid)
        away = [t for t in ("jules", "sam", "mom") if t not in mates]
        self.scene("mom", self.slot(first - timedelta(days=1), [17, 19]), "trip heads-up",
                   f"Morgan tells Mom he is leaving tomorrow for the {title}; she tells him to drive safely", 3, 7, event=tid)
        self.scene(away[0], trip["arrive"] + timedelta(minutes=rng.randint(5, 40)), "trip arrival",
                   f"Morgan has arrived in {town_name} ({title}); a photo of the place", 2, 6, style="clear", event=tid)
        day = first + timedelta(days=1)
        while day < last:
            thread = rng.choice(away)
            self.scene(thread, self.slot(day, [12.5, 17.5, 21]), "trip update",
                       f"mid-trip update from {town_name} ({title}) with a photo; what they did today", 3, 9, event=tid)
            day += timedelta(days=1)
        self.scene(away[-1] if away[-1] != "mom" else "fam", trip["home_at"] + timedelta(minutes=rng.randint(10, 90)), "trip home",
                   f"home from the {title}; tired; one-line verdict", 1, 5, event=tid)
        if "family" not in trip["how"]:   # the dog stays with the sitter
            self.scene("bri", self.slot(first - timedelta(days=rng.randint(6, 16)), [10, 14, 19]), "dog sitting",
                       f"Morgan asks Bri to watch Biscuit {first:%b %-d} to {last:%b %-d}; she confirms and quotes her rate", 4, 8, style="clear", event=tid)
            self.scene("bri", trip["leave"] - timedelta(minutes=rng.randint(50, 110)), "dog sitting",
                       "dropping Biscuit off at Bri's: food, leash, the sock habit", 2, 5, event=tid)
            day = first + timedelta(days=1)
            while day <= last:
                if rng.random() < 0.75:
                    self.scene("bri", self.slot(day, [9, 13, 18]), "dog sitting", "Bri sends a Biscuit update with a photo", 1, 4, style="emoji", event=tid)
                day += timedelta(days=1)
            self.scene("bri", trip["home_at"] + timedelta(minutes=rng.randint(60, 200)), "dog sitting",
                       "picking Biscuit up; Morgan pays Bri", 2, 5, event=tid)
        for mate in mates[:2]:
            self.scene(mate, self.slot(last + timedelta(days=rng.randint(1, 3)), [12, 19, 21]), "trip afterglow",
                       f"looking back at the {title}; sharing the best photos; an inside joke from the trip", 3, 9, event=tid)

    # ----------------------------------------------------------------- jobs --
    def plan_jobs(self):
        rng, number = self.rng, 1040
        for cid, business, site, main, others, billing, monthly in CLIENTS:
            day = START + timedelta(days=rng.randint(0, 20))
            while day < END - timedelta(days=4):
                kind = rng.choice(JOBS)
                category, problem, fix, mode, low, high = kind
                contact = main if rng.random() < 0.7 or not others else rng.choice(others)
                thread = "office" if cid == "whitlock" and rng.random() < 0.25 else contact
                person = self.cast[contact]
                late = contact == "priya"
                asked = self.slot(day, [21.5, 22.3] if late else [8.5, 9.5, 11, 13.5, 15, 16.5, 19], 0.6)
                fate = rng.choices(["done", "dropped", "ignored"], weights=[84, 9, 7])[0]
                hours = round(rng.uniform(low, high) * 4) / 4
                job = {"id": f"J{len(self.jobs) + 1:03d}", "client": cid, "business": business, "contact": contact, "thread": thread,
                       "category": category, "problem": problem, "fix": fix, "mode": mode, "asked_at": asked, "asked_by": "text",
                       "status": fate, "hours": hours, "work_from": None, "work_to": None, "invoice": None}
                first = person["name"].split()[-2] if person["name"].startswith("Dr.") else person["name"].split()[0]
                if rng.random() < (0.55 if contact == "marcus" else 0.18):
                    job["asked_by"] = "call"
                    self.call(contact, asked, "in", rng.randint(70, 520), f"{job['id']}: asks about: {problem}")
                    if rng.random() < 0.5:
                        self.scene(thread, asked + timedelta(minutes=rng.randint(4, 40)), "job confirm",
                                   f"after a phone call about this problem ({problem}), a short text to confirm what was agreed", 1, 4, event=job["id"])
                else:
                    self.scene(thread, asked, "job ask", f"{first} at {business} asks Morgan for help: {problem}"
                               + ("; Morgan never gets a clear answer on when" if fate == "ignored" else ""), 3, 9, event=job["id"])
                if fate == "dropped":
                    self.scene(thread, self.slot(asked.date() + timedelta(days=rng.randint(1, 4)), [9, 12, 16]), "job dropped",
                               f"{first} says never mind about that problem ({problem}): it went away by itself, or someone in the building fixed it", 1, 4, event=job["id"])
                if fate == "done":
                    self._do_job(job, site, first, billing)
                if job["invoice"]:
                    number += 1
                    job["invoice"]["number"] = number
                self.jobs.append(job)
                day = asked.date() + timedelta(days=max(2, round(rng.expovariate(monthly / 30.4))))

    def _do_job(self, job: dict, site: str, first: str, billing: str):
        rng, thread, asked, hours = self.rng, job["thread"], job["asked_at"], job["hours"]
        booked = None
        for _ in range(12):   # find a working day with room for it
            day = asked.date() + timedelta(days=rng.randint(0 if job["mode"] == "remote" else 1, 8))
            if job["mode"] != "remote" and day.weekday() >= 5 and rng.random() < 0.85:
                continue
            start = self.slot(day, [8.5, 9, 10, 13, 14], 0.4) if job["mode"] != "remote" else self.slot(day, [9, 11, 14, 16, 20], 0.5)
            start = max(start, asked + timedelta(minutes=50))
            end = start + timedelta(hours=hours)
            if job["mode"] == "onsite":
                if self.book(site, start, end, job["id"]):
                    booked = (start, end)
                    break
            elif self.free("home", start, end) and not self._away(start, end):
                self.outings.setdefault(start.date(), []).append((start, end, "home", job["id"]))   # keeps the desk free of other plans
                booked = (start, end)
                break
        if not booked:
            job["status"] = "ignored"
            return
        start, end = booked
        job["work_from"], job["work_to"] = start, end
        where = {"onsite": f"on site at {job['business']}", "remote": "remotely from home", "dropoff": "at Morgan's home, after they drop the machine off"}[job["mode"]]
        if rng.random() < 0.55 and start.date() > asked.date():
            self.scene(thread, self.slot(start.date() - timedelta(days=1), [15, 17, 19]), "job plan",
                       f"Morgan confirms he will do the work tomorrow ({start:%a %-I:%M %p}), {where}", 2, 5, event=job["id"])
        if job["mode"] == "onsite":
            if rng.random() < 0.4:
                self.scene(thread, start - timedelta(minutes=self.minutes("home", site) - 2), "job on the way",
                           "Morgan says he is on his way, or running a few minutes late", 1, 3, style="one-liner", event=job["id"])
            if rng.random() < 0.2:
                self.call(job["contact"], start - timedelta(minutes=rng.randint(2, 9)), "out", rng.randint(15, 70), f"{job['id']}: arriving")
            if rng.random() < 0.3:
                self.scene(thread, start + (end - start) * rng.uniform(0.3, 0.7), "job question",
                           "mid-job question from Morgan while on site: a password, where something is kept, or approval to buy a part", 2, 6, event=job["id"])
            if rng.random() < 0.45:
                self.photos_at(site, start, end, rng.randint(1, 3), "jobsite", f"{job['id']}: {job['problem']}", spread_m=15)
            if rng.random() < 0.25 and self.book("partsstore", start - timedelta(minutes=75), start - timedelta(minutes=50), f"{job['id']}: parts"):
                pass
        if job["mode"] == "dropoff":
            self.scene(thread, start - timedelta(minutes=rng.randint(20, 90)), "job handover",
                       f"{first} drops the machine off at Morgan's place (on the porch or in person)", 2, 5, event=job["id"])
        self.scene(thread, end + timedelta(minutes=rng.randint(2, 25)), "job done",
                   f"Morgan reports the work is finished ({where}): {job['fix']}" + ("; it can be picked up" if job["mode"] == "dropoff" else ""),
                   2, 6, event=job["id"])
        if job["mode"] == "dropoff" and rng.random() < 0.8:
            self.scene(thread, end + timedelta(hours=rng.uniform(2, 30)), "job handover", f"{first} picks the machine up and says thanks", 1, 3, event=job["id"])
        rate = 95 if job["client"] != "opendoor" else 60
        amount = round(max(0.5, hours) * rate / 5) * 5 + rng.choice([0, 0, 0, 45, 89, 129, 240])   # labour plus the odd part
        sent = self.slot(end.date() + timedelta(days=rng.randint(1, 6)), [9, 10, 16])
        job["invoice"] = {"number": None, "amount": amount, "sent_at": sent, "paid_at": None}
        self.scene(billing, sent, "job invoice", f"Morgan sends the invoice for the job ({job['problem']}): ${amount}; a short acknowledgement", 2, 4,
                   style="clear", event=job["id"])
        if rng.random() < 0.7:
            paid = self.slot(sent.date() + timedelta(days=rng.randint(2, 21)), [10, 13, 16])
            job["invoice"]["paid_at"] = paid
            self.scene(billing, paid, "job paid", f"they say the ${amount} invoice has been paid (check in the mail, or a bank transfer)", 1, 3, event=job["id"])
        if rng.random() < 0.12:
            self.scene(thread, self.slot(end.date() + timedelta(days=rng.randint(2, 9)), [9, 11, 15]), "job follow-up",
                       f"the same problem is back ({job['problem']}); Morgan talks them through a quick fix by text", 3, 8, event=job["id"])

    def _away(self, start: datetime, end: datetime) -> bool:
        return any(start < e and end > s for s, e in self.blocks)

    # ------------------------------------------------------------- routine --
    def plan_specials(self):
        for day, clock, hours, place, title, scenes, (n_photos, kind) in SPECIALS:
            start = _dt(day, clock)
            end = start + timedelta(hours=hours)
            eid = f"E{len(self.events) + 1:03d}"
            where = place or "home"
            if place and hours and not self.book(place, start, end, eid):
                raise RuntimeError(f"special does not fit: {title}")
            self.events.append({"id": eid, "title": title, "from": start, "to": end, "place": where})
            for thread, offset, low, high, about in scenes:
                self.scene(thread, start + timedelta(hours=offset) + timedelta(minutes=self.rng.randint(0, 25)), "event", about, low, high, event=eid)
            if n_photos:
                self.photos_at(where, start, end if hours else start + timedelta(hours=2), n_photos, kind, f"{eid}: {title}")

    def plan_routine(self):
        rng, day = self.rng, START
        hikes = ["trail_beartooth", "trail_mirror", "trail_saddle"]
        dinners = ["luna", "noodle", "copperhen", "cinema"]
        while day <= END:
            dow, together = day.weekday(), day >= MOVE_IN
            if dow == 1 and rng.random() < 0.72 and self.book("brewery", _dt(day, 19.0), _dt(day, 21.4), "trivia night"):
                self.scene("goblins", self.slot(day, [13, 15, 16.5]), "trivia", "who is in for trivia tonight at The Gilded Pint", 4, 13, event="trivia")
                if rng.random() < 0.35:
                    self.scene("goblins", _dt(day, 21.6 + rng.random()), "trivia", "after trivia: the score, the question they blew", 2, 8, event="trivia")
                if rng.random() < 0.3:
                    self.photos_at("brewery", _dt(day, 19.2), _dt(day, 21.2), rng.randint(1, 2), "friends", "trivia night", 10)
            if dow in (0, 3) and rng.random() < 0.6 and self.book("gym", _dt(day, 18.0), _dt(day, 19.6), "climbing with Devon"):
                self.scene("devon", self.slot(day, [11, 14, 16.5]), "climbing", "climbing tonight: what time", 2, 5, style="one-liner" if rng.random() < 0.5 else "shorthand",
                           event="climbing")
            if dow in (4, 5) and rng.random() < 0.55:
                place = rng.choice(dinners)
                start = _dt(day, 19.0 + rng.choice([0, 0.25, 0.5]))
                if self.book(place, start, start + timedelta(hours=1.9), "date night"):
                    self.scene("jules", self.slot(day, [12, 15, 17]), "date night", ("a film tonight at Bluebird Cinema" if place == "cinema" else f"dinner tonight at {self.places[place]['name']}") + ": what time, who drives", 3, 10, event="date night")
                    if rng.random() < 0.5:
                        self.photos_at(place, start, start + timedelta(hours=1.8), rng.randint(1, 2), "food", "date night", 8)
                    if not together and rng.random() < 0.6:
                        self.book("jules_place", start + timedelta(hours=2.3), _dt(day + timedelta(days=1), 9.5 + rng.random()), "night at Jules's")
            if dow in (5, 6) and 4 <= day.month <= 10 and rng.random() < 0.3:
                trail, mate = rng.choice(hikes), rng.choice(["jules", "jules", "sam", "devon"])
                start = _dt(day, 8 + rng.random())
                if self.book(trail, start, start + timedelta(hours=rng.uniform(2.5, 4.5)), f"hike with {mate}"):
                    self.scene(mate, self.slot(day - timedelta(days=1), [18, 20, 21]), "hike plan",
                               f"hike tomorrow morning at {self.places[trail]['name']}: what time, who brings what", 3, 9, event="hike")
                    self.photos_at(trail, start + timedelta(minutes=30), start + timedelta(hours=2.4), rng.randint(4, 12), "hike", f"hike at {self.places[trail]['name']}", 1100)
            if dow == 6 and day.day <= 7 and self.book("parents", _dt(day, 11.2), _dt(day, 15.8), "Sunday at Mom and Dad's"):
                self.scene("mom", self.slot(day - timedelta(days=1), [16, 19]), "family visit", "coming up tomorrow for Sunday lunch: what time, what to bring", 3, 8, event="family visit")
                self.scene("mom", _dt(day, 17.3 + rng.random()), "family visit", "home safe after the drive back from Wheatland", 1, 3, style="one-liner", event="family visit")
                self.photos_at("parents", _dt(day, 11.5), _dt(day, 15.5), rng.randint(1, 4), "family", "Sunday at Mom and Dad's", 25)
            if dow in (1, 5) and rng.random() < 0.8:
                start = _dt(day, (12.2 if dow == 1 else 10.3) + rng.random())   # Tuesday lunchtime (trivia is that evening), Saturday morning
                if self.book("grocery", start, start + timedelta(minutes=rng.randint(25, 45)), "groceries") and rng.random() < 0.45:
                    self.scene("jules", start + timedelta(minutes=rng.randint(1, 10)), "errand", "Morgan is at Fresh Basket: does she need anything", 2, 6, event="groceries")
            if dow < 5 and rng.random() < 0.16:
                start = _dt(day, 9 + rng.random() * 1.5)
                self.book("cafe", start, start + timedelta(hours=rng.uniform(1.2, 2.5)), "working from the cafe")
            if rng.random() < 0.3:
                start = _dt(day, rng.choice([7.4, 16.6, 17.2]) + rng.random() * 0.4)
                if self.book("dogpark", start, start + timedelta(minutes=rng.randint(25, 50)), "dog park") and rng.random() < 0.3:
                    self.photos_at("dogpark", start, start + timedelta(minutes=25), rng.randint(1, 3), "pet", "Biscuit at the dog park", 30)
            if day.day == 9 and day.month % 2 == 0:
                self.book("barber", _dt(day, 12.5), _dt(day, 13.1), "haircut")
            if (day.month, day.day) in ((6, 12), (12, 4)) and self.book("dentist", _dt(day, 14.0), _dt(day, 14.9), "dentist"):
                self.call("dentistoffice", _dt(day - timedelta(days=6), 10.4), "in", rng.randint(60, 150), "confirming the dentist appointment")
            if (day.month, day.day) in ((5, 20), (2, 3), (9, 15)) and self.book("vet", _dt(day, 9.5), _dt(day, 10.3), "Biscuit's check-up"):
                self.call("vetoffice", _dt(day - timedelta(days=3), 11.2), "out", rng.randint(80, 240), "booking Biscuit's check-up")
                self.scene("jules", _dt(day, 10.5), "errand", "Biscuit's check-up at the vet went fine; the weight verdict", 2, 6, event="vet")
            if (day.month, day.day) in ((10, 20), (4, 28)) and self.book("mechanic", _dt(day, 8.2), _dt(day, 8.6), "oil change drop-off"):
                self.scene("al", _dt(day, 15.2), "errand", "Al says the oil change is done and lists what else the car will need soon", 2, 4, event="car")
            if rng.random() < 0.62:   # a photo at home: the dog, dinner, something on the bench
                self.photo(self.slot(day, [8, 13, 19, 21], 1.2), self.at("home"), rng.choice(["pet", "pet", "home", "food", "misc"]), "at home", 12,
                           video=rng.random() < 0.08)
            day += timedelta(days=1)

    # -------------------------------------------------------------- chatter --
    def plan_chatter(self):
        rng = self.rng
        threads = [(p["id"], p["group"], p["rate"], p["line"]) for p in CAST if p["texts"] and p["rate"]]
        threads += [(gid, "client" if line == "work" else "family" if gid == "fam" else "friend", rate, line)
                    for gid, _, _, line, rate, _ in GROUPS if rate]
        day = START
        while day <= END:
            for thread, group, rate, line in threads:
                if thread == "jules" and day >= MOVE_IN:
                    rate *= 0.8    # living together: fewer texts, more of them about who is buying what
                count = sum(1 for _ in range(3) if rng.random() < rate / 21)
                if any(t["first"] <= day <= t["last"] and thread in t["with"] for t in self.trips):
                    continue   # nobody texts the person sitting next to them all week
                for _ in range(count):
                    hours = [9, 10.5, 12, 14, 15.5, 17] if line == "work" else [7.8, 9.5, 12.3, 13, 15, 17.5, 19, 20, 21, 22.2]
                    if thread == "priya":
                        hours = [21.3, 22, 22.6]
                    if line == "work" and day.weekday() >= 5 and rng.random() < 0.8:
                        continue
                    mood = rng.choice(MOODS[group])
                    person = self.cast.get(thread)
                    mix = (person or {}).get("mix") or STYLES
                    style = rng.choices(list(mix), weights=list(mix.values()))[0]
                    low, high = {"one-liner": (1, 2), "no-reply": (1, 3), "nonsense": (1, 4), "long": (2, 5), "fragment": (9, 26)}.get(style, (3, 14))
                    if thread in ("goblins", "fam"):
                        low, high = low + 2, high + 6
                    self.scene(thread, self.slot(day, hours, 0.8), "chat", mood, low, high, style=style)
            day += timedelta(days=1)
        for thread, when, low, high, about in [
            ("wrong", "2025-06-03 19:12", 3, 6, "a stranger texts 'Denise' about picking up a casserole dish; Morgan says wrong number"),
            ("wrong", "2025-08-19 08:40", 2, 4, "the same stranger texts 'Denise' again about Thursday"),
            ("wrong", "2026-02-08 21:05", 1, 2, "the stranger sends 'Denise' a happy birthday message; Morgan does not answer"),
            ("recruiter", "2026-04-21 10:15", 2, 4, "a recruiter pitches a full-time help-desk job; Morgan politely declines"),
            ("recruiter", "2026-04-29 14:30", 1, 2, "the recruiter follows up once more; no reply"),
            ("recruiter", "2026-06-09 09:50", 1, 1, "one last 'just circling back' from the recruiter; no reply"),
        ]:
            self.scene(thread, datetime.fromisoformat(when), "stranger", about, low, high, style="no-reply" if "no reply" in about or "not answer" in about else "clear")
        for person in CAST:   # everybody hears about the new number
            if person["texts"] and person["line"] == "personal" and person["group"] not in ("unknown",):
                when = _dt(SWITCH, 10) + timedelta(hours=rng.uniform(0, 30))
                self.scene(person["id"], when, "new number", "Morgan texts from his new iPhone number: new number, same Morgan; the old one is now for work only",
                           2, 6, style="clear", event="switch")
        day = SWITCH + timedelta(days=3)
        while day <= END:   # notes from the personal phone to the work phone
            if rng.random() < 0.085:
                self.scene("self", self.slot(day, [8, 12, 18, 22]), "note to self",
                           "Morgan texts his own work number a reminder (a part to order, a client to call back, a licence key, a parking spot)", 1, 2, style="one-liner")
            day += timedelta(days=1)

    # ---------------------------------------------------------------- calls --
    def plan_calls(self):
        rng, day = self.rng, START
        weekly = {"jules": 3.6, "sam": 0.8, "tess": 0.45, "mom": 0.6, "dad": 0.2, "nana": 0.45, "marcus": 1.1, "dana": 0.3, "tomas": 0.25,
                  "colette": 0.3, "wendy": 0.2, "gus": 0.35, "bea": 0.2, "ravi": 0.3, "hank": 0.12, "rita": 0.05, "imani": 0.1, "lena": 0.08}
        spam = [f"+1{area}55501{n:02d}" for area in (206, 404, 415, 512, 602, 617, 702, 801, 813) for n in range(0, 100, 7)]
        while day <= END:
            if day.weekday() == 6 and rng.random() < 0.8:
                self.call("mom", _dt(day, 17 + rng.random() * 2), rng.choice(["in", "out"]), rng.randint(700, 2900), "the Sunday call with Mom")
            for who_, rate in weekly.items():
                work = self.cast[who_]["line"] == "work"
                if rng.random() < rate / 7 and not (work and day.weekday() >= 5 and rng.random() < 0.85):
                    when = self.slot(day, [9, 11, 14, 16] if work else [8, 12.4, 17.6, 19, 20.5, 21.5], 0.9)
                    kind = rng.choices(["in", "out", "missed", "rejected"], weights=[36, 40, 19, 5])[0]
                    if who_ == "nana":
                        kind = rng.choices(["in", "missed"], weights=[45, 55])[0]
                    long = who_ in ("jules", "mom", "nana", "tess", "imani")
                    seconds = 0 if kind in ("missed", "rejected") else int(rng.lognormvariate(5.4 if long else 4.6, 0.9)) + 8
                    self.call(who_, when, kind, min(seconds, 4200))
                    if kind == "missed":
                        if rng.random() < (0.85 if who_ == "nana" else 0.3):
                            self.voicemails.append({"who": who_, "at": when + timedelta(seconds=28), "seconds": rng.randint(9, 75 if who_ != "nana" else 140),
                                                    "trashed": rng.random() < 0.15})
                        if self.cast[who_]["texts"] and rng.random() < 0.3:
                            self.scene(who_, when + timedelta(minutes=rng.randint(2, 50)), "missed call", "sorry I missed your call; what's up", 2, 5)
                        if rng.random() < 0.5:
                            self.call(who_, when + timedelta(minutes=rng.randint(6, 120)), "out", int(rng.lognormvariate(4.8, 0.8)) + 10, "calling back")
            for _ in range(sum(1 for _ in range(3) if rng.random() < 0.26)):   # strangers and robocalls
                when = self.slot(day, [9.5, 11, 13, 15, 17.5], 1.0)
                kind = rng.choices(["missed", "rejected", "blocked", "in"], weights=[55, 20, 12, 13])[0]
                number = rng.choice(spam)
                self.call(number, when, kind, rng.randint(4, 30) if kind == "in" else 0, "unknown caller")
                if kind == "missed" and rng.random() < 0.22:
                    self.voicemails.append({"who": number, "at": when + timedelta(seconds=30), "seconds": rng.randint(12, 32), "trashed": rng.random() < 0.5})
            day += timedelta(days=1)

    def plan_autos(self):
        rng, day = self.rng, START
        while day <= END:
            for sender, monthly, texts in AUTOS:
                if rng.random() < monthly / 30.4:
                    when = self.slot(day, [8.5, 10, 12, 14.5, 17, 19.5], 1.0)
                    text = rng.choice(texts).format(code=rng.randint(100000, 999999), amt=f"{rng.uniform(8, 240):.2f}", last4=rng.choice(["4471", "0926"]),
                                                    hm=f"{rng.randint(9, 18)}:{rng.randint(0, 59):02d}", small=rng.choice([3, 5, 10]),
                                                    day=(day + timedelta(days=2)).strftime("%A %b %-d"))
                    self.autos.append({"sender": sender, "at": when, "body": text})
            day += timedelta(days=1)

    # ------------------------------------------------------------ itinerary --
    def itinerary(self) -> tuple[list, list]:
        """Turn the booked outings into where the owner was (stays) and how he got from one to the next (moves)."""
        outs = sorted(o for day in self.outings.values() for o in day if not (o[2] == "home" and o[3].startswith("J")))
        stays, moves = [], []
        here, since, until, why = "home", _dt(START), None, "home"   # `until` is None while at home: he leaves when he has to

        def travel(a: str, b: str, leave: datetime) -> datetime:
            minutes = self.minutes(a, b)
            d = km(self.at(a), self.at(b))
            how = "FLYING" if d > 700 else "WALKING" if d * 1.25 < 1.0 else "IN_PASSENGER_VEHICLE"
            moves.append({"from": a, "to": b, "start": leave, "end": leave + timedelta(minutes=minutes), "how": how, "km": round(d * 1.25, 1)})
            return leave + timedelta(minutes=minutes)

        for start, end, place, tag in outs:
            if place == here:
                until = max(until or end, end) if here != "home" else None
                continue
            if here != "home":
                back, out = self.minutes(here, "home"), self.minutes("home", place)
                if start - until >= timedelta(minutes=back + out + 45):   # time to go home in between
                    stays.append({"place": here, "start": since, "end": until, "why": why})
                    since = travel(here, "home", until)
                    here, until, why = "home", None, "home"
            # At home he leaves when he has to; anywhere else he stays on until it is time to go.
            leave = max(start - timedelta(minutes=self.minutes(here, place)), since + timedelta(minutes=4) if until is None else until)
            stays.append({"place": here, "start": since, "end": leave, "why": why})
            since = travel(here, place, leave)
            here, until, why = place, max(end, since + timedelta(minutes=8)), tag
        if here != "home":
            stays.append({"place": here, "start": since, "end": until, "why": why})
            since = travel(here, "home", until)
        stays.append({"place": "home", "start": since, "end": _dt(END, 23.98), "why": "home"})
        return stays, moves

    def plan_outdoors(self) -> list:
        """Dog walks and runs that start and end at home: loops, not trips."""
        rng, day, loops = self.rng, START, []
        while day <= END:
            if rng.random() < 0.55:
                loops.append({"kind": "walk", "start": _dt(day, rng.choice([7.1, 12.6, 21.2]) + rng.random() * 0.5), "minutes": rng.randint(14, 32), "km": round(rng.uniform(0.9, 2.2), 1)})
            if day.weekday() in (2, 5) and rng.random() < 0.62:
                loops.append({"kind": "run", "start": _dt(day, 6.4 + rng.random() * 0.8), "minutes": rng.randint(24, 58), "km": round(rng.uniform(4, 10.5), 1)})
            day += timedelta(days=1)
        return loops


def vary_jobs(w: World) -> list[str]:
    """Give each client a different job every time. Returns the ids of the jobs it changed.

    `plan_jobs` draws from a short list, so a busy client was asked for the same
    thing five times and "when did I fix X there" had five answers. The draw
    itself is left alone, so the calendar the corpus was written against does
    not move: a job that repeats is swapped for an unused one done the same way
    (on site, remotely, dropped off) and of about the same length, and every
    line that mentions it follows.
    """
    changed = []
    for cid in dict.fromkeys(j["client"] for j in w.jobs):
        jobs = [j for j in w.jobs if j["client"] == cid]
        taken, seen = {j["problem"] for j in jobs}, set()
        for job in jobs:
            if job["problem"] not in seen:
                seen.add(job["problem"])
                continue
            spare = [k for k in JOBS + MORE_JOBS if k[3] == job["mode"] and k[1] not in taken]
            if not spare:
                continue
            category, problem, fix, *_ = min(spare, key=lambda k: abs((k[4] + k[5]) / 2 - job["hours"]))
            was = (job["problem"], job["fix"])
            job["category"], job["problem"], job["fix"] = category, problem, fix
            taken.add(problem)
            changed.append(job["id"])
            for scene in w.scenes:
                if scene["event"] == job["id"]:
                    scene["about"] = scene["about"].replace(was[0], problem).replace(was[1], fix)
            for item in w.calls + w.photos:
                if item["why"].startswith(job["id"] + ":"):
                    item["why"] = item["why"].replace(was[0], problem)
    return changed


def make(seed: int = 7) -> dict:
    w = World(seed)
    w.plan_trips()
    w.plan_specials()
    w.plan_jobs()
    w.plan_routine()
    w.plan_chatter()
    w.plan_calls()
    w.plan_autos()
    vary_jobs(w)
    stays, moves = w.itinerary()
    def at_home(a: datetime, b: datetime) -> bool:
        """Home for the whole of [a, b]: no stay elsewhere and no journey under way overlaps it."""
        away = [s for s in stays if s["place"] != "home"] + moves
        return not any(s["start"] < b and s["end"] > a for s in away)
    loops = [x for x in w.plan_outdoors() if at_home(x["start"] - timedelta(minutes=5), x["start"] + timedelta(minutes=x["minutes"] + 5))]
    photos = [p for p in w.photos if p["why"] != "at home" or at_home(p["at"], p["at"])]   # no pictures of the sofa from a campsite

    # A thread never has two scenes on top of each other: push the later one along.
    scenes = sorted(w.scenes, key=lambda s: (s["thread"], s["at"]))
    last: dict[str, datetime] = {}
    for s in scenes:
        floor = last.get(s["thread"])
        if floor and s["at"] < floor:
            s["at"] = floor
        last[s["thread"]] = s["at"] + timedelta(minutes=18 + 2 * s["n"])
    scenes = [s for s in scenes if s["at"].date() <= END]
    scenes.sort(key=lambda s: (s["at"], s["thread"]))
    for n, s in enumerate(scenes, 1):
        s["id"] = f"S{n:05d}"
    voicemails = sorted(w.voicemails, key=lambda v: v["at"])
    for n, v in enumerate(voicemails, 1):
        v["id"] = f"V{n:03d}"

    plan = {
        "meta": {"seed": seed, "timezone": TZ, "start": START, "end": END, "switch": SWITCH, "move_in": MOVE_IN,
                 "owner": OWNER, "iphone_number": ME, "android_number": ME_WORK},
        "towns": [dict(zip(("id", "name", "region", "country", "lat", "lon"), t)) for t in TOWNS],
        "places": w.places,
        "cast": CAST,
        "groups": [dict(zip(("id", "title", "members", "line", "rate", "about"), g)) for g in GROUPS],
        "clients": [dict(zip(("id", "business", "site", "contact", "others", "billing", "monthly"), c)) for c in CLIENTS],
        "trips": w.trips, "events": w.events, "jobs": w.jobs,
        "stays": stays, "moves": moves, "loops": loops,
        "scenes": scenes, "calls": sorted(w.calls, key=lambda c: c["at"]), "voicemails": voicemails,
        "photos": sorted(photos, key=lambda p: p["at"]), "autos": sorted(w.autos, key=lambda a: a["at"]),
        # Google Messages keeps sent RCS chats where an export cannot reach them: one thread has that hole.
        "gaps": [{"thread": "sam", "from": date(2025, 9, 1), "to": date(2025, 10, 15), "missing": "sent messages on the Android"}],
    }
    return _plain(plan)


def _plain(value):
    """Dates and times become text, so the plan can be saved and compared."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    return value


# ------------------------------------------------------------------ briefs --

STYLE_NOTES = {
    "clear": "plain, readable texting",
    "shorthand": "heavy abbreviations and dropped words",
    "fragment": "a rapid burst: many very short messages, thoughts split across several sends",
    "no-reply": "one side writes and the other never answers (the scene just stops)",
    "one-liner": "one or two messages, that is all",
    "garbled": "typos, autocorrect damage or voice-to-text mistakes; maybe a correction after",
    "emoji": "emoji-heavy, few words",
    "long": "one or two long messages (several sentences, maybe a paragraph)",
    "nonsense": "a pocket text, a message meant for someone else, or a half-typed thought; confusion may follow or not",
}


def thread_sheet(plan: dict, thread: str) -> str:
    cast = {p["id"]: p for p in plan["cast"]}
    groups = {g["id"]: g for g in plan["groups"]}
    if thread == "self":
        return "THREAD self: Morgan texting his own work phone from his personal phone. Every line is `>`. Terse notes, no greeting."
    if thread in groups:
        g = groups[thread]
        lines = [f"THREAD {thread}: group chat \"{g['title']}\". {g['about']} Incoming lines name the sender: `< {g['members'][0]}: text`.", "Members:"]
        lines += [f"- {m} = {cast[m]['name']}. {cast[m]['persona']} Style: {cast[m]['style']}" for m in g["members"]]
        return "\n".join(lines)
    p = cast[thread]
    return f"THREAD {thread}: Morgan and {p['name']} ({p['group']}). {p['persona']}\nHow {p['name'].split()[0]} writes: {p['style']}"


def briefs(plan: dict, per_file: int = 420) -> dict[str, str]:
    """One brief per corpus file: a thread (or a stretch of one) with every scene to write, oldest first."""
    away = [(t["first"], f"{t['first']} to {t['last']}: Morgan is away, {t['title']}"
             + (f" (with {', '.join(t['with'])})" if t["with"] else " (alone)")) for t in plan["trips"]]
    life = [(e["from"][:10], f"{e['from'][:10]}: {e['title']}") for e in plan["events"]]
    by_thread: dict[str, list] = {}
    for s in plan["scenes"]:
        by_thread.setdefault(s["thread"], []).append(s)
    work = {p["id"] for p in plan["cast"] if p["line"] == "work"} | {"office"}
    out = {}
    for thread, scenes in sorted(by_thread.items()):
        parts, run, size = [], [], 0
        for s in scenes:
            if run and size + s["n"] > per_file:
                parts.append(run)
                run, size = [], 0
            run.append(s)
            size += s["n"]
        parts.append(run)
        for i, part in enumerate(parts, 1):
            name = f"{thread}-{i:02d}"
            first, last = part[0]["at"][:10], part[-1]["at"][:10]
            lines = [f"# {name}  (file {i} of {len(parts)} for this thread; write {name}.txt)", "", thread_sheet(plan, thread), ""]
            if i > 1:
                lines += [f"This file continues the thread from {first}. Earlier files cover the time before; stay consistent with the people above.", ""]
            lines += ["SCENES  (id | when | kind | about how many messages | style | what it is about)"]
            pending = sorted(n for n in (away if thread in work else away + life) if first <= n[0] <= last)   # clients only see that he is away
            for s in part:
                while pending and pending[0][0] <= s["at"][:10]:
                    lines.append(f"  -- calendar: {pending.pop(0)[1]}")
                when = datetime.fromisoformat(s["at"])
                lines.append(f"{s['id']} | {when:%a %Y-%m-%d %H:%M} | {s['kind']} | {s['n']} | {s['style']} | {s['about']}")
            out[name] = "\n".join(lines) + "\n"
    return out


def voicemail_brief(plan: dict) -> str:
    cast = {p["id"]: p for p in plan["cast"]}
    lines = ["# voicemail  (write voicemail.txt)", "",
             "One voicemail per line below: id | when | caller | seconds. Write what the caller said, as a phone's automatic",
             "transcription would show it: mostly right, a mishearing here and there, a blank ___ where it gave up, little punctuation.",
             "About 2 to 2.5 words per second of message. Unknown callers are robocalls, scams, or a wrong number.", ""]
    for v in plan["voicemails"]:
        p = cast.get(v["who"])
        caller = f"{p['name']} ({p['group']}). {p['persona']}" if p else "unknown caller"
        lines.append(f"{v['id']} | {v['at'][:16].replace('T', ' ')} | {v['seconds']} s | {caller}")
    return "\n".join(lines) + "\n"


def photo_brief(per_kind: int = 40) -> str:
    kinds = [k for k in PHOTO_KINDS if k != "received"]
    return "\n".join([
        "# photos  (write photos.json)", "",
        "The demo has no real photographs: each picture is a coloured card with one line saying what the photo shows.",
        f"Write {per_kind} such lines for each kind below, as a JSON object {{kind: [lines]}}. Each line is what you would see",
        "in the picture, 6 to 16 words, no names of real people or brands. They are Morgan's own photos, so the people in",
        "them are the cast (Jules, Sam, Marisol, Devon, Theo, Mom, Dad, Tess, the dog Biscuit) and the places are Colorado",
        "mountains, the towns and venues of the world sheet, client offices, and home.", "",
        "landscape: mountains, lakes, desert rock, city skylines, roads, from trips",
        "hike: on a trail: switchbacks, summit views, boots, trail signs, a friend ahead on the path",
        "people: Jules or friends posing or caught off guard, away from home",
        "friends: the trivia group, parties, barbecues, a camp fire",
        "family: Mom, Dad, Tess, Nana June, the house in Wheatland, holiday tables",
        "food: plates in restaurants, something cooked at home, a pint, a failed bake",
        "pet: Biscuit, a scruffy terrier mix, doing dog things",
        "jobsite: a tangle of network cable, a dusty PC, a server closet, a label on a router, an error on a screen",
        "home: the flat, the desk with parts on it, moving boxes, the porch, a new plant",
        "concert: a stage from the crowd, lights, friends shouting",
        "misc: a parking spot sign, a receipt, a whiteboard, a dead car battery, a snow-covered street",
        "screenshot: a screenshot of a phone or computer screen: a settings page, a map, a chat, an order confirmation",
    ]) + "\n"
