from scripts.readme_numbers import README, fill


def test_the_numbers_in_the_readme_come_from_the_results() -> None:
    """If this fails, run: uv run python -m scripts.readme_numbers"""
    text = README.read_text("utf-8")
    assert fill(text) == text
