"use strict";

const $ = (id) => document.getElementById(id);
const question = $("question");
const student = $("student-id");
const settings = $("demo-panel");
const askButton = $("submit-question");
const reviewButtons = [$("review-approve"), $("review-reject")];
const demoButtons = [$("demo-basic"), $("demo-advanced")];
const answerInput = $("exercise-answer");
const responseCard = $("response-card");

const labels = {
  awaiting_approval: ["검토 대기", "pending"],
  approved: ["모의 승인 완료", ""],
  rejected: ["수정 요청", "rejected"],
  handoff: ["모의 이관", "pending"],
  needs_clarification: ["추가 확인", "pending"],
};
const emotionNames = {
  neutral: "중립",
  anxious: "불안 표현",
  anxiety: "불안 표현",
  frustrated: "좌절 표현",
  frustration: "좌절 표현",
  bored: "지루함 표현",
  boredom: "지루함 표현",
  uncertain: "불확실",
};
const choiceTitles = new Map([
  [0, "분자와 분모의 뜻"],
  [1, "분모가 같을 때"],
  [3, "같은 크기의 분수"],
]);

let currentResult = null;
let demoState = null;

function setStatus(id, message, type = "") {
  const status = $(id);
  status.textContent = message;
  status.className = type ? "status " + type : "status";
}

async function api(path, payload) {
  const options = payload === undefined ? {} : {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload),
  };
  const response = await fetch("/api/" + path, options);
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    throw new Error(data?.error || "응답을 받지 못했어요. 잠시 후 다시 해 봐요.");
  }
  return data;
}

function node(tag, value, className) {
  const element = document.createElement(tag);
  element.textContent = value;
  if (className) element.className = className;
  return element;
}

function renderDemoState() {
  const selected = student.value.trim().toUpperCase() || demoState?.student_id || "S001";
  const history = selected === demoState?.student_id ? demoState.history : null;
  $("current-student").textContent = selected;
  $("current-score").textContent = history ? history.recent_correct + " / " + history.recent_total : "—";
  $("current-revision").textContent = history?.revision ?? "—";
}

function renderChoices(questions) {
  const suggestions = $("suggestions");
  suggestions.replaceChildren();
  for (const [position, title] of choiceTitles) {
    if (!questions[position]) continue;
    const button = node("button", title + " ↗", "choice");
    button.type = "button";
    button.dataset.question = questions[position];
    button.setAttribute("aria-pressed", "false");
    button.addEventListener("click", () => {
      question.value = button.dataset.question;
      question.focus();
      syncChoices();
    });
    suggestions.append(button);
  }
}

function syncChoices() {
  for (const button of $("suggestions").children) {
    button.setAttribute("aria-pressed", String(button.dataset.question === question.value));
  }
}

function showEvidence(result) {
  $("evidence-empty").hidden = true;
  $("evidence-content").hidden = false;
  const emotion = result.uncertain ? "추정하기 어려움" : emotionNames[result.emotion] || result.emotion || "확인할 표현 없음";
  const cue = Array.isArray(result.emotion_evidence) ? result.emotion_evidence.join(", ") : result.emotion_evidence;
  $("emotion-summary").replaceChildren(
    node("h3", "마음 표현 · " + emotion),
    node("p", cue ? "살펴본 표현  “" + cue + "”" : "질문에 나타난 단서를 바탕으로 살폈어요."),
  );

  const sources = $("source-list");
  sources.replaceChildren();
  for (const source of result.sources || []) {
    const item = node("div", "", "source-entry");
    item.append(
      node("strong", [source.title, source.section].filter(Boolean).join(" · ")),
      node("p", source.excerpt),
    );
    const citation = [source.reference, source.version ? "판본 " + source.version : ""].filter(Boolean).join(" · ");
    if (citation) item.append(node("p", citation));
    sources.append(item);
  }
  if (!sources.childElementCount) sources.append(node("p", "이번에 확인한 문서 근거가 없어요."));

  const rows = [];
  if (result.profile) {
    const {student_id, grade, progress} = result.profile;
    rows.push([student_id, grade + "학년", progress].filter(Boolean).join(" · "));
  }
  if (result.history) {
    const {revision, recent_correct, recent_total} = result.history;
    rows.push("조회 기록 " + revision + " · 최근 정답 " + recent_correct + "/" + recent_total);
  }
  if (result.exercise) {
    rows.push("연습문제 " + result.exercise.exercise_id + " · " + levelName(result.exercise.level));
  }
  if (!rows.length) rows.push("이번에 확인한 학습 기록이 없어요.");
  $("system-summary").replaceChildren(...rows.map((row) => node("p", row)));

  $("event-list").replaceChildren(...(result.events || []).map((event) => {
    const pieces = [event.tool || event.node, event.event, event.status, event.ms == null ? null : event.ms + " ms", event.detail];
    return node("li", pieces.filter(Boolean).join(" · "));
  }));
}

