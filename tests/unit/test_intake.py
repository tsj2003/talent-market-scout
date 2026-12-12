"""Exercise incomplete scope, partial answers and concrete place names at intake."""

import pytest

from talent_scout.intake import apply_answer, geography, questions_for, search_role
from talent_scout.schemas import HiringRequest, QuestionKey


@pytest.mark.parametrize(
    ("role", "location", "keys"),
    [
        ("Any role", "Seattle", ["role"]),
        ("an open position", "somewhere in California", ["role", "location"]),
        ("Sr. Engineer", "a city in Texas", ["role", "location"]),
        ("Senior Staff Engineer", "any metro near Chicago", ["role", "location"]),
        ("UX Designer", "Kansas City", []),
        ("Product Designer", "City of London", []),
        ("Civil Engineer", "Salt Lake City", []),
        ("Database Administrator", "a nearby town in Oregon", ["location"]),
        ("Financial Analyst", "an unidentified metro", ["location"]),
        ("Registered Nurse", "the entire state of Texas", []),
        ("Sales Associate", "the state of Texas", ["location"]),
        ("I am not sure", "I don’t know", ["role", "location"]),
        ("I’m not sure", "Germany", ["role", "location"]),
        ("Chief of Staff", "France nationwide", []),
        ("Finance Manager", "Lyon, France", []),
    ],
)
def test_specific_role_and_geography(role: str, location: str, keys: list[QuestionKey]) -> None:
    request = HiringRequest(role=role, location=location)
    assert [item.key for item in questions_for(request)] == keys


def test_partial_and_vague_answers_preserve_named_scope() -> None:
    request = HiringRequest(role="Sr. Analyst", location="a town in Ontario")
    request = apply_answer(request, "role", "Not sure")
    request = apply_answer(request, "location", "Not sure")
    request = apply_answer(request, "role", "Business")
    request = apply_answer(request, "location", "province-wide")
    assert questions_for(request) == []
    assert search_role(request) == (["Business Analyst"], "senior")
    assert geography(request.location) == "Ontario"


def test_reviewer_can_supply_a_different_level_and_title() -> None:
    request = HiringRequest(role="Senior Engineer", location="Austin")
    request = apply_answer(request, "role", "Junior Data Scientist")
    assert search_role(request) == (["Data Scientist"], "junior")
    assert questions_for(request) == []


@pytest.mark.parametrize(
    ("original", "answer", "resolved"),
    [
        ("Senior Developer", "Python", "Python Developer"),
        ("Engineer", "Robotics", "Robotics Engineer"),
        ("Designer", "brand", "Brand Designer"),
        ("Engineer", "Accountant", "Accountant"),
    ],
)
def test_one_word_discipline_or_replacement_occupation(original: str, answer: str, resolved: str) -> None:
    request = apply_answer(HiringRequest(role=original, location="Barcelona"), "role", answer)
    titles, level = search_role(request)
    assert titles[0] == resolved and level == ("senior" if original.startswith("Senior") else "")
