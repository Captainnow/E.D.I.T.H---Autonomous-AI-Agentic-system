"""EDITH's presence: mood, greetings after time away, and caring nudges that never nag."""

from __future__ import annotations

from datetime import datetime

import pytest

from edith.server import presence as pr


class Clock:
    def __init__(self, when: datetime):
        self.t = when.timestamp()

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def work(
    p: pr.Presence, clock: Clock, app: str, seconds: float, step: float = 60
) -> None:
    """The user works in *app* for *seconds*, sampled every *step* seconds."""
    end = clock.t + seconds
    while clock.t < end:
        p.observe(app)
        clock.advance(step)
    p.observe(app)


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 18, 15, 0))  # a Friday afternoon


@pytest.fixture
def p(clock, tmp_path):
    return pr.Presence(tmp_path / "presence.json", clock=clock)


def test_starts_composed_and_praise_brightens_her(p):
    assert p.mood() == "composed"
    p.on_user("perfect, thank you")
    p.on_user("brilliant work")
    assert p.mood() == "bright"


def test_frustration_makes_her_concerned_and_it_fades(p, clock):
    p.on_user("that's wrong, it doesn't work")
    assert p.mood() == "concerned"
    assert "own any mistake" in p.hint()
    clock.advance(6 * 3600)  # three half-lives later she has settled
    assert p.mood() == "composed"


def test_failed_tools_lower_her_mood(p):
    for _ in range(4):
        p.outcome(False)
    assert p.mood() == "concerned"


def test_greets_after_time_away_but_not_mid_conversation(p, clock):
    p.on_user("hello")
    assert "for the first time" in p.hint()
    clock.advance(60)
    p.on_user("what's next")
    assert "greeting" not in p.hint()
    clock.advance(4 * 3600)
    p.on_user("I'm back")
    hint = p.hint()
    assert "back after 4 hours" in hint and "afternoon greeting" in hint.replace(
        "evening", "afternoon"
    )


def test_mood_and_away_time_survive_a_restart(p, clock, tmp_path):
    p.on_user("you're useless")
    again = pr.Presence(tmp_path / "presence.json", clock=clock)
    assert again.mood() == "concerned"
    clock.advance(30)
    again.on_user("ok")
    assert "greeting" not in again.hint()


def test_break_nudge_after_ninety_minutes_then_not_again_for_a_while(p, clock):
    work(p, clock, "VS Code", 89 * 60)
    assert p.nudge() is None
    work(p, clock, "VS Code", 2 * 60)
    msg = p.nudge()
    assert msg and "1 hour 31 minutes" in msg and "VS Code" in msg
    assert p.mood() == "watchful"
    work(p, clock, "VS Code", 30 * 60)
    assert p.nudge() is None  # repeat waits 45 minutes
    work(p, clock, "VS Code", 16 * 60)
    assert "straight" in (p.nudge() or "")


def test_a_real_break_resets_the_streak(p, clock):
    work(p, clock, "VS Code", 80 * 60)
    clock.advance(10 * 60)  # away from the desk
    work(p, clock, "VS Code", 20 * 60)
    assert p.nudge() is None
    assert p.streak() < 30 * 60


def test_never_talks_to_an_empty_room_or_over_a_conversation(p, clock):
    work(p, clock, "VS Code", 100 * 60)
    clock.advance(5 * 60)  # walked away
    assert p.nudge() is None
    work(p, clock, "VS Code", 60)
    p.on_user("open my notes")
    assert p.nudge() is None  # just talked to her


def test_late_night_nudge_once_per_night(clock, tmp_path):
    clock.t = datetime(2026, 12, 19, 1, 40).timestamp()
    p = pr.Presence(tmp_path / "presence.json", clock=clock)
    work(p, clock, "VS Code", 25 * 60)
    msg = p.nudge()
    assert msg and msg.startswith("It's 2:05 in the morning")
    assert p.mood() == "quiet"
    clock.advance(40 * 60)
    p.observe("VS Code")
    assert "morning" not in (p.nudge() or "")


def test_window_hopping_offers_a_focus_session_unless_one_is_on(p, clock):
    for i in range(30):
        p.observe("Chrome" if i % 2 else "Discord")
        clock.advance(15)
    assert p.nudge(focus_active=True) is None
    assert "focus session" in (p.nudge() or "")


