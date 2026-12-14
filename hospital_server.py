import re, sqlite3, sys
from pathlib import Path
from mcp.server import MCPServer   # in older SDK versions this was called FastMCP

mcp = MCPServer("hospital-data")

# The database file sits next to this script, wherever the server is launched from.
DB_FILE = Path(__file__).resolve().parent / "hospital.db"
DB_URI = DB_FILE.as_uri() + "?mode=ro"   # mode=ro -> the database refuses all writes


def open_db_readonly():
    return sqlite3.connect(DB_URI, uri=True)


# ---------- TOOLS: things the AI can DO ----------
@mcp.tool()
def get_schema() -> dict:
    """Get the tables and columns of the hospital database. Call this FIRST, before writing any SQL."""
    con = open_db_readonly()
    rows = con.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall()
    con.close()
    return {name: sql for name, sql in rows}


BLOCKED = ["insert", "update", "delete", "drop", "alter", "create",
           "attach", "detach", "pragma", "replace", "vacuum"]


@mcp.tool()
def run_sql(query: str) -> dict:
    """Run ONE read-only SQLite SELECT query and get up to 50 rows back. If the result has an error, read it, fix the query and try again."""
    q = query.strip().rstrip(";")
    low = q.lower()
    if not low.startswith(("select", "with")):
        return {"error": "Only SELECT queries are allowed."}
    if ";" in q:
        return {"error": "Only one statement at a time."}
    for word in BLOCKED:
        if re.search(rf"\b{word}\b", low):
            return {"error": f"The word '{word}' is not allowed."}
    con = open_db_readonly()
    try:
        cur = con.execute(q)
        columns = [c[0] for c in cur.description]
        return {"columns": columns, "rows": cur.fetchmany(50)}
    except sqlite3.Error as e:
        return {"error": f"SQL error: {e}"}
    finally:
        con.close()


# ---------- RESOURCE: read-only information the app can load ----------
@mcp.resource("hospital://data-dictionary")
def data_dictionary() -> str:
    """What each column of the patients table means."""
    return ("patients table (300 made-up patients)\n"
            "- age_group: age bracket such as [70-80)\n"
            "- gender: Male or Female\n"
            "- time_in_hospital: days spent in hospital (1-14)\n"
            "- num_medications: number of medicines given\n"
            "- readmitted: YES if the patient came back, otherwise NO")


# ---------- PROMPT: a ready-made template the USER can pick ----------
@mcp.prompt()
def readmission_report(age_group: str) -> str:
    """A ready-made request for a short readmission report on one age group."""
    return (f"Write a short readmission report for patients in age group "
            f"{age_group}: their readmission rate, average hospital stay and "
            f"average number of medications, compared with all patients.")


if __name__ == "__main__":
    # NEVER use print() to stdout here: stdio servers talk to the client through
    # stdout, so a stray print breaks the connection. Log to stderr instead.
    mode = sys.argv[1] if len(sys.argv) > 1 else "stdio"
    if mode == "http":
        print("hospital-data MCP server on http://127.0.0.1:8001/mcp", file=sys.stderr)
        mcp.run(transport="streamable-http", host="127.0.0.1", port=8001)
    else:
        print("hospital-data MCP server starting...", file=sys.stderr)
        mcp.run(transport="stdio")