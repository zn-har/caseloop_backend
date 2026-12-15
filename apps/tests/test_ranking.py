from caseloop_api.core.ranking import Candidate, Matter, rank_advocates

MATTER = Matter(category="Property Law", city="Mumbai", assistance_type="Contract Review", urgency="medium")


def advocate(name, experience=5, active=0, waiting=0, cities=("Mumbai",),
             specialisations=("Property Law",), availability="available"):
    return Candidate(id=name, name=name, specialisations=list(specialisations), cities=list(cities),
                     experience=experience, availability=availability, active_cases=active, waiting_requests=waiting)


def names(matter, *candidates):
    return [m.candidate.name for m in rank_advocates(matter, list(candidates))]


def test_only_advocates_who_practise_the_category_are_ranked():
    assert names(MATTER, advocate("a"), advocate("b", specialisations=["Tax Law"])) == ["a"]


def test_other_category_keeps_every_practice_area():
    other = Matter("Other", "Mumbai", "Contract Review", "medium")
    assert set(names(other, advocate("a"), advocate("b", specialisations=["Tax Law"]))) == {"a", "b"}


def test_unavailable_advocates_are_left_out():
    assert names(MATTER, advocate("a", availability="unavailable")) == []


def test_court_work_needs_an_advocate_in_that_city_but_paperwork_does_not():
    court = Matter("Property Law", "Mumbai", "Court Representation", "medium")
    remote = advocate("remote", cities=["Pune"])
    assert names(court, remote) == []
    assert names(MATTER, remote) == ["remote"]


def test_an_advocate_with_room_outranks_an_equally_experienced_busy_one():
    assert names(MATTER, advocate("busy", active=10), advocate("free", active=1)) == ["free", "busy"]


def test_urgent_matters_favour_capacity_over_seniority():
    senior_but_full = advocate("senior", experience=25, active=9)
    junior_with_room = advocate("junior", experience=4, active=0)
    assert names(MATTER, senior_but_full, junior_with_room)[0] == "senior"
    urgent = Matter("Property Law", "Mumbai", "Contract Review", "critical")
    assert names(urgent, senior_but_full, junior_with_room)[0] == "junior"


def test_reasons_describe_the_match_in_plain_words():
    match = rank_advocates(MATTER, [advocate("a", experience=1)])[0]
    assert match.reasons == ["Practises Property Law", "1 year's experience", "Practises in Mumbai", "Light caseload"]


def test_ties_keep_a_stable_order():
    assert names(MATTER, advocate("b"), advocate("a")) == ["a", "b"]
