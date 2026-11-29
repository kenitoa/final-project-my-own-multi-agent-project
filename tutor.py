"""LangGraph 분수 튜터. 실제 문서와 MCP 조회에 근거해 로컬에서 문장을 구성한다."""

from collections import OrderedDict
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from time import perf_counter
from typing import Annotated, TypedDict
from uuid import uuid4
import argparse
import asyncio
import json
import operator
import re
import sys

from fastmcp import Client
from fastmcp.client.transports import PythonStdioTransport
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

import config
from demo_data import initialize_demo_db
from rag_tools import equivalent_factor, normalize, outside_topic, retrieve, target_denominators


MCP_TOOLS = {"get_student_profile", "get_learning_history", "get_practice_exercise", "check_practice_answer"}
EMOTION_CUES = {
    "불안": re.compile(r"틀릴까\s*봐|못할까\s*봐|걱정(?:이)?\s*(?:돼|되네)|불안(?:해|하네)|겁이\s*나|긴장돼"),
    "좌절": re.compile(r"몇\s*번(?:이나|을)?\s*해도\s*안\s*돼|계속\s*틀려|답답해|속상해|포기하고\s*싶|짜증(?:이\s*)?\s*나"),
    "지루함": re.compile(r"지루해|재미\s*없어|재미가\s*없어|너무\s*뻔해|또\s*똑같아|시시해|따분해"),
}
NEGATED_EMOTION = re.compile(r"(?:걱정|불안|답답|속상|지루|따분|시시)(?:하|되)?(?:지는|지|진)\s*않"
                             r"|(?:걱정|불안|짜증)(?:이|은|는)?\s*(?:안\s*(?:돼|나)|없어)")
NEGATED_WORRY = re.compile(r"(?:걱정|불안)(?:하|되)?(?:지는|지|진)\s*않"
                            r"|(?:걱정|불안)(?:이|은|는)?\s*(?:안\s*돼|없어)"
                            r"|안\s*(?:걱정(?:이)?\s*돼|불안해)")
ANTICIPATION = re.compile(r"(?:틀릴까|못할까)\s*봐$")
CLAUSE = re.compile(r"[^.!?。！？;\n]+")
SUBJECT = re.compile(r"(?<!\w)(?:(?P<self>나는|난|내가|나도|저는|제가|저도)|친구[가는]|동생[이은]|선생님[이은]|엄마[가는]|아빠[가는])(?=\s|$)")
NEGATION_PREFIX = re.compile(r"(?:^|[^\w])(?:안|별로)\s*$")
REPORTED_SUFFIX = re.compile(r"\s*(?:(?:[’'”\"]\s*)?(?:라는\s*말|라고|라며)|(?:는\s*건|는\s*편은|진)\s*아니)")
REPORTED_QUOTE = re.compile(r"['\"‘“「][^'\"’”」\n]+['\"’”」]\s*(?:라고|라며|[이]?라는)")
AMBIGUOUS_EMOTION = ("감정이뭔지", "기분이어떤지모르", "괜찮은것같기도", "괜찮은지모르")
EXPLANATION_PREFERENCES = {"example": "생활 속 예", "hint": "한 단계 힌트"}
HANDOFF_CUES = re.compile(r"(?:미분|적분|이차방정식|삼각함수|"
                           r"(?:선생님|보호자|어른)(?:한테|께|에게|랑|하고|과|와)(?:직접)?"
                           r"(?:연결(?:해|시켜|을부탁|(?=[.!?。！？]|$))|넘겨(?:줘|주)|바꿔(?:줘|주)|물어보고싶|이야기하고싶|말하고싶|대화하고싶))"
                           r"(?![은는을를]?(?:말고|아니고|빼고|하지말|하지않|주지마|지는않|진않|지않))")
