from pathlib import Path

_DIR = Path(__file__).parent


def load(name: str, **values) -> str:
    text = (_DIR / f"{name}.md").read_text(encoding="utf-8")
    return text.format(**values) if values else text
