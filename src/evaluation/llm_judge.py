"""LLM scoring for reference agreement and retrieved-evidence grounding."""

import json
import re
from typing import Any

from src.rag.llm_provider import LLMProvider


class LLMJudge:
    """Render one example at a time and accept only a valid 1–5 verdict."""

    def __init__(self, config: dict[str, Any], llm_provider: LLMProvider):
        self.prompt_template = config.get("prompt")
        self.llm_provider = llm_provider

    def evaluate(
        self, question: str, answer: str, ground_truth: str
    ) -> tuple[int | None, str]:
        """Score agreement with a reference answer for the saved-results MLflow metric."""
        return self._score(
            "Score answer agreement with the reference from 1 to 5. Return JSON with score and justification.",
            question=question,
            answer=answer,
            ground_truth=ground_truth,
        )

    def evaluate_grounding(
        self, question: str, answer: str, evidence: str
    ) -> tuple[int | None, str]:
        """Score factual support using only the retrieved evidence supplied to the generator."""
        return self._score(
            "Score support from the retrieved evidence from 1 to 5. Return JSON with score and justification.",
            question=question,
            answer=answer,
            evidence=evidence,
        )

    def _score(self, default_rubric: str, **fields: str) -> tuple[int | None, str]:
        template = self.prompt_template or default_rubric
        # Older configs contain a rubric alone. Append any absent inputs, then substitute in
        # one pass so JSON braces and placeholder-like text inside examples stay literal.
        for name in fields:
            if "{" + name + "}" not in template:
                template += f"\n{name.replace('_', ' ').capitalize()}: {{{name}}}"
        pattern = r"\{(" + "|".join(fields) + r")\}"
        prompt = re.sub(pattern, lambda match: fields[match[1]], template)
        response = self.llm_provider.get_completion(prompt)

        # raw_decode also accepts an object surrounded by Markdown fences or explanatory text.
        if isinstance(response, str) and "{" in response:
            try:
                obj, _ = json.JSONDecoder().raw_decode(response[response.index("{") :])
            except ValueError:
                obj = {}
            score = obj.get("score")
            if isinstance(score, str) and score in ("1", "2", "3", "4", "5"):
                score = int(score)
            if type(score) is int and 1 <= score <= 5:
                return score, str(obj.get("justification", ""))
        return None, "Invalid judge score"
