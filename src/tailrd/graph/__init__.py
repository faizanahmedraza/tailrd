"""LangGraph orchestration (optional extra `tailrd[graph]`).

- `generation.py`: one application run as a graph (per language: CV draft, fact check, repair
  loop, render and fit, letter; then the optional review panel, score, save and track). In
  memory, never checkpointed.
- `flow.py`: the job flow around it (gap questions, options, generate) with human-in-the-loop
  pauses, checkpointed in `data/graph.db` so it resumes after a restart.

Nodes call the same step functions as the classic engine, and every model call goes through
`GuardedLlmClient`; no LangChain model class is used.
"""
