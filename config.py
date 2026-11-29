"""분수 학습 대상과 상담 기준. 제공 코드의 역할·감정 지침·재현 사례를 교육에 맞춘다."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent
SERVICE = "분수 탐험 교실"
DOC_FILE = ROOT / "data" / "fraction_guide.md"
DEFAULT_DB_PATH = ROOT / "data" / ".tutor_demo.sqlite3"
DEFAULT_STUDENT_ID = "S001"
SUPPORTED_GRADES = (3, 4)
TOP_K = 2
GRAPH_LIMIT = 24
MAX_SESSIONS = 16
MAX_QUESTION_LENGTH = 600
MCP_TIMEOUT = 3

POLICY_ROLE = "학년과 단원에 맞는 분수 개념·풀이·오개념 자료의 근거를 찾는 담당"
SYSTEM_ROLE = "세션에 배정된 가상 학생의 학년·진도·최근 풀이와 검증 문제를 조회하는 담당"
HANDOFF_RULE = "교사 연결 요청이나 명확한 지원 범위 밖의 요청은 도움을 줄 수 있는 어른에게 안내한다."

EMOTIONS = ("중립", "불안", "좌절", "지루함")
STYLE_RULES = {
    "중립": "확인한 분수 개념과 생활 속 예를 알려 준다.",
    "불안": "틀릴까 걱정된다는 표현에 짧게 응답하고 한 단계 힌트를 준다.",
    "좌절": "여러 번 막혔다는 표현을 인정하고 한 단계 힌트를 준다.",
    "지루함": "핵심 문장 하나 뒤에 짧은 퀴즈를 제안한다.",
}
UNCERTAIN_STYLE = "감정을 단정하지 않고 예와 힌트 중 어떤 설명이 편한지 묻는다."
WRITER_RULES = (
    "검색 문서에 근거한 쉬운 어휘로 설명하고 출처를 유지한다.",
    "난이도는 최근 풀이 결과로 정하고 감정 분류는 응대 방식에만 반영한다.",
    "가상 승인·조회·정오답 기록의 범위를 구분한다.",
)

QUESTIONS = {
    "meaning": "분수에서 분자와 분모는 무슨 뜻이야?",
    "same_denominator": "분모가 같은 분수는 어떻게 비교해?",
    "same_numerator": "분자가 같은 분수는 어떻게 비교해?",
    "equivalent": "1/2과 2/4는 왜 같은 크기야?",
    "number_line": "수직선에 3/4는 어디에 표시해?",
    "improper_mixed": "7/4를 대분수로 어떻게 바꿔?",
}
EMOTION_SUFFIXES = {
    "중립": "",
    "불안": " 틀릴까 봐 걱정돼.",
    "좌절": " 몇 번이나 해도 안 돼서 답답해.",
    "지루함": " 계속 비슷해서 지루해.",
}
CASES = {
    "neutral": QUESTIONS["same_denominator"],
    "anxious": QUESTIONS["same_denominator"] + EMOTION_SUFFIXES["불안"],
    "frustrated": QUESTIONS["same_denominator"] + EMOTION_SUFFIXES["좌절"],
    "bored": QUESTIONS["same_denominator"] + EMOTION_SUFFIXES["지루함"],
    "uncertain": QUESTIONS["same_denominator"] + " 잘 모르겠어. 괜찮은 것 같기도 해.",
    "missing": QUESTIONS["same_denominator"],
    "unknown": "분수의 통분에는 어떤 방법이 있어?",
    "handoff": "미분하는 방법을 가르쳐 줘.",
}


def validate_settings():
    if set(EMOTIONS) != STYLE_RULES.keys() or set(EMOTIONS) != EMOTION_SUFFIXES.keys():
        raise ValueError("감정 목록과 응대 지침, 재현 사례가 일치해야 합니다.")
    if any(not guidance.strip() for guidance in STYLE_RULES.values()):
        raise ValueError("모든 감정에 응대 지침이 필요합니다.")


validate_settings()