LEVEL_LABELS = {"basic": "기본", "advanced": "도전"}
CLARIFICATIONS = {
    "not_found": "이 실습에서 확인할 수 있는 가상 학생 번호를 입력해 줘.",
    "unsupported_grade": "이 튜터는 3~4학년 분수 자료를 사용해. 가상 학생의 학년을 확인해 줘.",
    "no_evidence": "이 자료에서는 그 질문을 확인하기 어려워. 분자와 분모, 분수의 크기 비교, 수직선 중 어떤 내용인지 다시 알려 줄래?",
    "ambiguous_topic": "한 번에 한 가지를 살펴보자. 지금 먼저 알고 싶은 분수 단원을 골라 다시 물어봐 줄래?",
    "invalid_fraction": "분수는 3/4나 4분의 3처럼 적어 줘. 아래 숫자에는 0을 쓸 수 없어.",
    "outside_fraction_scope": "여기서는 0과 양의 분수를 살펴봐. 위와 아래에 세 자리 이하의 숫자로 한 번 더 써 줄래?",
    "fraction_mismatch": "질문에 적힌 분수와 비교 조건이 맞는지 살펴봐 줘. 어느 분수를 어떻게 비교할지 다시 알려 줄래?",
    "grade_filtered": "지금 학년으로 확인할 수 있는 자료가 없어. 분자와 분모의 뜻이나 분모가 같은 분수부터 물어봐 줄래?",
    "document_unavailable": "지금 학습 자료를 읽기 어려워. 잠시 뒤에 다시 물어봐 줘.",
    "history_changed": "최근 풀이 기록이 바뀌었어. 새 기록으로 확인할 수 있게 질문을 다시 보내 줘.",
    "exercise_not_found": "이 단원의 연습문제를 확인하지 못했어. 다른 분수 단원을 골라 줄래?",
    "backend_unavailable": "지금 학습 기록을 확인하기 어려워. 잠시 뒤에 다시 물어봐 줘.",
}


class State(TypedDict, total=False):
    run_id: str
    student_id: str
    message: str
    emotion: str
    emotion_evidence: str
    emotion_basis: str
    uncertain: bool
    style: str
    explanation_preference: str | None
    handoff_reason: str
    topic: str | None
    profile: dict
    history: dict
    sources: list[dict]
    numbers: tuple[tuple[int, int], ...]
    facts: dict
    opening: str
    support: str
    exercise: dict
    error_code: str
    status: str
    reply: str
    grade_result: dict
    submitted_answer: str
    events: Annotated[list[dict], operator.add]


def event(node: str, action: str, status: str, start: float, *, tool: str = "", detail: str = "") -> dict:
    return {"node": node, "event": action, "tool": tool, "status": status,
            "ms": round((perf_counter() - start) * 1000, 2), "detail": detail,
            "time": datetime.now(timezone.utc).isoformat(timespec="milliseconds")}


def learner_statement(subjects: tuple[re.Match, ...], position: int) -> bool:
    return next((bool(subject["self"]) for subject in reversed(subjects) if subject.end() <= position), True)


def analyze(state: State) -> dict:
    start = perf_counter()
    message = state["message"]
    readable = REPORTED_QUOTE.sub(lambda match: " " * len(match[0]), message)
    text = normalize(readable)
    found = {}
    negated = False
    for clause in CLAUSE.finditer(readable):
        left, right = clause.span()
        subjects = tuple(SUBJECT.finditer(readable, left, right))
        negated = negated or any(learner_statement(subjects, match.start())
                                for match in NEGATED_EMOTION.finditer(readable, left, right))
        for emotion, pattern in EMOTION_CUES.items():
            if emotion in found:
                continue
            for match in pattern.finditer(readable, left, right):
                if not learner_statement(subjects, match.start()) or REPORTED_SUFFIX.match(readable, match.end(), right):
                    continue
                denied = NEGATION_PREFIX.search(readable, max(left, match.start() - 6), match.start())
                if ANTICIPATION.fullmatch(match[0]):
                    denied = denied or any(learner_statement(subjects, worry.start())
                                           for worry in NEGATED_WORRY.finditer(readable, match.end(), right))
                if denied:
                    negated = True
                else:
                    found[emotion] = message[match.start():match.end()]
                    break
    if len(found) > 1:
        basis = "mixed"
    elif any(phrase in text for phrase in AMBIGUOUS_EMOTION):
        basis = "ambiguous"
    elif found:
        basis = "explicit"
    else:
        basis = "negated" if negated else "none"
    uncertain = basis in ("mixed", "ambiguous")
    emotion = next(iter(found)) if basis == "explicit" else "중립"
    evidence = ", ".join(found.values())
    style = config.UNCERTAIN_STYLE if uncertain else config.STYLE_RULES[emotion]
    handoff_match = HANDOFF_CUES.search(text)
    reason = handoff_match.group() if handoff_match else outside_topic(text)
    return {"emotion": emotion, "emotion_evidence": evidence, "emotion_basis": basis, "uncertain": uncertain, "style": style,
            "handoff_reason": reason, "events": [event("analyze", "analyze", "ok", start,
                                                     detail=f"{emotion} / 표현 근거: {basis}")]}


