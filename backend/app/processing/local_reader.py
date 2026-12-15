"""Basic on-server reading of a policy, for users who have not turned on AI analysis.

Pure regex/keyword heuristics (the same rules the offline provider uses): insurer, policy number, dates, premium,
sum insured and a few cover details. Nothing leaves our servers. The user checks the values on the verify screen,
and can ask for the full AI reading later (POST /policies/{id}/analyse) once they give AI consent.
"""

from typing import Any

from app.ai.providers.mock import MockProvider


def read_locally(text: str) -> dict[str, Any]:
    return MockProvider().complete_json("extract", "", "", context={"text": text})
