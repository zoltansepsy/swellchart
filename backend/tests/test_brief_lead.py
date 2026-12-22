"""The model's opening: what it is asked, checked and refused."""

from __future__ import annotations

import pytest

from swellchart.copilot.brief.facts import (
    ChangeFact,
    CountFacts,
    CountRef,
    Lead,
    facts_text,
)
from swellchart.copilot.brief.lead import MAX_TOKENS, ModelLeadWriter, problems
from swellchart.copilot.model import (
    ModelUnavailableError,
    TurnDeadlineError,
    Usage,
)
from swellchart.copilot.numbers import NumberPool, extract
from swellchart.domain import BriefLeadStatus, Degree, Direction, Pattern, Timeframe
from swellchart.settings import AnalysisSettings, CopilotSettings
from swellchart.waves import notation
from tests.brief_fakes import BAR, D1, H4, brief_world
from tests.copilot_fakes import FakeModel, text_reply
from tests.data_fakes import BINANCE

CLEAN = "The daily top count still points up, while the 4h count, wave (3), has turned down."


def facts() -> CountFacts:
    w = brief_world()
    return w.builder().counts(BINANCE, BAR, AnalysisSettings(), BAR).facts


def write(*replies: object) -> tuple[Lead, FakeModel]:
    model = FakeModel(replies)  # type: ignore[arg-type]
    lead = ModelLeadWriter(model, lambda: CopilotSettings(model="claude-test")).write(facts(), BAR)
    return lead, model


@pytest.mark.parametrize("degree", list(Degree))
@pytest.mark.parametrize("pattern", list(Pattern))
def test_the_facts_hold_no_figure(degree: Degree, pattern: Pattern) -> None:
    base = facts()
    labels = [notation.label(raw, degree) for raw in ("1", "2", "3", "4", "5", "A", "C", "Y")]
    lower = notation.lower_degree(degree)
    positions = [f"wave {w} in progress" for w in labels]
    positions.append(f"wave {notation.label('3', lower)} of {labels[2]} in progress")
    positions.append(f"{pattern.value.replace('_', ' ')} complete")
    for position in positions:
        count = base.counts[0].model_copy(update={"pattern": pattern, "position": position})
        before = CountRef(
            scenario_id="btc-1d-000001",
            pattern=pattern,
            direction=Direction.UP,
            position=position,
        )
        changes = (
            ChangeFact(timeframe=D1, kind="new_top", before=before, before_rank=2),
            ChangeFact(timeframe=H4, kind="moved", before=before),
        )
        text = facts_text(base.model_copy(update={"counts": (count,), "changes": changes}))
        assert extract(text, year=2026) == [], text
        assert position in text


def test_the_request_has_no_tools_and_low_effort() -> None:
    lead, model = write(text_reply(CLEAN, usage=Usage(700, 200, 50, 10)))
    assert lead == Lead(BriefLeadStatus.WRITTEN, CLEAN, "claude-opus-5-5", 760, 200)
    [request] = model.requests
    assert (request.model, request.effort, request.tool_choice) == ("claude-test", "low", "none")
    assert request.tools == ()
    assert request.max_tokens == MAX_TOKENS
    content = request.messages[0]["content"]
    assert "104" not in content
    assert "1d: impulse up" in content


@pytest.mark.parametrize("bad", ["above 104,250 now", "up 3% on the day", "a setup of 2.5R"])
def test_a_figure_gets_one_regeneration_that_names_it(bad: str) -> None:
    first = text_reply(f"The daily count points up, {bad}.")
    lead, model = write(first, text_reply(CLEAN))
    assert (lead.status, lead.text) == (BriefLeadStatus.WRITTEN, CLEAN)
    again = model.requests[1].messages
    assert again[1] == {"role": "assistant", "content": first.content}
    assert "figure" in again[2]["content"]