def handoff(state: State) -> dict:
    start = perf_counter()
    return {"status": "handoff", "reply": "여기서는 초등 분수 개념을 함께 공부할 수 있어. 다른 도움이 필요하면 선생님이나 보호자에게 물어봐 줘.",
            "events": [event("handoff", "handoff", "guidance_only", start, detail="교사·보호자에게 질문하도록 안내")]}


def supervisor(state: State) -> dict:
    start = perf_counter()
    return {"events": [event("supervisor", "route", "ok", start, detail="가상 학습 기록 → 학년별 문서 → 검증 문제")]}


def ground(state: State) -> dict:
    start = perf_counter()
    code = state.get("error_code", "")
    if not code:
        if not (state.get("sources") and state.get("profile") and state.get("history") and state.get("exercise")):
            code = "no_evidence"
        elif any(state["profile"]["grade"] not in source["grade"] or source["topic"] != state["topic"]
                 for source in state["sources"]):
            code = "grade_filtered"
        elif state["exercise"]["topic"] != state["topic"] or state["exercise"]["level"] != state["history"]["level"]:
            code = "exercise_not_found"
        elif state["exercise"]["history_revision"] != state["history"]["revision"]:
            code = "history_changed"
    detail = code if code else "학년·단원·이력 판본과 문서 출처 확인"
    return {"error_code": code, "events": [event("ground", "verify", "blocked" if code else "ok", start, detail=detail)]}


def clarify(state: State) -> dict:
    start = perf_counter()
    code = state["error_code"]
    return {"status": "needs_clarification", "reply": CLARIFICATIONS.get(code, CLARIFICATIONS["backend_unavailable"]),
            "events": [event("clarify", "clarify", "ok", start, detail=code)]}


def specific_conclusion(pairs: tuple[tuple[int, int], ...], topic: str, message: str) -> str:
    """문서에서 확인한 규칙을 입력에 있는 작은 양의 분수에 적용한다."""
    if not pairs:
        return ""
    n, d = pairs[0]
    if topic == "meaning":
        return f"{n}/{d}에서 위의 {n}이 분자이고 아래의 {d}가 분모야."
    if topic == "number_line":
        if n == 0:
            return f"0/{d}는 0이니까 수직선의 시작점에 있어."
        return f"{n}/{d}는 0과 1 사이를 {d}칸으로 나누고 그 간격으로 0에서 오른쪽으로 {n}칸 간 곳에 있어."
    if topic == "improper_mixed":
        whole, remainder = divmod(n, d)
        if whole == 0:
            return f"{n}/{d}는 1보다 작아서 자연수 부분을 따로 적지 않아."
        if remainder == 0:
            return f"{n}/{d}는 {d}/{d}가 {whole}묶음이라서 자연수 {whole}이야."
        return f"{n}/{d}는 {d}/{d}가 {whole}묶음이고 {remainder}/{d}가 남아. 그래서 {whole}과 {remainder}/{d}야."
    if topic == "equivalent":
        if len(pairs) == 1:
            targets = target_denominators(message)
            answers = []
            for target in targets:
                numerator, remainder = divmod(n * target, d)
                if remainder:
                    answers.append(f"{n}/{d}와 크기가 같고 아래 숫자가 {target}인 분수는 만들 수 없어.")
                else:
                    answers.append(f"{n}/{d}와 크기가 같고 아래 숫자가 {target}인 분수는 {numerator}/{target}야.")
            if answers:
                return " ".join(answers)
            factor = equivalent_factor(normalize(message)) or 2
            return f"{n}/{d}의 위와 아래에 각각 {factor}를 곱하면 같은 크기의 {n * factor}/{d * factor}가 돼."
        m, e = pairs[1]
        if Fraction(n, d) == Fraction(m, e):
            return f"{n}/{d}와 {m}/{e}는 전체에서 차지하는 크기가 같아."
        return f"{n}/{d}와 {m}/{e}는 전체에서 차지하는 크기가 달라."
    if topic in ("same_denominator", "same_numerator"):
        descending = any(cue in normalize(message) for cue in ("큰순서", "큰것부터", "내림차순"))
        ordered = sorted(pairs, key=lambda pair: Fraction(*pair), reverse=descending)
        if Fraction(*ordered[0]) == Fraction(*ordered[-1]):
            return "적어 준 분수는 모두 크기가 같아."
        parts = [f"{ordered[0][0]}/{ordered[0][1]}"]
        for left, right in zip(ordered, ordered[1:]):
            symbol = "=" if Fraction(*left) == Fraction(*right) else ">" if descending else "<"
            parts.extend((symbol, f"{right[0]}/{right[1]}"))
        return f"{'큰' if descending else '작은'} 쪽부터 쓰면 {' '.join(parts)}야."
    return ""