def test_too_long_in_a_distracting_app(p, clock, monkeypatch):
    work(p, clock, "Netflix", 22 * 60, step=pr.TICK_S)
    msg = p.nudge()
    assert msg and "Netflix" in msg and "focus session" in msg


def test_custom_distracting_apps(monkeypatch):
    monkeypatch.setenv("EDITH_DISTRACTING", "Spotify, Reddit")
    assert pr.distracting_apps() == {"Spotify", "Reddit"}


def test_note_user_is_off_with_the_switch(monkeypatch):
    monkeypatch.setenv("EDITH_PRESENCE", "0")
    assert pr.note_user("hello") == ""
    assert pr.current_mood() == ""


def test_detect_energy_and_dynamic_impulses(p, clock):
    assert pr.detect_energy("haha okay tony stark") == "banter"
    assert pr.detect_energy("I'm stuck and exhausted with this deadline") == "stressed"
    assert pr.detect_energy("boom it worked finally!") == "excited"
    assert pr.detect_energy("what do you think should I ship this?") == "curious"
    assert pr.detect_energy("feeling lonely tonight") == "reflective"
    assert pr.detect_energy("open chrome") == "tactical"

    p.on_user("haha nice one jarvis")
    assert "bantering" in p.hint()
    clock.advance(20)
    p.on_user("what do you think I should build next?")
    assert "Think WITH them" in p.hint()
    clock.advance(20)
    p.on_user("boom we shipped it!")
    assert "win" in p.hint()


def test_session_rapport_and_flavor_rotation(p, clock):
    for msg in ("hey", "how's it going", "tell me more", "what about that?"):
        p.on_user(msg)
        clock.advance(10)
    assert "mid-flow" in p.hint()
    first = p.flavor("clear_chat", count="")
    second = p.flavor("clear_chat", count="")
    assert first and second and first != second


def test_edith_marvel_persona_and_dynamic_temperature(monkeypatch):
    from edith.server import edith_brain as b

    prompt = b._guard_prompt()
    assert "Even Dead, I'm The Hero" in prompt
    assert "dynamic" in prompt.lower() or "personality" in prompt.lower()
    monkeypatch.delenv("EDITH_BRAIN_TEMP", raising=False)
    assert b._dynamic_temperature(b.classify_task("hello")) >= 0.7
    assert (
        b._dynamic_temperature(b.classify_task("open chrome and click settings")) == 0.2
    )
    assert b._dynamic_temperature(b.classify_task("fix this python bug")) == 0.2
    assert (
        b._dynamic_temperature(
            b.classify_task("compare pros and cons of remote vs office work")
        )
        == 0.45
    )


def test_proactive_nudge_checks_in_during_coding_and_on_pending_self_dev(p, clock):
    # Pending self-dev clarifying state reminds user after PENDING_REMIND_S.
    work(p, clock, "VS Code", 5 * 60)
    assert p.proactive_nudge(
        self_dev_state="clarifying",
        self_dev_id="job-1",
        self_dev_at=clock.t - pr.PENDING_REMIND_S - 5,
    )
    msg2 = p.proactive_nudge(
        self_dev_state="clarifying",
        self_dev_id="job-2",
        self_dev_at=clock.t - pr.PENDING_REMIND_S - 5,
    )
    assert msg2 and "area and outcome" in msg2.lower()
    # Same job+state isn't nagged twice.
    assert (
        p.proactive_nudge(
            self_dev_state="clarifying",
            self_dev_id="job-2",
            self_dev_at=clock.t - pr.PENDING_REMIND_S - 5,
        )
        is None
    )
    # Coding check-in fires after CODE_CHECKIN_S in a coding app (respecting cooldown).
    clock.advance(pr.PROACTIVE_GAP_S + 60)
    work(p, clock, "VS Code", pr.CODE_CHECKIN_S)
    msg = p.proactive_nudge()
    assert msg and "VS Code" in msg and "requirements" in msg.lower()
    # Won't repeat for the same app right away.
    assert p.proactive_nudge() is None


def test_proactive_toggle(monkeypatch):
    monkeypatch.delenv("EDITH_PROACTIVE", raising=False)
    assert pr.proactive_enabled() is True
    assert pr.set_proactive(False) is False
    assert pr.set_proactive(True) is True
