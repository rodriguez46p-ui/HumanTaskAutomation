from automation_agent.planner import RuleBasedPlanner, Risk


def test_unrecognized_instruction_produces_comment_only_plan():
    plan = RuleBasedPlanner().plan("teleport the keyboard to mars")
    assert len(plan.steps) == 1
    assert plan.steps[0].action == "comment"


def test_calculator_plan_is_pywinauto_targeted():
    plan = RuleBasedPlanner().plan("Open Calculator and compute 12*3")
    assert plan.require_backend == "pywinauto"
    actions = [s.action for s in plan.steps]
    assert "open_app" in actions
    assert actions.count("find_and_click") >= 4  # digits + operator + equals
    assert plan.max_risk() == Risk.MODERATE


def test_search_plan_is_playwright_targeted():
    plan = RuleBasedPlanner().plan("Search for prompt caching in chrome")
    assert plan.require_backend == "playwright"
    assert any(s.action == "open_url" for s in plan.steps)
    assert any(s.action == "type" for s in plan.steps)


def test_open_url_is_recognized_as_browser_task():
    plan = RuleBasedPlanner().plan("open https://example.com")
    assert plan.steps[0].action == "open_url"
    assert plan.steps[0].risk == Risk.MODERATE


def test_open_app_is_recognized_as_desktop_task():
    plan = RuleBasedPlanner().plan("Open notepad")
    assert plan.steps[0].action == "open_app"
