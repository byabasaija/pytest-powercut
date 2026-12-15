def test_fixture_is_available(powercut):
    calls = []
    powercut.run(scenario=lambda: calls.append("ran"))
    assert calls == ["ran"]
