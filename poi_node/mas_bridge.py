import json, urllib.request
def dispatch_to_mas(domain: str, task: str, telemetry: dict | None = None) -> dict:
    req = urllib.request.Request("http://localhost:8765/api/mas/dispatch", data=json.dumps({"domain": domain, "task": task, "telemetry": telemetry or {}, "use_rag": True}).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode())