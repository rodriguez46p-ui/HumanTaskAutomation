from automation_agent.planner import Risk, Step
from automation_agent.safety import SafetyEvaluator, SafetyPolicy


def _eval(step: Step, policy: SafetyPolicy | None = None) -> tuple[bool, str]:
    policy = policy or SafetyPolicy(confirm_fn=lambda *_: False)
    return SafetyEvaluator(policy).evaluate(step)


def test_safe_step_passes_with_defaults():
    allowed, _ = _eval(Step("a", "type", {"text": "hi"}))
    assert allowed is True


def test_high_risk_step_blocked_unless_allow_destructive():
    step = Step("rm", "open_app", {"name": "format.com"}, risk=Risk.HIGH)
    allowed, reason = _eval(step)
    assert not allowed
    assert "allow_destructive" in reason


def test_high_risk_step_allowed_when_allow_destructive_true():
    step = Step("rm", "open_app", {"name": "cmd.exe"}, risk=Risk.HIGH)
    policy = SafetyPolicy(allow_destructive=True, confirm_fn=lambda *_: True)
    allowed, _ = _eval(step, policy)
    assert allowed is True


def test_app_blocklist_rejects_matching_app():
    step = Step("malware", "open_app", {"name": "mimikatz.exe"})
    policy = SafetyPolicy(app_blocklist=["mimikatz*"], confirm_fn=lambda *_: True)
    allowed, reason = _eval(step, policy)
    assert not allowed
    assert "app_blocklist" in reason


def test_app_allowlist_rejects_non_matching_app():
    step = Step("rogue", "open_app", {"name": "regedit.exe"})
    policy = SafetyPolicy(app_allowlist=["calc.exe", "notepad.exe"], confirm_fn=lambda *_: True)
    allowed, reason = _eval(step, policy)
    assert not allowed
    assert "app_allowlist" in reason


def test_url_blocklist_rejects_payment_hosts():
    step = Step("pay", "open_url", {"url": "https://login.example.com/auth"})
    allowed, reason = _eval(step)  # default policy blocks *login*
    assert not allowed
    assert "url_blocklist" in reason


def test_blocked_actions_are_refused():
    step = Step("danger", "drag", {})
    policy = SafetyPolicy(blocked_actions=["drag"], confirm_fn=lambda *_: True)
    allowed, reason = _eval(step, policy)
    assert not allowed
    assert "blocked_actions" in reason


def test_confirmation_threshold_invokes_confirm_fn():
    decisions: list[bool] = []

    def fake_confirm(reason: str, step: Step) -> bool:
        decisions.append(True)
        return True

    step = Step("moderate", "open_url", {"url": "https://example.com"}, risk=Risk.MODERATE)
    policy = SafetyPolicy(
        url_allowlist=["example.com"],
        require_confirmation_above=Risk.SAFE,
        confirm_fn=fake_confirm,
    )
    allowed, _ = _eval(step, policy)
    assert allowed is True
    assert decisions == [True]
