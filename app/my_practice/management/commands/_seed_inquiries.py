"""Inquiry literals for the seed_sample_data command, and the pipeline built from them."""

import random
from datetime import date, timedelta
from typing import NamedTuple

# ── Inquiries ────────────────────────────────────────────────────────────────
# A pipeline that looks lived in: a few open inquiries, and a long tail of closed and
# onboarded ones spread over most of a year, in two languages, from several sources.


class InquirySeed(NamedTuple):
    """One demo inquiry. The ``*_after`` fields are days since the previous milestone."""

    full_name: str
    source: str
    status: str
    notes: str
    days_ago: int
    language: str = "de"
    contacted_after: int | None = None
    intro_after: int | None = None
    decision_after: int | None = None
    converted_after: int | None = None


# The open inquiries, written by hand so each pipeline stage has someone in it.
_OPEN_INQUIRIES: tuple[InquirySeed, ...] = (
    InquirySeed(
        "Voldemort Riddle", "google_organic", "new", "Getting in touch after a long gap.", 2
    ),
    InquirySeed("Sauron Maia", "referral", "new", "Referred by a colleague.", 5),
    InquirySeed("Circe Aiaia", "website", "contacted", "First appointment arranged.", 14, "de", 1),
    InquirySeed(
        "Jadis Narnia", "directory", "intro_meeting", "Intro meeting went well.", 21, "en", 1, 3
    ),
    InquirySeed(
        "Draco Malfoy",
        "google_organic",
        "waitlist",
        "Added to the waiting list.",
        30,
        "de",
        1,
        4,
        2,
    ),
    InquirySeed(
        "Tom Ripley", "referral", "in_intake", "Intake process under way.", 45, "de", 2, 3, 3
    ),
)

# How the rest ended: (status, how many, note). The notes are generic on purpose.
_CLOSED_OUTCOMES: tuple[tuple[str, int, str], ...] = (
    ("converted", 18, "Onboarded after the intro meeting."),
    ("declined", 8, "Decided against it after the intro meeting."),
    ("not_suitable", 8, "Not a match, referred on."),
    ("unreachable", 10, "Tried several times, no call back."),
    ("lapsed", 8, "No reply to the follow-up."),
)

_GIVEN_NAMES = [
    "Mira",
    "Jonas",
    "Lea",
    "Noah",
    "Elif",
    "Tobias",
    "Clara",
    "Felix",
    "Nora",
    "Ben",
    "Sofia",
    "Paul",
    "Ida",
    "Leon",
    "Maja",
    "Theo",
    "Alma",
    "Finn",
    "Emma",
    "Luca",
    "Hanna",
    "Jakob",
    "Zoe",
    "Anton",
]
_SURNAMES = [
    "Fenwick",
    "Albrecht",
    "Marlowe",
    "Brandt",
    "Okafor",
    "Lindqvist",
    "Havel",
    "Roth",
    "Castell",
    "Ebner",
    "Varga",
    "Moser",
    "Kessler",
    "Dalton",
    "Sorell",
    "Winter",
    "Pohl",
    "Arden",
    "Hollis",
    "Berger",
    "Quint",
    "Falk",
    "Imhof",
    "Tarn",
    "Lorenz",
]

# The demo's one small marketing campaign (span in days ago), which also shapes where the
# inquiries cluster: the campaign brings a burst of them.
MARKETING_ADS_START_DAYS_AGO = 276
MARKETING_ADS_END_DAYS_AGO = 155
MARKETING_PERIODS: tuple[tuple[int, int, str], ...] = (
    (MARKETING_ADS_START_DAYS_AGO, MARKETING_ADS_END_DAYS_AGO, "Ad campaign 5 €/day"),
)


def _build_inquiries() -> list[InquirySeed]:
    """The demo inquiries, fixed by a seeded generator so reruns and clears match."""
    rng = random.Random(61)
    names = [f"{g} {s}" for g in _GIVEN_NAMES for s in _SURNAMES]
    taken = {i.full_name for i in _OPEN_INQUIRIES}
    pool = [n for n in rng.sample(names, len(names)) if n not in taken]

    statuses = [(status, note) for status, count, note in _CLOSED_OUTCOMES for _ in range(count)]
    rng.shuffle(statuses)

    base = {
        "website": 3,
        "google_organic": 3,
        "directory": 3,
        "referral": 2,
        "network": 1,
        "other": 4,
    }
    generated: list[InquirySeed] = []
    for name, (status, note) in zip(pool, statuses, strict=False):
        # Most inquiries cluster in the ad campaign's window, the rest are spread out.
        if rng.random() < 0.45:
            days_ago = rng.randint(MARKETING_ADS_END_DAYS_AGO, MARKETING_ADS_START_DAYS_AGO)
        else:
            days_ago = rng.randint(35, 290)
        weights = dict(base)
        if MARKETING_ADS_END_DAYS_AGO <= days_ago <= MARKETING_ADS_START_DAYS_AGO:
            weights["google_ads"] = 8
        source = rng.choices(list(weights), weights=list(weights.values()))[0]
        language = "en" if rng.random() < 0.3 else "de"

        contacted = rng.choice([1, 1, 2, 3, 3, 5, 8])
        intro = rng.choice([1, 2, 3, 3, 4, 6])
        decision = rng.choice([0, 1, 3, 4, 7])
        converted = rng.choice([0, 0, 1, 1, 2])
        steps: tuple[int | None, int | None, int | None, int | None]
        if status == "converted":
            steps = (contacted, intro, decision, converted)
        elif status in ("declined", "not_suitable"):
            steps = (contacted, intro, decision, None)
        elif status == "lapsed":
            steps = (contacted, intro if rng.random() < 0.5 else None, None, None)
        else:  # unreachable: sometimes a first reply, never more
            steps = (contacted if rng.random() < 0.5 else None, None, None, None)
        generated.append(InquirySeed(name, source, status, note, days_ago, language, *steps))
    return [*_OPEN_INQUIRIES, *generated]


INQUIRIES: list[InquirySeed] = _build_inquiries()


def inquiry_milestones(seed: InquirySeed, today):
    """The milestone dates of an inquiry, each a step after the one before."""
    received = today - timedelta(days=seed.days_ago)
    dates: list[date | None] = []
    last = received
    for step in (seed.contacted_after, seed.intro_after, seed.decision_after, seed.converted_after):
        if step is None:
            dates.append(None)
            continue
        last = min(last + timedelta(days=step), today)
        dates.append(last)
    return received, *dates
