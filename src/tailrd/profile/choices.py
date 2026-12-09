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
SKILL_LEVEL = ["Beginner", "Intermediate", "Advanced", "Expert"]
LANGUAGE_LEVEL = ["A1", "A2", "B1", "B2", "C1", "C2", "native"]
MARITAL_STATUS = ["Single", "Married", "Registered partnership", "Divorced", "Widowed"]
GENDER = ["Male", "Female", "Non-binary", "Other", "Prefer not to say"]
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
LANGUAGE_PREFERENCE = [("de", "German"), ("en", "English"), ("both", "Both")]
EXPERIENCE_INCLUDE = [
    ("always", "Always include"),
    ("if_relevant", "Only if relevant to the job"),
]
