from types import SimpleNamespace

from offers_agent.models import Offer
from offers_agent.scoring import Assessment, Scorer
from tests.test_scoring import assessment


class FakeMessages:
    def __init__(self, response):
        self.response = response
        self.kwargs = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def make_scorer(tmp_path, response):
    profile = tmp_path / "profile.md"
    profile.write_text("Senior .NET developer", encoding="utf-8")
    scorer = Scorer("test-key", profile, model="claude-haiku-5-5")
    fake = FakeMessages(response)
    scorer._client = SimpleNamespace(messages=fake)
    return scorer, fake


def test_request_shape(tmp_path):
    expected = assessment()
    scorer, fake = make_scorer(tmp_path, SimpleNamespace(stop_reason="end_turn", parsed_output=expected))

    result = scorer.assess(Offer(source="s", external_id="1", url="u", title="Dev", company="Acme"))

    assert result is expected
    kw = fake.kwargs
    assert kw["model"] == "claude-haiku-5-5"
    assert kw["output_format"] is Assessment
    assert kw["output_config"] == {"effort": "low"}
    system = kw["system"][0]
    assert "Senior .NET developer" in system["text"]
    assert system["cache_control"] == {"type": "ephemeral"}
    assert "Title: Dev" in kw["messages"][0]["content"]


def test_refusal_returns_none(tmp_path):
    scorer, _ = make_scorer(tmp_path, SimpleNamespace(stop_reason="refusal", parsed_output=None))
    assert scorer.assess(Offer(source="s", external_id="1", url="u", title="Dev", company="A")) is None
