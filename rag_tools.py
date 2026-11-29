"""학습 자료의 절을 보존하고 학년·단원 범위 안에서 문장 근거를 검색한다."""

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
import unicodedata

import config


SECTION = re.compile(r"###\s+(\d+\.\d+)\s+(.+)")
SPACE = re.compile(r"\s+")
FRACTION = re.compile(r"(?<![\d/.])(?:(?P<n>[−+\-]?\s*[0-9]+)\s*/\s*(?P<d>[−+\-]?\s*[0-9]+)|"
                      r"(?P<kd>[−+\-]?\s*[0-9]+)\s*분의\s*(?P<kn>[−+\-]?\s*[0-9]+))(?![\d/.])")
FRACTION_LIKE = re.compile(r"[0-9]\s*/|/\s*[0-9]|[0-9]\s*분의")
ARITHMETIC = re.compile(r"[0-9]\s*(?:[+\-−×÷*]|[xX])\s*[0-9]")
MIXED_NUMBER = re.compile(r"(?<![0-9/.])[0-9]+(?:\s+|\s*과\s*)[0-9]+\s*(?:/|분의)\s*[0-9]+")
TARGET_DENOMINATOR = re.compile(r"(?:분모|아래숫자)(?:가|를)?([0-9]+)(?:인|으로|로)")
MAX_GUIDE_BYTES = 128 * 1024
MAX_OPERAND = 999
UNSUPPORTED_OPERATIONS = ("통분", "약분", "덧셈", "뺄셈", "곱셈", "나눗셈", "더하는법", "빼는법",
                          "백분율", "가분수로", "소수로바꾸")
EQUIVALENCE_CUES = ("같은크기", "크기가같", "크기가똑같", "크기가왜같", "크기는같", "크기가같은지",
                    "같은값", "값이같", "똑같은값", "크기가같니", "둘이같", "둘이똑같")
COMPARISON_CUES = ("비교", "더커", "더큰", "더작", "더적", "어느쪽", "어떤게커", "어떤게작",
                   "뭐가커", "뭐가작", "큰순서", "작은순서", "큰분수", "작은분수", "크기순", "큰것부터", "작은것부터")


def normalize(text: str) -> str:
    return SPACE.sub("", unicodedata.normalize("NFKC", text).casefold()).replace("⁄", "/")


@dataclass(frozen=True, slots=True)
class Article:
    document_id: str
    title: str
    version: str
    path: str
    section: str
    section_name: str
    start_line: int
    end_line: int
    topic: str
    grades: tuple[int, ...]
    aliases: tuple[str, ...]
    fact: str
    fact_line: int
    example: str
    hint: str
    misconception: str

    def evidence(self, source_hash: str) -> dict:
        return {
            "document_id": self.document_id,
            "title": self.title,
            "version": self.version,
            "path": self.path,
            "section": self.section,
            "section_name": self.section_name,
            "reference": f"{self.title} {self.section}절",
            "line_start": self.start_line,
            "line_end": self.end_line,
            "excerpt_line": self.fact_line,
            "source_sha256": source_hash,
            "topic": self.topic,
            "grade": list(self.grades),
            "excerpt": self.fact,
            "example": self.example,
            "hint": self.hint,
            "misconception": self.misconception,
        }


def split_articles(path: Path) -> tuple[tuple[Article, ...], str]:
    """조항 헤더로 분할하고 원문 줄 범위와 판본을 연결한다."""
    title = version = doc_id = ""
    articles = []
    heading = None
    values = {}
    end_line = 0
    fact_line = None
    digest = sha256()
    scanned = 0
    try:
        source = path.relative_to(config.ROOT).as_posix()
    except ValueError:
        source = path.name

    def append_current():
        if heading is None:
            return
        start, section, section_name = heading
        if not title or not version or not doc_id:
            raise ValueError("학습 자료의 제목, 판본 및 문서 ID가 필요합니다.")
        required = ("단원 ID", "대상 학년", "검색어", "핵심", "생활 예", "한 단계 힌트", "오개념")
        if fact_line is None or any(not values.get(key) for key in required):
            raise ValueError(f"{section}절의 필수 필드가 비어 있습니다.")
        grades = tuple(int(value) for value in values["대상 학년"].split(","))
        if not set(grades).issubset(config.SUPPORTED_GRADES):
            raise ValueError(f"{section}절의 학년이 지원 범위를 벗어났습니다.")
        articles.append(Article(doc_id, title, version, source, section, section_name, start, end_line,
                                values["단원 ID"], grades,
                                tuple(normalize(alias) for alias in values["검색어"].split("|") if alias.strip()),
                                values["핵심"], fact_line, values["생활 예"], values["한 단계 힌트"], values["오개념"]))

    with path.open("rb") as stream:
        for line_no, raw in enumerate(iter(lambda: stream.readline(MAX_GUIDE_BYTES + 1), b""), start=1):
            scanned += len(raw)
            if scanned > MAX_GUIDE_BYTES:
                raise ValueError("학습 자료가 시제품의 인덱스 한도를 넘었습니다.")
            digest.update(raw)
            line = raw.decode("utf-8-sig" if line_no == 1 else "utf-8").strip()
            if not line:
                continue
            match = SECTION.fullmatch(line)
            if match:
                append_current()
                heading = (line_no, *match.groups())
                values.clear()
                fact_line = None
            elif heading:
                field, sep, value = line.partition(":")
                if sep:
                    field = field.strip()
                    if field in values:
                        raise ValueError(f"{heading[1]}절에 중복된 학습 자료 필드가 있습니다.")
                    values[field] = value.strip()
                    if field == "핵심":
                        fact_line = line_no
            elif line.startswith("# "):
                title = line[2:]
            elif line.startswith("판본:"):
                version = line.partition(":")[2].strip()
            elif line.startswith("문서 ID:"):
                doc_id = line.partition(":")[2].strip()
            end_line = line_no
        append_current()
    if not articles or len({article.section for article in articles}) != len(articles):
        raise ValueError("학습 자료에 고유한 절 번호가 필요합니다.")
    return tuple(articles), digest.hexdigest()


