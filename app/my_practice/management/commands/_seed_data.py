"""Fixture literals for the seed_sample_data management command.

Fictional characters (Tolkien, Le Guin, Greek mythology) and their clinical
demo copy — pure data, no seeding logic. Kept separate from
management/commands/seed_sample_data.py so the command's actual logic isn't
buried under ~400 lines of literals.
"""

import random
from datetime import date, timedelta
from typing import NamedTuple

from ...models.clinical import MoodTag

# ── Character data ────────────────────────────────────────────────────────────
# (client_code, full_name, archetype, avg_sessions_per_month, has_90min)
# archetype: hero / exile / ruler / seeker
# avg_sessions_per_month: float, used as base Poisson-ish rate
# has_90min: True → ~30% of sessions are 90 min instead of 60 min

CHARACTERS: list[tuple[str, str, str, float, bool]] = [
    # Tolkien — 15 characters
    ("FB", "Frodo Baggins", "hero", 3.0, True),
    ("SAG", "Samwise Gamgee", "hero", 2.0, False),
    ("GAL", "Galadriel", "ruler", 1.5, True),
    ("ARA", "Aragorn", "hero", 2.5, True),
    ("LEG", "Legolas", "seeker", 2.0, False),
    ("BO", "Boromir", "ruler", 1.0, False),
    ("GIM", "Gimli", "hero", 1.5, False),
    ("PEK", "Peregrin Took", "seeker", 3.0, False),
    ("MB", "Meriadoc Brandybuck", "exile", 2.0, False),
    ("FA", "Faramir", "exile", 2.5, True),
    ("EO", "Eowyn", "exile", 3.5, True),
    ("AW", "Arwen", "seeker", 1.0, True),
    ("TH", "Theoden", "ruler", 1.5, True),
    ("GL", "Glorfindel", "ruler", 1.0, True),
    ("ELR", "Elrond", "seeker", 1.0, True),
    # Le Guin — 15 characters
    ("GED", "Ged", "seeker", 2.5, True),
    ("TN", "Tenar", "exile", 3.0, True),
    ("SHV", "Shevek", "seeker", 2.0, True),
    ("GEN", "Genly Ai", "exile", 2.0, False),
    ("EST", "Estraven", "exile", 1.5, True),
    ("THR", "Therru", "seeker", 2.5, True),
    ("OIR", "Orm Irian", "seeker", 1.5, True),
    ("OGI", "Ogion", "ruler", 0.8, False),
    ("VET", "Vetch", "hero", 2.0, False),
    ("ALD", "Alder", "hero", 2.5, False),
    ("SEL", "Selver", "exile", 1.5, True),
    ("PEC", "Pechvarry", "hero", 3.0, False),
    ("HA", "Hare", "exile", 2.0, False),
    ("COB", "Cob", "ruler", 1.0, True),
    ("ORM", "Orm Embar", "hero", 1.5, False),
    # Greek mythology — 15 characters
    ("OD", "Odysseus", "hero", 2.5, True),
    ("PE", "Penelope", "exile", 2.0, True),
    ("ACH", "Achilles", "hero", 3.5, False),
    ("MED", "Medea", "ruler", 2.0, True),
    ("PRS", "Persephone", "exile", 3.0, True),
    ("HRM", "Hermes", "seeker", 1.5, False),
    ("AI", "Ariadne", "seeker", 2.5, True),
    ("DAE", "Daedalus", "seeker", 1.5, True),
    ("IC", "Icarus", "hero", 4.0, False),
    ("DEM", "Demeter", "ruler", 2.0, True),
    ("APO", "Apollo", "ruler", 1.0, True),
    ("ATH", "Athena", "seeker", 1.5, False),
    ("HEC", "Hecate", "ruler", 1.5, True),
    ("ORP", "Orpheus", "exile", 2.5, True),
    ("EUR", "Eurydice", "exile", 1.0, True),
]

# ── GebüH billing demo clients ────────────────────────────────────────────────
# Client codes billed via the GebüH fee schedule (Client.needs_gebueh_invoice).
# Mode drives what the demo shows on the client detail page:
#   diagnosed       — working diagnosis on file; invoices print the ICD-10 code
#   probatorik      — early in the probationary phase, no diagnosis yet
#   probatorik_due  — no diagnosis but >= 5 diagnostic codes billed, so the
#                     client detail callout escalates to its warning variant
GEBUEH_CLIENT_MODES: dict[str, str] = {
    "ARA": "diagnosed",
    "GED": "probatorik",
    "THR": "probatorik_due",
}

