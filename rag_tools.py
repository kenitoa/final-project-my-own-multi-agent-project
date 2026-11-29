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
TARGET_DENOMINATOR = re.compile(r"(?:분모|아래숫자)(?:가|를|는)?"
                                r"(?P<values>[+−\-]?[0-9]+(?:(?:,|·|과|와|이랑|랑|이나|나|및|또는|그리고)[+−\-]?[0-9]+)*)"
                                r"(?:인|으로|로|이어야|여야|(?=[.!?。！？]|$))"
                                r"(?P<more>(?:것?(?:과|와|,|및|또는|이랑|랑)[+−\-]?[0-9]+인)*)")
UNSUPPORTED_DOMAIN = re.compile(r"(?:소수|일기예보|(?:오늘)?날씨|자연수(?:만|끼리|의(?:덧셈|뺄셈|곱셈|나눗셈|계산|약수|개수)|란|는(?:뭐|무슨|무엇)|가(?:있|몇|어)))"
                                r"(?!(?:점|(?:의)?(?:계산|문제|공부|이야기))?[은는이가을를]?(?:말고|아니고|아닌|빼고))")
DECIMAL_LITERAL = re.compile(r"(?<![0-9./])[0-9]+(?:\.|점)[0-9]+(?![0-9./]|절|쪽|장|항)")
OPERATION_INTENT = re.compile(r"(?:(?P<multiply>곱하(?:면|는|기|고|니|는지)|곱해(?:서|주|줘|봐|도)?|곱한|곱셈)|"
                              r"(?P<divide>나누(?:면|는|기|고|니|는지)|나눠(?:서|주|줘|봐|도)?|나눈|나눴|나눗셈)|"
                              r"덧셈|뺄셈|더하(?:면|는|기|고|니|는지)|더해(?:서|주|줘|봐|도)?|더한|합(?:하면|하는|해|을|은|이|계)|"
                              r"빼(?:면|는|기|다|고|서|줘|주|봐)|뺀|통분|약분|백분율|제곱)"
                              r"(?![은는이가을를]?(?:말고|아니고|빼고))")
REVERSE_CONVERSION = re.compile(r"가분수로(?!말고|아니고|빼고)")
SAME_SCALE = re.compile(r"(?:분자(?:와|랑|하고|·|,)분모|위(?:와|랑|하고)?아래|분모(?:와|랑|하고|·|,)분자)"
                        r"(?:양쪽|모두)?(?:에|에는|를)?(?:각각|의?같은수|똑같은수|같은자연수)(?:(?P<factor>[0-9]+)(?:을|를)?)?"
                        r"(?:에|로|을|를)?$")
PARTITION = re.compile(r"(?:똑같이|같은크기로|[0-9]+(?:조각|칸|등분)(?:으로)?|분모만큼)(?:똑같이)?$")
MAX_GUIDE_BYTES = 128 * 1024
MAX_OPERAND = 999
EQUIVALENCE_CUES = ("같은크기", "크기가같", "크기가똑같", "크기가왜같", "크기는같", "크기가같은지",
                    "같은값", "값이같", "똑같은값", "크기가같니", "둘이같", "둘이똑같")
COMPARISON_CUES = ("비교", "더커", "더큰", "더작", "더적", "어느쪽", "어떤게커", "어떤게작",
                   "뭐가커", "뭐가작", "큰순서", "작은순서", "큰분수", "작은분수", "크기순", "큰것부터", "작은것부터",
                   "더크", "큰지", "작은지", "제일큰", "제일작", "크기는어때", "크기가어떻", "대소", "등호", "부등호", "<", ">", "≤", "≥")
COMPARISON_TOPICS = ("same_denominator", "same_numerator")
COMPARISON_INTENT = re.compile("(?:" + "|".join(map(re.escape, COMPARISON_CUES + EQUIVALENCE_CUES)) + ")"
                               r"(?!(?:하는법|하기)?[은는이가을를]?(?:말고|아니고|빼고|하지말|하지않))")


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


def target_denominators(query: str) -> tuple[int, ...]:
    targets = {}
    for match in TARGET_DENOMINATOR.finditer(normalize(query)):
        for value in re.findall(r"[+−\-]?[0-9]+", match["values"] + match["more"]):
            targets[int(value.replace("−", "-"))] = None
    return tuple(targets)


def outside_topic(text: str) -> str:
    match = UNSUPPORTED_DOMAIN.search(text)
    if match:
        return match.group()
    return "십진소수" if DECIMAL_LITERAL.search(text) else ""


