"""Claude agents, run every morning on the Azure server after the GitHub run has built the map.

    python pipeline/agents.py

1. Scouts search the web for new startups (scout.py)          -> pipeline/scout/found.json, tasks.json
2. Checkup looks at today's share of the map (checkup.py)     -> pipeline/overrides_auto.csv, checkup.csv
Its own bookkeeping goes to pipeline/agents_state.json.

This script never writes the map (data/) or the files of the GitHub run (state.json, review.csv, ...).
The next GitHub run reads the files above: scout finds go through the usual checks, confident
corrections are applied. So the two runs can never overwrite each other.

Needs the anthropic SDK and ANTHROPIC_API_KEY (see deploy/azure/env.example).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import checkup  # noqa: E402
import scout  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "agents_state.json")
MAP = os.path.join(os.path.dirname(HERE), "data", "startups.json")


def log(*a):
    print(*a, flush=True)


def main(client=None):
    state = scout.load(STATE, {})
    with open(MAP, encoding="utf-8") as f:
        startups = json.load(f)["startups"]
    log(f"map: {len(startups)} startups")

    log("1/2 scouts (new startups)")
    scout.run(state, log, client=client)          # saves found.json and tasks.json after every task
    scout.save(STATE, state)

    log("2/2 checkup (existing entries)")
    checkup.run(startups, state, log, client=client)
    scout.save(STATE, state)

    spent = state.get("_scout", {}).get("usd", 0) + state.get("_checkup", {}).get("usd", 0)
    log(f"done: about ${spent:.2f} today. The GitHub run puts the results on the map tomorrow morning.")


if __name__ == "__main__":
    main()
