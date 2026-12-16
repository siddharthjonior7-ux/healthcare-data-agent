import re, sqlite3, sys
from pathlib import Path
from mcp.server import MCPServer   # in older SDK versions this was called FastMCP

mcp = MCPServer("hospital-data")

# The database file sits next to this script, wherever the server is launched from.
DB_FILE = Path(__file__).resolve().parent / "hospital.db"
DB_URI = DB_FILE.as_uri() + "?mode=ro"   # mode=ro -> the database refuses all writes

NOTES = """About the data: real, de-identified records of diabetic patients' hospital stays from 130 US hospitals, 1999-2008 (UCI Diabetes 130-US Hospitals dataset, CC BY 4.0).
Each row of encounters is ONE hospital stay, not one person. For "patients" use COUNT(DISTINCT patient_nbr). For "stays", "encounters" or "admissions" use COUNT(*).
"Readmission rate" with no other detail means the 30-day rate: ROUND(100.0 * AVG(readmitted_30d), 1). Work out any percentage as 100.0 * AVG(a 0/1 column).
Include died_or_hospice rows unless the user asks to leave them out (those patients cannot be readmitted).
Small groups give unreliable rates, so always say how many stays a rate is based on.
NOT in the data: costs or charges, weight, insurance, dates or years, doctor or hospital names, lab values other than a1c_result."""


def open_db_readonly():
    return sqlite3.connect(DB_URI, uri=True)


# ---------- TOOLS: things the AI can DO ----------
@mcp.tool()
def get_schema() -> dict:
    """Get the table columns and notes about the data. The app already loads this at the start of every question."""
    con = open_db_readonly()
    rows = con.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall()
    con.close()
    return {"tables": {name: sql for name, sql in rows}, "notes": NOTES}


BLOCKED = ["insert", "update", "delete", "drop", "alter", "create",
           "attach", "detach", "pragma", "replace", "vacuum"]


@mcp.tool()
def run_sql(query: str) -> dict:
    """Run ONE read-only SQLite SELECT query on the encounters table and get up to 50 rows back. If the result has an error, read it, fix the query and try again."""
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
    """Notes about what the data is and how to read it."""
    return NOTES


# ---------- PROMPT: a ready-made template the USER can pick ----------
@mcp.prompt()
def readmission_report(age_group: str) -> str:
    """A ready-made request for a short 30-day readmission report on one age group."""
    return (f"Write a short report for hospital stays in age group {age_group}: "
            f"how many stays, the 30-day readmission rate, the average time in "
            f"hospital and the average number of medications, compared with all stays.")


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
