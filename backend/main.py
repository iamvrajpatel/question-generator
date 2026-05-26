import json
import os
import re
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent
FRONTEND_DIR = PROJECT_DIR / "frontend"
INDEX_FILE = FRONTEND_DIR / "index.html"

load_dotenv(PROJECT_DIR.parent / ".env")
load_dotenv(PROJECT_DIR / ".env")
load_dotenv(BACKEND_DIR / ".env")


class DifficultyLevel(str, Enum):
    easy = "Easy"
    medium = "Medium"
    hard = "Hard"


class ExamTarget(str, Enum):
    general_school = "General School"
    neet = "NEET"
    jee_main = "JEE Main"
    jee_advanced = "JEE Advanced"


class QuestionGenerationRequest(BaseModel):
    standard: str = Field(..., min_length=1, examples=["Class 8"])
    subject: str = Field(..., min_length=1, examples=["Mathematics"])
    topic: str = Field(..., min_length=1, examples=["Linear Equations"])
    level: DifficultyLevel = Field(..., examples=["Medium"])
    exam: ExamTarget = Field(default=ExamTarget.general_school, examples=["JEE Advanced"])
    count: int = Field(..., ge=1, le=20, examples=[5])


class GeneratedQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_text: str = Field(..., min_length=1)
    options: dict[Literal["A", "B", "C", "D"], str]


class GeneratedSolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correct_answer: Literal["A", "B", "C", "D"]
    explanation: str = Field(..., min_length=1)
    formula_used: str = Field(..., min_length=1)
    option_analysis: str = Field(..., min_length=1)


class QuestionGenerationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_format: Literal["latex_only_structured"]
    questions: list[GeneratedQuestion] = Field(..., min_length=1)
    solutions: list[GeneratedSolution] = Field(..., min_length=1)

    @classmethod
    def openai_json_schema(cls) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "content_format": {
                    "type": "string",
                    "enum": ["latex_only_structured"],
                },
                "questions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "question_text": {"type": "string"},
                            "options": {
                                "type": "object",
                                "properties": {
                                    "A": {"type": "string"},
                                    "B": {"type": "string"},
                                    "C": {"type": "string"},
                                    "D": {"type": "string"},
                                },
                                "required": ["A", "B", "C", "D"],
                                "additionalProperties": False,
                            },
                        },
                        "required": ["question_text", "options"],
                        "additionalProperties": False,
                    },
                },
                "solutions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "correct_answer": {
                                "type": "string",
                                "enum": ["A", "B", "C", "D"],
                            },
                            "explanation": {"type": "string"},
                            "formula_used": {"type": "string"},
                            "option_analysis": {"type": "string"},
                        },
                        "required": [
                            "correct_answer",
                            "explanation",
                            "formula_used",
                            "option_analysis",
                        ],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["content_format", "questions", "solutions"],
            "additionalProperties": False,
        }


class LatexContentValidationError(ValueError):
    """Raised when the model returns content outside the supported LaTeX contract."""


