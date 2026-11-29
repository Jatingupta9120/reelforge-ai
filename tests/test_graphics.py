from autopilot.graphics import wrap_hook


def test_wrap_hook_rules():
    for text in ["Remote job chahiye to GitHub strong karo", "one two", "a b c d e f g h i j k l m n o p"]:
        lines = wrap_hook(text)
        assert 1 <= len(lines) <= 3
        assert all(1 <= len(l.split()) <= 4 for l in lines)
    assert wrap_hook("Remote job chahiye to GitHub strong karo") == ["Remote job chahiye", "to GitHub strong", "karo"] \
        or all(len(l.split()) >= 2 for l in wrap_hook("Remote job chahiye to GitHub strong karo"))
