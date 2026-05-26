# AI EdTech Question Generator Demo

A small demo application that generates school-level multiple-choice questions with detailed solutions. The backend uses FastAPI and the OpenAI Responses API, while the frontend is a single-page HTML/CSS/JavaScript dashboard with structured LaTeX rendering.

## Project Structure

```text
question-generator-demo/
  backend/
    main.py
    requirements.txt
    .env.example
  frontend/
    index.html
    style.css
    app.js
  run.py
  README.md
```

## Backend Setup

From the project root:

```bash
cd question-generator-demo
python -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
```

Edit `.env` and add your OpenAI API key:

```bash
OPENAI_API_KEY=your_real_api_key_here
OPENAI_MODEL=gpt-4.1-mini
```

Never hardcode API keys in source files.

## Run The App

From `question-generator-demo`:

```bash
python run.py
```

Then open the app:

```text
http://localhost:8000/
```

Health check:

```bash
curl http://localhost:8000/health
```

Expected health response:

```json
{
  "status": "ok",
  "service": "question-generator-demo"
}
```

The frontend is served by FastAPI and calls the same backend service:

```text
/generate-questions
```

If you want a different host or port, set `HOST` or `PORT` before running `python run.py`.

## Sample Request

```bash
curl -X POST http://localhost:8000/generate-questions \
  -H "Content-Type: application/json" \
  -d '{
    "standard": "Class 8",
    "subject": "Mathematics",
    "topic": "Linear Equations",
    "level": "Medium",
    "exam": "General School",
    "count": 5
  }'
```

Sample response shape:

```json
{
  "content_format": "latex_only_structured",
  "questions": [
    {
      "question_text": "Consider $x + 2 = 5$. What is the value of $x$?",
      "options": {
        "A": "$1$",
        "B": "$2$",
        "C": "$3$",
        "D": "$4$"
      }
    }
  ],
  "solutions": [
    {
      "correct_answer": "C",
      "explanation": "Subtract $2$ from both sides.\n$$x + 2 - 2 = 5 - 2$$\nSo $x = 3$.",
      "formula_used": "$$x + a = b \\Rightarrow x = b - a$$",
      "option_analysis": "Option A and option B are too small. Option D is too large."
    }
  ]
}
```

## Notes For School Demo

- The Questions tab intentionally does not reveal answers.
- The Detailed Solutions tab includes correct answers and educational explanations.
- Mathematical notation should be written with only `$...$` and `$$...$$` delimiters so it renders cleanly in KaTeX.
- Question count is limited to 1 through 20 for predictable classroom-friendly output.
- Use clear topics such as `Fractions`, `Photosynthesis`, `Linear Equations`, or `Indian Constitution`.