class LatexContentValidator:
    _UNSUPPORTED_DELIMITER_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
        (re.compile(r"\\\("), r"\("),
        (re.compile(r"\\\)"), r"\)"),
        (re.compile(r"\\\["), r"\["),
        (re.compile(r"\\\]"), r"\]"),
    )
    _MARKDOWN_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
        (re.compile(r"(?m)^\s{0,3}#{1,6}\s"), "Markdown headings"),
        (re.compile(r"(?m)^\s{0,3}(?:[-*+]|\d+\.)\s+"), "Markdown list syntax"),
        (re.compile(r"(?m)^\s{0,3}>\s+"), "Markdown blockquote syntax"),
        (re.compile(r"```"), "code fences"),
        (re.compile(r"`"), "inline code markers"),
        (re.compile(r"\*\*|__|~~"), "Markdown emphasis syntax"),
    )
    _RAW_TEX_COMMAND_PATTERN = re.compile(r"\\[A-Za-z]+")

    @classmethod
    def validate_question_set(
        cls,
        question_set: QuestionGenerationResponse,
        expected_count: int,
    ) -> QuestionGenerationResponse:
        if len(question_set.questions) != expected_count or len(question_set.solutions) != expected_count:
            raise LatexContentValidationError(
                "OpenAI returned the wrong number of questions or solutions. "
                f"Expected {expected_count} of each."
            )

        for index, question in enumerate(question_set.questions, start=1):
            cls._validate_text_field(f"questions[{index}].question_text", question.question_text)
            for option_key, option_text in question.options.items():
                cls._validate_text_field(
                    f"questions[{index}].options.{option_key}",
                    option_text,
                )

        for index, solution in enumerate(question_set.solutions, start=1):
            cls._validate_text_field(f"solutions[{index}].explanation", solution.explanation)
            cls._validate_text_field(f"solutions[{index}].formula_used", solution.formula_used)
            cls._validate_text_field(
                f"solutions[{index}].option_analysis",
                solution.option_analysis,
            )

        return question_set

    @classmethod
    def _validate_text_field(cls, field_name: str, value: str) -> None:
        if not value or not value.strip():
            raise LatexContentValidationError(f"{field_name} must not be empty.")

        for pattern, label in cls._UNSUPPORTED_DELIMITER_PATTERNS:
            if pattern.search(value):
                raise LatexContentValidationError(
                    f"{field_name} contains unsupported LaTeX delimiter {label}. "
                    "Use only $...$ or $$...$$."
                )

        plain_text_segments = cls._extract_plain_text_segments(field_name, value)
        for segment in plain_text_segments:
            cls._validate_plain_text_segment(field_name, segment)

    @classmethod
    def _validate_plain_text_segment(cls, field_name: str, value: str) -> None:
        for pattern, label in cls._MARKDOWN_PATTERNS:
            if pattern.search(value):
                raise LatexContentValidationError(
                    f"{field_name} contains unsupported {label}. "
                    "Return plain prose with $...$ or $$...$$ math only."
                )

        raw_tex_command = cls._RAW_TEX_COMMAND_PATTERN.search(value)
        if raw_tex_command:
            raise LatexContentValidationError(
                f"{field_name} contains raw TeX command '{raw_tex_command.group(0)}' outside math mode."
            )

    @classmethod
    def _extract_plain_text_segments(cls, field_name: str, value: str) -> list[str]:
        plain_segments: list[str] = []
        plain_start = 0
        index = 0

        while index < len(value):
            if value.startswith("$$", index):
                plain_segments.append(value[plain_start:index])
                closing_index = value.find("$$", index + 2)
                if closing_index == -1:
                    raise LatexContentValidationError(
                        f"{field_name} contains an unclosed $$...$$ block."
                    )

                math_content = value[index + 2 : closing_index]
                if not math_content.strip():
                    raise LatexContentValidationError(
                        f"{field_name} contains an empty $$...$$ block."
                    )

                index = closing_index + 2
                plain_start = index
                continue

            if value[index] == "$":
                plain_segments.append(value[plain_start:index])
                closing_index = cls._find_inline_math_close(value, index + 1)
                if closing_index == -1:
                    raise LatexContentValidationError(
                        f"{field_name} contains an unclosed $...$ segment."
                    )

                math_content = value[index + 1 : closing_index]
                if not math_content.strip():
                    raise LatexContentValidationError(
                        f"{field_name} contains an empty $...$ segment."
                    )

                if "\n" in math_content:
                    raise LatexContentValidationError(
                        f"{field_name} contains a multiline $...$ segment. "
                        "Use $$...$$ for display math."
                    )

                index = closing_index + 1
                plain_start = index
                continue

            index += 1

        plain_segments.append(value[plain_start:])
        return plain_segments

    @staticmethod
    def _find_inline_math_close(value: str, start_index: int) -> int:
        index = start_index
        while index < len(value):
            if value.startswith("$$", index):
                return -1
            if value[index] == "\n":
                return -1
            if value[index] == "$":
                return index
            index += 1
        return -1


