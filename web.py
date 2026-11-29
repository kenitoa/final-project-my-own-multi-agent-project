"""Local web interface for the fractions tutor."""

import argparse
import json
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from config import DEFAULT_DB_PATH, DEFAULT_STUDENT_ID, MAX_QUESTION_LENGTH, QUESTIONS
from demo_data import get_demo_history, set_demo_history
from tutor import TutorRuntime

STATIC_DIR = Path(__file__).with_name("static")
MAX_REQUEST_BYTES = 4096


def text_field(body, name, limit):
    value = body.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise HTTPException(400, f"{name} 입력을 확인해 주세요.")
    return value.strip()


async def read_json(request):
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, "분수 탐험 교실에서 다시 시도해 주세요.")
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
        raise HTTPException(415, "JSON 요청 형식이 필요해요.")

    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_REQUEST_BYTES:
            raise HTTPException(413, "입력이 너무 길어요.")
        raw.extend(chunk)
    try:
        body = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, "요청 형식을 확인해 주세요.") from exc
    if not isinstance(body, dict):
        raise HTTPException(400, "요청 형식을 확인해 주세요.")
    return body


async def api_error(request, error):
    return JSONResponse({"error": error.detail}, status_code=error.status_code)


async def index(request):
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


def demo_state(db_path):
    return {
        "student_id": DEFAULT_STUDENT_ID,
        "history": get_demo_history(db_path),
        "questions": list(QUESTIONS.values()),
    }


async def demo(request):
    db_path = request.app.state.db_path
    if request.method == "POST":
        body = await read_json(request)
        level = text_field(body, "level", 12)
        if level not in {"basic", "advanced"}:
            raise HTTPException(400, "가상 기록은 기초 또는 심화로 선택해 주세요.")
        set_demo_history(db_path, level)
    return JSONResponse(demo_state(db_path))


async def ask(request):
    body = await read_json(request)
    message = text_field(body, "message", MAX_QUESTION_LENGTH)
    student_id = text_field(body, "student_id", 16)
    preference = body.get("preference")
    if preference not in (None, "example", "hint"):
        raise HTTPException(400, "생활 예 또는 한 단계 힌트를 선택해 주세요.")
    result = await request.app.state.tutor.start(message, student_id, explanation_preference=preference)
    return JSONResponse(result)


async def review(request):
    body = await read_json(request)
    run_id = text_field(body, "run_id", 64)
    decision = text_field(body, "decision", 12)
    if decision not in {"approve", "reject"}:
        raise HTTPException(400, "승인 또는 수정 요청을 선택해 주세요.")
    try:
        result = await request.app.state.tutor.resume(run_id, decision)
    except (KeyError, ValueError) as exc:
        raise HTTPException(409, "검토할 초안을 찾을 수 없어요. 질문을 다시 보내 주세요.") from exc
    return JSONResponse(result)


async def submit_answer(request):
    body = await read_json(request)
    run_id = text_field(body, "run_id", 64)
    answer = text_field(body, "answer", 40)
    try:
        result = await request.app.state.tutor.submit_answer(run_id, answer)
    except (KeyError, ValueError) as exc:
        raise HTTPException(409, "문제를 승인한 뒤 답을 한 번 제출해 주세요.") from exc
    return JSONResponse(result)


def create_app(db_path=DEFAULT_DB_PATH):
    @asynccontextmanager
    async def lifespan(app):
        async with TutorRuntime(db_path=db_path) as tutor:
            app.state.tutor = tutor
            app.state.db_path = db_path
            yield

    return Starlette(
        lifespan=lifespan,
        middleware=[
            Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"]),
        ],
        routes=[
            Route("/", index),
            Route("/api/demo", demo, methods=["GET", "POST"]),
            Route("/api/ask", ask, methods=["POST"]),
            Route("/api/review", review, methods=["POST"]),
            Route("/api/answer", submit_answer, methods=["POST"]),
            Mount("/static", app=StaticFiles(directory=STATIC_DIR)),
        ],
        exception_handlers={HTTPException: api_error},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    options = parser.parse_args()
    uvicorn.run(create_app(options.db), host="127.0.0.1", port=options.port, access_log=False)
