"""Linking: which events of a storyline belong together, worked out without a model.

Every event here is invented. Names and numbers are fictional (example.com, 555-01xx).
"""

from __future__ import annotations

import json

from datafactory import links


def said(thread: str, who: str, text: str, date: str = "2026-05-01") -> dict:
    return {"kind": "message", "conversation": f"k-{thread}", "with": thread, "from": who, "date": date,
            "text": f"[10:00] ({thread}) {who}: {text}"}


def event(eid: str, date: str, title: str, lines: list[dict], end: str | None = None, **more) -> dict:
    return {"id": eid, "title": title, "summary": title, "start": date, "end": end or date, "work_dates": [date],
            "evidence": lines, "confidence": {"score": 70}, **more}


# Twelve unrelated events, so that a word shared by two of them is rare in the story.
FILLER = [event(f"f{n}", f"2026-{1 + n // 3:02d}-{3 + 7 * (n % 3):02d}", topic.capitalize(),
                [said(f"Person {n}", f"Person {n}", f"About the {topic} and nothing else")])
          for n, topic in enumerate("garden plumbing taxes violin marathon passport kitten furnace bicycle recipe choir telescope".split())]


def chapters(events: list[dict], lens: str = "tone", by_date: dict | None = None) -> list[dict]:
    return links.outline({"lens": lens, "episodes": [*FILLER, *events]}, by_date)["chapters"]


def test_words_drop_filler_and_keep_what_could_name_a_subject():
    assert links.words("Thanks so much, I GOT the Promotion today!!") == ["promotion"]
    assert links.words("Séance à Montréal 2026") == ["séance", "montréal"]


def test_being_next_to_each_other_in_one_conversation_ties_nothing():
    # Found the hard way: in a storyline that is mostly one conversation this ties everything to everything.
    assert chapters([
        event("a", "2026-06-01", "Sam about the weather", [said("Sam Friend", "Sam Friend", "You will not believe today")]),
        event("b", "2026-06-02", "Sam cannot sleep", [said("Sam Friend", "Sam Friend", "Still awake after yesterday")]),
    ]) == []


def test_the_same_words_sent_to_several_people_are_one_chapter():
    news = "We are moving to the coast in September, the offer on the house was accepted this morning"
    made = chapters([
        event("a", "2026-06-01", "Telling Dana", [said("Dana Client", "me", news)]),
        event("b", "2026-06-02", "Telling Kai", [said("Kai Office", "me", news + " and I wanted you to know")]),
        event("c", "2026-06-02", "Lunch on Thursday", [said("Robin Else", "me", "Shall we get lunch on Thursday at the usual place?")]),
    ])
    assert len(made) == 1 and made[0]["events"] == ["a", "b"] and made[0]["kind"] == "told"
    assert made[0]["n_people"] == 2 and made[0]["why"] == ["you sent nearly the same words to more than one person"]


def test_a_rare_word_in_two_titles_ties_them_and_a_name_or_what_was_done_does_not():
    made = chapters([
        event("a", "2026-06-01", "Sam's promotion", [said("Sam Friend", "Sam Friend", "I got the promotion! Rooftop on Saturday")]),
        event("b", "2026-06-03", "Telling Dana about the promotion", [said("Dana Client", "me", "Sam got promoted, rooftop party Saturday")]),
        event("c", "2026-06-04", "Sam's dentist update", [said("Sam Friend", "Sam Friend", "Dentist was fine in the end")]),
        event("d", "2026-06-05", "Printer update", [said("Kai Office", "Kai Office", "The printer is back")]),
        event("e", "2026-07-20", "Kai's promotion", [said("Kai Office", "Kai Office", "My promotion came through")]),
    ])
    assert len(made) == 1
    chapter = made[0]
    # c shares only Sam with a; c and d share only "update", which says what was done; e is seven weeks on.
    assert chapter["events"] == ["a", "b"] and chapter["kind"] == "subject"
    assert chapter["why"] == ["their titles share: promotion"] and chapter["words"][0] == "promotion" and "sam" not in chapter["words"]
    assert chapter["people"] == ["Dana Client", "Sam Friend"] or chapter["people"] == ["Sam Friend", "Dana Client"]


def test_a_common_word_ties_only_where_its_uses_are_bunched():
    # "birthday" is in many titles across the year, so it is not rare; on one day five people use it.
    scattered = [event(f"s{n}", f"2026-{2 + n:02d}-14", f"Birthday greeting {n}", [said(f"Friend {n}", "me", "Happy birthday to you")])
                 for n in range(8)]
    mine = [event(f"m{n}", "2026-11-0" + str(2 + n % 2), "Birthday wishes, mine", [said(f"Caller {n}", f"Caller {n}", "Happy birthday!")])
            for n in range(5)]
    made = chapters([*scattered, *mine])
    assert [sorted(c["events"]) for c in made] == [["m0", "m1", "m2", "m3", "m4"]]
    assert made[0]["why"] == ["their titles share: birthday"] and made[0]["n_people"] == 5


def test_a_chapter_is_named_for_its_strongest_event_and_leaves_out_what_the_owner_rejected():
    story = [
        event("a", "2026-06-01", "An engagement hint", [said("Sam Friend", "Sam Friend", "Big news soon")], strength="nice"),
        event("b", "2026-06-02", "The engagement", [said("Sam Friend", "Sam Friend", "We are engaged!")], strength="milestone"),
        event("c", "2026-06-03", "Engagement, or not", [said("Sam Friend", "Sam Friend", "Never mind")], owner={"verdict": "no"}),
    ]
    made = chapters(story)
    assert [(c["title"], c["lead"], c["events"], c["strength"]) for c in made] == [("The engagement", "b", ["a", "b"], 3)]


