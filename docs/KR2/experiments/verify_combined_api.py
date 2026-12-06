"""Smoke-test both serving modes and compare with the original v1.0 model."""

import argparse
import asyncio
import csv
import json
import math
import os
import socket
import sys
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote

import numpy as np
import uvicorn

from docs.KR2.experiments.train_fpl import measure
from docs.KR2.experiments.verify_ml_v1 import request
from ml_model.team_api import create_app, file_hash


PROBABILITIES = ("away_win_prob", "draw_prob", "home_win_prob")


def _probabilities(result):
    probs = tuple(result[key] for key in PROBABILITIES)
    if not math.isclose(sum(probs), 1.0, abs_tol=1e-6) or not all(0 <= value <= 1 for value in probs):
        raise ValueError(f"Invalid HTTP probabilities: {probs}")
    return probs


def _expect_status(url, body, status):
    try:
        request(url, body)
    except HTTPError as error:
        if error.code == status:
            error.close()
            return
        raise
    raise ValueError(f"Expected HTTP {status} from {url}")


def check_http(bundle):
    config = uvicorn.Config(create_app(bundle), access_log=False)
    server = uvicorn.Server(config)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = monotonic() + 20
            while worker.is_alive() and monotonic() < deadline:
                try:
                    health = request(f"{url}/health")
                    break
                except URLError:
                    sleep(0.1)
            else:
                raise RuntimeError("Combined ML API did not start")
            known = request(f"{url}/teams")["teams"]
            body = {"home_team": "Arsenal", "away_team": "Man City"}
            response = request(f"{url}/predict", body)
            _probabilities(response)
            _expect_status(f"{url}/predict", {**body, "home_team": "unknown"}, 400)
            _expect_status(f"{url}/predict", {**body, "match_date": health["data_through"]}, 400)
            home, away = (
                [player["id"] for player in request(f"{url}/teams/{quote(name)}/players")["players"]]
                for name in body.values()
            )
            scenario = {**body, "home_xi": home[:11], "away_xi": away[:11]}
            initial = request(f"{url}/predict/lineup", scenario)
            initial_probs = _probabilities(initial)
            _expect_status(f"{url}/predict/lineup", {**scenario, "home_xi": [home[0]] * 11}, 400)
            _expect_status(f"{url}/predict/lineup", {**scenario, "home_xi": away[:11]}, 400)
            _expect_status(f"{url}/predict/lineup", {**scenario, "home_xi": home[:10]}, 422)
            for player in home[11:]:
                changed = request(f"{url}/predict/lineup", {**scenario, "home_xi": [*home[:10], player]})
                if _probabilities(changed) != initial_probs:
                    break
            else:
                raise ValueError("The test scenario showed no response to changing the XI")
            if (
                not health["model_loaded"]
                or response["model_version"] != health["model_version"]
                or initial["model_version"] != health["experimental_xi"]
            ):
                raise ValueError("API model versions disagree with health metadata")
            return {"health": health, "known_clubs": len(known), "team": response, "xi": initial,
                    "xi_after_replacement": changed}
        finally:
            server.should_exit = True
            worker.join(timeout=10)


async def compare_original(bundle):
    repo = Path(__file__).resolve().parents[3]
    model_dir = repo / "ml_model"
    audit = json.loads(Path(__file__).with_name("ml-v1-smoke.json").read_text(encoding="utf-8"))
    if any(file_hash(model_dir / name) != digest for name, digest in audit["sha256"].items()):
        raise ValueError("Original v1.0 artifact does not match the audit")
    with (bundle / "test_predictions.csv").open(encoding="utf-8", newline="") as file:
        matches = list(csv.DictReader(file))
    working_dir = Path.cwd()
    sys.path.insert(0, str(model_dir))
    os.chdir(model_dir)
    try:
        import app as legacy

        prob, targets, common = [], [], []
        meta = json.loads((bundle / "model_meta.json").read_text(encoding="utf-8"))
        async with legacy.lifespan(legacy.app):
            known = set(legacy.list_teams()["teams"])
            for row in matches:
                if not {row["home_team"], row["away_team"]} <= known:
                    continue
                prediction = legacy.predict_match(legacy.MatchRequest(
                    home_team=row["home_team"], away_team=row["away_team"],
                ))
                prob.append(_probabilities(prediction.model_dump()))
                targets.append(int(row["target"]))
                common.append([float(row[f"long_{meta['family']}_{label}"]) for label in meta["label_order"]])
    finally:
        os.chdir(working_dir)
        sys.path.pop(0)
    return {"matches": len(targets), "original_v1": measure(targets, np.array(prob)),
            "combined_same_matches": measure(targets, np.array(common))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    result = {"http": check_http(bundle), "comparison": asyncio.run(compare_original(bundle))}
    args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
