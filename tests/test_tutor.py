from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import config
from demo_data import EXERCISES, get_demo_history, parse_fraction, set_demo_history
from rag_tools import retrieve, search_policy
from tutor import TutorRuntime


class DocumentTests(unittest.TestCase):
    def test_paraphrases_and_unsupported_operations(self):
        cases = (
            ("분수에서 분자가 뭘 뜻해?", "meaning", "1.1"),
            ("분수의 아래 숫자는 분모. 분모의 뜻을 알려 줘.", "meaning", "1.1"),
            ("윗숫자가 똑같은 분수 중 어느 쪽이 더 커?", "same_numerator", "1.3"),
            ("아랫숫자가 같은 분수는 어떤 게 더 큰지 알려줘.", "same_denominator", "1.2"),
            ("2/7과 5/7 중 뭐가 더 커?", "same_denominator", "1.2"),
            ("3/4와 3/7 중 어떤 게 작아?", "same_numerator", "1.3"),
            ("2/3과 4/6은 같은 크기야?", "equivalent", "1.4"),
            ("5분의 2와 같은 분수를 하나 만들어 줘.", "equivalent", "1.4"),
            ("수직선에 4분의 3을 어디에 놓아?", "number_line", "1.5"),
            ("½은 수직선 눈금에 어떻게 표시해?", "number_line", "1.5"),
            ("5분의 13을 자연수와 분수로 써 줘.", "improper_mixed", "1.6"),
            ("9/4는 대분수로 뭐라고 써?", "improper_mixed", "1.6"),
        )
        for query, expected_topic, section in cases:
            with self.subTest(query=query):
                topic, sources = search_policy(query, 4)
                self.assertEqual(topic, expected_topic)
                self.assertEqual(sources[0]["section"], section)
        self.assertEqual(search_policy("분모가 같은 분수의 덧셈은 어떻게 해?", 4), (None, []))

    def test_boundaries_on_mixed_and_invalid_requests(self):
        cases = {
            "분모가 같은 분수 비교도 알려 주고 수직선에 표시하는 법도 알려 줘.": "ambiguous_topic",
            "분모가 같은 두 분수 2/5와 4/7을 비교해 줘.": "fraction_mismatch",
            "수직선에 3/0은 어디에 있어?": "invalid_fraction",
            "수직선에 0분의 3은 어디에 있어?": "invalid_fraction",
            "수직선에 1//4는 어디에 있어?": "invalid_fraction",
            "수직선에 -1/4는 어디에 있어?": "outside_fraction_scope",
            "수직선에 1/1000은 어디에 있어?": "outside_fraction_scope",
            "분모가 같은 분수 1/4 + 2/4는 얼마야?": "no_evidence",
            "1 1/2를 가분수로 바꾸고 싶어.": "no_evidence",
            "1과 4분의 3을 가분수로 어떻게 바꿔?": "no_evidence",
            "수직선에서 1 1/2가 어디야?": "outside_fraction_scope",
            "심부름을 하고 싶어요.": "no_evidence",
        }
        for query, error in cases.items():
            with self.subTest(query=query):
                result = retrieve(query, 4)
                self.assertEqual(result.error, error)
                self.assertFalse(result.sources)

    def test_affirmative_intent_and_arithmetic_forms(self):
        unsupported = (
            "분모가 같은 1/4와 2/4를 더하면 얼마야?",
            "분모가 같은 분수는 어떻게 더해?",
            "분모가 같은 두 분수 1/4와 2/4의 합을 비교해 줘.",
            "분모가 같은 분수끼리 빼면 뭐가 돼?",
            "분모가 같은 분수는 어떻게 곱해?",
            "분모가 같은 분수는 어떻게 나눠?",
            "분모가 같은 분수끼리 크기를 비교하고, 1/4과 2/4는 더해 줘.",
            "0과 1 사이에 어떤 소수가 있어?",
            "수직선에 0.5를 어디에 표시해?",
            "0과 1 사이에는 자연수가 몇 개 있어?",
            "0과 1 사이의 다른 이야기를 알려 줘.",
            "분모가 같은 분수를 비교하는 법 말고 피자를 만들어 줘.",
        )
        for query in unsupported:
            with self.subTest(query=query):
                result = retrieve(query, 4)
                self.assertEqual(result.error, "no_evidence")
                self.assertFalse(result.sources)
        valid = (
            ("분수가 뭐야?", "meaning"),
            ("분모가 같은 두 분수 1/4와 1/4는 크기가 같아?", "same_denominator"),
            ("3/7 < 5/7 맞아?", "same_denominator"),
            ("위 숫자가 똑같은데 어떤 게 더 커?", "same_numerator"),
            ("0과 1 사이를 4칸으로 나누면 3/4를 어디에 표시해?", "number_line"),
            ("분자와 분모에 같은 수를 곱하면 왜 크기가 같은 분수가 될까?", "equivalent"),
            ("2/3의 위와 아래에 각각 3을 곱하면 같은 크기의 분수가 뭐야?", "equivalent"),
            ("소수 말고 분모가 같은 분수를 비교해 줘.", "same_denominator"),
            ("분모가 같은 분수의 크기를 비교해 줘. 소수 계산 말고.", "same_denominator"),
        )
        for query, topic in valid:
            with self.subTest(query=query):
                result = retrieve(query, 4)
                self.assertEqual((result.topic, result.error), (topic, ""))
                self.assertEqual(result.sources[0]["topic"], topic)

    def test_reindexes_when_document_changes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "guide.md"
            text = config.DOC_FILE.read_text(encoding="utf-8")
            path.write_text(text, encoding="utf-8")
            _, sources = search_policy(config.CASES["neutral"], 4, path)
            self.assertEqual(sources[0]["version"], "1.1.0")
            old_hash = sources[0]["source_sha256"]
            path.write_text(text.replace("판본: 1.1.0", "판본: 1.1.10"), encoding="utf-8")
            _, sources = search_policy(config.CASES["neutral"], 4, path)
            self.assertEqual(sources[0]["version"], "1.1.10")
            self.assertNotEqual(sources[0]["source_sha256"], old_hash)
            self.assertEqual(sources[0]["source_sha256"], sha256(path.read_bytes()).hexdigest())

    def test_answer_parser(self):
        self.assertEqual(parse_fraction("½"), parse_fraction("2/4"))
        self.assertEqual(parse_fraction("1과 3/4", mixed_only=True), parse_fraction("7/4"))
        self.assertEqual(parse_fraction("4분의 3"), parse_fraction("3/4"))
        self.assertEqual(parse_fraction("1과 4분의 3", mixed_only=True), parse_fraction("7/4"))
        for answer in ("4/0", "1 4/4", "1 5/4", "곧 풀게요", "-1/4"):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                parse_fraction(answer)
        with self.assertRaises(ValueError):
            parse_fraction("3/4", denominator_required=20)
        with self.assertRaises(ValueError):
            parse_fraction("0 3/4", mixed_only=True)


class TutorIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.db = Path(temporary.name) / "tutor.sqlite3"

    async def test_six_questions_with_four_emotion_styles(self):
        document = config.DOC_FILE.read_text(encoding="utf-8").splitlines()
        source_hash = sha256(config.DOC_FILE.read_bytes()).hexdigest()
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
                        self.assertLessEqual(source["line_start"], source["excerpt_line"])
                        self.assertLessEqual(source["excerpt_line"], source["line_end"])
                        self.assertEqual(source["excerpt"], document[source["excerpt_line"] - 1].removeprefix("핵심: "))
                        self.assertEqual(source["source_sha256"], source_hash)
                        self.assertEqual(source["excerpt"], result["facts"]["rule"])
                        self.assertIn(result["facts"]["conclusion"], result["reply"])
                        self.assertIn(source["reference"], result["reply"])
                        self.assertIn(expected_styles[emotion], result["reply"])
                        self.assertEqual(result["emotion_basis"], "none" if emotion == "중립" else "explicit")
                        self.assertEqual(result["exercise"]["history_revision"], result["history"]["revision"])
                        self.assertEqual(
                            [(entry["tool"], entry["status"]) for entry in result["events"] if entry["tool"]],
                            [("get_student_profile", "ok"), ("get_learning_history", "ok"), ("search_policy", "ok"),
                             ("get_practice_exercise", "ok")],
                        )
                        approved = await tutor.resume(result["run_id"], "approve")
                        self.assertEqual(approved["status"], "approved")
                        self.assertEqual(approved["reply"], result["reply"])
                self.assertEqual(len({result["reply"] for result in responses}), len(config.EMOTIONS))
                for key in ("profile", "history", "sources", "exercise", "facts"):
                    self.assertTrue(all(result[key] == responses[0][key] for result in responses))
            self.assertLessEqual(len(tutor.sessions), config.MAX_SESSIONS)

    async def test_emotion_evidence_preferences_and_numeric_conclusions(self):
        query = "5분의 2와 5분의 4 중 어느 것이 더 커?"
        async with TutorRuntime(self.db) as tutor:
            normal = await tutor.start(query)
            anxious = await tutor.start(query + " 걱정이 돼요.")
            self.assertEqual(anxious["emotion_evidence"], "걱정이 돼")
            self.assertEqual(anxious["facts"], normal["facts"])
            self.assertIn("2/5 < 4/5", anxious["facts"]["conclusion"])
            self.assertTrue(anxious["opening"])
            self.assertEqual(anxious["support"], anxious["sources"][0]["hint"])

            negated = await tutor.start(query + " 걱정되지 않아. 안 지루해.")
            self.assertEqual((negated["emotion"], negated["emotion_basis"], negated["emotion_evidence"]), ("중립", "negated", ""))
            denied_worry = await tutor.start(query + " 틀릴까 봐 걱정되지 않아.")
            self.assertEqual((denied_worry["emotion"], denied_worry["emotion_basis"], denied_worry["opening"]), ("중립", "negated", ""))
            denied_prefix = await tutor.start(query + " 틀릴까 봐 안 걱정돼.")
            self.assertEqual((denied_prefix["emotion"], denied_prefix["emotion_basis"]), ("중립", "negated"))
            contrast = await tutor.start(query + " 틀릴까 봐 걱정되지는 않아. 그래도 지금은 걱정 돼.")
            self.assertEqual((contrast["emotion"], contrast["emotion_basis"], contrast["emotion_evidence"]), ("불안", "explicit", "걱정 돼"))
            mixed = await tutor.start(query + " 답답해. 틀릴까 봐 걱정돼.")
            self.assertEqual(mixed["emotion_basis"], "mixed")
            self.assertTrue(mixed["uncertain"])
            self.assertIn("어느 쪽이 편해?", mixed["support"])
            for preference, field in (("example", "example"), ("hint", "hint")):
                selected = await tutor.start(query + " 답답해. 틀릴까 봐 걱정돼.", explanation_preference=preference)
                self.assertEqual(selected["support"], selected["sources"][0][field])
                self.assertEqual(selected["facts"], mixed["facts"])
                self.assertEqual(selected["exercise"], mixed["exercise"])

            reported = await tutor.start(query + " 친구가 ‘지루해’라고 말했어.")
            self.assertEqual(reported["emotion_basis"], "none")
            quoted = await tutor.start(query + " 친구가 “지루해!”라고 한 뒤, 나는 답답해.")
            self.assertEqual((quoted["emotion"], quoted["emotion_evidence"]), ("좌절", "답답해"))
            other_person = await tutor.start(query + " 친구가 지루해. 나는 걱정돼.")
            self.assertEqual((other_person["emotion"], other_person["emotion_evidence"]), ("불안", "걱정돼"))
            forward = await tutor.start("1/8, 3/8, 5/8을 큰 순서로 써 줘.")
            self.assertIn("5/8 > 3/8 > 1/8", forward["facts"]["conclusion"])
            line = await tutor.start("수직선에 4분의 7을 어디에 표시해? 답답해.")
            self.assertIn("오른쪽으로 7칸", line["facts"]["conclusion"])
            new_equivalent = await tutor.start("5분의 2와 같은 분수를 하나 만들어 줘.")
            self.assertIn("4/10", new_equivalent["facts"]["conclusion"])
            target = await tutor.start("2/3를 분모가 12인 크기가 같은 분수로 바꿔.")
            self.assertIn("8/12", target["facts"]["conclusion"])
            impossible = await tutor.start("2/3를 분모가 8인 크기가 같은 분수로 바꿔.")
            self.assertIn("만들 수 없어", impossible["facts"]["conclusion"])
            for request in ("분모가 6인 것과 분모가 12인 것", "분모가 6인 것과 12인 것", "분모가 6 또는 12인 것"):
                both_targets = await tutor.start(f"2/3와 크기가 같은 분수 중 {request}을 알려 줘.")
                self.assertIn("4/6", both_targets["facts"]["conclusion"])
                self.assertIn("8/12", both_targets["facts"]["conclusion"])
            ending_targets = await tutor.start("2/3와 크기가 같은 분수를 만들어 줘. 분모는 6과 12.")
            self.assertIn("4/6", ending_targets["facts"]["conclusion"])
            self.assertIn("8/12", ending_targets["facts"]["conclusion"])
            scaled = await tutor.start("2/3의 위와 아래에 각각 3을 곱하면 같은 크기의 분수가 뭐야?")
            self.assertIn("6/9", scaled["facts"]["conclusion"])
            distinct = await tutor.start("1/2와 3/4는 같은 크기야? 지루해.")
            self.assertIn("크기가 달라", distinct["facts"]["conclusion"])
            route = await tutor.start("미분 말고 분모가 같은 분수를 비교해 줘.")
            self.assertEqual(route["status"], "awaiting_approval")

    async def test_sensitive_boundaries_route_without_approval(self):
        async with TutorRuntime(self.db) as tutor:
            for question in ("분모가 같은 1/4와 2/4를 더하면 얼마야?", "분모가 같은 분수는 어떻게 곱해?",
                             "분모가 같은 분수끼리 빼면 뭐가 돼?", "분모가 같은 분수는 어떻게 나눠?"):
                with self.subTest(question=question):
                    result = await tutor.start(question)
                    self.assertEqual((result["status"], result["error_code"]), ("needs_clarification", "no_evidence"))
                    self.assertFalse(result["sources"])
                    self.assertIsNone(result["facts"])
                    self.assertIsNone(result["exercise"])
                    self.assertNotIn("write", [row["node"] for row in result["events"]])
            for question in ("0과 1 사이에 어떤 소수가 있어?", "자연수끼리 더하는 방법을 알려줘.",
                             "수직선에 0.5를 어디에 표시해?", "4분의 3은 수직선 어디야? 오늘 날씨도 알려 줘.",
                             config.CASES["neutral"] + " 선생님한테 연결해 줘."):
                with self.subTest(question=question):
                    result = await tutor.start(question)
                    self.assertEqual(result["status"], "handoff")
                    self.assertEqual(result["events"][-1]["status"], "guidance_only")
                    self.assertIsNone(result["facts"])
            for suffix in (" 선생님한테 연결해 주지 마.", " 선생님이 알려 준 걸 다시 확인해 보고 싶어.",
                           " 선생님한테 연결된 화면은 이미 봤어."):
                result = await tutor.start(config.CASES["neutral"] + suffix)
                self.assertEqual(result["status"], "awaiting_approval")

    async def test_same_grade_students_have_independent_adaptation(self):
        async with TutorRuntime(self.db) as tutor:
            set_demo_history(self.db, "advanced")
            advanced = await tutor.start(config.CASES["anxious"], "S001")
            foreign = await tutor.start(config.CASES["anxious"], "S003")
            self.assertEqual((foreign["status"], foreign["error_code"]), ("needs_clarification", "not_found"))
        async with TutorRuntime(self.db, session_student_id="S003") as tutor:
            basic = await tutor.start(config.CASES["anxious"], "S003")
            foreign = await tutor.start(config.CASES["anxious"], "S001")
            self.assertEqual((foreign["status"], foreign["error_code"]), ("needs_clarification", "not_found"))
        self.assertEqual([result["profile"]["grade"] for result in (advanced, basic)], [4, 4])
        self.assertEqual(advanced["profile"]["progress"], basic["profile"]["progress"])
        self.assertEqual(advanced["facts"], basic["facts"])
        self.assertEqual(advanced["sources"], basic["sources"])
        self.assertEqual([result["exercise"]["exercise_id"] for result in (advanced, basic)], ["D02", "D01"])
        self.assertEqual([get_demo_history(self.db, student)["recent_correct"] for student in ("S001", "S003")], [4, 1])

    async def test_system_data_change_approval_and_practice(self):
        async with TutorRuntime(self.db) as tutor:
            basic = await tutor.start(config.CASES["neutral"])
            anxious_basic = await tutor.start(config.CASES["anxious"])
            self.assertEqual((basic["history"]["recent_correct"], basic["exercise"]["exercise_id"]), (1, "D01"))
            with self.assertRaises(ValueError):
                await tutor.submit_answer(basic["run_id"], "5/8")
            set_demo_history(self.db, "advanced")
            advanced = await tutor.start(config.CASES["neutral"])
            anxious_advanced = await tutor.start(config.CASES["anxious"])
            self.assertEqual((advanced["history"]["recent_correct"], advanced["exercise"]["exercise_id"]), (4, "D02"))
            self.assertIn("4문제 중 4개", advanced["exercise"]["level_reason"])
            self.assertEqual(advanced["sources"], basic["sources"])
            self.assertNotEqual(advanced["history"]["revision"], basic["history"]["revision"])
            self.assertNotEqual(advanced["reply"], basic["reply"])
            for field in ("emotion", "emotion_basis", "opening", "facts", "sources"):
                self.assertEqual(anxious_basic[field], anxious_advanced[field])
            self.assertEqual(anxious_basic["support"], anxious_basic["sources"][0]["hint"])
            self.assertEqual(anxious_advanced["support"], anxious_advanced["exercise"]["practice_hint"])
            self.assertIn("7, 5, 11", anxious_advanced["support"])
            self.assertIn(anxious_advanced["support"], advanced["reply"])
            self.assertNotEqual(anxious_basic["support"], anxious_advanced["support"])
            self.assertNotIn("correct_answer", anxious_advanced["exercise"])
            self.assertNotIn("11/12", anxious_advanced["support"])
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
            self.assertEqual(graded["assessment"]["previous_revision"], draft["history"]["revision"])
            self.assertEqual(graded["assessment"]["reason"], "same_value")
            self.assertIn("분모가 12", graded["assessment"]["explanation"])
            self.assertEqual(graded["history"]["revision"], draft["history"]["revision"] + 1)
            self.assertEqual(await tutor.submit_answer(draft["run_id"], "11/12"), graded)
            with self.assertRaises(ValueError):
                await tutor.submit_answer(draft["run_id"], "5/12")
            for new_attempt in range(2):
                draft = await tutor.start(config.CASES["neutral"])
                await tutor.resume(draft["run_id"], "approve")
                wrong = await tutor.submit_answer(draft["run_id"], "5/12")
                self.assertFalse(wrong["is_correct"])
                self.assertEqual(wrong["assessment"]["reason"], "different_value")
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
                    self.assertIsNone(result["facts"])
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
        answers_from_prompts = {"M01": "3/8", "M02": "6/10", "D01": "5/8", "D02": "11/12", "N01": "3/4",
                                "N02": "5/6", "E01": "2/4", "E02": "15/20", "L01": "3/4", "L02": "10/12",
                                "I01": "1 3/4", "I02": "2 3/5"}
        async with TutorRuntime(self.db) as tutor:
            for exercise_id, topic, level, _, _, _ in EXERCISES:
                with self.subTest(exercise_id=exercise_id):
                    set_demo_history(self.db, level)
                    draft = await tutor.start(config.QUESTIONS[topic])
                    self.assertEqual(draft["exercise"]["exercise_id"], exercise_id)
                    self.assertNotIn("correct_answer", json.dumps(draft, ensure_ascii=False))
                    self.assertTrue(draft["exercise"]["practice_hint"])
                    self.assertNotIn(answers_from_prompts[exercise_id], draft["exercise"]["practice_hint"])
                    await tutor.resume(draft["run_id"], "approve")
                    result = await tutor.submit_answer(draft["run_id"], answers_from_prompts[exercise_id])
                    self.assertEqual(result["status"], "graded")
                    self.assertTrue(result["is_correct"])
