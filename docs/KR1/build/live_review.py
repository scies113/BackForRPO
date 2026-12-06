"""Run the backend against a disposable database and save a redacted protocol.

Requires .tmp/kr1-api.exe, .env connection settings and migrated DB_NAME override.
Never prints credentials, cookies or token response bodies.
"""
from pathlib import Path
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

REPO = Path(__file__).resolve().parents[3]
METRICS = REPO / "docs/KR1/metrics"


def main():
    env = os.environ.copy()
    for line in (REPO / ".env").read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            env.setdefault(key.strip(), value.strip().strip("\"'"))
    env.update(DB_NAME="football_kr1_review", PORT="18081", DB_AUTO_MIGRATE="false",
               ML_PREDICT_URL="http://127.0.0.1:1/predict", ML_TIMEOUT="500ms", ML_RETRIES="1",
               RATE_LIMIT_ENABLED="false")
    base = "http://127.0.0.1:18081"
    rows = []

    def request(method, path, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(base + path, method=method, headers=headers,
                                     data=json.dumps(data).encode() if data is not None else None)
        try:
            response = urllib.request.urlopen(req, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def check(name, method, path, expected, data=None, token=None):
        status, body = request(method, path, data, token)
        rows.append({"check": name, "status": status, "expected": expected, "pass":status == expected})
        if status != expected:
            raise RuntimeError(f"{name}: HTTP {status}, expected {expected}")
        return body

    with (METRICS / "review-server.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([str(REPO / ".tmp/kr1-api.exe")], cwd=REPO, env=env,
                                   stdout=log, stderr=log, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            for attempt in range(100):
                if process.poll() is not None:
                    raise RuntimeError("API failed to start; see review-server.log")
                try:
                    request("GET", "/healthz")
                    break
                except (OSError, urllib.error.URLError):
                    time.sleep(0.1)
            check("Liveness", "GET", "/healthz", 200)
            check("Readiness PostgreSQL", "GET", "/readyz", 200)
            login = check("Admin login", "POST", "/api/login", 200,
                          {"email": env.get("ADMIN_EMAIL", "admin@demo.com"), "password": env.get("ADMIN_PASSWORD", "admin123")})
            admin = login["token"]
            match = check("Create match DTO", "POST", "/api/matches", 201,
                          {"home_team":"Arsenal", "away_team":"Chelsea", "match_date":"2030-06-01T15:00:00Z", "id":999}, admin)
            if match["id"] == 999:
                raise RuntimeError("Mass assignment accepted")
            mid = str(match["id"])
            check("List pagination", "GET", "/api/matches?limit=1", 200, token=admin)
            check("Read match", "GET", "/api/matches/" + mid, 200, token=admin)
            check("Update match", "PUT", "/api/matches/" + mid, 200,
                  {"home_team":"Arsenal", "away_team":"Everton", "match_date":"2030-07-01T15:00:00Z"}, admin)
            check("ML unavailable bounded timeout", "POST", "/api/predict/" + mid, 502, token=admin)
            user = check("Register user", "POST", "/api/register", 201,
                         {"username":"reviewfan", "email":"reviewfan@example.com", "password":"strong-password"})
            check("RBAC denial", "POST", "/api/matches", 403,
                  {"home_team":"Arsenal", "away_team":"Chelsea", "match_date":"2030-06-01T15:00:00Z"}, user["token"])
            check("Failed login", "POST", "/api/login", 401,
                  {"email":"reviewfan@example.com", "password":"wrong-password"})
            audit = check("Audit list", "GET", "/api/audit?limit=100", 200, token=admin)
            denied = [r for r in audit["data"] if r["action"] == "ACCESS_DENIED"]
            if not denied or any(r["success"] for r in denied):
                raise RuntimeError("Denial audit has incorrect success flag")
            rows.append({"check":"ACCESS_DENIED success=false", "pass":True})
            check("Delete match", "DELETE", "/api/matches/" + mid, 200, token=admin)
            check("Deleted match hidden", "GET", "/api/matches/" + mid, 404, token=admin)
            check("Logout revokes session", "POST", "/api/logout", 200, token=admin)
            check("Revoked token rejected", "GET", "/api/me", 401, token=admin)
            check("Anonymous request rejected", "GET", "/api/matches", 401)
        finally:
            process.terminate()
            process.wait(timeout=10)
            (METRICS / "review-live.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Live checks: {len(rows)}/{len(rows)} PASS; no tokens saved")


if __name__ == "__main__":
    main()
