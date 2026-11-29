"use strict";

const $ = (id) => document.getElementById(id);
const question = $("question");
const student = $("student-id");
const settings = $("demo-panel");
const profileSelect = $("demo-student");
const applyProfile = $("apply-demo-student");
const askButton = $("submit-question");
const reviewButtons = [$("review-approve"), $("review-reject")];
const demoButtons = [$("demo-basic"), $("demo-advanced")];
const answerInput = $("exercise-answer");
const responseCard = $("response-card");

const labels = {
  awaiting_approval: ["검토 대기", "pending"],
  approved: ["모의 승인 완료", ""],
  graded: ["풀이 확인 완료", ""],
  rejected: ["수정 요청", "rejected"],
  handoff: ["모의 이관", "pending"],
  needs_clarification: ["추가 확인", "pending"],
};
const emotionNames = {
  중립: "중립",
  불안: "불안 표현",
  좌절: "좌절 표현",
  지루함: "지루함 표현",
};
const emotionNotes = {
  mixed: "여러 표현이 함께 나왔어요. 원하는 설명 방식을 골라 보세요.",
  ambiguous: "표현만으로는 추정하기 어려워요. 원하는 설명 방식을 골라 보세요.",
  negated: "질문에 감정을 부정하는 표현이 있었어요.",
  none: "분류할 만한 감정 표현이 보이지 않았어요.",
};
const choiceTitles = new Map([
  [0, "분자와 분모의 뜻"],
  [1, "분모가 같을 때"],
  [3, "같은 크기의 분수"],
]);

let currentResult = null;
let demoState = null;
let lastSubmission = null;
let lastComparable = null;
let submissionNumber = 0;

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
  const profile = demoState?.students.find((item) => item.student_id === selected);
  $("current-student").textContent = profile ? selected + " · " + profile.grade + "학년" : selected;
  $("current-score").textContent = history ? history.recent_correct + " / " + history.recent_total : "—";
  $("current-revision").textContent = history?.revision ?? "—";
  const attempts = $("current-attempts");
  attempts.replaceChildren(...(history?.attempts || []).map((correct, index) => {
    const item = node("li", correct ? "✓" : "×", correct ? "" : "missed");
    item.setAttribute("aria-label", (index + 1) + "번째 풀이 " + (correct ? "정답" : "오답"));
    return item;
  }));
  attempts.hidden = !attempts.childElementCount;
  const previousRevision = currentResult?.history?.revision;
  const changed = history && selected === lastSubmission?.studentId && previousRevision != null && history.revision !== previousRevision;
  $("record-note").textContent = changed && currentResult.status !== "graded"
    ? "기록이 바뀌었어요. 질문을 다시 보내면 새 기록을 읽어요."
    : "질문할 때마다 MCP가 현재 기록을 읽어 와요.";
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
  const emotion = $("emotion-summary");
  const cue = result.emotion_evidence;
  emotion.replaceChildren(node("h3", "마음 표현 · " + emotionName(result)));
  if (cue) emotion.append(node("p", "살펴본 표현  “" + cue + "”"));
  const note = emotionNotes[result.emotion_basis];
  if (note) emotion.append(node("p", note));

  const sources = $("source-list");
  sources.replaceChildren();
  for (const source of result.sources || []) {
    const item = node("div", "", "source-entry");
    item.append(
      node("strong", [source.title, source.section + "절", source.section_name].filter(Boolean).join(" · ")),
      node("p", source.excerpt),
    );
    const location = source.path && source.excerpt_line ? source.path + ":" + source.excerpt_line : source.path;
    const citation = ["판본 " + source.version, location].filter(Boolean).join(" · ");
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
    if (result.exercise.level_reason) rows.push(result.exercise.level_reason);
  }
  if (!rows.length) rows.push("이번에 확인한 학습 기록이 없어요.");
  $("system-summary").replaceChildren(...rows.map((row) => node("p", row)));

  $("event-list").replaceChildren(...(result.events || []).map((event) => {
    const pieces = [event.tool || event.node, event.event, event.status, event.ms == null ? null : event.ms + " ms", event.detail];
    return node("li", pieces.filter(Boolean).join(" · "));
  }));
}

function emotionName(result) {
  return result.uncertain ? "판단 보류" : emotionNames[result.emotion] || result.emotion || "확인할 표현 없음";
}

function levelName(level) {
  return level === "advanced" ? "심화" : "기초";
}

