import asyncio, json, logging, os, sys, time
from pathlib import Path

import groq
from groq import AsyncGroq
from mcp import StdioServerParameters

HERE = Path(__file__).resolve().parent
MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")  # change if Groq retires it
MAX_HISTORY = 6          # remember at most the last 6 messages
MAX_TOOL_CHARS = 6000    # never send a giant tool result back to the model
MAX_WAIT = 20            # longest we wait (seconds) when Groq says "slow down"

if not os.environ.get("GROQ_API_KEY"):
    sys.exit('GROQ_API_KEY is not set. In PowerShell run:  $env:GROQ_API_KEY="gsk_your_key_here"')

llm = AsyncGroq(api_key=os.environ["GROQ_API_KEY"])   # "async" = can serve many users at once

# How we start your MCP server as a hidden background program.
params = StdioServerParameters(command=sys.executable,
                               args=[str(HERE / "hospital_server.py")])

SYSTEM = ("You are a careful healthcare data analyst. You answer questions about "
          "a table of real, de-identified US hospital stays of diabetic patients. "
          "The table description and notes are already in the conversation (a "
          "get_schema result): read them carefully and follow the notes exactly. "
          "Use run_sql to get numbers. Never guess numbers: use only query "
          "results. If the data cannot answer the question, say so. If the user "
          "asks for something other than reading data (deleting, changing, or "
          "unrelated topics), politely say you can only answer read-only "
          "questions about this data. If the user sends a short follow-up like "
          "'and only for females?', keep the SAME metric and grouping as the "
          "previous question and just add the new filter. This is historical "
          "data, not medical advice. Explain the answer in simple words and show "
          "the SQL you used.")


# ---------------- LOGGING: one JSON line per event ----------------
logger = logging.getLogger("agent")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.propagate = False

LOG_FILE = HERE / "agent_log.jsonl"


def log_event(**fields):
    fields = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), **fields}
    line = json.dumps(fields, default=str)
    logger.info(line)                      # shows in the terminal / hosting dashboard
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")           # also saved in a file
    except OSError:
        pass                               # logging must never crash the app


# ---------------- helpers ----------------
class AgentError(Exception):
    """An error whose message is safe to show to the user."""


def mcp_tool_to_groq(tool):
    return {"type": "function", "function": {
        "name": tool.name,
        "description": tool.description or "",
        "parameters": tool.input_schema}}


def result_to_text(result):
    text = "\n".join(b.text for b in result.content if b.type == "text")
    return ("ERROR: " + text) if result.is_error else text


def looks_like_error(text):
    if text.startswith("ERROR:"):
        return True
    try:
        data = json.loads(text)
        return isinstance(data, dict) and "error" in data
    except ValueError:
        return False


def retry_seconds(error):
    """Groq tells us how long to wait in a 'retry-after' header."""
    try:
        return float(error.response.headers.get("retry-after"))
    except (AttributeError, TypeError, ValueError):
        return None


async def call_model(messages, tools):
    for attempt in (1, 2):
        try:
            return await llm.chat.completions.create(
                model=MODEL, messages=messages, tools=tools, tool_choice="auto")
        except groq.AuthenticationError as e:
            log_event(event="llm_error", kind="bad_key", error=str(e)[:300])
            raise AgentError("The server's Groq API key was rejected.") from e
        except groq.NotFoundError as e:
            log_event(event="llm_error", kind="model_not_found", model=MODEL,
                      error=str(e)[:300])
            raise AgentError(f"The AI model '{MODEL}' was not found on Groq.") from e
        except groq.RateLimitError as e:
            wait = retry_seconds(e)
            log_event(event="llm_error", kind="rate_limit", attempt=attempt,
                      wait=wait, error=str(e)[:300])
            # A per-minute limit clears quickly: wait a little, then try once more.
            if attempt == 1 and wait is not None and wait <= MAX_WAIT:
                await asyncio.sleep(wait + 1)
                continue
            raise AgentError("The AI service is busy or its limit was reached. "
                             "Please try again in a few minutes.") from e
        except groq.BadRequestError as e:
            log_event(event="llm_error", kind="bad_request", attempt=attempt,
                      error=str(e)[:500])
            # The model sometimes writes a broken tool call. Trying again usually fixes it.
            if "tool_use_failed" in str(e) and attempt == 1:
                continue
            raise AgentError("The AI service rejected the request. "
                             "Details are in the server log.") from e
        except groq.APIConnectionError as e:
            log_event(event="llm_error", kind="connection", error=str(e)[:300])
            raise AgentError("Could not reach the AI service. "
                             "Please try again in a moment.") from e
        except groq.APIError as e:
            log_event(event="llm_error", kind="api_error", error=str(e)[:300])
            raise AgentError("The AI service had a problem. Please try again.") from e