# GebüH codes used by the seeder, from the schedule loaded in migration 0006.
GEBUEH_ZIFFER_THERAPY = "19.2"  # Psychotherapie 50–90 Min
GEBUEH_ZIFFER_ANAMNESE = "1"  # Anamnese / Folgeanamnese
GEBUEH_ZIFFER_EXPLORATION = "19.5"  # Psychologische Exploration

# ── Session note templates per archetype ─────────────────────────────────────
NOTE_TEMPLATES: dict[str, list[str]] = {
    "hero": [
        "Client reported recurring dreams of carrying a burden he cannot put down. "
        "Theme: responsibility and self-worth. Homework: journalling.",
        "Theme: sense of duty vs. own needs. Client showed good capacity for reflection. "
        "Next session: resource work.",
        "Marked exhaustion from sustained strain. Psychoeducation on boundaries and "
        "self-care. Introduced a breathing exercise.",
        "Client speaks of a task he must complete at any cost. Explored the inner drivers. "
        "Inner critic identified.",
        "Closing a block of work. Client reflects on progress. Positive development "
        "around self-compassion.",
    ],
    "exile": [
        "Client describes a deep sense of strangeness, even in familiar surroundings. "
        "Discussed EMDR preparation.",
        "Theme: home and belonging. Ambivalent feelings about her origins. "
        "Body work: grounding exercise.",
        "Client explores the question 'who am I outside this context?'. Identity work begun.",
        "Strong feelings of shame about the past. Normalisation and reframing. "
        "Good therapeutic alliance.",
        "Theme: transformation and loss of identity. The image of 'becoming someone else' "
        "surfaces. Parts work begun.",
    ],
    "ruler": [
        "Client describes difficulty asking for help. Perfectionism and need for control "
        "identified as protective strategies.",
        "Loneliness despite considerable social responsibility. Client doubts the "
        "authenticity of his relationships. Attachment work.",
        "Theme: authority and fear of failure. Client had a difficult week. "
        "Repeated stabilisation exercises.",
        "Client reflects on the pattern of showing strength at the cost of his own "
        "vulnerability. Good progress.",
        "First session after a crisis phase. Client stable. Protective factors worked out.",
    ],
    "seeker": [
        "Client searches for meaning in recurring experiences of loss. Existential themes. "
        "Discussed referral to further resources.",
        "Theme: change and fear of the unknown. Introduced a mindfulness exercise.",
        "Client explores her own values. What actually matters? A deep conversation "
        "about life goals.",
        "Dreams of transformation and rebirth. Symbol work. Client very reflective.",
        "Closing an important phase of work. Integration of insights. Client seems more settled.",
    ],
}

