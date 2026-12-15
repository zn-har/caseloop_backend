"""Order verified advocates for one client's matter. Pure functions, no I/O.

The ranking is deliberately explainable: every point an advocate earns maps to
a reason the client can read. Clients see the order and the reasons, never the
number, so nobody mistakes it for a quality rating of the advocate.
"""
from dataclasses import dataclass
from math import sqrt

# A solo practitioner can carry about this many live matters well. Past it,
# new clients wait. Tune it from real response times, not intuition.
COMFORTABLE_CASELOAD = 12

# Experience pays off with diminishing returns: 25 years should not bury 8.
EXPERIENCE_CEILING = 25

# Assistance that needs the advocate physically in the client's courts.
IN_PERSON_ASSISTANCE = {"Court Representation", "Dispute Resolution"}

# Urgent matters care more about who can start now than about seniority.
WEIGHTS = {
    "routine": {"experience": 45, "bandwidth": 35, "city": 20},
    "urgent": {"experience": 30, "bandwidth": 55, "city": 15},
}


@dataclass(frozen=True)
class Matter:
    category: str
    city: str
    assistance_type: str
    urgency: str


@dataclass(frozen=True)
class Candidate:
    id: str
    name: str
    specialisations: list[str]
    cities: list[str]
    experience: int
    availability: str
    active_cases: int
    waiting_requests: int


@dataclass(frozen=True)
class Match:
    candidate: Candidate
    score: float
    caseload: str
    reasons: list[str]


def caseload_of(candidate: Candidate) -> float:
    # Unanswered requests count half: they are likely, not certain, work.
    # Counting them at all spreads leads instead of piling them on one advocate.
    load = candidate.active_cases + 0.5 * candidate.waiting_requests
    if candidate.availability == "busy":
        load = max(load, 0.75 * COMFORTABLE_CASELOAD)
    return load


def caseload_band(load: float) -> str:
    if load < COMFORTABLE_CASELOAD / 3:
        return "light"
    if load < 2 * COMFORTABLE_CASELOAD / 3:
        return "moderate"
    return "heavy"


def is_eligible(matter: Matter, candidate: Candidate) -> bool:
    if candidate.availability == "unavailable":
        return False
    # "Other" has no specialisation to match, so every practice area stays in.
    if matter.category != "Other" and matter.category not in candidate.specialisations:
        return False
    if matter.assistance_type in IN_PERSON_ASSISTANCE and matter.city not in candidate.cities:
        return False
    return True


def score_candidate(matter: Matter, candidate: Candidate) -> Match:
    weights = WEIGHTS["urgent" if matter.urgency in ("high", "critical") else "routine"]
    years = max(candidate.experience, 0)
    load = caseload_of(candidate)
    experience_share = sqrt(min(years, EXPERIENCE_CEILING) / EXPERIENCE_CEILING)
    free_share = max(0.0, 1 - load / COMFORTABLE_CASELOAD)
    local = matter.city in candidate.cities
    score = (weights["experience"] * experience_share + weights["bandwidth"] * free_share
             + (weights["city"] if local else 0))

    band = caseload_band(load)
    reasons = []
    if matter.category != "Other":
        reasons.append(f"Practises {matter.category}")
    reasons.append(f"{years} year's experience" if years == 1 else f"{years} years' experience")
    if local:
        reasons.append(f"Practises in {matter.city}")
    reasons.append(f"{band.capitalize()} caseload")
    return Match(candidate=candidate, score=round(score, 2), caseload=band, reasons=reasons)


def rank_advocates(matter: Matter, candidates: list[Candidate]) -> list[Match]:
    matches = [score_candidate(matter, c) for c in candidates if is_eligible(matter, c)]
    # Ties break on experience, then id, so the order never shuffles between visits.
    return sorted(matches, key=lambda m: (-m.score, -m.candidate.experience, m.candidate.id))
