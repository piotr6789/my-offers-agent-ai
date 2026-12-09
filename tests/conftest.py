import pytest

from offers_agent import criteria

# Invented values: the owner's real criteria are private and never used by the tests.
TEST_CRITERIA = criteria.Criteria(
    min_hourly_part_time=30,
    min_hourly_full_time=45,
    part_time_bonus=10,
    azure_bonus=3,
    foreign_penalty=10,
    hybrid_penalty=10,
    english_c1_penalty=10,
    hybrid_city_keyword="springfield",
    hybrid_city_name="Springfield",
    max_office_days_per_month=3,
    full_time_stacks=["dotnet", "jvm"],
    python_roles_need_part_time=True,
    gem_rate=100,
    soft_gem_rate=90,
    soft_gem_min_fit=85,
    gem_stacks={"dotnet": ".NET", "jvm": "JVM"},
    top_companies={
        "Acme Labs": ["acme labs", "acmelabs"],
        "Globex": ["globex", "=hq"],
    },
    prompt_text="Test criteria text.",
)


@pytest.fixture(autouse=True)
def _test_criteria():
    criteria.set_current(TEST_CRITERIA)
    yield
    criteria.set_current(None)
