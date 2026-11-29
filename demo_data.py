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
PROFILES = (
    (DEFAULT_STUDENT_ID, 4, "분수의 크기 비교", DEMO_ATTEMPTS["basic"]),
    ("S002", 3, "분자와 분모", (True, False, True, True)),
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


def select_level(attempts: list[bool] | tuple[bool, ...]) -> str:
    return "advanced" if len(attempts) >= 3 and sum(attempts) * 4 >= len(attempts) * 3 else "basic"


def format_history(row, attempts=None, revision=None) -> dict:
    if attempts is None:
        attempts = json.loads(row["attempts"])
    return {
        "revision": row["revision"] if revision is None else revision,
        "attempts": attempts,
        "recent_correct": sum(attempts),
        "recent_total": len(attempts),
        "level": select_level(attempts),
    }


def get_demo_history(db_path: Path = DEFAULT_DB_PATH) -> dict:
    with closing(open_existing(Path(db_path))) as connection:
        row = connection.execute("SELECT attempts, revision FROM students WHERE student_id = ?", (DEFAULT_STUDENT_ID,)).fetchone()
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
    return dict(exercise_id=row[0], topic=row[1], level=row[2], prompt=row[4])


def parse_fraction(value: str, *, mixed_only: bool = False, denominator_required: int | None = None) -> Fraction:
    normalized = unicodedata.normalize("NFKC", value).replace("⁄", "/").strip()
    match = re.fullmatch(r"(?:(\d{1,3})(?:\s+|\s*과\s*))?(\d{1,3})\s*/\s*(\d{1,3})", normalized)
    if not match:
        raise ValueError("분수는 3/4, 대분수는 1 3/4처럼 써 줘.")
    whole, numerator, denominator = match.groups()
    if int(denominator) == 0:
        raise ValueError("분모에 0을 쓸 수 없어.")
    if mixed_only and whole is None:
        raise ValueError("대분수로 써야 해. 자연수와 분수 부분을 띄어 써 줘.")
    if denominator_required is not None and int(denominator) != denominator_required:
        raise ValueError(f"이번 문제에서는 분모를 {denominator_required}으로 써 줘.")
    if whole is not None and not 0 < int(numerator) < int(denominator):
        raise ValueError("대분수의 분수 부분은 0보다 크고 1보다 작게 써 줘.")
    return int(whole or 0) + Fraction(int(numerator), int(denominator))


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