# ── Session-log templates per archetype ──────────────────────────────────────
# Each tuple: (content, interventions, therapist_reflection, mood_tags, summary)
# summary = short one-liner ≤120 chars, stored unencrypted — visible in session cockpit
SESSION_LOG_TEMPLATES: dict[str, list[tuple[str, str, str, list[str], str]]] = {
    "hero": [
        (
            "Client reported exhaustion after a particularly demanding week. "
            "Theme: responsibility vs. his own depletion. We explored what drives him "
            "and where the sense of duty comes from. Productive session.",
            "Psychoeducation on self-care. Resource activation. Breathing exercise.",
            "Strong resonance with the theme of self-sacrifice. Watch countertransference.",
            [MoodTag.MITTEL, MoodTag.GUTE_RESSOURCEN],
            "Exhaustion after a hard week – responsibility vs. self-care",
        ),
        (
            "Client reported a conflict he could not avoid. Feeling of powerlessness "
            "alongside an urge to control. Inner driver 'be strong' identified. "
            "Very open session.",
            "Parts work (inner critic vs. vulnerable child). Chair work prepared.",
            "Moved by the client's openness. Good therapeutic alliance palpable.",
            [MoodTag.SCHWER, MoodTag.HOHE_AKTIVIERUNG],
            "Conflict & powerlessness; inner driver 'be strong' recognised",
        ),
        (
            "Client showed clear progress today on setting boundaries. Reported a "
            "situation in which he said no for the first time. Session felt light "
            "and encouraging.",
            "Behavioural experiment reviewed. Positive reinforcement. Next steps planned.",
            "Pleased at the progress. Stay mindful, don't celebrate too early.",
            [MoodTag.LEICHT, MoodTag.FORTSCHRITT, MoodTag.GUTE_RESSOURCEN],
            "Progress: said no for the first time, set boundaries",
        ),
        (
            "Trauma triggers reactivated by external events. Client arrived distressed. "
            "Stabilisation first. Practised safe place. Client was able to self-regulate.",
            "Stabilisation: safe place, breath work. No trauma processing today.",
            "Concern for the client. Raise in supervision. Keep resources in view.",
            [MoodTag.SCHWER, MoodTag.HOHE_AKTIVIERUNG, MoodTag.UNSICHER],
            "Trauma triggers reactivated – stabilisation, safe place",
        ),
        (
            "Closing a longer block of work on autonomy. Client summarises his "
            "insights. We plan the next phase of the work.",
            "Review conversation. Goals formulated for the next phase.",
            "Proud of the development. The relationship has deepened.",
            [MoodTag.LEICHT, MoodTag.FORTSCHRITT, MoodTag.DURCHBRUCH],
            "Closed the autonomy block; next phase planned",
        ),
    ],
    "exile": [
        (
            "Client describes a persistent sense of not belonging. "
            "Theme: home and inner emptiness. Session was deep and moving.",
            "Body work: grounding exercise. Resource image developed.",
            "Deeply moved. My own themes of belonging surfaced briefly — take care.",
            [MoodTag.SCHWER, MoodTag.NIEDRIG_AFFEKTIV],
            "Theme of not belonging; home and inner emptiness",
        ),
        (
            "Client reported a significant dream. Symbols of transformation and loss. "
            "Exploratory work with the dream content. Very fruitful session.",
            "Dream work (exploratory method). Symbolism discussed.",
            "Fascinated by the client's depth. Good transference dynamic.",
            [MoodTag.MITTEL, MoodTag.GUTE_RESSOURCEN],
            "Dream work: symbols of transformation and loss",
        ),
        (
            "Shame was in the foreground today. Client dared to speak about an "
            "experience long kept silent. Great courage. Normalisation.",
            "Psychoeducation on shame vs. guilt. Externalisation. Reframing.",
            "Moved by her courage. Keep the client's dignity in view.",
            [MoodTag.SCHWER, MoodTag.HOHE_AKTIVIERUNG, MoodTag.DURCHBRUCH],
            "Shame – spoke about a long-silenced experience",
        ),
        (
            "Quieter session. Client reports on daily life and how she applies what "
            "she has learned. Some chitchat, but also deeper reflection on relational patterns.",
            "Resource strengthening. Relationship analysis (attachment patterns).",
            "Session felt somewhat diffuse. Focus more clearly next time.",
            [MoodTag.LEICHT, MoodTag.UPDATE_CHITCHAT],
            "Quieter session: daily life and relational patterns",
        ),
        (
            "Client in crisis: a separation has reactivated old wounds. "
            "Crisis intervention. Client left stabilised. Next session brought forward.",
            "Crisis intervention: safety planning discussed, resources activated.",
            "Concerned. Check the client's safety. Plan close contact.",
            [MoodTag.SCHWER, MoodTag.KRISE, MoodTag.HOHE_AKTIVIERUNG],
            "Crisis after separation – intervention, left stabilised",
        ),
    ],
    "ruler": [
        (
            "Client reports a loss of control in a work situation. Feelings of shame "
            "and anger. We explored the inner imperative 'perform'. "
            "Confrontational but productive session.",
            "Cognitive restructuring. Work with inner drivers.",
            "Friction in the session was palpable — healing confrontation. Good.",
            [MoodTag.MITTEL, MoodTag.HOHE_AKTIVIERUNG],
            "Loss of control at work; inner imperative 'perform'",
        ),
        (
            "Client spoke for the first time about his loneliness despite many "
            "social contacts. Important breakthrough. Touching session.",
            "Mirroring emotions. Validation. Psychoeducation on emotional need.",
            "Touched by the client's vulnerability. Protecting these moments matters.",
            [MoodTag.MITTEL, MoodTag.DURCHBRUCH, MoodTag.GUTE_RESSOURCEN],
            "Loneliness despite many contacts – important breakthrough",
        ),
        (
            "Theme: fear of attachment and closeness. Client withdrew somewhat during "
            "the session. We worked with that as in-vivo material.",
            "Relational work as intervention. Process work.",
            "Held the closeness/distance tension well. Consider supervision.",
            [MoodTag.SCHWER, MoodTag.UNSICHER, MoodTag.NIEDRIG_AFFEKTIV],
            "Fear of closeness; withdrawal worked as in-vivo material",
        ),
        (
            "Good session. Client reflects on changes in his leadership style. "
            "Less control, more trust. Insights transferred from therapy.",
            "Transfer work (therapy → everyday life). Review.",
            "Pleased at the development. The client is visibly growing.",
            [MoodTag.LEICHT, MoodTag.FORTSCHRITT],
            "Changed leadership style: more trust, less control",
        ),
        (
            "Client facing a decision. Inner conflict between duty and his own wish. "
            "Values clarification.",
            "Values clarification exercise. Scenario work (what if).",
            "I feel like a companion at an important moment. Good work.",
            [MoodTag.MITTEL, MoodTag.RICHTUNGSLOS],
            "Decision: duty vs. own wish, values clarification",
        ),
    ],
    "seeker": [
        (
            "Client explores meaning in life after a loss. Existential themes. "
            "Profound session with a lot of silence.",
            "Existential conversation. Silence as a therapeutic means.",
            "Touched by the depth of her search. Prompted my own reflection on meaning.",
            [MoodTag.SCHWER, MoodTag.NIEDRIG_AFFEKTIV],
            "Meaning after loss – existential themes, much silence",
        ),
        (
            "Client reports new energy and an appetite for change. "
            "Plans for the future. A real sense of departure.",
            "Resource activation. Vision of the future developed. Goals made concrete.",
            "Infectious energy. Stay mindful — don't slip into busyness.",
            [MoodTag.LEICHT, MoodTag.FORTSCHRITT, MoodTag.GUTE_RESSOURCEN],
            "New energy and momentum; future plans made concrete",
        ),
        (
            "Client has made an important decision. We reflect on the process and "
            "on what carried her through.",
            "Decision analysis. Client's strengths drawn out.",
            "Proud of the client. The work ends soon — prepare for closure.",
            [MoodTag.LEICHT, MoodTag.DURCHBRUCH, MoodTag.FORTSCHRITT],
            "Important decision made; process reflected on",
        ),
        (
            "Client arrives with diffuse restlessness. Searching for something, "
            "doesn't know what. We worked with the image of 'the seeker'. Productive.",
            "Imagination work (inner journey). Symbol work.",
            "Resonance with the theme of searching. Reflected on my own search.",
            [MoodTag.MITTEL, MoodTag.RICHTUNGSLOS],
            "Diffuse restlessness – work with the image of 'the seeker'",
        ),
        (
            "Client reported experiences that shake her view of the world. "
            "Theme: loss of control and basic trust in life.",
            "Psychoeducation on stress and uncertainty. Acceptance work.",
            "Solidarity with the client through a difficult phase.",
            [MoodTag.SCHWER, MoodTag.HOHE_AKTIVIERUNG, MoodTag.UNSICHER],
            "Worldview shaken – loss of control and basic trust",
        ),
    ],
}

