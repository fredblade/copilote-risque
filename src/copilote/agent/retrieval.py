"""BM25 search over the fictional policy documents.

Five short documents do not justify embeddings or a vector database; BM25 is transparent,
offline and testable.
"""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

POLICY_DIR = Path(__file__).parent / "policies"
_STOPWORDS = """
a au aux ce ces d dans de des du en est et il l la le les leur ou par pas pour qu que qui se
sont sur un une
"""
STOPWORDS = frozenset(_STOPWORDS.split())


@dataclass(frozen=True)
class Section:
    section_id: str  # e.g. "POL-02 §1"
    title: str
    text: str


def tokenize(text: str) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(c for c in decomposed if not unicodedata.combining(c))
    # Trimming a final "s" is a crude but sufficient French plural stemmer here.
    words = re.findall(r"[a-z0-9]+", folded)
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if w not in STOPWORDS]


def load_sections(directory: Path = POLICY_DIR) -> list[Section]:
    sections = []
    for path in sorted(directory.glob("*.md")):
        blocks = path.read_text(encoding="utf-8").split("\n## ")
        document = blocks[0].lstrip("# ").strip()
        code = document.split()[0]
        for block in blocks[1:]:
            heading, _, body = block.partition("\n")
            number = heading.split(".")[0]
            sections.append(
                Section(f"{code} §{number}", f"{document} : {heading}", " ".join(body.split()))
            )
    return sections


class PolicyIndex:
    def __init__(self, sections: list[Section] | None = None) -> None:
        self.sections = sections or load_sections()
        self.counts = [Counter(tokenize(f"{s.title} {s.text}")) for s in self.sections]
        self.average = sum(sum(c.values()) for c in self.counts) / len(self.counts)

    def search(self, query: str, limit: int = 3, k1: float = 1.5, b: float = 0.75) -> list[Section]:
        scores = [0.0] * len(self.sections)
        for term in set(tokenize(query)):
            containing = sum(1 for counts in self.counts if term in counts)
            if not containing:
                continue
            idf = math.log(1 + (len(self.counts) - containing + 0.5) / (containing + 0.5))
            for i, counts in enumerate(self.counts):
                frequency = counts[term]
                length = sum(counts.values())
                denominator = frequency + k1 * (1 - b + b * length / self.average)
                scores[i] += idf * frequency * (k1 + 1) / denominator
        ranked = sorted(range(len(scores)), key=lambda i: -scores[i])
        return [self.sections[i] for i in ranked[:limit] if scores[i] > 0]