def instructional_hint(source: dict, exercise: dict) -> str:
    return exercise["practice_hint"] if exercise["level"] == "advanced" else source["hint"]


def write(state: State) -> dict:
    start = perf_counter()
    source, exercise = state["sources"][0], state["exercise"]
    conclusion = specific_conclusion(state["numbers"], state["topic"], state["message"]) or source["excerpt"]
    facts = {"rule": source["excerpt"], "conclusion": conclusion}
    emotion = state["emotion"]
    preference = state.get("explanation_preference")
    hint = instructional_hint(source, exercise)
    opening = ""
    if emotion == "불안":
        opening = "틀릴까 걱정될 수 있어."
    elif emotion == "좌절":
        opening = "여러 번 해 봤는데 막힐 수 있어." if "해도" in normalize(state["emotion_evidence"]) else "풀다가 막힌 느낌이 들 수 있어."
    if preference == "example":
        support = source["example"]
    elif preference == "hint":
        support = hint
    elif state["uncertain"]:
        support = "생활 속 예와 한 단계 힌트 중 어느 쪽이 편해?"
    elif emotion == "불안":
        support = hint
    elif emotion == "좌절":
        support = f"이번에는 한 가지만 해 보자. {hint}"
    elif emotion == "지루함":
        support = "이번에는 짧은 퀴즈로 확인해 보자."
    else:
        support = source["example"]
        if exercise["level"] == "advanced":
            support = f"{support} 연습 문제는 이렇게 시작해 봐. {hint}"
    core = conclusion if conclusion == facts["rule"] else f"{facts['rule']} {conclusion}"
    question = f"{LEVEL_LABELS[exercise['level']]} 문제 · {exercise['prompt']}"
    reply = "\n\n".join(part for part in (opening, core, support, question, f"출처 · {source['reference']}") if part)
    detail = f"선택한 설명: {EXPLANATION_PREFERENCES[preference]}" if preference else state["style"]
    return {"status": "awaiting_approval", "reply": reply, "facts": facts, "opening": opening, "support": support,
            "events": [event("write", "compose", "draft", start, detail=detail)]}


def approval(state: State) -> dict:
    decision = interrupt({"kind": "teacher_review_simulation", "run_id": state["run_id"]})
    start = perf_counter()
    if decision == "approve":
        return {"status": "approved", "events": [event("approval", "review", "approved", start, detail="시연 검토 승인")]}
    if decision != "reject":
        raise ValueError("승인값은 approve 또는 reject입니다.")
    return {"status": "rejected", "reply": "이 설명은 시연 검토에서 반려되었습니다. 질문을 다시 보내면 새 답안을 만들 수 있어요.",
            "events": [event("approval", "review", "rejected", start, detail="시연 검토 반려")]}


