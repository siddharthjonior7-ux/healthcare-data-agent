# Healthcare Data Agent

Ask questions about hospital patient data in plain English. An LLM writes read-only SQL, runs it through an MCP server, and explains the answer.

**Live demo:** [https://YOUR-RENDER-URL.onrender.com](https://healthcare-data-agent.onrender.com)
(Free hosting: the first visit after a quiet period can take about a minute to wake up.)

The demo uses 300 synthetic (made-up) patients. No real patient data is used.

## What it does

- Answers questions like "Which age group has the highest readmission rate?" and shows the SQL it used.
- Remembers the last few messages, so follow-ups like "And only for females?" work.
- Refuses to change data and says so when the data cannot answer a question.

## How it works

```
Browser (index.html) --> FastAPI (app.py) --> Agent loop (agent.py) --> Groq LLM
                                                   |
                                                   v
                                      MCP server (hospital_server.py)
                                                   |
                                                   v
                                       SQLite (hospital.db, read-only)
```

1. The browser sends the question plus the last 6 messages. The server keeps no memory between requests.
2. The agent loop gives the model two tools from the MCP server: `get_schema` and `run_sql`.
3. The model calls the tools, reads the results, and writes the answer. The page shows each tool call.

## Tech stack

Python, FastAPI, Groq (openai/gpt-oss-120b), Model Context Protocol (Python SDK), SQLite, Pydantic.

## Safety and reliability

- Two layers around SQL: only a single SELECT is allowed, and the database is opened in read-only mode.
- Requests are validated with Pydantic (length limits, allowed roles, history size).
- Rate limit per visitor, a daily cap for the whole app, and a step limit on the agent loop.
- Retry once on a broken tool call, and clear error messages for a bad key, a missing model, a busy service or a lost connection.

## Observability

Every request writes one JSON log line with the tool calls, latency and token count.

## Evaluation

`python evals.py` asks 7 questions and compares each answer with numbers computed directly from the database. It checks counts, rates, follow-up memory, refusing to delete data, and admitting that a column does not exist.

## Run it locally

```
git clone https://github.com/siddharthjonior7-ux/healthcare-data-agent.git
cd healthcare-data-agent
pip install -r requirements.txt
```

Set your Groq API key (Windows PowerShell, then Mac/Linux):

```
$env:GROQ_API_KEY="your_key"
export GROQ_API_KEY="your_key"
```

Then run:

```
python app.py
```

Open http://127.0.0.1:8000. `python setup_db.py` rebuilds the sample database.

## Files

| File | Purpose |
|---|---|
| app.py | FastAPI server, validation, rate limits |
| agent.py | Agent loop, logging, error handling |
| hospital_server.py | MCP server with the database tools |
| index.html | Chat page |
| evals.py | Automated answer checks |
| setup_db.py | Builds the synthetic database |

## MCP over HTTP

`python hospital_server.py http` serves the same tools at http://127.0.0.1:8001/mcp for any MCP client.

## Limitations and next steps

- Data is synthetic. Next: connect the real Diabetes 130-US Hospitals dataset.
- Evals use simple text matching. Next: add an LLM judge for open-ended answers.
- No user accounts or long-term memory.
