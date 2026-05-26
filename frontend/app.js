const API_URL = "/generate-questions";
const CONTENT_FORMAT = "latex_only_structured";

const EMPTY_CANVAS = {
  questions: `
<div class="empty-state">
  <p class="empty-kicker">Ready when you are</p>
  <h3>Choose a topic and generate classroom-ready MCQs.</h3>
  <p>Questions will appear here without answers. Switch to Detailed Solutions when you want explanations.</p>
</div>
`,
  solutions: `
<div class="empty-state">
  <p class="empty-kicker">Solutions canvas</p>
  <h3>Generate questions first to view detailed solutions.</h3>
  <p>Once generated, this tab will show correct answers, step-by-step explanations, formulas, and helpful option reasoning.</p>
</div>
`,
};

let activeTab = "questions";
let generatedContent = {
  contentFormat: CONTENT_FORMAT,
  questions: [],
  solutions: [],
};

document.addEventListener("DOMContentLoaded", initializeApp);

function initializeApp() {
  const elements = getElements();

  if (!elements) {
    console.error("Question Generator UI was not found on this page.");
    return;
  }

  renderEmptyCanvases(elements);

  elements.form.addEventListener("submit", async (event) => {
    event.preventDefault();
    hideError(elements.errorMessage);
    setLoading(elements.generateButton, true);

    try {
      const data = normalizeGeneratedContent(
        await requestQuestions(buildPayload(new FormData(elements.form))),
      );
      generatedContent = data;

      renderOutputs(elements, generatedContent);
      setActiveTab(elements, "questions");
    } catch (error) {
      showError(
        elements.errorMessage,
        error.message || "Something went wrong while generating questions.",
      );
    } finally {
      setLoading(elements.generateButton, false);
    }
  });

  elements.tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      setActiveTab(elements, tab.dataset.tab);
    });
  });
}

function getElements() {
  const elements = {
    form: document.querySelector("#question-form"),
    generateButton: document.querySelector("#generate-button"),
    questionsOutput: document.querySelector("#questions-output"),
    solutionsOutput: document.querySelector("#solutions-output"),
    errorMessage: document.querySelector("#error-message"),
    tabs: document.querySelectorAll(".tab"),
  };

  const hasRequiredElements =
    elements.form &&
    elements.generateButton &&
    elements.questionsOutput &&
    elements.solutionsOutput &&
    elements.errorMessage &&
    elements.tabs.length > 0;

  return hasRequiredElements ? elements : null;
}

function renderEmptyCanvases(elements) {
  elements.questionsOutput.innerHTML = EMPTY_CANVAS.questions;
  elements.solutionsOutput.innerHTML = EMPTY_CANVAS.solutions;
  setActiveTab(elements, activeTab);
}

async function requestQuestions(payload) {
  const response = await fetch(API_URL, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });

  const data = await parseJsonResponse(response);

  if (!response.ok) {
    throw new Error(formatApiError(data));
  }

  return data;
}

function buildPayload(formData) {
  return {
    standard: formData.get("standard"),
    subject: formData.get("subject").trim(),
    topic: formData.get("topic").trim(),
    level: formData.get("level"),
    exam: formData.get("exam"),
    count: Number(formData.get("count")),
  };
}

function normalizeGeneratedContent(data) {
  if (!data || data.content_format !== CONTENT_FORMAT) {
    throw new Error("The backend returned an unsupported response format.");
  }

  if (!Array.isArray(data.questions) || !Array.isArray(data.solutions)) {
    throw new Error("The backend response is missing generated questions or solutions.");
  }

  return {
    contentFormat: data.content_format,
    questions: data.questions,
    solutions: data.solutions,
  };
}

function renderOutputs(elements, content) {
  renderQuestionCanvas(elements.questionsOutput, content.questions);
  renderSolutionCanvas(elements.solutionsOutput, content.solutions);
}

function renderQuestionCanvas(element, questions) {
  if (!questions.length) {
    element.innerHTML = '<p class="canvas-placeholder">No content was generated for this section.</p>';
    return;
  }

  const cards = questions
    .map(
      (question, index) => `
        <article class="content-card question-card">
          <div class="card-header">
            <p class="card-kicker">Question ${index + 1}</p>
            <h3>MCQ Prompt</h3>
          </div>
          <div class="latex-copy question-copy">${renderLatexText(question.question_text || "")}</div>
          <div class="option-list">
            ${renderOptions(question.options || {})}
          </div>
        </article>
      `,
    )
    .join("");

  element.innerHTML = `<div class="content-stack">${cards}</div>`;
  renderMath(element);
}