def test_twice_bad_is_rejected_with_no_text() -> None:
    reply = text_reply("Up 3%.", usage=Usage(10, 5))
    lead, model = write(reply, reply)
    assert (lead.status, lead.text) == (BriefLeadStatus.REJECTED, None)
    assert (lead.input_tokens, lead.output_tokens) == (20, 10)
    assert len(model.requests) == 2


@pytest.mark.parametrize(
    "bad",
    [
        "The probability favours up.",
        "Guaranteed upside.",
        "Traders may buy here.",
        "The **daily** count points up.",
        "x" * 321,
    ],
)
def test_wording_and_length_are_refused(bad: str) -> None:
    lead, _ = write(text_reply(bad), text_reply(bad))
    assert lead.status is BriefLeadStatus.REJECTED


def test_timeframes_and_wave_labels_pass() -> None:
    lead, _ = write(text_reply("The 4h count is in wave (3) and the 1d count agrees."))
    assert lead.status is BriefLeadStatus.WRITTEN


@pytest.mark.parametrize(
    "reply",
    [
        TurnDeadlineError(Usage(3, 1)),
        ModelUnavailableError(503, "busy", Usage(3, 1)),
        text_reply("I cannot.", stop="refusal"),
        text_reply("Cut off", stop="max_tokens"),
        text_reply("   "),
    ],
)
def test_a_model_that_does_not_answer_gives_no_opening(reply: object) -> None:
    lead, _ = write(reply)
    assert (lead.status, lead.text) == (BriefLeadStatus.FAILED, None)


def test_the_timeframe_order_is_highest_first() -> None:
    text = facts_text(facts())
    assert text.index(f"- {Timeframe.D1.value}:") < text.index(f"- {Timeframe.H4.value}:")


@pytest.mark.parametrize(
    "bad",
    [
        "Consider selling here.",
        "A good time for buying the dip.",
        "Going long looks fine here.",
        "Keep holding your position.",
        "Take profits now.",
        "We promise higher prices.",
        "It is improbable that the daily count turns.",
        "The daily count has a 62 likelihood.",
        "Up ٣٪ today.",
        "Up ½ since yesterday.",
        "Details at https://example.com/x today.",
        "Ask t.me/somebot about the daily count.",
        "Ask @somebot about the daily count.",
        "The sell-off paused.",
        "Shorting the 4h count looks attractive.",
        "Gains of sixty percent are possible.",
        "Wave 3 targets sit near ９５ thousand.",
        "In wave 3, up 3.5% since a day ago.",
        "The count is ² times stronger.",
    ],
)
def test_advice_figures_and_links_are_refused(bad: str) -> None:
    assert problems(bad, NumberPool(), 2026), bad


@pytest.mark.parametrize(
    "fine",
    [
        "The 4h count has turned down while the daily count still points up.",
        "Wave (3) is in progress on the 1d and wave ③ on the weekly.",
        "The 15m count is in wave c; the 1h count agrees.",
        "Relative likelihood ranks the counts, and the leading 1d count changed since a day ago.",
        "The four-hour count disagrees with the daily one.",
        "In the 1w count, wave 3 of (3) is in progress.",
        "The zigzag is complete and the next move points up.",
        "A short-lived turn on the 15-minute count leaves higher timeframes unchanged.",
        "The 4-hour count moved from wave 4 to wave 5.",
        "No timeframe changed its leading count since a day ago.",
        "Shorter timeframes point down, longer ones point up.",
        "The 1d and 4h counts agree, e.g. both are in wave (5).",
        "Waves 3 and 5 of the daily impulse are up.",
        "The daily count stays in wave Ⓒ, longer than a day ago.",
    ],
)
def test_harmless_wording_passes(fine: str) -> None:
    assert problems(fine, NumberPool(), 2026) == []


def test_both_calls_share_one_deadline() -> None:
    now = [100.0]

    def clock() -> float:
        now[0] += 7.0
        return now[0]

    model = FakeModel([text_reply("Up 3%."), text_reply(CLEAN)])
    ModelLeadWriter(model, CopilotSettings, clock).write(facts(), BAR)
    assert [r.deadline for r in model.requests] == [167.0, 167.0]