# Worked case sheets for the demo, one per archetype, written to match that archetype's
# session logs (SESSION_LOG_TEMPLATES) so the sheet and the timeline tell one story. A line
# is (kind, sub, text, days ago it was noted). A sheet is complete in itself, diagnosis and
# history included; cells left out (first trigger, shame/guilt …) stay empty on purpose, the
# review page lists them as "still empty". The working hypothesis is reworded over time:
# HYPOTHESES holds its versions oldest first, the last one being the current wording.
WORKED_SHEETS: dict[str, tuple[tuple[str, str, str, int], ...]] = {
    "hero": (
        ("diagnosis", "", "Anpassungsstörung mit depressiver Reaktion (F43.2)", 52),
        ("history", "", "Years of carrying responsibility for others; no psychiatric history", 180),
        ("concern", "", "Stop running on empty; learn to say no", 180),
        ("symptoms", "onset", "Two years of sustained strain", 180),
        ("symptoms", "change", "Worse since taking over a team", 90),
        ("physical", "", "Exhaustion, tension in neck and shoulders", 180),
        ("affective", "", "Powerlessness next to an urge to control", 150),
        ("current_triggers", "", "Conflicts he cannot avoid", 150),
        ("current_triggers", "", "Reminders of the old events", 60),
        ("ans", "arousal", "Stays in alert mode, rarely rests; settles with breath work", 60),
        ("limbic", "closeness", "Gives a lot, takes little", 120),
        ("limbic", "empathy", "High for others, low for himself", 120),
        ("neocortical", "presence", "Good; reflects readily", 180),
        ("beliefs", "", "“I have to be strong.”", 150),
        ("beliefs", "", "“Others depend on me.”", 150),
        ("sibam", "preferred", "Meaning, behaviour", 120),
        ("sibam", "missing", "Affect", 60),
        ("resources", "", "Breathing exercise", 150),
        ("resources", "", "Safe place", 60),
        ("goal", "", "“To say no without a guilty conscience.”", 180),
        ("safety", "", "Open conflict, feeling powerless", 90),
        ("process", "", "Stabilise first, then parts work (inner critic and vulnerable part)", 60),
        ("in_their_words", "", "“I can't put it down.”", 180),
        ("in_their_words", "", "“I said no for the first time.”", 25),
        ("themes", "", "Responsibility versus his own needs", 150),
        ("themes", "", "Autonomy", 40),
        ("family", "", "Eldest child, took responsibility early", 120),
        ("challenges", "", "Celebrates progress too early: keep the pace", 25),
        ("future_work", "", "Chair work with the inner critic", 40),
        ("future_work", "", "Review the autonomy block", 14),
    ),
    "exile": (
        ("diagnosis", "", "Posttraumatische Belastungsstörung (F43.1)", 120),
        ("history", "", "Several moves and early losses; a separation reactivated old wounds", 150),
        ("concern", "", "To feel at home, in myself first", 150),
        ("symptoms", "onset", "Childhood, sharper since the separation", 150),
        ("symptoms", "change", "Since the separation in spring", 90),
        ("physical", "", "Sleep disturbance, hollow feeling in the chest", 150),
        ("affective", "", "Inner emptiness, shame", 150),
        ("first_trigger", "", "A move at the age of nine, leaving everything behind", 120),
        ("current_triggers", "", "Farewells and separations", 120),
        ("current_triggers", "", "Feeling left out in groups", 60),
        ("ans", "arousal", "Tips into shutdown under stress; grounding helps", 60),
        ("limbic", "closeness", "Wants closeness, expects to be left", 120),
        ("limbic", "loyalty", "Shame about an experience kept silent for years", 35),
        ("beliefs", "", "“I don't belong anywhere.”", 150),
        ("sibam", "preferred", "Image, sensation", 90),
        ("resources", "", "Dreams and symbols as a way in", 90),
        ("resources", "", "Grounding exercise", 60),
        ("resources", "", "A friend from the choir", 30),
        ("goal", "", "“To feel at home, even when nobody is there.”", 150),
        ("safety", "", "Being left, sudden farewells", 90),
        ("process", "", "Stabilise, resource image, then shame work with externalisation", 60),
        ("in_their_words", "", "“Home is where I'm not.”", 150),
        ("in_their_words", "", "“I finally said it out loud.”", 35),
        ("themes", "", "Belonging and inner emptiness", 120),
        ("themes", "", "Shame and silence", 35),
        ("family", "", "Frequent moves, parents absorbed in work", 120),
        ("challenges", "", "Risk of crisis after separations: keep contact close", 60),
        ("future_work", "", "Agree a safety plan", 60),
        ("future_work", "", "Continue the dream work", 30),
    ),
    "ruler": (
        ("diagnosis", "", "Dysthymia (F34.1)", 120),
        (
            "history",
            "",
            "Long-standing low mood, functions well outwardly; first time in therapy",
            150,
        ),
        ("concern", "", "Less control, more closeness, less exhaustion", 150),
        ("symptoms", "onset", "Gradual, over years", 150),
        ("symptoms", "change", "Since a promotion", 90),
        ("physical", "", "Chronic tiredness, tense jaw", 150),
        ("affective", "", "Flat mood; anger when control slips", 150),
        ("current_triggers", "", "Loss of control at work", 120),
        ("current_triggers", "", "Being seen as vulnerable", 60),
        ("ans", "arousal", "Controlled surface, high baseline tension", 90),
        ("limbic", "closeness", "Fear of closeness, withdraws when it gets near", 80),
        ("limbic", "empathy", "Good, rarely shown", 80),
        ("neocortical", "mentalization", "High intelligence, limited access to feelings", 90),
        ("beliefs", "", "“Perform, or you're worth nothing.”", 120),
        ("resources", "", "Analytical strength", 150),
        ("resources", "", "Leadership experience", 150),
        ("resources", "", "A loyal team", 90),
        ("goal", "", "“To lead with more trust, and to let someone in.”", 150),
        ("safety", "", "Losing control, being unmasked", 90),
        (
            "process",
            "",
            "Respect the need for control; open deeper levels slowly; relational work",
            60,
        ),
        ("in_their_words", "", "“I have many contacts and nobody to call.”", 100),
        ("in_their_words", "", "“Less control, and nothing collapsed.”", 30),
        ("themes", "", "Achievement versus being", 120),
        ("themes", "", "Loneliness", 100),
        ("family", "", "Affection was tied to achievement", 100),
        ("challenges", "", "Withdraws as closeness grows: work with it in the room", 60),
        ("future_work", "", "Values clarification for the decision ahead", 14),
    ),
    "seeker": (
        (
            "diagnosis",
            "",
            "Anpassungsstörung mit Angst und depressiver Reaktion, gemischt (F43.22)",
            120,
        ),
        (
            "history",
            "",
            "Separation and career change in one year; no psychiatric history; good resources",
            150,
        ),
        ("concern", "", "Find out what matters now", 150),
        ("symptoms", "onset", "After the separation last year", 150),
        ("symptoms", "change", "Since the career change", 90),
        ("physical", "", "Restlessness, shallow sleep", 150),
        ("affective", "", "Diffuse anxiety, searching", 150),
        ("first_trigger", "", "A loss last year", 120),
        ("current_triggers", "", "Uncertainty about the future", 90),
        ("ans", "arousal", "Restless, hard to settle; calms with imagery", 60),
        ("limbic", "closeness", "Open, but keeps an exit", 90),
        ("neocortical", "presence", "Very reflective; tends to analyse instead of feel", 60),
        ("beliefs", "", "“I should know by now what I want.”", 120),
        ("sibam", "preferred", "Meaning, image", 90),
        ("sibam", "missing", "Sensation", 60),
        ("resources", "", "Capacity for reflection", 150),
        ("resources", "", "Inner journey images", 60),
        ("resources", "", "Friends who stayed", 90),
        ("goal", "", "“To know what I want to build next.”", 150),
        ("safety", "", "Uncertainty, loss of control", 90),
        ("process", "", "Existential conversation and imagery, then more body work", 60),
        ("in_their_words", "", "“I'm searching, and I don't know for what.”", 120),
        ("in_their_words", "", "“I decided, and it felt right.”", 20),
        ("themes", "", "Identity, values and meaning", 120),
        ("family", "", "Raised to be independent early", 100),
        ("challenges", "", "Too much analysis, too little felt experience: add body work", 40),
        ("future_work", "", "Integrate the decision", 20),
        ("future_work", "", "Prepare the closing of this block", 14),
    ),
}