function renderSolutionCanvas(element, solutions) {
  if (!solutions.length) {
    element.innerHTML = '<p class="canvas-placeholder">No content was generated for this section.</p>';
    return;
  }

  const cards = solutions
    .map(
      (solution, index) => `
        <article class="content-card solution-card">
          <div class="card-header">
            <p class="card-kicker">Solution ${index + 1}</p>
            <div class="answer-badge">Correct Answer: ${escapeHtml(solution.correct_answer || "")}</div>
          </div>
          ${renderSolutionSection("Explanation", solution.explanation || "")}
          ${renderSolutionSection("Formula Used", solution.formula_used || "")}
          ${renderSolutionSection("Why Other Options Are Wrong", solution.option_analysis || "")}
        </article>
      `,
    )
    .join("");

  element.innerHTML = `<div class="content-stack">${cards}</div>`;
  renderMath(element);
}

function renderOptions(options) {
  return ["A", "B", "C", "D"]
    .map(
      (optionKey) => `
        <div class="option-row">
          <span class="option-label">${optionKey}</span>
          <div class="latex-copy option-value">${renderLatexText(options[optionKey] || "")}</div>
        </div>
      `,
    )
    .join("");
}

function renderSolutionSection(title, content) {
  return `
    <section class="solution-section">
      <p class="section-label">${escapeHtml(title)}</p>
      <div class="latex-copy section-copy">${renderLatexText(content)}</div>
    </section>
  `;
}

function renderLatexText(text) {
  return tokenizeLatexAwareText(text)
    .map((segment) => {
      if (segment.type === "math") {
        return segment.value;
      }

      return escapeHtml(segment.value).replace(/\n/g, "<br>");
    })
    .join("");
}

function tokenizeLatexAwareText(text) {
  const segments = [];
  let plainStart = 0;
  let index = 0;

  while (index < text.length) {
    const delimiter = getMathDelimiter(text, index);
    if (!delimiter) {
      index += 1;
      continue;
    }

    const closingIndex = findClosingDelimiter(text, index + delimiter.length, delimiter);
    if (closingIndex === -1) {
      return [{ type: "text", value: text }];
    }

    if (plainStart < index) {
      segments.push({ type: "text", value: text.slice(plainStart, index) });
    }

    segments.push({
      type: "math",
      value: text.slice(index, closingIndex + delimiter.length),
    });

    index = closingIndex + delimiter.length;
    plainStart = index;
  }

  if (plainStart < text.length) {
    segments.push({ type: "text", value: text.slice(plainStart) });
  }

  return segments;
}

function getMathDelimiter(text, index) {
  if (text.startsWith("$$", index)) {
    return "$$";
  }

  if (text[index] === "$") {
    return "$";
  }

  return null;
}

function findClosingDelimiter(text, startIndex, delimiter) {
  if (delimiter === "$$") {
    return text.indexOf("$$", startIndex);
  }

  for (let index = startIndex; index < text.length; index += 1) {
    if (text[index] === "\n") {
      return -1;
    }

    if (text[index] === "$" && !text.startsWith("$$", index)) {
      return index;
    }
  }

  return -1;
}

function escapeHtml(value) {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function renderMath(element) {
  if (typeof renderMathInElement !== "function") {
    const attempts = Number(element.dataset.mathAttempts || "0");
    if (attempts >= 25) {
      return;
    }

    element.dataset.mathAttempts = String(attempts + 1);
    window.setTimeout(() => renderMath(element), 80);
    return;
  }

  element.dataset.mathAttempts = "0";
  renderMathInElement(element, {
    delimiters: [
      { left: "$$", right: "$$", display: true },
      { left: "$", right: "$", display: false },
    ],
    throwOnError: false,
  });
}

function setActiveTab(elements, tabName) {
  activeTab = tabName === "solutions" ? "solutions" : "questions";

  elements.tabs.forEach((tab) => {
    const isActive = tab.dataset.tab === activeTab;
    tab.classList.toggle("active", isActive);
    tab.setAttribute("aria-selected", String(isActive));
  });

  elements.questionsOutput.hidden = activeTab !== "questions";
  elements.solutionsOutput.hidden = activeTab !== "solutions";

  const activeOutput =
    activeTab === "questions" ? elements.questionsOutput : elements.solutionsOutput;
  renderMath(activeOutput);
}

function setLoading(generateButton, isLoading) {
  document.body.classList.toggle("is-loading", isLoading);
  generateButton.disabled = isLoading;
  generateButton.querySelector(".button-text").textContent = isLoading
    ? "Generating..."
    : "Generate Questions";
}

function showError(errorMessage, message) {
  errorMessage.textContent = message;
  errorMessage.hidden = false;
}

function hideError(errorMessage) {
  errorMessage.textContent = "";
  errorMessage.hidden = true;
}

async function parseJsonResponse(response) {
  const text = await response.text();
  if (!text) {
    return null;
  }

  try {
    return JSON.parse(text);
  } catch {
    return {
      detail: text,
    };
  }
}

function formatApiError(data) {
  if (!data) {
    return "The backend returned an empty error response.";
  }

  if (typeof data.detail === "string") {
    return data.detail;
  }

  if (Array.isArray(data.detail)) {
    return data.detail
      .map((item) => `${item.loc?.join(".") || "field"}: ${item.msg}`)
      .join(" ");
  }

  return "The backend could not generate questions. Please try again.";
}
