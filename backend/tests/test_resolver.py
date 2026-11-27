"""Historical identifier resolution: reused inventory numbers must map by lifecycle."""
from datetime import date

from app.etl.resolver import AnimalIndex, Candidate

OLD = Candidate(1, "1027", date(2018, 4, 4), date(2022, 6, 1), "KZT111111111")
NEW = Candidate(2, "1027", date(2023, 1, 10), None, "KZT222222222")
idx = AnimalIndex([OLD, NEW, Candidate(3, "2000", date(2020, 1, 1), None, None)])


def test_event_before_reassignment_goes_to_previous_holder():
    r = idx.resolve("1027", date(2022, 3, 1))
    assert r.animal_id == 1 and r.status == "resolved" and r.confidence < 1


def test_event_after_reassignment_goes_to_new_holder():
    r = idx.resolve("1027", date(2024, 5, 20))
    assert r.animal_id == 2 and r.status == "resolved"


def test_gap_between_holders_is_ambiguous_not_guessed():
    r = idx.resolve("1027", date(2022, 9, 1))
    assert r.animal_id is None and r.status == "ambiguous"


def test_unknown_inventory_is_unresolved():
    r = idx.resolve("9999", date(2024, 1, 1))
    assert r.animal_id is None and r.status == "unresolved"


def test_inzh_wins_over_inventory():
    r = idx.resolve("1027", date(2024, 5, 20), inzh="KZT111111111")
    assert r.animal_id == 1 and r.status == "resolved"
    assert r.note  # mismatch is explained


def test_missing_date_with_reused_number_is_ambiguous():
    assert idx.resolve("1027", None).status == "ambiguous"


def test_single_candidate_outside_lifecycle_is_low_confidence():
    r = idx.resolve("2000", date(2019, 1, 1))
    assert r.animal_id == 3 and r.status == "resolved_low"


def test_duplicate_inzh_is_resolved_by_date_or_left_ambiguous():
    i = AnimalIndex([Candidate(10, "1", date(2020, 1, 1), date(2021, 1, 1), "KZT333333333"), Candidate(11, "2", date(2022, 1, 1), None, "KZT333333333")])
    assert i.resolve(None, date(2023, 1, 1), "KZT333333333").animal_id == 11
    assert i.resolve(None, None, "KZT333333333").status == "ambiguous"