function renderCompareSide(id, title, run) {
  $(id).replaceChildren(
    node("h3", title + " · 질문 " + run.number),
    node("p", run.message, "compare-ask"),
    node("p", run.studentId + " · " + run.grade + "학년"),
    node("p", "마음 표현 " + run.emotion),
    node("p", "문서 " + run.section + "절 · 판본 " + run.version),
    node("p", "기록 " + run.revision + " · 정답 " + run.score),
    node("p", "문제 " + run.exercise + " · " + run.level),
    node("p", run.support, "compare-support"),
  );
}

function compareWithPrevious(result, submission) {
  const panel = $("compare-panel");
  panel.hidden = true;
  if (!result.facts || !result.history || !result.exercise || !result.sources.length) {
    lastComparable = null;
    return;
  }
  const {section, version, document_id, source_sha256} = result.sources[0];
  const {revision, recent_correct, recent_total} = result.history;
  const current = {
    ...submission, topic: result.topic, emotion: emotionName(result),
    grade: result.profile.grade, progress: result.profile.progress,
    section, version, document_id, source_sha256, revision,
    score: recent_correct + "/" + recent_total, exercise: result.exercise.exercise_id,
    level: levelName(result.exercise.level),
    rule: result.facts.rule, conclusion: result.facts.conclusion,
    support: [result.opening, result.support].filter(Boolean).join(" "),
  };
  const before = lastComparable;
  lastComparable = current;
  if (!before || before.topic !== current.topic) return;
  const sameStudent = before.studentId === current.studentId;
  if (!sameStudent && (before.grade !== current.grade || before.progress !== current.progress ||
      before.message !== current.message || before.preference !== current.preference)) return;
  renderCompareSide("compare-before", "이전", before);
  renderCompareSide("compare-current", "현재", current);
  const sameSource = before.document_id === document_id && before.section === section &&
    before.version === version && before.source_sha256 === source_sha256;
  const sameFinding = before.rule === current.rule && before.conclusion === current.conclusion;
  const text = [
    sameSource ? "문서 근거 같음" : "문서 근거 바뀜",
    sameFinding ? "수학 설명 같음" : "수학 설명 바뀜",
    sameStudent ? (before.revision === revision ? "학습 기록 같음" : "학습 기록 바뀜") : "같은 학년·진도에서 학생 변경",
    before.exercise === current.exercise ? "확인 문제 같음" : "확인 문제 바뀜",
  ];
  $("compare-summary").textContent = text.join(" · ");
  panel.hidden = false;
}

function showResult(result) {
  currentResult = result;
  const [label, theme] = labels[result.status] || ["확인 완료", ""];
  const status = $("response-status");
  status.textContent = label;
  status.className = theme ? "pill " + theme : "pill";
  const facts = result.facts;
  const structured = Boolean(facts?.rule) && ["awaiting_approval", "approved", "graded"].includes(result.status);
  $("response-text").textContent = structured ? result.opening || "" : result.reply;
  $("response-text").hidden = !$("response-text").textContent;
  $("math-finding").hidden = !structured;
  $("math-rule").textContent = structured ? facts.rule : "";
  $("math-conclusion").textContent = structured && facts.conclusion !== facts.rule ? facts.conclusion || "" : "";
  $("math-conclusion").hidden = !$("math-conclusion").textContent;
  $("response-support").textContent = structured ? result.support || "" : "";
  $("response-support").hidden = !$("response-support").textContent;
  $("preference-actions").hidden = !structured || !result.uncertain || Boolean(lastSubmission?.preference);
  $("review-panel").hidden = result.status !== "awaiting_approval";
  $("review-feedback").hidden = true;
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
  $("exercise-assessment").hidden = true;
  showEvidence(result);
  responseCard.hidden = false;
}

async function submitQuestion(message, studentId, preference) {
  if (askButton.disabled) return;
  if (!message) {
    setStatus("request-status", "궁금한 내용을 적어 주세요.", "error");
    question.focus();
    return;
  }
  askButton.disabled = true;
  setStatus("request-status", "분수 자료와 학습 기록을 살펴보고 있어요.");
  try {
    const result = await api("ask", {message, student_id: studentId, preference});
    lastSubmission = {message, studentId, preference, number: ++submissionNumber};
    $("executed-question").textContent = message;
    $("executed-run").textContent = "질문 " + submissionNumber + " · " + result.run_id.slice(0, 8);
    showResult(result);
    compareWithPrevious(result, lastSubmission);
    renderDemoState();
    setStatus("request-status", "질문 " + submissionNumber + " 실행 완료", "success");
    responseCard.focus();
  } catch (error) {
    setStatus("request-status", error.message, "error");
  } finally {
    askButton.disabled = false;
  }
}