class PromptBuilder:
    """Builds the strict generation prompt while keeping route handlers simple."""

    @staticmethod
    def build(request: QuestionGenerationRequest) -> str:
        calibration = PromptBuilder._difficulty_calibration(request)

        return f"""You are an expert school question paper generator.

Generate {request.count} multiple-choice questions for:
Standard/Class: {request.standard}
Subject: {request.subject}
Topic: {request.topic}
Difficulty Level: {request.level.value}
Exam Target: {request.exam.value}

Difficulty and exam calibration:
{calibration}

Rules:
1. Each question must have exactly 4 options: A, B, C, D.
2. Only one option must be correct.
3. The question must be age-appropriate for the selected standard.
4. Match the selected exam target and difficulty level exactly.
5. Do not reveal the correct answer in the question section.
6. Return structured JSON fields only. Do not return a Markdown document.
7. Every string value must be non-empty after trimming.
8. All content strings must be plain prose plus KaTeX-compatible LaTeX only.
9. Use only these math delimiters:
   - Inline: $x + 2 = 5$
   - Display:
     $$
     x = \\frac{{-b \\pm \\sqrt{{b^2 - 4ac}}}}{{2a}}
     $$
10. Never use \\(...\\), \\[...\\], Markdown headings, bullet lists, code fences, bold markers, or raw TeX commands outside math mode.
11. Never put malformed or partial LaTeX delimiters in the output.
12. Put a space after commands before the next command, for example: \\int_0^1 \\frac{{...}}{{...}}, not \\int_0^1\\frac{{...}}{{...}}.
13. Always group function arguments clearly: \\ln(1 + x^2), \\sin(2x), \\cos^2 x.
14. Avoid duplicate questions.
15. Avoid vague or subjective questions.
16. Keep explanations clear and educational.
17. For each solution, include why other options are wrong in concise plain prose.
18. The questions array and solutions array must both contain exactly {request.count} items and match by index.
19. If a formula is not needed, set formula_used to plain text: Not applicable.

Return ONLY valid JSON in this format:
{{
  "content_format": "latex_only_structured",
  "questions": [
    {{
      "question_text": "Consider $x + 2 = 5$. What is the value of $x$?",
      "options": {{
        "A": "$1$",
        "B": "$2$",
        "C": "$3$",
        "D": "$4$"
      }}
    }}
  ],
  "solutions": [
    {{
      "correct_answer": "C",
      "explanation": "Subtract $2$ from both sides.\n$$x + 2 - 2 = 5 - 2$$\nSo $x = 3$.",
      "formula_used": "$$x + a = b \\Rightarrow x = b - a$$",
      "option_analysis": "Option A and option B are too small. Option D is too large."
    }}
  ]
}}"""

    @staticmethod
    def _difficulty_calibration(request: QuestionGenerationRequest) -> str:
        exam_guidance = {
            ExamTarget.general_school: (
                "Use age-appropriate school-level curriculum expectations for the selected class. "
                "Hard questions should be challenging but still classroom-test appropriate."
            ),
            ExamTarget.neet: (
                "Use NEET-style framing: NCERT-heavy, conceptually precise, application-oriented, "
                "and suitable for medical entrance preparation."
            ),
            ExamTarget.jee_main: (
                "Use JEE Main-style framing: engineering entrance level, concept plus numerical "
                "application, moderate calculations, and plausible formula-based distractors."
            ),
            ExamTarget.jee_advanced: (
                "Use JEE Advanced-style framing: multi-step reasoning, non-trivial conceptual traps, "
                "harder distractors, and deeper analytical thinking."
            ),
        }

        level_guidance = {
            DifficultyLevel.easy: (
                "Easy means direct concept recall or one-step application with simple numbers."
            ),
            DifficultyLevel.medium: (
                "Medium means two-step reasoning, careful interpretation, and moderately plausible distractors."
            ),
            DifficultyLevel.hard: (
                "Hard means rigorous reasoning, multi-step application, and distractors that expose common misconceptions."
            ),
        }

        advanced_hard_guidance = ""
        if request.level == DifficultyLevel.hard and request.exam == ExamTarget.jee_advanced:
            advanced_hard_guidance = (
                "\nFor Hard + JEE Advanced: avoid direct formula-substitution questions. "
                "Each question must require multi-step reasoning, careful condition analysis, "
                "and at least one non-obvious distractor."
            )

        return (
            f"- Exam target: {exam_guidance[request.exam]}\n"
            f"- Difficulty level: {level_guidance[request.level]}"
            f"{advanced_hard_guidance}"
        )


class OpenAIQuestionGenerator:
    def __init__(self, client: OpenAI, model: str, temperature: float = 0.4) -> None:
        self.client = client
        self.model = model
        self.temperature = temperature

    def generate(self, request: QuestionGenerationRequest) -> QuestionGenerationResponse:
        prompt = PromptBuilder.build(request)

        try:
            response = self.client.responses.create(
                model=self.model,
                input=prompt,
                temperature=self.temperature,
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "generated_question_set",
                        "strict": True,
                        "schema": QuestionGenerationResponse.openai_json_schema(),
                    }
                },
            )
        except OpenAIError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"OpenAI request failed: {exc}",
            ) from exc

        return self._parse_response(response.output_text, request.count)

    @staticmethod
    def _parse_response(output_text: str, expected_count: int) -> QuestionGenerationResponse:
        try:
            parsed: dict[str, Any] = json.loads(output_text)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=502,
                detail="OpenAI returned invalid JSON. Please try generating again.",
            ) from exc

        try:
            question_set = QuestionGenerationResponse.model_validate(parsed)
            return LatexContentValidator.validate_question_set(question_set, expected_count)
        except ValidationError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"OpenAI JSON did not match the expected schema: {exc.errors()}",
            ) from exc
        except LatexContentValidationError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"OpenAI returned unsupported LaTeX content: {exc}",
            ) from exc


def create_question_generator() -> OpenAIQuestionGenerator:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="OPENAI_API_KEY is not configured. Add it to your environment or .env file.",
        )

    model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    return OpenAIQuestionGenerator(client=OpenAI(api_key=api_key), model=model)


app = FastAPI(
    title="AI EdTech Question Generator Demo",
    description="Generates school-level MCQs with structured LaTeX-safe questions and solutions.",
    version="1.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", response_class=FileResponse)
def serve_frontend() -> FileResponse:
    if not INDEX_FILE.exists():
        raise HTTPException(status_code=404, detail="Frontend index.html was not found.")
    return FileResponse(INDEX_FILE)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "question-generator-demo"}


@app.post("/generate-questions", response_model=QuestionGenerationResponse)
def generate_questions(request: QuestionGenerationRequest) -> QuestionGenerationResponse:
    generator = create_question_generator()
    return generator.generate(request)


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
