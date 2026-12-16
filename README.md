# Healthcare Data Agent

Ask questions about **101,766 real, de-identified hospital stays of diabetic patients** in plain English. An AI agent writes the SQL, runs it safely, and explains the answer.

**Live demo:** https://healthcare-data-agent.onrender.com/
(Free hosting: the first visit after a quiet period can take about a minute to wake up.)

## What it does

- Answers questions like "What is the overall 30-day readmission rate?" or "Which primary diagnosis group has the most 30-day readmissions?"
- Remembers the last few messages, so "And only for females?" works as a follow-up.
- Refuses to change data ("Delete all patients older than 70") and admits when the data cannot answer a question ("average treatment cost" does not exist in this data).
- Shows the SQL steps it ran, so every number can be checked.

## How it works

```
Browser chat page
      |  POST /chat
      v
FastAPI backend (app.py)  - validation (Pydantic), rate limits, JSON logs
      |
      v
Agent loop (agent.py)     - Groq LLM with function calling, max 6 steps
      |  MCP (stdio)
      v
MCP server (hospital_server.py) - tools: get_schema, run_sql
      |
      v
SQLite database (hospital.db), opened READ-ONLY
```

**Safety, in layers:** the SQL tool only allows one `SELECT`/`WITH` statement and blocks write keywords; the database file is opened read-only, so even a bypassed check cannot change data; per-visitor and daily rate limits protect the API key; inputs are validated; the API key lives only in an environment variable.

**Data understanding built in:** the server sends the table description plus notes to the model (one row is one stay, not one person; how the 30-day rate is defined; what is NOT in the data), so the agent does not mix up patients and stays.

## The data

[Diabetes 130-US Hospitals for Years 1999-2008](https://archive.ics.uci.edu/dataset/296), UCI Machine Learning Repository, licensed CC BY 4.0.
Clore, J., Cios, K., DeShazo, J. & Strack, B. (2014). DOI: 10.24432/C5230J.

`build_db.py` turns the original file into one clean SQLite table called `encounters` (26 columns): missing values (`?`) become NULL, numeric ID codes become readable labels, the main ICD-9 diagnosis is grouped into families (Circulatory, Respiratory, ...), and flags such as `readmitted_30d` are added. The raw CSV is not stored in this repo.

## Run it yourself

1. Python 3.13. Create a free Groq API key.
2. Download `diabetic_data.csv` from the UCI link above and put it in this folder.
3. In PowerShell:
   ```
   pip install -r requirements.txt
   python build_db.py
   $env:GROQ_API_KEY="your key here"
   python app.py
   ```
4. Open http://127.0.0.1:8000

(`hospital.db` is already included in the repo, so step 2 and `build_db.py` are only needed if you want to rebuild it.)

## Evaluation

`python evals.py` asks 7 questions and checks each answer against the truth computed directly from the database: counts, the 30-day rate, the top diagnosis group, a follow-up question, a refused delete (and the row count is checked afterwards), and an honest "that is not in the data".

Last run: 7 of 7 passed 

## Configuration

| Environment variable | Meaning | Default |
|---|---|---|
| `GROQ_API_KEY` | Your Groq key (required) | none |
| `GROQ_MODEL` | Model name | `openai/gpt-oss-120b` |
| `RATE_PER_MINUTE` | Questions per visitor per minute | 8 |
| `DAILY_LIMIT` | Questions per day for the whole app | 300 |

## Limitations

- Historical, observational data (1999-2008) from 130 US hospitals. Not medical advice.
- One row is one hospital stay. One patient can have several stays.
- No costs, dates, insurance or weight in this data.
- Small groups (for example ages 0-10) give unreliable rates.
- The LLM can still make mistakes. Always check the SQL it shows.
- Free hosting sleeps when idle, and the free Groq quota is small, so heavy use may be refused.

## Files

| File | Purpose |
|---|---|
| `app.py` | FastAPI server: `/chat`, `/health`, rate limits |
| `agent.py` | The agent loop, error handling, logging |
| `hospital_server.py` | MCP server with the two tools |
| `build_db.py` | Builds `hospital.db` from the original CSV |
| `hospital.db` | The cleaned SQLite database |
| `index.html` | The chat page |
| `evals.py` | Automatic accuracy checks |
| `requirements.txt`, `.python-version` | Dependencies and Python version for hosting |
