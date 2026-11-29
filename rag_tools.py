"""학습 자료의 절을 보존하고 학년·단원 범위 안에서 문장 근거를 검색한다."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

import config


SECTION = re.compile(r"###\s+(\d+\.\d+)\s+(.+)")
SPACE = re.compile(r"\s+")
FRACTION = re.compile(r"(?<![\d/])([0-9]{1,3})\s*/\s*([0-9]{1,3})(?![\d/])")
MAX_GUIDE_BYTES = 128 * 1024
UNSUPPORTED_OPERATIONS = ("통분", "약분", "덧셈", "뺄셈", "곱셈", "나눗셈", "더하는법", "빼는법", "백분율")
EQUIVALENCE_CUES = ("같은크기", "크기가같", "크기가똑같", "크기가왜같", "크기는같")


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
    example: str
    hint: str
    misconception: str

    def evidence(self) -> dict:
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
            "grade": list(self.grades),
            "excerpt": self.fact,
            "example": self.example,
            "hint": self.hint,
            "misconception": self.misconception,
        }


def split_articles(path: Path) -> tuple[Article, ...]:
    """조항 헤더로 분할하고 원문 줄 범위와 판본을 연결한다."""
    title = version = doc_id = ""
    articles = []
    heading = None
    values = {}
    end_line = 0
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
        if any(not values.get(key) for key in required):
            raise ValueError(f"{section}절의 필수 필드가 비어 있습니다.")
        grades = tuple(int(value) for value in values["대상 학년"].split(","))
        if not set(grades).issubset(config.SUPPORTED_GRADES):
            raise ValueError(f"{section}절의 학년이 지원 범위를 벗어났습니다.")
        articles.append(Article(doc_id, title, version, source, section, section_name, start, end_line,
                                values["단원 ID"], grades,
                                tuple(normalize(alias) for alias in values["검색어"].split("|") if alias.strip()),
                                values["핵심"], values["생활 예"], values["한 단계 힌트"], values["오개념"]))

    with path.open(encoding="utf-8") as stream:
        for line_no, raw in enumerate(stream, start=1):
            line = raw.strip()
            if not line:
                continue
            match = SECTION.fullmatch(line)
            if match:
                append_current()
                heading = (line_no, *match.groups())
                values.clear()
            elif heading:
                field, sep, value = line.partition(":")
                if sep:
                    values[field.strip()] = value.strip()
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
    return tuple(articles)


@lru_cache(maxsize=1)
def build_store(path: Path, modified_ns: int, byte_count: int) -> tuple[Article, ...]:
    """파일 판본 변경에는 새 인덱스를 만들고 한 판본만 메모리에 유지한다."""
    if byte_count > MAX_GUIDE_BYTES:
        raise ValueError("학습 자료가 시제품의 인덱스 한도를 넘었습니다.")
    articles = split_articles(path)
    final_stat = path.stat()
    if (final_stat.st_mtime_ns, final_stat.st_size) != (modified_ns, byte_count):
        raise OSError("색인 중 학습 자료가 변경되었습니다.")
    return articles


def find_fraction_pairs(query: str) -> tuple[tuple[int, int], ...]:
    normalized = unicodedata.normalize("NFKC", query).replace("⁄", "/")
    return tuple((int(m[1]), int(m[2])) for m in FRACTION.finditer(normalized))


def comparison_topic(query: str, normalized: str) -> str | None:
    pairs = find_fraction_pairs(query)
    if len(pairs) != 2 or not all(d > 0 for _, d in pairs):
        return None
    if any(token in normalized for token in EQUIVALENCE_CUES):
        return "equivalent"
    if not any(token in normalized for token in ("비교", "더커", "더큰", "더작", "더적", "어느쪽", "뭐가커", "뭐가작")):
        return None
    (first_n, first_d), (second_n, second_d) = pairs
    if first_d == second_d:
        return "same_denominator"
    if first_n == second_n:
        return "same_numerator"
    return None


def search_policy(query: str, grade: int, path: Path = config.DOC_FILE) -> tuple[str | None, list[dict]]:
    """색인의 단원 별칭과 비교 조건으로 매칭하고 학년·단원을 적용해 실제 근거를 반환한다."""
    stat = path.stat()
    articles = build_store(path, stat.st_mtime_ns, stat.st_size)
    normalized = normalize(query)
    if any(operation in normalized for operation in UNSUPPORTED_OPERATIONS):
        return None, []
    derived_topic = comparison_topic(query, normalized)
    matches = []
    for article in articles:
        score = max((len(alias) for alias in article.aliases if alias in normalized), default=0)
        if article.topic == derived_topic:
            score += 32
        if score:
            matches.append((score, article))
    if not matches:
        return None, []
    matches.sort(key=lambda match: match[0], reverse=True)
    topic = matches[0][1].topic
    evidence = [article.evidence() for _, article in matches if article.topic == topic and grade in article.grades]
    return topic, evidence[:config.TOP_K]