def affirmative_topic(topic: str, normalized: str, pairs: tuple[tuple[int, int], ...]) -> bool:
    if topic in COMPARISON_TOPICS:
        return bool(COMPARISON_INTENT.search(normalized))
    if topic == "number_line":
        return bool(pairs) or any(cue in normalized for cue in ("수직선", "눈금", "몇칸", "점으로표시", "점찍"))
    if topic == "meaning" and "분수가뭐" in normalized:
        return normalized.startswith(("분수가뭐", "도대체분수가뭐", "있잖아분수가뭐")) or any(
            cue in normalized for cue in ("뜻", "분자는뭐", "분모는뭐", "피자조각을분수로", "위숫자와아래숫자")
        )
    return True


def unsupported_operation(text: str, topic: str | None) -> bool:
    if ARITHMETIC.search(text):
        return True
    for match in OPERATION_INTENT.finditer(text):
        start = match.start()
        if match["multiply"] and topic == "equivalent" and SAME_SCALE.search(text, max(0, start - 35), start):
            continue
        if match["divide"] and topic in ("meaning", "number_line") and PARTITION.search(text, max(0, start - 20), start):
            continue
        return True
    return False


def equivalent_factor(normalized: str) -> int | None:
    for match in OPERATION_INTENT.finditer(normalized):
        if match["multiply"]:
            scale = SAME_SCALE.search(normalized, max(0, match.start() - 35), match.start())
            if scale and scale["factor"] is not None:
                return int(scale["factor"])
    return None


def comparison_topic(pairs: tuple[tuple[int, int], ...], normalized: str) -> str | None:
    equal_question = any(token in normalized for token in EQUIVALENCE_CUES)
    if len(pairs) >= 2 and COMPARISON_INTENT.search(normalized):
        first_n, first_d = pairs[0]
        if all(denominator == first_d for _, denominator in pairs):
            return "same_denominator"
        if all(numerator == first_n for numerator, _ in pairs):
            return "same_numerator"
    if len(pairs) in (1, 2) and equal_question:
        return "equivalent"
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
    if outside_topic(normalized) or REVERSE_CONVERSION.search(normalized):
        return Retrieval(error="no_evidence")
    normalized_numbers = unicodedata.normalize("NFKC", query).replace("⁄", "/")
    if MIXED_NUMBER.search(normalized_numbers):
        return Retrieval(error="outside_fraction_scope")
    pairs = find_fraction_pairs(query)
    if FRACTION_LIKE.search(FRACTION.sub("", normalized)) or any(d == 0 for _, d in pairs):
        return Retrieval(error="invalid_fraction")
    if any(not 0 <= n <= MAX_OPERAND or not 0 < d <= MAX_OPERAND for n, d in pairs):
        return Retrieval(error="outside_fraction_scope")
    matched_topics = {article.topic for article in articles if any(alias in normalized for alias in article.aliases)
                      and affirmative_topic(article.topic, normalized, pairs)}
    if len(matched_topics) > 1:
        return Retrieval(error="ambiguous_topic")
    topic = next(iter(matched_topics), None) or comparison_topic(pairs, normalized)
    if not topic or unsupported_operation(normalized, topic):
        return Retrieval(error="no_evidence")

    if pairs:
        if topic in ("meaning", "number_line", "improper_mixed") and len(pairs) != 1:
            return Retrieval(topic, error="fraction_mismatch")
        if topic in COMPARISON_TOPICS:
            index = 1 if topic == "same_denominator" else 0
            if not 2 <= len(pairs) <= 6 or len({pair[index] for pair in pairs}) != 1:
                return Retrieval(topic, error="fraction_mismatch")
        if topic == "equivalent" and len(pairs) > 2:
            return Retrieval(topic, error="fraction_mismatch")
        if topic == "equivalent" and len(pairs) == 1:
            targets = target_denominators(query)
            if 0 in targets:
                return Retrieval(topic, error="invalid_fraction")
            if any(not 0 < target <= MAX_OPERAND for target in targets):
                return Retrieval(topic, error="outside_fraction_scope")
            if len(targets) > 4:
                return Retrieval(topic, error="fraction_mismatch")
            factor = equivalent_factor(normalized)
            if factor == 0:
                return Retrieval(topic, error="invalid_fraction")
            if factor is not None and factor > MAX_OPERAND:
                return Retrieval(topic, error="outside_fraction_scope")
            if factor is not None and any(target != pairs[0][1] * factor for target in targets):
                return Retrieval(topic, error="fraction_mismatch")
    documents = tuple(article.evidence(source_hash) for article in articles if article.topic == topic and grade in article.grades)
    return Retrieval(topic, pairs, documents[:config.TOP_K], "" if documents else "grade_filtered")


def search_policy(query: str, grade: int, path: Path = config.DOC_FILE) -> tuple[str | None, list[dict]]:
    """문서 검색 결과를 간단한 단원·근거 목록으로 확인한다."""
    result = retrieve(query, grade, path)
    return result.topic, list(result.sources)