HYPOTHESES: dict[str, tuple[tuple[str, int], ...]] = {
    "hero": (
        ("Exhaustion from workload", 180),
        ("The inner driver 'be strong' keeps the overload going", 90),
        (
            "A sense of duty keeps him in permanent effort, rooted in early responsibility. "
            "Safe place and boundaries are the first resources.",
            40,
        ),
    ),
    "exile": (
        ("Reaction to the separation", 150),
        ("Old experiences of loss reactivated", 90),
        (
            "Early losses and the silence about them keep the feeling of not belonging alive; "
            "shame guards the secret.",
            35,
        ),
    ),
    "ruler": (
        ("Work stress", 150),
        ("Perfectionism as protection against vulnerability", 80),
        (
            "Control and performance protect against loneliness and shame; "
            "closeness is felt as a threat.",
            40,
        ),
    ),
    "seeker": (
        ("Exhaustion after the career change", 150),
        ("Crisis of meaning after the loss", 80),
        (
            "Loss and separation shook basic trust; the searching is a healthy attempt "
            "at reorientation, held back by too much analysis.",
            30,
        ),
    ),
}

# (diagnosis, history, themes): one line each in the diagnosis, history and themes rows
# ICD-10 labels are kept in their official German wording — they are catalogue
# entries, not UI text, and that is what appears on a German invoice.
CASE_SHEET_TEMPLATES: dict[str, list[tuple[str, str, str]]] = {
    "hero": [
        (
            "Anpassungsstörung mit depressiver Reaktion (F43.2)",
            "Client presents with sustained exhaustion and the feeling of no longer "
            "being able to perform. High strain at work. No psychiatric history. "
            "Social environment stable. Motivated to change.",
            "Central themes: inner drivers, perfectionism, self-care. "
            "Resources: strong social bonds, capacity for reflection. "
            "Challenge: fear of change. Next phase: consider trauma assessment.",
        ),
        (
            "Rezidivierende depressive Störung, ggw. mittelgradige Episode (F33.1)",
            "Client reports recurring phases of low mood since adolescence. First "
            "inpatient treatment 8 years ago. Currently outpatient. Good compliance. "
            "Medication managed by a psychiatrist.",
            "Focus: relapse prevention, strengthening self-worth. "
            "Good progress on emotion regulation. "
            "Continued work on early core beliefs.",
        ),
    ],
    "exile": [
        (
            "Posttraumatische Belastungsstörung (F43.1)",
            "Client with long-standing post-traumatic symptoms: intrusions, avoidance, "
            "sleep disturbance. Multiple traumatisation in childhood and early adulthood. "
            "No acute suicidality. Previous attempts at therapy: 2.",
            "Stabilisation phase complete. Trauma processing begun (EMDR prepared). "
            "Good alliance. Challenge: dissociation during exposure. "
            "Resources: creative expression, stable housing.",
        ),
        (
            "Emotional instabile Persönlichkeitsstörung, Borderline-Typ (F60.31)",
            "Client presented after a crisis intervention in A&E. Self-harming behaviour "
            "in the past, currently in remission. Familiar with DBT basics. "
            "Wishes for deeper relational work.",
            "Work on distress tolerance and identity. Relational dynamics in focus. "
            "Use in-vivo material from the therapeutic relationship. "
            "Close support, clear boundaries important.",
        ),
    ],
    "ruler": [
        (
            "Zwanghafte Persönlichkeitsstörung (F60.5)",
            "Client holds a leadership position. Presents with work stress and "
            "relationship difficulties. Perfectionism and a need for control as "
            "leitmotifs. High intelligence, limited access to emotions.",
            "Themes: loss of control, fear of attachment, allowing vulnerability. "
            "Cautious therapeutic process — respect the need for control. "
            "Open up deeper levels slowly.",
        ),
        (
            "Dysthymia (F34.1)",
            "Client describes long-standing, low-grade sadness. Functions well "
            "outwardly, chronically exhausted inwardly. First time in therapy. "
            "Sceptical at first, now motivated.",
            "Relational work in the foreground — client is learning to allow himself "
            "support. Themes: achievement vs. being, loneliness, dignity. "
            "Good collaboration despite initial resistance.",
        ),
    ],
    "seeker": [
        (
            "Anpassungsstörung mit Angst und depressiver Reaktion, gemischt (F43.22)",
            "Client in a period of upheaval (separation + career change). "
            "Sustained exhaustion, diffuse anxiety, crisis of meaning. "
            "No psychiatric history. Good resources.",
            "Themes: identity, values, meaning. Existential conversation. "
            "Client very reflective. Risk: too much cognitive analysis, too little "
            "felt experience. Introduce more body work.",
        ),
        (
            "Generalisierte Angststörung (F41.1)",
            "Client with a years-long tendency to worry. Physical accompanying symptoms: "
            "sleep disturbance, muscle tension. Previous treatment: behavioural therapy. "
            "Would like a psychodynamic approach.",
            "Work on the function of the anxiety. Mindfulness as an anchor. "
            "Exploring the origins in her attachment history. "
            "Client is opening up increasingly — mind the pace.",
        ),
    ],
}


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