function levelName(level) {
  return level === "advanced" ? "심화" : "기초";
}

function showResult(result) {
  currentResult = result;
  const [label, theme] = labels[result.status] || ["확인 완료", ""];
  const status = $("response-status");
  status.textContent = label;
  status.className = theme ? "pill " + theme : "pill";
  $("response-text").textContent = result.reply;
  $("review-panel").hidden = result.status !== "awaiting_approval";
  const exercisePanel = $("exercise-panel");
  const exercise = result.exercise;
  exercisePanel.hidden = !exercise || !["awaiting_approval", "approved"].includes(result.status);
  exercisePanel.classList.toggle("locked", result.status !== "approved");
  if (exercise) {
    $("exercise-prompt").textContent = exercise.prompt;
    $("exercise-level").textContent = levelName(exercise.level);
  }
  answerInput.value = "";
  setStatus("exercise-feedback", "");
  showEvidence(result);
  responseCard.hidden = false;
}

$("question-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (askButton.disabled) return;
  const message = question.value.trim();
  if (!message) {
    setStatus("request-status", "궁금한 내용을 적어 주세요.", "error");
    question.focus();
    return;
  }
  askButton.disabled = true;
  setStatus("request-status", "분수 자료와 학습 기록을 살펴보고 있어요.");
  try {
    showResult(await api("ask", {message, student_id: student.value.trim().toUpperCase() || "S001"}));
    setStatus("request-status", "");
    responseCard.focus();
  } catch (error) {
    setStatus("request-status", error.message, "error");
  } finally {
    askButton.disabled = false;
  }
});

async function review(decision) {
  if (!currentResult || reviewButtons.some((button) => button.disabled)) return;
  const runId = currentResult.run_id;
  for (const button of reviewButtons) button.disabled = true;
  try {
    const result = await api("review", {run_id: runId, decision});
    if (currentResult?.run_id === runId) {
      showResult(result);
      if (result.status === "approved" && !answerInput.closest("section").hidden) answerInput.focus();
      else responseCard.focus();
    }
  } catch (error) {
    setStatus("request-status", error.message, "error");
  } finally {
    for (const button of reviewButtons) button.disabled = false;
  }
}

$("exercise-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("submit-exercise");
  const answer = answerInput.value.trim();
  if (!answer || !currentResult || button.disabled) return;
  const runId = currentResult.run_id;
  button.disabled = true;
  try {
    const result = await api("answer", {run_id: runId, answer});
    if (currentResult?.run_id === runId) {
      if (result.events) {
        currentResult.events = result.events;
        showEvidence(currentResult);
      }
      const feedback = result.feedback || "풀이를 확인했어요.";
      $("exercise-panel").classList.toggle("locked", result.status === "graded");
      const theme = result.status !== "graded" ? "error" : result.is_correct ? "success" : "";
      setStatus("exercise-feedback", feedback, theme);
    }
    demoState = await api("demo");
    renderDemoState();
  } catch (error) {
    setStatus("exercise-feedback", error.message, "error");
  } finally {
    button.disabled = false;
  }
});

async function changeDemo(level) {
  if (demoButtons.some((button) => button.disabled)) return;
  for (const button of demoButtons) button.disabled = true;
  try {
    demoState = await api("demo", {level});
    renderDemoState();
    const history = demoState.history;
    setStatus("demo-status", levelName(level) + " 기록을 적용했어요. 최근 정답 " + history.recent_correct + "/" + history.recent_total + " · 기록 " + history.revision, "success");
  } catch (error) {
    setStatus("demo-status", error.message, "error");
  } finally {
    for (const button of demoButtons) button.disabled = false;
  }
}

question.addEventListener("input", syncChoices);
question.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") $("question-form").requestSubmit();
});
student.addEventListener("input", renderDemoState);
$("open-demo").addEventListener("click", () => settings.showModal());
$("review-approve").addEventListener("click", () => review("approve"));
$("review-reject").addEventListener("click", () => review("reject"));
$("demo-basic").addEventListener("click", () => changeDemo("basic"));
$("demo-advanced").addEventListener("click", () => changeDemo("advanced"));

api("demo").then((data) => {
  demoState = data;
  renderDemoState();
  renderChoices(data.questions);
}).catch((error) => setStatus("request-status", error.message, "error"));