def file_revision(path: Path) -> tuple[int, ...]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino


@lru_cache(maxsize=1)
def build_store(path: Path, revision: tuple[int, ...]) -> tuple[tuple[Article, ...], str]:
    """파일 판본 변경에는 새 인덱스를 만들고 한 판본만 메모리에 유지한다."""
    if revision[0] > MAX_GUIDE_BYTES:
        raise ValueError("학습 자료가 시제품의 인덱스 한도를 넘었습니다.")
    index = split_articles(path)
    if file_revision(path) != revision:
        raise OSError("색인 중 학습 자료가 변경되었습니다.")
    return index


def find_fraction_pairs(query: str) -> tuple[tuple[int, int], ...]:
    normalized = unicodedata.normalize("NFKC", query).replace("⁄", "/").replace("−", "-")
    return tuple(
        (int(SPACE.sub("", match["n"] or match["kn"])), int(SPACE.sub("", match["d"] or match["kd"])))
        for match in FRACTION.finditer(normalized)
    )


def target_denominator(query: str) -> int | None:
    match = TARGET_DENOMINATOR.search(normalize(query))
    return int(match[1]) if match else None


def comparison_topic(pairs: tuple[tuple[int, int], ...], normalized: str) -> str | None:
    if len(pairs) in (1, 2) and any(token in normalized for token in EQUIVALENCE_CUES):
        return "equivalent"
    if len(pairs) < 2 or not any(token in normalized for token in COMPARISON_CUES):
        return None
    first_n, first_d = pairs[0]
    if all(denominator == first_d for _, denominator in pairs):
        return "same_denominator"
    if all(numerator == first_n for numerator, _ in pairs):
        return "same_numerator"
    return None


@dataclass(frozen=True, slots=True)
class Retrieval:
    topic: str | None = None
    numbers: tuple[tuple[int, int], ...] = ()
    sources: tuple[dict, ...] = ()
    error: str = ""


def retrieve(query: str, grade: int, path: Path = config.DOC_FILE) -> Retrieval:
    """별칭으로 의도를 구분하고, 확인된 학년·단원에서 근거를 제한해 반환한다."""
    articles, source_hash = build_store(path, file_revision(path))
    normalized = normalize(query)
    if any(operation in normalized for operation in UNSUPPORTED_OPERATIONS) or ARITHMETIC.search(normalized):
        return Retrieval(error="no_evidence")
    normalized_numbers = unicodedata.normalize("NFKC", query).replace("⁄", "/")
    if MIXED_NUMBER.search(normalized_numbers):
        return Retrieval(error="outside_fraction_scope")
    pairs = find_fraction_pairs(query)
    if FRACTION_LIKE.search(FRACTION.sub("", normalized)) or any(d == 0 for _, d in pairs):
        return Retrieval(error="invalid_fraction")
    if any(not 0 <= n <= MAX_OPERAND or not 0 < d <= MAX_OPERAND for n, d in pairs):
        return Retrieval(error="outside_fraction_scope")
    matched_topics = {
        article.topic for article in articles if any(alias in normalized for alias in article.aliases)
    }
    if len(matched_topics) > 1:
        return Retrieval(error="ambiguous_topic")
    topic = next(iter(matched_topics), None) or comparison_topic(pairs, normalized)
    if not topic:
        return Retrieval(error="no_evidence")

    if pairs:
        if topic in ("meaning", "number_line", "improper_mixed") and len(pairs) != 1:
            return Retrieval(topic, error="fraction_mismatch")
        if topic in ("same_denominator", "same_numerator"):
            index = 1 if topic == "same_denominator" else 0
            if not 2 <= len(pairs) <= 6 or len({pair[index] for pair in pairs}) != 1:
                return Retrieval(topic, error="fraction_mismatch")
        if topic == "equivalent" and len(pairs) > 2:
            return Retrieval(topic, error="fraction_mismatch")
        if topic == "equivalent" and len(pairs) == 1:
            target = target_denominator(query)
            if target == 0:
                return Retrieval(topic, error="invalid_fraction")
            if target is not None and target > MAX_OPERAND:
                return Retrieval(topic, error="outside_fraction_scope")
    documents = tuple(article.evidence(source_hash) for article in articles if article.topic == topic and grade in article.grades)
    return Retrieval(topic, pairs, documents[:config.TOP_K], "" if documents else "grade_filtered")


def search_policy(query: str, grade: int, path: Path = config.DOC_FILE) -> tuple[str | None, list[dict]]:
    """문서 검색 결과를 간단한 단원·근거 목록으로 확인한다."""
    result = retrieve(query, grade, path)
    return result.topic, list(result.sources)