class TutorRuntime:
    """하나의 FastMCP 프로세스와 개수 제한을 둔 LangGraph 세션을 관리한다."""

    def __init__(self, db_path: Path = config.DEFAULT_DB_PATH, session_student_id: str = config.DEFAULT_STUDENT_ID,
                 *, document_path: Path = config.DOC_FILE):
        self.db_path = Path(db_path)
        self.document_path = Path(document_path)
        transport = PythonStdioTransport(config.ROOT / "mcp_server.py", python_cmd=sys.executable,
                                         env={"FRACTION_TUTOR_DB_PATH": str(self.db_path.resolve()),
                                              "FRACTION_TUTOR_STUDENT": session_student_id,
                                              "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"})
        self.client = Client(transport, timeout=config.MCP_TIMEOUT, init_timeout=8, cache=False)
        self.checkpointer = InMemorySaver()
        self.graph = self.build_graph()
        self.sessions: OrderedDict[str, None] = OrderedDict()
        self.operations = asyncio.Lock()

    async def __aenter__(self):
        initialize_demo_db(self.db_path)
        await self.client.__aenter__()
        try:
            tools = await self.client.list_tools()
            if not MCP_TOOLS.issubset(tool.name for tool in tools):
                raise RuntimeError("시연에 필요한 MCP 학습 도구가 연결되지 않았습니다.")
        except BaseException:
            await self.client.__aexit__(*sys.exc_info())
            raise
        return self

    async def __aexit__(self, *exc):
        return await self.client.__aexit__(*exc)

    async def call_tool(self, node: str, tool: str, **args) -> tuple[dict, dict]:
        start = perf_counter()
        if tool not in MCP_TOOLS:
            raise ValueError("허용된 MCP 학습 도구만 호출할 수 있습니다.")
        try:
            response = await self.client.call_tool(tool, args, raise_on_error=False)
            data = response.structured_content
            if response.is_error or not isinstance(data, dict):
                data = {"error": "backend_unavailable"}
        except Exception as error:
            data = {"error": "backend_unavailable"}
            return data, event(node, "mcp_tool", "error", start, tool=tool, detail=type(error).__name__)
        code = data.get("error", "")
        if code:
            return data, event(node, "mcp_tool", "error", start, tool=tool, detail=code)
        detail = {
            "get_student_profile": f"{data.get('grade')}학년 · {data.get('progress')}",
            "get_learning_history": f"{data.get('recent_correct')}/{data.get('recent_total')} · 이력 #{data.get('revision')}",
            "get_practice_exercise": f"{data.get('exercise_id')} · {LEVEL_LABELS.get(data.get('level'))} · 이력 #{data.get('history_revision')}",
            "check_practice_answer": f"{'정답' if data.get('is_correct') else '오답'} · 이력 #{data.get('history', {}).get('revision')}",
        }[tool]
        return data, event(node, "mcp_tool", "ok", start, tool=tool, detail=detail)

    async def system_worker(self, state: State) -> dict:
        profile, profile_event = await self.call_tool("system_worker", "get_student_profile", student_id=state["student_id"])
        if "error" in profile:
            return {"error_code": profile["error"], "events": [profile_event]}
        if profile.get("grade") not in config.SUPPORTED_GRADES:
            return {"profile": profile, "error_code": "unsupported_grade", "events": [profile_event]}
        history, history_event = await self.call_tool("system_worker", "get_learning_history", student_id=state["student_id"])
        if "error" in history:
            return {"profile": profile, "error_code": history["error"], "events": [profile_event, history_event]}
        return {"profile": profile, "history": history, "events": [profile_event, history_event]}

    def document_worker(self, state: State) -> dict:
        start = perf_counter()
        tool = "search_policy"
        try:
            result = retrieve(state["message"], state["profile"]["grade"], self.document_path)
        except (OSError, ValueError) as error:
            return {"error_code": "document_unavailable", "events": [event("document_worker", "rag_tool", "error", start,
                                                                          tool=tool, detail=type(error).__name__)]}
        if result.error:
            return {"topic": result.topic, "error_code": result.error,
                    "events": [event("document_worker", "rag_tool", "empty", start, tool=tool, detail=result.error)]}
        return {"topic": result.topic, "numbers": result.numbers, "sources": list(result.sources),
                "events": [event("document_worker", "rag_tool", "ok", start, tool=tool,
                                 detail=", ".join(f"{source['reference']} v{source['version']} L{source['excerpt_line']}"
                                                  for source in result.sources))]}

    async def exercise_worker(self, state: State) -> dict:
        exercise, lookup_event = await self.call_tool("exercise_worker", "get_practice_exercise", student_id=state["student_id"],
                                                      topic=state["topic"], history_revision=state["history"]["revision"])
        if "error" in exercise:
            return {"error_code": exercise["error"], "events": [lookup_event]}
        return {"exercise": exercise, "events": [lookup_event]}

    def build_graph(self):
        graph = StateGraph(State)
        for node in (analyze, handoff, supervisor, self.system_worker, self.document_worker, self.exercise_worker,
                     ground, clarify, write, approval):
            graph.add_node(node.__name__, node)
        graph.add_edge(START, "analyze")
        graph.add_conditional_edges("analyze", lambda state: bool(state["handoff_reason"]), {True: "handoff", False: "supervisor"})
        graph.add_edge("handoff", END)
        graph.add_edge("supervisor", "system_worker")
        for current, following in (("system_worker", "document_worker"), ("document_worker", "exercise_worker")):
            graph.add_conditional_edges(current, lambda state: bool(state.get("error_code")), {True: "ground", False: following})
        graph.add_edge("exercise_worker", "ground")
        graph.add_conditional_edges("ground", lambda state: bool(state["error_code"]), {True: "clarify", False: "write"})
        graph.add_edge("clarify", END)
        graph.add_edge("write", "approval")
        graph.add_edge("approval", END)
        return graph.compile(checkpointer=self.checkpointer)

    @staticmethod
    def graph_config(run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id}, "recursion_limit": config.GRAPH_LIMIT}

    @staticmethod
    def public(state: dict) -> dict:
        fields = ("run_id", "status", "reply", "emotion", "emotion_evidence", "uncertain", "style", "topic", "profile",
                  "history", "sources", "exercise", "events", "error_code", "facts", "opening", "support",
                  "emotion_basis", "explanation_preference")
        defaults = {"sources": [], "events": [], "profile": None, "history": None, "topic": None, "exercise": None, "error_code": ""}
        return {field: state.get(field, defaults.get(field)) for field in fields}

    async def start(self, message: str, student_id: str = config.DEFAULT_STUDENT_ID, *,
                    explanation_preference: str | None = None) -> dict:
        message = message.strip()
        if not message or len(message) > config.MAX_QUESTION_LENGTH:
            raise ValueError(f"질문은 1~{config.MAX_QUESTION_LENGTH}자 안에서 써 줘.")
        student_id = student_id.strip().upper()
        if not student_id or len(student_id) > 16:
            raise ValueError("가상 학생 번호를 확인해 줘.")
        if explanation_preference is not None and explanation_preference not in EXPLANATION_PREFERENCES:
            raise ValueError("생활 속 예와 한 단계 힌트 중 골라 줘.")
        async with self.operations:
            if len(self.sessions) >= config.MAX_SESSIONS:
                expired, _ = self.sessions.popitem(last=False)
                await self.checkpointer.adelete_thread(expired)
            run_id = uuid4().hex
            start_time = perf_counter()
            initial = {"run_id": run_id, "student_id": student_id, "message": message, "explanation_preference": explanation_preference,
                       "events": [event("start", "start", "ok", start_time, detail="로컬 문서와 MCP stdio 사용")]}
            try:
                result = await self.graph.ainvoke(initial, self.graph_config(run_id))
            except BaseException:
                await self.checkpointer.adelete_thread(run_id)
                raise
            self.sessions[run_id] = None
            return self.public(result)

    async def saved_state(self, run_id: str) -> State:
        if run_id not in self.sessions:
            raise ValueError("시연 대화가 만료되었어요. 새 질문을 보내 줘.")
        self.sessions.move_to_end(run_id)
        return (await self.graph.aget_state(self.graph_config(run_id))).values

    async def resume(self, run_id: str, decision: str) -> dict:
        if decision not in ("approve", "reject"):
            raise ValueError("승인값은 approve 또는 reject입니다.")
        async with self.operations:
            state = await self.saved_state(run_id)
            if state["status"] == {"approve": "approved", "reject": "rejected"}[decision]:
                return self.public(state)
            if state["status"] != "awaiting_approval":
                raise ValueError("검토를 기다리는 설명만 승인하거나 반려할 수 있어요.")
            return self.public(await self.graph.ainvoke(Command(resume=decision), self.graph_config(run_id)))

    async def submit_answer(self, run_id: str, answer: str) -> dict:
        answer = answer.strip()
        if not answer or len(answer) > 40:
            raise ValueError("답은 1~40자 안에서 분수로 써 줘.")
        async with self.operations:
            state = await self.saved_state(run_id)
            if (saved := state.get("grade_result")) is not None:
                if answer != state["submitted_answer"]:
                    raise ValueError("이미 답을 확인했어요. 새 문제를 풀어 봐요.")
                return {**self.public(state), **saved}
            if state["status"] != "approved":
                raise ValueError("검토를 통과한 설명에서 연습 답을 확인할 수 있어요.")
            raw, check = await self.call_tool("practice", "check_practice_answer", student_id=state["student_id"],
                                              exercise_id=state["exercise"]["exercise_id"], topic=state["topic"], answer=answer,
                                              history_revision=state["history"]["revision"], run_id=run_id)
            if code := raw.get("error"):
                status = "answer_invalid" if code == "invalid_answer" else "answer_unavailable"
                return {**self.public(state), "status": status, "error_code": code, "events": [*state["events"], check],
                        "feedback": raw.get("notice", CLARIFICATIONS.get(code, CLARIFICATIONS["backend_unavailable"]))}
            hint = instructional_hint(state["sources"][0], state["exercise"])
            feedback = "맞았어!" if raw["is_correct"] else f"한 번 더 살펴보자. {hint}"
            explanation = raw["assessment"]["explanation"]
            result = {"status": "graded", **raw, "feedback": f"{feedback} {explanation} {raw['history']['level_reason']}"}
            updates = {"status": "graded", "grade_result": result, "submitted_answer": answer, "events": [check], "history": raw["history"]}
            await self.graph.aupdate_state(self.graph_config(run_id), updates, as_node="approval")
            return {**self.public(await self.saved_state(run_id)), **result}


