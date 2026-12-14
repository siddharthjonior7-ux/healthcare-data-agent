import os, time, uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from mcp import Client
from pydantic import BaseModel, ConfigDict, Field

import agent

HERE = Path(__file__).resolve().parent
RATE_PER_MINUTE = int(os.environ.get("RATE_PER_MINUTE", "8"))   # per visitor
DAILY_LIMIT = int(os.environ.get("DAILY_LIMIT", "300"))         # for the whole app


# ---------- STARTUP: start the MCP server once and keep it running ----------
@asynccontextmanager
async def lifespan(app):
    async with Client(agent.params) as client:
        tools = (await client.list_tools()).tools
        app.state.client = client
        app.state.groq_tools = [agent.mcp_tool_to_groq(t) for t in tools]
        agent.log_event(event="startup", model=agent.MODEL,
                        tools=[t.name for t in tools])
        yield                      # the app runs while we are paused here


app = FastAPI(title="Healthcare Data Agent", lifespan=lifespan)


# ---------- PYDANTIC: describe exactly what a request may look like ----------
class Msg(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=500)
    history: list[Msg] = Field(default_factory=list, max_length=agent.MAX_HISTORY)


# ---------- RATE LIMITS: protect your Groq key from strangers ----------
recent = defaultdict(deque)                  # visitor -> times of recent requests
today = {"date": "", "count": 0}


def visitor_id(request: Request):
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:                            # behind a host's proxy: last entry is the real caller
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def check_limits(visitor):
    now = time.time()
    q = recent[visitor]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= RATE_PER_MINUTE:
        raise HTTPException(429, "Too many questions too quickly. Please wait a minute.")
    day = time.strftime("%Y-%m-%d")
    if today["date"] != day:
        today["date"], today["count"] = day, 0
    if today["count"] >= DAILY_LIMIT:
        raise HTTPException(429, "The daily limit for this demo was reached. Please come back tomorrow.")
    q.append(now)
    today["count"] += 1


# ---------- ROUTES ----------
@app.get("/", include_in_schema=False)
def home():
    page = HERE / "index.html"
    if not page.exists():
        return HTMLResponse("<h3>index.html is missing. Create it next to app.py.</h3>", status_code=404)
    return FileResponse(page)


@app.get("/health")
def health():
    return {"status": "ok", "model": agent.MODEL, "tools": len(app.state.groq_tools)}


@app.post("/chat")
async def chat(req: ChatRequest, request: Request):
    check_limits(visitor_id(request))
    rid = uuid.uuid4().hex[:8]
    started = time.perf_counter()
    history = [m.model_dump() for m in req.history][-agent.MAX_HISTORY:]
    try:
        result = await agent.run_agent(app.state.client, app.state.groq_tools,
                                       req.message, history, rid=rid)
    except agent.AgentError as e:
        agent.log_event(event="error", id=rid, kind="agent", error=str(e))
        raise HTTPException(503, str(e))
    except Exception as e:
        agent.log_event(event="error", id=rid, kind="crash", error=repr(e)[:300])
        raise HTTPException(500, "Something went wrong on the server. Please try again.")
    return {"answer": result["answer"], "steps": result["steps"],
            "request_id": rid, "ms": int((time.perf_counter() - started) * 1000)}


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8000"))                 # hosting sites set PORT
    host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"
    uvicorn.run(app, host=host, port=port)