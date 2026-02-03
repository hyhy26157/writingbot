# Overview
WRITINGBOT is a AI-powered writing assistant that remove the pain of writer's block and provide suggestion to improve your writing quality by analyzing your text

# Features
- Rich text writing interface (H1/H2/Bold/Italic)
- Periodic snapshots of your writing progress
- Flow mode toggle. (Distraction free writing mode)
- Writing statistics (word count, time spent, etc.)
- AI-powered suggestions for improving writing style, grammar, and coherence

# Run (local)
1. Create venv and install dependencies from `requirements.txt`
   - Set `OPENAI_API_KEY` in your environment (server-side)
   - Optional: set `OPENAI_MODEL` (default: `gpt-4o-mini`)
2. Start server: `python -m uvicorn app.main:app --reload`
3. Open: `http://127.0.0.1:8000`

# Notes
- Snapshots capture every N seconds (default 5s), even when you don’t type.
- AI suggestions run on a separate timer (default 300s) and use snapshot-to-snapshot deltas within that window.
