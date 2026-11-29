"""로컬 시연용 가상 학습 기록과 검증 문제. 실제 개인 정보는 수집하지 않는다."""

from contextlib import closing
from fractions import Fraction
from pathlib import Path
import argparse
import json
import re
import sqlite3
import unicodedata

from config import DEFAULT_DB_PATH, DEFAULT_STUDENT_ID


DEMO_ATTEMPTS = {"basic": (False, True, False, False), "advanced": (True, True, True, True)}
RECENT_LIMIT = 4
MIN_CHALLENGE_ATTEMPTS = 3
CHALLENGE_PERCENT = 75
PROFILES = (
    (DEFAULT_STUDENT_ID, 4, "분수의 크기 비교", DEMO_ATTEMPTS["basic"]),
    ("S002", 3, "분자와 분모", (True, False, True, True)),
    ("S003", 4, "분수의 크기 비교", (True, False, False, False)),
)
EXERCISES = (
    ("M01", "meaning", "basic", 3, "피자 8조각 중 3조각을 분수로 쓰면?", "3/8"),
    ("M02", "meaning", "advanced", 3, "초콜릿 10조각 중 4조각을 먹었어. 남은 몫을 분수로 쓰면?", "6/10"),
    ("D01", "same_denominator", "basic", 3, "3/8과 5/8 중 더 큰 분수는 무엇일까?", "5/8"),
    ("D02", "same_denominator", "advanced", 3, "7/12, 5/12, 11/12 중 가장 큰 분수는 무엇일까?", "11/12"),
    ("N01", "same_numerator", "basic", 3, "3/4와 3/8 중 더 큰 분수는 무엇일까?", "3/4"),
    ("N02", "same_numerator", "advanced", 3, "5/6, 5/9, 5/12 중 가장 큰 분수는 무엇일까?", "5/6"),
    ("E01", "equivalent", "basic", 4, "1/2와 크기가 같은 분수는 2/4일까, 2/5일까?", "2/4"),
    ("E02", "equivalent", "advanced", 4, "3/4와 크기가 같고 분모가 20인 분수는 무엇일까?", "15/20"),
    ("L01", "number_line", "basic", 3, "0과 1 사이를 4칸으로 나눴어. 0부터 세 번째 눈금의 분수는?", "3/4"),
    ("L02", "number_line", "advanced", 3, "0과 1 사이를 12칸으로 나눴어. 0부터 열 번째 눈금의 분수는?", "10/12"),
    ("I01", "improper_mixed", "basic", 4, "7/4를 대분수로 바꿔 보자. 예시처럼 자연수와 분수를 띄어 써 봐.", "1 3/4"),
    ("I02", "improper_mixed", "advanced", 4, "13/5를 대분수로 바꿔 보자. 자연수와 분수를 띄어 써 봐.", "2 3/5"),
)
PRACTICE_HINTS = {
    "M01": "8조각 모두를 나타내는 숫자를 아래에 적는 것부터 시작해 봐.",
    "M02": "전체 10조각에서 먹은 4조각을 빼고 남은 조각 수를 생각해 봐.",
    "D01": "아래 숫자가 같은지 확인하고, 위 숫자 두 개만 비교해 봐.",
    "D02": "세 분수의 아래 숫자가 모두 12인지 확인하고, 위 숫자 7, 5, 11을 비교해 봐.",
    "N01": "똑같은 크기의 전체를 4조각으로 나눈 쪽과 8조각으로 나눈 쪽을 떠올려 봐.",
    "N02": "아래 숫자 6, 9, 12 중 어느 쪽으로 나눌 때 한 조각이 가장 큰지 생각해 봐.",
    "E01": "빵의 반쪽을 다시 두 조각으로 나눌 때 전체에서 고른 크기가 달라지는지 생각해 봐.",
    "E02": "아래 숫자 4에 어떤 수를 곱해야 20이 되는지 먼저 찾아봐.",
    "L01": "0은 시작점이야. 0에서 한 칸씩 이동하며 눈금을 세어 봐.",
    "L02": "0과 1 사이에 똑같은 칸이 12개야. 한 칸이 전체의 얼마인지 먼저 생각해 봐.",
    "I01": "전체 7개에서 조각 4개를 먼저 한 묶음으로 만들어 봐.",
    "I02": "13개를 5개씩 묶을 때 남는 조각을 세어 봐.",
}
PRACTICE_EXPLANATIONS = {
    "M01": "전체가 8조각이고 그중 3조각을 고르니까 3/8이야.",
    "M02": "10조각에서 4조각을 먹으면 6조각이 남아서 6/10이야.",
    "D01": "분모가 8로 같고, 분자는 5가 3보다 커서 5/8이 더 커.",
    "D02": "분모가 12로 같고, 7과 5와 11 중 11이 가장 커서 11/12가 가장 커.",
    "N01": "똑같이 3조각을 고를 때 4등분한 조각이 8등분한 조각보다 커서 3/4가 더 커.",
    "N02": "고르는 조각은 모두 5개야. 6등분한 한 조각이 가장 커서 5/6이 가장 커.",
    "E01": "1/2의 위와 아래에 각각 2를 곱하면 2/4가 돼.",
    "E02": "4에 5를 곱하면 20이 돼. 위의 3에도 5를 곱해서 15/20이야.",
    "L01": "한 칸은 1/4이므로 0에서 세 칸 가면 3/4야.",
    "L02": "한 칸은 1/12이므로 0에서 열 칸 가면 10/12야.",
    "I01": "7/4에는 4/4 한 묶음과 3/4가 들어 있어. 그래서 1과 3/4야.",
    "I02": "13/5에는 5/5 두 묶음과 3/5가 들어 있어. 그래서 2와 3/5야.",
}

