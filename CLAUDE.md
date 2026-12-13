# Novu Deal Radar
- Spec: docs/BRD.md (read it fully before any work). Decisions: docs/DECISIONS.md.
- Stack: FastAPI + SQLAlchemy + Alembic + Celery/Redis + Postgres/pgvector,
  Next.js + TypeScript + Tailwind + shadcn/ui, Gemini + Groq free-tier APIs.
- Zero paid services. All AI via LLMService (rate limiter + Redactor). All scraping via adapters.
- Run: make dev | make test | make lint | make migrate
- Build one phase at a time (BRD Section 12) and stop for review when its acceptance criteria pass.
