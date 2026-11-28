"""Guess a book's language from its text with stopword counts (no dependencies)."""
import re
from collections import Counter
from typing import Optional

# Frequent function words; each list favours words that are rare in the others.
STOPWORDS: dict[str, frozenset[str]] = {
    "en": frozenset("the and of to is that it with for was as his on are be this have from "
                    "not which by they but what were been their would".split()),
    "pt": frozenset("não uma ao dos das mais mas foi pela pelo são também isso você ele ela "
                    "já então há às muito seu sua nas nós e um o do da os no na".split()),
    "es": frozenset("el los las del y es pero más fue muy hay sin sobre su sus también "
                    "cuando ya todo ser un".split()),
    "fr": frozenset("le les des est une et il pas qui dans du au ce sur avec pour sont ou "
                    "je nous vous elle était cette aux été".split()),
    "de": frozenset("der die und das ist nicht ein eine zu den von mit sich auf für im dem "
                    "auch wird war sie wie oder aber nach bei".split()),
    "it": frozenset("il di della è non per sono gli nel alla anche più questo ma ha lo dei "
                    "delle essere perché".split()),
    "nl": frozenset("het een van dat niet op zijn met voor hij ook maar aan er wordt bij "
                    "worden naar zich deze heeft".split()),
}

MIN_HITS = 20          # stopwords needed before trusting any guess
MIN_MARGIN = 1.25      # best language must beat the runner-up by this factor
_WORD = re.compile(r"[^\W\d_]+")


def detect_language(text: str, max_chars: int = 200_000) -> Optional[str]:
    """ISO 639-1 code of the most likely language, or None when unsure."""
    words = Counter(w.lower() for w in _WORD.findall(text[:max_chars]))
    scores = sorted(
        ((sum(words[w] for w in stopwords), lang) for lang, stopwords in STOPWORDS.items()),
        reverse=True,
    )
    (best, lang), (runner_up, _) = scores[0], scores[1]
    if best < MIN_HITS or best < runner_up * MIN_MARGIN:
        return None
    return lang
