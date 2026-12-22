"""Fixed choices for profile fields, so users pick instead of guessing what to type."""

from __future__ import annotations

WORK_PERMIT = [
    "EU, EEA or Swiss citizen (no permit needed)",
    "EU Blue Card",
    "Permanent residence or settlement permit",
    "Residence permit with permission to work",
    "Residence permit, work permission still to be arranged",
    "Visa or sponsorship needed",
]
RELOCATION = [
    "Not open to relocation",
    "Open to relocation within my country",
    "Open to relocation within the EU",
    "Open to relocation worldwide",
    "Remote or hybrid only",
]
WORK_MODE = [
    "Remote only",
    "Hybrid (1-2 days/week onsite)",
    "Hybrid (2-3 days/week onsite)",
    "Willing to work 4 days a week onsite",
    "Full-time onsite (5 days/week)",
    "Flexible (remote, hybrid or onsite)",
]
NOTICE_PERIOD = [
    "Immediately available",
    "2 weeks",
    "1 month",
    "2 months",
    "3 months",
    "6 months",
]
SPONSORSHIP = [
    "No, not now or in the future",
    "Not now, but later",
    "Yes, now",
]
CONSENT = ["Yes", "No", "Ask me each time"]
SKILL_LEVEL = ["Beginner", "Intermediate", "Advanced", "Expert"]
LANGUAGE_LEVEL = ["A1", "A2", "B1", "B2", "C1", "C2", "native"]
MARITAL_STATUS = ["Single", "Married", "Registered partnership", "Divorced", "Widowed"]
GENDER = ["Male", "Female", "Non-binary", "Other", "Prefer not to say"]
PRONOUNS = [
    "He/Him",
    "She/Her",
    "They/Them",
    "He/They",
    "She/They",
    "Other",
    "Prefer not to say",
]
SEXUAL_ORIENTATION = [
    "Heterosexual / Straight",
    "Gay or Lesbian",
    "Bisexual",
    "Pansexual",
    "Queer",
    "Asexual",
    "Other",
    "Prefer not to say",
]
DISABILITY = [
    "No, I do not have a disability",
    "Yes, I have a disability",
    "Prefer not to say",
]
VETERAN_STATUS = [
    "I am not a protected veteran",
    "I identify as one or more of the classifications of a protected veteran",
    "Prefer not to say",
]
RACE: list[tuple[str, str]] = [
    (
        "Hispanic or Latino",
        "Hispanic or Latino - A person of Cuban, Mexican, Puerto Rican, South or Central American, "
        "or other Spanish culture or origin regardless of race.",
    ),
    (
        "White (Not Hispanic or Latino)",
        "White (Not Hispanic or Latino) - A person having origins in any of the original peoples "
        "of Europe, the Middle East, or North Africa.",
    ),
    (
        "Black or African American (Not Hispanic or Latino)",
        "Black or African American (Not Hispanic or Latino) - A person having origins in any of "
        "the Black racial groups of Africa.",
    ),
    (
        "Native Hawaiian or Other Pacific Islander (Not Hispanic or Latino)",
        "Native Hawaiian or Other Pacific Islander (Not Hispanic or Latino) - A person having "
        "origins in any of the peoples of Hawaii, Guam, Samoa, or other Pacific Islands.",
    ),
    (
        "Asian (Not Hispanic or Latino)",
        "Asian (Not Hispanic or Latino) - A person having origins in any of the original peoples "
        "of the Far East, Southeast Asia, or the Indian Subcontinent, including, for example, "
        "Cambodia, China, India, Japan, Korea, Malaysia, Pakistan, the Philippine Islands, "
        "Thailand, and Vietnam.",
    ),
    (
        "American Indian or Alaska Native (Not Hispanic or Latino)",
        "American Indian or Alaska Native (Not Hispanic or Latino) - A person having origins in "
        "any of the original peoples of North and South America (including Central America), and "
        "who maintain tribal affiliation or community attachment.",
    ),
    (
        "Two or More Races (Not Hispanic or Latino)",
        "Two or More Races (Not Hispanic or Latino) - All persons who identify with more than one "
        "of the above five races.",
    ),
    ("Prefer not to say", "Prefer not to say"),
]
LANGUAGE_PREFERENCE = [("de", "German"), ("en", "English"), ("both", "Both")]
EXPERIENCE_INCLUDE = [
    ("always", "Always include"),
    ("if_relevant", "Only if relevant to the job"),
]