def test_one_stay_away_from_home_is_a_chapter_in_a_story_about_life_but_not_in_moments_or_work():
    away = lambda km, city: {"facts": {"main": {"km": km, "city": city, "region": "Colorado", "hours": 6}}}  # noqa: E731
    by_date = {"2026-06-10": away(330, "Farhaven"), "2026-06-11": away(350, "Highpass"), "2026-06-12": away(330, "Farhaven"),
               "2026-06-20": away(12, "Samplebrook")}
    story = [
        event("a", "2026-06-10", "The drive down", [said("Sam Friend", "me", "Made it down")]),
        event("b", "2026-06-12", "The last morning", [said("Dana Client", "me", "Heading home after breakfast")]),
        event("c", "2026-06-20", "A short errand", [said("Kai Office", "me", "Dropping the keys off")]),
    ]
    assert links.stays(by_date) == [{"start": "2026-06-10", "end": "2026-06-12", "place": "Farhaven, Colorado"}]
    made = chapters(story, "life", by_date)
    assert len(made) == 1 and made[0]["events"] == ["a", "b"] and made[0]["kind"] == "trip"
    assert made[0]["place"] == "Farhaven, Colorado" and made[0]["why"] == ["the same stay away from home, near Farhaven, Colorado"]
    assert chapters(story, "tone", by_date) == [] and chapters(story, "work", by_date) == []


def test_a_chain_of_resemblances_cannot_swallow_the_year():
    # Each day shares one rare word with the next: tied day to day for two months, but a chapter in Moments
    # runs three weeks at most.
    name = lambda n: "tale" + "abcdefghij"[n // 10] + "abcdefghij"[n % 10]  # noqa: E731
    daily = [event(f"d{n:02d}", f"2026-{9 + n // 30:02d}-{1 + n % 30:02d}", f"{name(n)} {name(n + 1)}",
                   [said(f"Person {n}", f"Person {n}", "hello")]) for n in range(60)]
    made = chapters(daily)
    assert len(made) >= 3 and sum(len(c["events"]) for c in made) >= 56
    assert all(links._days(c["start"], c["end"]) <= links.REACH["tone"][1] for c in made)


def test_themes_are_the_words_and_phrases_that_keep_coming_back_in_titles():
    titles = ["Brother Printer Installation", "Brother printer toner advice", "Printer troubleshooting for Felix", "Hugo's printers fixed",
              "ZENDO access", "Zendo unlock instructions", "ZENDO issue for Kelly", "Active Directory login", "Old Active Directory advice",
              "Website update", "Login update", "Password update", "A single mention of Bellwether"]
    result = {"lens": "work", "episodes": [event(f"t{n:02d}", f"2026-{1 + n % 9:02d}-10", title, []) for n, title in enumerate(titles)]}
    made = {t["name"]: t for t in links.outline(result)["themes"]}
    # A phrase needs two titles and a word three; "update" says what was done; "Bellwether" is there once.
    assert set(made) == {"Printer", "Brother Printer", "ZENDO", "Active Directory"}
    assert made["Printer"]["events"] == ["t00", "t01", "t02", "t03"] and made["Brother Printer"]["events"] == ["t00", "t01"]
    assert made["ZENDO"]["events"] == ["t04", "t05", "t06"]           # however it was capitalised
    assert (made["Active Directory"]["start"], made["Active Directory"]["end"]) == ("2026-08-10", "2026-09-10")
    assert links.outline({**result, "episodes": [{**e, "owner": {"verdict": "no"}} if e["id"] == "t06" else e
                                                 for e in result["episodes"]]})["linked"]["in_themes"] == 6    # ZENDO is down to two


def test_months_carry_their_own_words_and_the_answer_is_kept_until_the_events_change(tmp_path):
    result = {"lens": "tone", "episodes": [
        *FILLER,
        event("a", "2026-10-03", "Pumpkin patch and cider", [said("Sam Friend", "Sam Friend", "Pumpkin patch then cider, pumpkin pie after")], strength="high point"),
        event("b", "2026-10-19", "More pumpkins", [said("Dana Client", "Dana Client", "Carved the pumpkin, cider on the porch")]),
    ]}
    made = links.outline(result)
    october = next(m for m in made["months"] if m["month"] == "2026-10")
    assert (october["events"], october["standouts"]) == (2, 1) and october["words"][0] == "pumpkin" and "cider" in october["words"]
    assert "porch" not in october["words"]              # said in passing: no title or summary is about it
    assert sorted(october["people"]) == ["Dana Client", "Sam Friend"]
    assert made["linked"]["events"] == 14 and made["chapters"] == []            # sixteen days apart: too far for Moments
    assert links.outline(result) == made                                         # the same input, the same answer
    # Kept beside the storyline, and worked out again only when the events change.
    assert links.cached(tmp_path, result) == made
    kept = json.loads((tmp_path / "links.json").read_text())
    (tmp_path / "links.json").write_text(json.dumps({**kept, "outline": {"chapters": ["kept"], "months": []}}))
    assert links.cached(tmp_path, result)["chapters"] == ["kept"]
    result["episodes"].append(event("c", "2026-10-20", "Pumpkin cider again", [said("Dana Client", "Dana Client", "Pumpkin cider again")]))
    assert [c["events"] for c in links.cached(tmp_path, result)["chapters"]] == [["b", "c"]]