$("question-form").addEventListener("submit", (event) => {
  event.preventDefault();
  submitQuestion(question.value.trim(), student.value.trim().toUpperCase() || "S001");
});

function requestPreferredExplanation(preference) {
  if (!lastSubmission) return;
  question.value = lastSubmission.message;
  syncChoices();
  submitQuestion(lastSubmission.message, lastSubmission.studentId, preference);
}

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
    setStatus("review-feedback", error.message, "error");
    $("review-feedback").hidden = false;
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
      const assessment = result.assessment;
      $("exercise-assessment").textContent = assessment?.explanation && !feedback.includes(assessment.explanation)
        ? assessment.explanation : "";
      $("exercise-assessment").hidden = !$("exercise-assessment").textContent;
      if (result.status === "graded") {
        currentResult.status = result.status;
        $("response-status").textContent = labels.graded[0];
      }
    }
    if (result.status === "graded" && result.profile?.student_id === demoState?.student_id) {
      demoState.history = result.history;
      renderDemoState();
    }
  } catch (error) {
    setStatus("exercise-feedback", error.message, "error");
  } finally {
    button.disabled = false;
  }
});

async function changeDemo(level) {
  if (demoButtons.some((button) => button.disabled)) return;
  for (const button of demoButtons) button.disabled = true;
  profileSelect.disabled = true;
  applyProfile.disabled = true;
  try {
    demoState = await api("demo", {level});
    renderDemoState();
    const history = demoState.history;
    setStatus("demo-status", levelName(level) + " 기록을 적용했어요. 최근 정답 " + history.recent_correct + "/" + history.recent_total + " · 기록 " + history.revision, "success");
  } catch (error) {
    setStatus("demo-status", error.message, "error");
  } finally {
    profileSelect.disabled = false;
    updateProfileControls();
  }
}

function updateProfileControls() {
  const active = demoState?.student_id;
  applyProfile.disabled = !active || profileSelect.value === active;
  for (const button of demoButtons) button.disabled = active !== "S001";
}

function resetProfileActions() {
  if (!currentResult) return;
  $("review-panel").hidden = true;
  $("preference-actions").hidden = true;
  $("exercise-panel").classList.add("locked");
  $("response-status").textContent = "이전 학생 결과";
  $("response-status").className = "pill pending";
}

async function chooseProfile() {
  if (applyProfile.disabled) return;
  profileSelect.disabled = true;
  applyProfile.disabled = true;
  for (const button of demoButtons) button.disabled = true;
  setStatus("demo-status", "선택한 학생의 학습 기록 연결을 여는 중이에요.");
  try {
    demoState = await api("student", {student_id: profileSelect.value});
    student.value = demoState.student_id;
    resetProfileActions();
    renderDemoState();
    setStatus("demo-status", demoState.student_id + "에 연결했어요. 같은 질문을 다시 보낼 수 있어요.", "success");
  } catch (error) {
    setStatus("demo-status", error.message, "error");
  } finally {
    profileSelect.disabled = false;
    updateProfileControls();
  }
}

question.addEventListener("input", syncChoices);
question.addEventListener("keydown", (event) => {
  if (!event.isComposing && (event.ctrlKey || event.metaKey) && event.key === "Enter") $("question-form").requestSubmit();
});
student.addEventListener("input", renderDemoState);
$("open-demo").addEventListener("click", () => settings.showModal());
$("review-approve").addEventListener("click", () => review("approve"));
$("review-reject").addEventListener("click", () => review("reject"));
$("demo-basic").addEventListener("click", () => changeDemo("basic"));
$("demo-advanced").addEventListener("click", () => changeDemo("advanced"));
profileSelect.addEventListener("change", updateProfileControls);
applyProfile.addEventListener("click", chooseProfile);
$("prefer-example").addEventListener("click", () => requestPreferredExplanation("example"));
$("prefer-hint").addEventListener("click", () => requestPreferredExplanation("hint"));

api("demo").then((data) => {
  demoState = data;
  profileSelect.replaceChildren(...data.students.map((item) => {
    const option = node("option", item.student_id + " · " + item.grade + "학년");
    option.value = item.student_id;
    return option;
  }));
  profileSelect.value = data.student_id;
  student.value = data.student_id;
  updateProfileControls();
  renderDemoState();
  renderChoices(data.questions);
}).catch((error) => setStatus("request-status", error.message, "error"));
