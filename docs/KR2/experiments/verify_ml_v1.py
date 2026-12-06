"""Check that the repository's ML v1.0 artifacts work over loopback HTTP."""

import hashlib
import json
import math
import os
import platform
import socket
import sys
from contextlib import redirect_stdout
from importlib.metadata import version
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import Request, urlopen

import uvicorn


ARTIFACTS = (
    "epl_final.csv", "feature_cols.json", "latest_team_stats.pkl",
    "team_encoder.pkl", "xgboost_model.pkl",
)


def hashes():
    return {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in ARTIFACTS}


def request(url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as response:
        return json.load(response)


def main():
    model_dir = Path(__file__).resolve().parents[3] / "ml_model"
    os.chdir(model_dir)
    sys.path.insert(0, str(model_dir))
    before = hashes()
    matchup = {"home_team": "Arsenal", "away_team": "Chelsea"}
    server = uvicorn.Server(uvicorn.Config("app:app", access_log=False))
    with redirect_stdout(sys.stderr), socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = monotonic() + 30
            while worker.is_alive() and monotonic() < deadline:
                try:
                    health = request(f"{url}/health")
                    break
                except URLError:
                    sleep(0.1)
            else:
                raise RuntimeError("The ML service did not start")
            teams = request(f"{url}/teams")["teams"]
            probabilities = request(f"{url}/predict", matchup)
        finally:
            server.should_exit = True
            worker.join(timeout=10)

    keys = {"home_win_prob", "draw_prob", "away_win_prob"}
    if health != {"status": "ok", "model_loaded": True} or not set(matchup.values()) <= set(teams):
        raise RuntimeError(f"Artifacts did not load: {health}, {len(teams)} teams")
    if (
        probabilities.keys() != keys
        or any(not 0 <= value <= 1 for value in probabilities.values())
        or not math.isclose(sum(probabilities.values()), 1, abs_tol=1e-6)
    ):
        raise RuntimeError(f"Invalid 1X2 response: {probabilities}")
    if before != hashes():
        raise RuntimeError("An original ML artifact has changed")

    print(json.dumps({
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.machine()}",
        "dependencies": {
            name: version(name) for name in (
                "xgboost-cpu", "scikit-learn", "pandas", "numpy", "fastapi", "uvicorn", "pydantic",
            )
        },
        "sha256": before, "health": health, "teams": len(teams),
        "matchup": matchup, "probabilities": probabilities,
    }, indent=2))


if __name__ == "__main__":
    main()
