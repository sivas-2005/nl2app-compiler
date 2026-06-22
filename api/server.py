"""
LIVE API SERVER

This is the "Live URL" deliverable: a simple interface where you enter
a prompt and see the generated JSON config. Also exposes the
materialized runtime (real SQLite + API) for any successfully
generated app, proving execution-awareness end to end.

Run with: uvicorn api.server:app --reload --port 8000
Then open http://localhost:8000
"""

import env_setup  # noqa: F401 -- loads .env before anything touches os.environ

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from pipeline.orchestrator import run_pipeline
from runtime.executor import materialize_app

app = FastAPI(title="NL -> App Compiler")

# In-memory store of generated apps, keyed by a simple incrementing id.
# A real deployment would persist this; fine for a demo.
_generated_apps: dict = {}
_next_id = 1


class GenerateRequest(BaseModel):
    prompt: str


@app.get("/", response_class=HTMLResponse)
def index():
    return """<!DOCTYPE html>
<html><head><title>NL to App Compiler</title>
<style>
body{font-family:system-ui,sans-serif;max-width:800px;margin:2rem auto;padding:0 1rem}
textarea{width:100%;height:100px;font-size:14px;padding:0.5rem;box-sizing:border-box}
button{padding:0.6rem 1.2rem;font-size:14px;cursor:pointer;margin-top:0.5rem}
pre{background:#f5f5f5;padding:1rem;border-radius:8px;overflow-x:auto;white-space:pre-wrap}
#status{color:#666;margin:0.5rem 0}
#meta{font-size:13px;color:#555;margin:0.5rem 0}
</style></head>
<body>
<h1>Natural Language → App Compiler</h1>
<p>Describe an app in plain English. The system runs it through a 4-stage pipeline
(intent → design → schema → refinement) and returns a validated, executable config.</p>
<textarea id="prompt" placeholder="Build a CRM with login, contacts, dashboard, role-based access, and premium plan with payments. Admins can see analytics."></textarea>
<br><button onclick="generate()">Generate</button>
<div id="status"></div>
<div id="meta"></div>
<pre id="output"></pre>

<script>
async function generate() {
  const prompt = document.getElementById('prompt').value;
  const status = document.getElementById('status');
  const meta = document.getElementById('meta');
  const output = document.getElementById('output');
  status.textContent = 'Running pipeline...';
  output.textContent = '';
  meta.textContent = '';
  try {
    const res = await fetch('/generate', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({prompt})
    });
    const data = await res.json();
    status.textContent = data.success ? 'Success' : ('Failed at stage: ' + data.failed_stage);
    if (data.success) {
      meta.textContent = `Attempts: ${data.total_attempts} | Repairs: ${data.total_repairs} | ` +
        `Regenerations: ${data.total_regenerations} | Latency: ${data.latency_seconds}s | ` +
        `Issues auto-fixed: ${data.consistency_issues_fixed.length}`;
      output.textContent = JSON.stringify(data.config, null, 2);
    } else {
      output.textContent = data.failure_detail || 'No details available';
    }
  } catch (e) {
    status.textContent = 'Error: ' + e.message;
  }
}
</script>
</body></html>"""


@app.post("/generate")
def generate(req: GenerateRequest):
    global _next_id
    result = run_pipeline(req.prompt)

    response = {
        "success": result.success,
        "failed_stage": result.failed_stage,
        "failure_detail": result.failure_detail,
        "total_attempts": result.total_attempts,
        "total_repairs": result.total_repairs,
        "total_regenerations": result.total_regenerations,
        "clarification_needed": result.clarification_needed,
        "consistency_issues_fixed": (
            result.refinement_report.issues_fixed if result.refinement_report else []
        ),
        "latency_seconds": round(result.total_latency_seconds, 2),
        "config": None,
        "app_id": None,
    }

    if result.success:
        response["config"] = result.config.model_dump()
        app_id = _next_id
        _next_id += 1
        materialized = materialize_app(result.config, f"/tmp/nl2app_runs/{app_id}")
        _generated_apps[app_id] = {"config": result.config, "materialized": materialized}
        response["app_id"] = app_id
        response["execution_proof"] = {
            "tables_created": materialized["table_count"],
            "endpoints_wired": materialized["endpoint_count"],
            "pages_rendered": materialized["page_count"],
            "db_path": materialized["db_path"],
        }

    return JSONResponse(response)


@app.get("/apps/{app_id}/pages/{route:path}", response_class=HTMLResponse)
def view_page(app_id: int, route: str):
    """Serves the rendered HTML for a generated app's page -- proves
    the UI schema is directly viewable, not just JSON."""
    if app_id not in _generated_apps:
        return HTMLResponse("<h1>App not found</h1>", status_code=404)
    pages = _generated_apps[app_id]["materialized"]["pages"]
    full_route = "/" + route
    if full_route not in pages:
        return HTMLResponse(f"<h1>Page {full_route} not found</h1>", status_code=404)
    return HTMLResponse(pages[full_route])