ANSWER = re.compile(r"(?:(?P<whole>[0-9]{1,3})(?:\s+|\s*과\s*))?"
                    r"(?:(?P<n>[0-9]{1,3})\s*/\s*(?P<d>[0-9]{1,3})|"
                    r"(?P<kd>[0-9]{1,3})\s*분의\s*(?P<kn>[0-9]{1,3}))")


def open_existing(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=rw", uri=True, timeout=1)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_demo_db(path: Path = DEFAULT_DB_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=2)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS students (
                student_id TEXT PRIMARY KEY, grade INTEGER NOT NULL, progress TEXT NOT NULL,
                attempts TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
                last_run TEXT, last_answer TEXT, last_result TEXT
            )
        """)
        connection.executemany("""
            INSERT OR IGNORE INTO students (student_id, grade, progress, attempts) VALUES (?, ?, ?, ?)
        """, ((student_id, grade, progress, json.dumps(attempts)) for student_id, grade, progress, attempts in PROFILES))


def format_history(row, attempts=None, revision=None) -> dict:
    if attempts is None:
        attempts = json.loads(row["attempts"])
    if not isinstance(attempts, list) or len(attempts) > RECENT_LIMIT or any(type(value) is not bool for value in attempts):
        raise ValueError("가상 학습 이력 형식이 올바르지 않습니다.")
    recent_total = len(attempts)
    recent_correct = sum(attempts)
    level = "basic"
    if recent_total < MIN_CHALLENGE_ATTEMPTS:
        reason = f"풀이가 {MIN_CHALLENGE_ATTEMPTS}개 모일 때까지 기본 문제를 풀어요."
    elif recent_correct * 100 >= recent_total * CHALLENGE_PERCENT:
        level = "advanced"
        reason = f"최근 {recent_total}문제 중 {recent_correct}개를 맞혀 도전 문제를 골랐어요."
    else:
        reason = f"최근 {recent_total}문제 중 {recent_correct}개를 맞혀 기본 문제를 더 연습해요."
    return {
        "revision": row["revision"] if revision is None else revision,
        "attempts": attempts,
        "recent_correct": recent_correct,
        "recent_total": recent_total,
        "level": level,
        "level_reason": reason,
    }


def get_demo_history(db_path: Path = DEFAULT_DB_PATH, student_id: str = DEFAULT_STUDENT_ID) -> dict:
    with closing(open_existing(Path(db_path))) as connection:
        row = connection.execute("SELECT attempts, revision FROM students WHERE student_id = ?", (student_id,)).fetchone()
        if row is None:
            raise ValueError("해당 가상 학생의 학습 이력을 찾을 수 없습니다.")
        return format_history(row)


def set_demo_history(db_path: Path, level: str) -> dict:
    """시연 담당자가 S001의 가상 최근 이력을 바꾸고 새 판본을 받는다."""
    if level not in DEMO_ATTEMPTS:
        raise ValueError("학습 이력 예시는 basic 또는 advanced만 지원합니다.")
    with closing(open_existing(Path(db_path))) as connection, connection:
        row = connection.execute("""
            UPDATE students SET attempts = ?, revision = revision + 1,
                last_run = NULL, last_answer = NULL, last_result = NULL
            WHERE student_id = ? RETURNING attempts, revision
        """, (json.dumps(DEMO_ATTEMPTS[level]), DEFAULT_STUDENT_ID)).fetchone()
        return format_history(row)


def find_exercise(topic: str, level: str, grade: int) -> tuple | None:
    return next((row for row in EXERCISES if row[1:3] == (topic, level) and grade >= row[3]), None)


def public_exercise(row: tuple) -> dict:
    return dict(exercise_id=row[0], topic=row[1], level=row[2], prompt=row[4], practice_hint=PRACTICE_HINTS[row[0]])


def parse_fraction(value: str, *, mixed_only: bool = False, denominator_required: int | None = None) -> Fraction:
    normalized = unicodedata.normalize("NFKC", value).replace("⁄", "/").strip()
    match = ANSWER.fullmatch(normalized)
    if not match:
        raise ValueError("분수는 3/4나 4분의 3으로, 대분수는 1 3/4처럼 써 줘.")
    whole = int(match["whole"] or 0)
    numerator = int(match["n"] or match["kn"])
    denominator = int(match["d"] or match["kd"])
    if denominator == 0:
        raise ValueError("분모에 0을 쓸 수 없어.")
    if mixed_only and whole == 0:
        raise ValueError("대분수로 써야 해. 자연수와 분수 부분을 띄어 써 줘.")
    if denominator_required is not None and denominator != denominator_required:
        raise ValueError(f"이번 문제에서는 분모를 {denominator_required}으로 써 줘.")
    if match["whole"] is not None and not 0 < numerator < denominator:
        raise ValueError("대분수의 분수 부분은 0보다 크고 1보다 작게 써 줘.")
    return whole + Fraction(numerator, denominator)


def main():
    parser = argparse.ArgumentParser(description="가상 S001의 최근 풀이 이력 조회 또는 변경")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--level", choices=DEMO_ATTEMPTS)
    args = parser.parse_args()
    initialize_demo_db(args.db)
    result = set_demo_history(args.db, args.level) if args.level else get_demo_history(args.db)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
