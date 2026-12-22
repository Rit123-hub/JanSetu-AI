# Six-agent architecture

1. Conversational intake: `intake_agent.py`, `voice_agent.py`
2. Safety & Policy: `policy_agent.py`
3. Case Memory / RAG: `memory_agent.py`, `services/memory.py`
4. Duplicate detection: `duplicate_agent.py`, `services/duplicates.py` (reviewed incident grouping)
5. Predictive intelligence: pending
6. Mock action execution: pending

Policy and authorization gates must fail closed. Historical evidence and AI
confidence estimates are advisory. Sensitive and identity-hiding cases must be
kept in human review. All actual operations require explicit rules and audit
entries. Only fictional/demo data is supported; there is no role authentication.
