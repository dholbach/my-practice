"""Case-sheet literals for the seed_sample_data command: diagnoses, worked sheets, templates.

Pure data, like _seed_data.py. The worked case histories (_seed_case_histories.py)
take their diagnoses from DIAGNOSES too.
"""

# ICD-10 diagnoses the demo uses, each written once. The labels keep their official
# German wording: they are catalogue entries, not UI text, and that is what appears
# on a German invoice.
DIAGNOSES: dict[str, str] = {
    "F32.0": "Leichte depressive Episode (F32.0)",
    "F33.1": "Rezidivierende depressive Störung, ggw. mittelgradige Episode (F33.1)",
    "F34.1": "Dysthymia (F34.1)",
    "F41.1": "Generalisierte Angststörung (F41.1)",
    "F43.1": "Posttraumatische Belastungsstörung (F43.1)",
    "F43.2": "Anpassungsstörung mit depressiver Reaktion (F43.2)",
    "F43.22": "Anpassungsstörung mit Angst und depressiver Reaktion, gemischt (F43.22)",
    "F60.31": "Emotional instabile Persönlichkeitsstörung, Borderline-Typ (F60.31)",
    "F60.5": "Zwanghafte Persönlichkeitsstörung (F60.5)",
}


# Worked case sheets for the demo, one per archetype, written to match that archetype's
# session logs (SESSION_LOG_TEMPLATES) so the sheet and the timeline tell one story. A line
# is (kind, sub, text, days ago it was noted). A sheet is complete in itself, diagnosis and
# history included; cells left out (first trigger, shame/guilt …) stay empty on purpose, the
# review page lists them as "still empty". The working hypothesis is reworded over time:
# HYPOTHESES holds its versions oldest first, the last one being the current wording.
WORKED_SHEETS: dict[str, tuple[tuple[str, str, str, int], ...]] = {
    "hero": (
        ("diagnosis", "", DIAGNOSES["F43.2"], 52),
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
        ("diagnosis", "", DIAGNOSES["F43.1"], 120),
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
        ("diagnosis", "", DIAGNOSES["F34.1"], 120),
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
            DIAGNOSES["F43.22"],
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
CASE_SHEET_TEMPLATES: dict[str, list[tuple[str, str, str]]] = {
    "hero": [
        (
            DIAGNOSES["F43.2"],
            "Client presents with sustained exhaustion and the feeling of no longer "
            "being able to perform. High strain at work. No psychiatric history. "
            "Social environment stable. Motivated to change.",
            "Central themes: inner drivers, perfectionism, self-care. "
            "Resources: strong social bonds, capacity for reflection. "
            "Challenge: fear of change. Next phase: consider trauma assessment.",
        ),
        (
            DIAGNOSES["F33.1"],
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
            DIAGNOSES["F43.1"],
            "Client with long-standing post-traumatic symptoms: intrusions, avoidance, "
            "sleep disturbance. Multiple traumatisation in childhood and early adulthood. "
            "No acute suicidality. Previous attempts at therapy: 2.",
            "Stabilisation phase complete. Trauma processing begun (EMDR prepared). "
            "Good alliance. Challenge: dissociation during exposure. "
            "Resources: creative expression, stable housing.",
        ),
        (
            DIAGNOSES["F60.31"],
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
            DIAGNOSES["F60.5"],
            "Client holds a leadership position. Presents with work stress and "
            "relationship difficulties. Perfectionism and a need for control as "
            "leitmotifs. High intelligence, limited access to emotions.",
            "Themes: loss of control, fear of attachment, allowing vulnerability. "
            "Cautious therapeutic process — respect the need for control. "
            "Open up deeper levels slowly.",
        ),
        (
            DIAGNOSES["F34.1"],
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
            DIAGNOSES["F43.22"],
            "Client in a period of upheaval (separation + career change). "
            "Sustained exhaustion, diffuse anxiety, crisis of meaning. "
            "No psychiatric history. Good resources.",
            "Themes: identity, values, meaning. Existential conversation. "
            "Client very reflective. Risk: too much cognitive analysis, too little "
            "felt experience. Introduce more body work.",
        ),
        (
            DIAGNOSES["F41.1"],
            "Client with a years-long tendency to worry. Physical accompanying symptoms: "
            "sleep disturbance, muscle tension. Previous treatment: behavioural therapy. "
            "Would like a psychodynamic approach.",
            "Work on the function of the anxiety. Mindfulness as an anchor. "
            "Exploring the origins in her attachment history. "
            "Client is opening up increasingly — mind the pace.",
        ),
    ],
}
