"""Local retrieval over the user's own facts, answers and past jobs (Phase 11).

Keyword search (SQLite FTS5, BM25) always works. When the optional extra `tailrd[rag]` is installed
and a local Ollama has the embedding model, meaning-based (vector) results are fused in. Nothing in
this package sends data anywhere except to a local (loopback) Ollama.
"""
