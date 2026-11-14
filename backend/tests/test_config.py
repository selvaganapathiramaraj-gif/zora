"""Settings and their documentation stay in step."""

from pathlib import Path

from app.config import Settings

EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"


def test_env_example_lists_every_setting_with_its_default():
    example = {}
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, value = line.split("=", 1)
            example[key] = value
    defaults = {name.upper(): field.default for name, field in Settings.model_fields.items()}
    assert set(example) == set(defaults)
    assert {k: str(v).lower() for k, v in defaults.items()} == {k: v.lower() for k, v in example.items()}
