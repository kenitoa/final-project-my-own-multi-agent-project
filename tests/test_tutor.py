from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import config
from demo_data import EXERCISES, get_demo_history, parse_fraction, set_demo_history
from rag_tools import search_policy
from tutor import TutorRuntime


class DocumentTests(unittest.TestCase):
    def test_paraphrases_and_unsupported_operations(self):
        cases = (
            ("윗숫자가 똑같은 분수 중 어느 쪽이 더 커?", "same_numerator", "1.3"),
            ("아랫숫자가 같은 분수는 어떤 게 더 큰지 알려줘.", "same_denominator", "1.2"),
            ("2/7과 5/7 중 뭐가 더 커?", "same_denominator", "1.2"),
            ("2/3과 4/6은 같은 크기야?", "equivalent", "1.4"),
        )
        for query, expected_topic, section in cases:
            with self.subTest(query=query):
                topic, sources = search_policy(query, 4)
                self.assertEqual(topic, expected_topic)
                self.assertEqual(sources[0]["section"], section)
        self.assertEqual(search_policy("분모가 같은 분수의 덧셈은 어떻게 해?", 4), (None, []))

    def test_reindexes_when_document_changes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "guide.md"
            text = config.DOC_FILE.read_text(encoding="utf-8")
            path.write_text(text, encoding="utf-8")
            _, sources = search_policy(config.CASES["neutral"], 4, path)
            self.assertEqual(sources[0]["version"], "1.0.0")
            path.write_text(text.replace("판본: 1.0.0", "판본: 1.0.10"), encoding="utf-8")
            _, sources = search_policy(config.CASES["neutral"], 4, path)
            self.assertEqual(sources[0]["version"], "1.0.10")

    def test_answer_parser(self):
        self.assertEqual(parse_fraction("½"), parse_fraction("2/4"))
        self.assertEqual(parse_fraction("1과 3/4", mixed_only=True), parse_fraction("7/4"))
        for answer in ("4/0", "1 4/4", "1 5/4", "곧 풀게요"):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                parse_fraction(answer)
        with self.assertRaises(ValueError):
            parse_fraction("3/4", denominator_required=20)


class TutorIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = Path(temporary.name) / "tutor.sqlite3"

    async def test_six_questions_with_four_emotion_styles(self):
        document = config.DOC_FILE.read_text(encoding="utf-8").splitlines()
        expected_styles = {
            "중립": "출처 ·",
            "불안": "틀릴까 걱정될 수 있어.",
            "좌절": "여러 번 해 봤는데 막힐 수 있어.",
            "지루함": "짧은 퀴즈로 확인해 보자.",
        }
        async with TutorRuntime(self.db) as tutor:
            for number, (topic, question) in enumerate(config.QUESTIONS.items(), start=1):
                responses = []
                for emotion, suffix in config.EMOTION_SUFFIXES.items():
                    with self.subTest(topic=topic, emotion=emotion):
                        result = await tutor.start(question + suffix)
                        responses.append(result)
                        self.assertEqual(result["status"], "awaiting_approval")
                        self.assertEqual(result["topic"], topic)
                        self.assertEqual(result["emotion"], emotion)
                        self.assertFalse(result["uncertain"])
                        self.assertEqual(result["style"], config.STYLE_RULES[emotion])
                        source = result["sources"][0]
                        self.assertEqual(source["section"], f"1.{number}")
                        excerpt = "\n".join(document[source["line_start"] - 1:source["line_end"]])
                        self.assertIn(source["excerpt"], excerpt)
                        self.assertIn(source["reference"], result["reply"])
                        self.assertIn(expected_styles[emotion], result["reply"])
                        self.assertEqual(
                            [(entry["tool"], entry["status"]) for entry in result["events"] if entry["tool"]],
                            [("get_student_profile", "ok"), ("get_learning_history", "ok"), ("search_policy", "ok"),
                             ("get_practice_exercise", "ok")],
                        )
                        approved = await tutor.resume(result["run_id"], "approve")
                        self.assertEqual(approved["status"], "approved")
                        self.assertEqual(approved["reply"], result["reply"])
                self.assertEqual(len({result["reply"] for result in responses}), len(config.EMOTIONS))
                for key in ("profile", "history", "sources", "exercise"):
                    self.assertTrue(all(result[key] == responses[0][key] for result in responses))
            self.assertLessEqual(len(tutor.sessions), config.MAX_SESSIONS)

    async def test_system_data_change_approval_and_practice(self):
        async with TutorRuntime(self.db) as tutor:
            basic = await tutor.start(config.CASES["neutral"])
            self.assertEqual((basic["history"]["recent_correct"], basic["exercise"]["exercise_id"]), (1, "D01"))
            with self.assertRaises(ValueError):
                await tutor.submit_answer(basic["run_id"], "5/8")
            set_demo_history(self.db, "advanced")
            advanced = await tutor.start(config.CASES["neutral"])
            self.assertEqual((advanced["history"]["recent_correct"], advanced["exercise"]["exercise_id"]), (4, "D02"))
            self.assertEqual(advanced["sources"], basic["sources"])
            self.assertNotEqual(advanced["history"]["revision"], basic["history"]["revision"])
            self.assertNotEqual(advanced["reply"], basic["reply"])
            await tutor.resume(basic["run_id"], "approve")
            stale = await tutor.submit_answer(basic["run_id"], "5/8")
            self.assertEqual((stale["status"], stale["error_code"]), ("answer_unavailable", "history_changed"))
            rejected = await tutor.resume(advanced["run_id"], "reject")
            self.assertEqual(rejected["status"], "rejected")
            with self.assertRaises(ValueError):
                await tutor.submit_answer(advanced["run_id"], "11/12")

            draft = await tutor.start(config.CASES["anxious"])
            await tutor.resume(draft["run_id"], "approve")
            invalid = await tutor.submit_answer(draft["run_id"], "11/0")
            self.assertEqual(invalid["status"], "answer_invalid")
            self.assertEqual(get_demo_history(self.db)["revision"], draft["history"]["revision"])
            graded = await tutor.submit_answer(draft["run_id"], "11/12")
            self.assertEqual(graded["status"], "graded")
            self.assertTrue(graded["is_correct"])
            self.assertEqual(graded["history"]["revision"], draft["history"]["revision"] + 1)
            self.assertEqual(await tutor.submit_answer(draft["run_id"], "11/12"), graded)
            with self.assertRaises(ValueError):
                await tutor.submit_answer(draft["run_id"], "5/12")
            for new_attempt in range(2):
                draft = await tutor.start(config.CASES["neutral"])
                await tutor.resume(draft["run_id"], "approve")
                wrong = await tutor.submit_answer(draft["run_id"], "5/12")
                self.assertFalse(wrong["is_correct"])
                self.assertEqual(wrong["next_level"], "advanced" if new_attempt == 0 else "basic")

    async def test_safe_branches_on_missing_records_and_evidence(self):
        async with TutorRuntime(self.db) as tutor:
            cases = (
                ("missing", "S999", "needs_clarification", "not_found"),
                ("missing", "S002", "needs_clarification", "not_found"),
                ("unknown", "S001", "needs_clarification", "no_evidence"),
                ("handoff", "S001", "handoff", ""),
            )
            for case, student, status, error in cases:
                with self.subTest(case=case, student=student):
                    result = await tutor.start(config.CASES[case], student)
                    self.assertEqual((result["status"], result["error_code"]), (status, error))
                    self.assertFalse(result["sources"])
                    self.assertIsNone(result["exercise"])
                    self.assertFalse(any(row["node"] == "write" for row in result["events"]))
            uncertain = await tutor.start(config.CASES["uncertain"])
            self.assertTrue(uncertain["uncertain"])
            self.assertIn("어느 쪽이 편해?", uncertain["reply"])
            with closing(sqlite3.connect(self.db)) as connection, connection:
                connection.execute("DROP TABLE students")
            failure = await tutor.start(config.CASES["neutral"])
            self.assertEqual((failure["status"], failure["error_code"]), ("needs_clarification", "backend_unavailable"))
            self.assertTrue(any(row["tool"] == "get_student_profile" and row["status"] == "error" for row in failure["events"]))

    async def test_three_grade_scope_and_missing_document(self):
        async with TutorRuntime(self.db, session_student_id="S002") as tutor:
            result = await tutor.start(config.CASES["neutral"], "S002")
            self.assertEqual(result["profile"]["grade"], 3)
            self.assertEqual(result["exercise"]["exercise_id"], "D02")
            result = await tutor.start(config.QUESTIONS["equivalent"], "S002")
            self.assertEqual((result["status"], result["error_code"]), ("needs_clarification", "grade_filtered"))
            tutor.document_path = self.db.parent / "missing.md"
            result = await tutor.start(config.CASES["neutral"], "S002")
            self.assertEqual((result["status"], result["error_code"]), ("needs_clarification", "document_unavailable"))

    async def test_practice_answers_match_verified_exercises(self):
        async with TutorRuntime(self.db) as tutor:
            for exercise_id, topic, level, _, _, known_answer in EXERCISES:
                with self.subTest(exercise_id=exercise_id):
                    set_demo_history(self.db, level)
                    draft = await tutor.start(config.QUESTIONS[topic])
                    self.assertEqual(draft["exercise"]["exercise_id"], exercise_id)
                    self.assertNotIn("correct_answer", json.dumps(draft, ensure_ascii=False))
                    await tutor.resume(draft["run_id"], "approve")
                    result = await tutor.submit_answer(draft["run_id"], known_answer)
                    self.assertEqual(result["status"], "graded")
                    self.assertTrue(result["is_correct"])
