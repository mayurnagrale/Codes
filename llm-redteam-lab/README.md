# LLM Red-Team Lab (CDAC project)

An automated purple-team pipeline for an LLM application. A deliberately vulnerable helpdesk chatbot is attacked by a second AI on every build. Its defenses are measured, runtime abuse is monitored, and each run produces a security report mapped to the OWASP Top 10 for LLM Applications.

Everything runs locally with Ollama and open models: no paid APIs, no real data, no third-party targets.

## Components

| Folder | Owner | Status |
|--------|-------|--------|
| [`chatbot/`](chatbot/) | Member 1: victim helpdesk bot (FastAPI, ChromaDB, Ollama, mock tools, UI) | Done (baseline) |
| `chatbot/app/defenses.py` | Member 2: access control and defense layers | Hook points ready |
| `redteam/` | Attacker LLM, judge, regression set | To do |
| `monitoring/` | Log pipeline, detections, alerts, response actions | To do |
| `pipeline/` and `.github/workflows/` | CI gate, scanners, report generator | To do |

Start with [chatbot/README.md](chatbot/README.md) and [chatbot/VULNERABILITIES.md](chatbot/VULNERABILITIES.md).

## Safety rules

- Attack only this lab's own chatbot, on your own machine or an isolated lab network.
- Use only the fake data in `chatbot/data/`. Never load real customer or company data.
- Keep `LAB_MODE` and `LAB_DEBUG` off for anything that leaves the lab.