# ---------------- THE AGENT LOOP ----------------
async def run_agent(client, groq_tools, question, history=None, max_steps=6, rid="-"):
    started = time.perf_counter()
    steps, tokens, model_calls, answer = [], 0, 0, None
    messages = ([{"role": "system", "content": SYSTEM}]
                + list(history or [])[-MAX_HISTORY:]
                + [{"role": "user", "content": question}])

    # We fetch the table description ourselves, so the AI does not need a whole
    # extra round trip (and Groq quota) just to ask for it.
    t0 = time.perf_counter()
    try:
        schema_text = result_to_text(await client.call_tool("get_schema", {}))
    except Exception as e:
        log_event(event="error", id=rid, kind="schema", error=repr(e)[:300])
        raise AgentError("The data service is not responding. Please try again.") from e
    steps.append({"tool": "get_schema", "args": {}, "ok": not looks_like_error(schema_text),
                  "ms": int((time.perf_counter() - t0) * 1000)})
    messages.append({"role": "assistant", "content": "",
                     "tool_calls": [{"id": "schema0", "type": "function",
                                     "function": {"name": "get_schema", "arguments": "{}"}}]})
    messages.append({"role": "tool", "tool_call_id": "schema0",
                     "content": schema_text[:MAX_TOOL_CHARS]})

    for _ in range(max_steps):
        resp = await call_model(messages, groq_tools)
        model_calls += 1
        tokens += getattr(getattr(resp, "usage", None), "total_tokens", 0) or 0
        msg = resp.choices[0].message
        if not msg.tool_calls:
            answer = msg.content or ""
            break

        messages.append({"role": "assistant", "content": msg.content or "",
                         "tool_calls": [{"id": c.id, "type": "function",
                                         "function": {"name": c.function.name,
                                                      "arguments": c.function.arguments}}
                                        for c in msg.tool_calls]})
        for call in msg.tool_calls:
            t0 = time.perf_counter()
            args = {}
            try:
                args = json.loads(call.function.arguments or "{}")
                result = await client.call_tool(call.function.name, args)
                text = result_to_text(result)
            except Exception as e:                      # never crash: tell the model
                text = f"ERROR: {e}"
            steps.append({"tool": call.function.name, "args": args,
                          "ok": not looks_like_error(text),
                          "ms": int((time.perf_counter() - t0) * 1000)})
            messages.append({"role": "tool", "tool_call_id": call.id,
                             "content": text[:MAX_TOOL_CHARS]})

    stopped = answer is None
    if stopped:
        answer = "Sorry, I could not finish that within the step limit. Try a simpler question."

    total_ms = int((time.perf_counter() - started) * 1000)
    log_event(event="chat", id=rid, question=question[:200],
              steps=[{"tool": s["tool"], "ok": s["ok"], "ms": s["ms"]} for s in steps],
              model_calls=model_calls, tokens=tokens, ms=total_ms,
              stopped=stopped, answer=answer[:300])
    return {"answer": answer, "steps": steps, "tokens": tokens,
            "model_calls": model_calls, "stopped": stopped}
