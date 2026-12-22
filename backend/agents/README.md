# Six-agent architecture

1. Conversational intake: `intake_agent.py`, `voice_agent.py`
2. Safety & Policy: `policy_agent.py`
3. Case Memory / RAG: `memory_agent.py`, `services/memory.py`
4. Duplicate detection: `duplicate_agent.py`, `services/duplicates.py` (reviewed incident grouping)
5. Predictive intelligence: `predictive_agent.py`, `services/predictive.py` (resolution forecasts and deterministic demo SLA alerts)
6. Mock action execution: `action_agent.py`, `services/actions.py` (policy-gated local work orders, mock receipts and independent citizen verification)

Policy and authorization gates must fail closed. Historical evidence and AI
confidence estimates are advisory. Sensitive and identity-hiding cases must be
kept in human review. All actual operations require explicit rules and audit
entries. Only fictional/demo data is supported. Administrative API access uses authenticated officer sessions; citizen confirmation requires a separate verification code. See backend/workflows/orchestrator.py for unified workflow.