async def run_cli(args):
    student = args.student
    if not student:
        student = "S999" if args.case == "missing" else config.DEFAULT_STUDENT_ID
    async with TutorRuntime(db_path=args.db, session_student_id=args.session_student) as tutor:
        result = await tutor.start(args.message if args.message is not None else config.CASES[args.case], student,
                                   explanation_preference=args.preference)
        if result["status"] == "awaiting_approval" and args.decision != "pause":
            result = await tutor.resume(result["run_id"], args.decision)
        if args.answer is not None:
            result = await tutor.submit_answer(result["run_id"], args.answer)
    if args.jsonl:
        with args.jsonl.open("a", encoding="utf-8") as stream:
            for row in result["events"]:
                stream.write(json.dumps({"run_id": result["run_id"], **row}, ensure_ascii=False) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=config.SERVICE)
    parser.add_argument("--case", choices=config.CASES, default="neutral")
    parser.add_argument("--message")
    parser.add_argument("--student")
    parser.add_argument("--session-student", default=config.DEFAULT_STUDENT_ID)
    parser.add_argument("--db", type=Path, default=config.DEFAULT_DB_PATH)
    parser.add_argument("--decision", choices=("pause", "approve", "reject"), default="pause")
    parser.add_argument("--answer")
    parser.add_argument("--preference", choices=EXPLANATION_PREFERENCES)
    parser.add_argument("--jsonl", type=Path)
    asyncio.run(run_cli(parser.parse_args()))
