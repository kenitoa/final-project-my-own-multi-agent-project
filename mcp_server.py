"""FastMCP stdio 서버. 연결된 가상 학생의 데이터와 연습문제만 제공한다."""

from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3

from fastmcp import FastMCP

from config import DEFAULT_DB_PATH, DEFAULT_STUDENT_ID
from demo_data import PRACTICE_EXPLANATIONS, RECENT_LIMIT, find_exercise, format_history, open_existing, parse_fraction, public_exercise


mcp = FastMCP("fraction-tutor-system")
DB_PATH = Path(os.environ.get("FRACTION_TUTOR_DB_PATH", str(DEFAULT_DB_PATH)))
SESSION_STUDENT = os.environ.get("FRACTION_TUTOR_STUDENT", DEFAULT_STUDENT_ID)
NO_RECORD = {"error": "not_found"}
DB_UNAVAILABLE = {"error": "backend_unavailable"}


def lookup(connection, student_id: str):
    if student_id != SESSION_STUDENT:
        return None
    return connection.execute("SELECT * FROM students WHERE student_id = ?", (student_id,)).fetchone()


@mcp.tool
def get_student_profile(student_id: str) -> dict:
    """세션의 가상 학생 학년과 현재 진도를 조회한다."""
    try:
        with closing(open_existing(DB_PATH)) as connection:
            row = lookup(connection, student_id)
            if row is None:
                return NO_RECORD
            return {key: row[key] for key in ("student_id", "grade", "progress")}
    except (sqlite3.Error, ValueError):
        return DB_UNAVAILABLE


@mcp.tool
def get_learning_history(student_id: str) -> dict:
    """세션의 최근 가상 정오답과 학습 이력 판본을 확인한다."""
    try:
        with closing(open_existing(DB_PATH)) as connection:
            row = lookup(connection, student_id)
            return NO_RECORD if row is None else format_history(row)
    except (sqlite3.Error, ValueError):
        return DB_UNAVAILABLE


@mcp.tool
def get_practice_exercise(student_id: str, topic: str, history_revision: int) -> dict:
    """서버가 학습 이력으로 난이도를 선택하고 정답을 제외한 검증 문제를 반환한다."""
    try:
        with closing(open_existing(DB_PATH)) as connection:
            row = lookup(connection, student_id)
            if row is None:
                return NO_RECORD
            if row["revision"] != history_revision:
                return {"error": "history_changed"}
            history = format_history(row)
            exercise = find_exercise(topic, history["level"], row["grade"])
            if not exercise:
                return {"error": "exercise_not_found"}
            return {**public_exercise(exercise), "history_revision": history["revision"], "level_reason": history["level_reason"]}
    except (sqlite3.Error, ValueError):
        return DB_UNAVAILABLE


@mcp.tool
def check_practice_answer(student_id: str, exercise_id: str, topic: str, answer: str, history_revision: int, run_id: str) -> dict:
    """승인된 시연의 분수 답을 검증하고 해당 가상 학생의 최근 풀이를 갱신한다."""
    try:
        submitted = parse_fraction(answer, mixed_only=topic == "improper_mixed", denominator_required=20 if exercise_id == "E02" else None)
    except ValueError as error:
        return {"error": "invalid_answer", "notice": str(error)}

    try:
        with closing(open_existing(DB_PATH)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = lookup(connection, student_id)
            if row is None:
                return NO_RECORD
            if row["last_run"] == run_id:
                return json.loads(row["last_result"]) if answer == row["last_answer"] else {"error": "already_graded"}
            if row["revision"] != history_revision:
                return {"error": "history_changed"}
            previous = format_history(row)
            exercise = find_exercise(topic, previous["level"], row["grade"])
            if not exercise or exercise[0] != exercise_id:
                return {"error": "exercise_not_found"}
            correct = submitted == parse_fraction(exercise[5])
            attempts = [*previous["attempts"][-(RECENT_LIMIT - 1):], correct]
            history = format_history(row, attempts, row["revision"] + 1)
            assessment = {"previous_revision": previous["revision"], "previous_level": previous["level"],
                          "reason": "same_value" if correct else "different_value",
                          "explanation": PRACTICE_EXPLANATIONS[exercise_id]}
            result = {"is_correct": correct, "correct_answer": exercise[5], "next_level": history["level"],
                      "history": history, "assessment": assessment}
            connection.execute("""
                UPDATE students SET attempts = ?, revision = ?, last_run = ?, last_answer = ?, last_result = ?
                WHERE student_id = ?
            """, (json.dumps(attempts), history["revision"], run_id, answer, json.dumps(result), student_id))
            return result
    except (sqlite3.Error, ValueError):
        return DB_UNAVAILABLE


if __name__ == "__main__":
    mcp.run(show_banner=False)
