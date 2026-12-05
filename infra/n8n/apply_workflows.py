#!/usr/bin/env python3
"""Import the committed workflow exports into the running n8n.

The exports in workflows/ stay portable: they carry REPLACE_ME placeholders
rather than credential ids, because credential ids belong to one n8n instance
and would be wrong in anyone else's. This script reads the real ids out of the
running container, substitutes them along with the spreadsheet and chat ids
from the project .env, and imports the result -- updating a workflow in place
when one of the same name already exists instead of creating a duplicate.

    python3 infra/n8n/apply_workflows.py [--activate]
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / "infra" / "n8n" / "workflows"
CONTAINER = "careerpilot-demo-n8n-1"

# Which credential type each placeholder-bearing node needs.
CRED_TYPE_FOR_NODE = {
    "n8n-nodes-base.emailSend": "smtp",
    "n8n-nodes-base.googleSheets": "googleApi",
    "n8n-nodes-base.telegram": "telegramApi",
}


def sh(*args: str, check: bool = True) -> str:
    # check=False here because the return code is handled below, which gives a
    # readable message instead of a traceback.
    out = subprocess.run(args, check=False, capture_output=True, text=True)
    if check and out.returncode != 0:
        sys.exit(f"command failed: {' '.join(args)}\n{out.stderr.strip()}")
    return out.stdout


def in_n8n(script: str) -> str:
    return sh("docker", "compose", "--profile", "full", "exec", "-T", "n8n",
              "sh", "-lc", script)


def env_value(name: str) -> str:
    """Read one value from the project .env the way python-dotenv would."""
    path = ROOT / ".env"
    if not path.exists():
        return ""
    for line in path.read_text().splitlines():
        if line.startswith(f"{name}="):
            value = line.split("=", 1)[1]
            value = re.sub(r"\s#.*$", "", value).strip()
            return value.strip("\"'")
    return ""


def credential_ids() -> dict[str, str]:
    """Newest credential id per type, read from the running n8n."""
    raw = in_n8n(
        "n8n export:credentials --all --output=/tmp/_c.json >/dev/null 2>&1"
        " && cat /tmp/_c.json; rm -f /tmp/_c.json")
    found: dict[str, str] = {}
    for cred in json.loads(raw or "[]"):
        found[cred["type"]] = cred["id"]
    return found


def existing_workflow_ids() -> dict[str, str]:
    """Map workflow name -> id, so a re-run updates rather than duplicates."""
    raw = in_n8n("n8n list:workflow 2>/dev/null")
    out: dict[str, str] = {}
    for line in raw.splitlines():
        if "|" in line:
            wid, name = line.split("|", 1)
            out[name.strip()] = wid.strip()
    return out


def active_workflow_names() -> set[str]:
    """Which workflows are live right now.

    The committed exports carry active: false, so importing one over a running
    workflow would switch it off -- and a cron that silently stops firing is
    the hardest kind of breakage to notice. Whatever was live before is put
    back afterwards.
    """
    raw = in_n8n(
        "n8n export:workflow --all --output=/tmp/_a.json >/dev/null 2>&1"
        " && cat /tmp/_a.json; rm -f /tmp/_a.json")
    try:
        return {w["name"] for w in json.loads(raw or "[]") if w.get("active")}
    except json.JSONDecodeError:
        return set()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--activate", action="store_true",
                    help="publish the workflows after importing")
    args = ap.parse_args()

    creds = credential_ids()
    known = existing_workflow_ids()
    was_active = active_workflow_names()
    sheet_id = env_value("N8N_SPREADSHEET_ID")
    chat_id = env_value("TELEGRAM_CHAT_ID")

    missing = [t for t in set(CRED_TYPE_FOR_NODE.values()) if t not in creds]
    if missing:
        print(f"  ! no credential saved in n8n for: {', '.join(sorted(missing))}")

    pending: list[str] = []
    for path in sorted(WORKFLOWS.glob("*.json")):
        wf = json.loads(path.read_text())

        for node in wf["nodes"]:
            wanted = CRED_TYPE_FOR_NODE.get(node["type"])
            if wanted and wanted in creds:
                node["credentials"] = {
                    wanted: {"id": creds[wanted],
                             "name": node.get("credentials", {})
                                         .get(wanted, {}).get("name", wanted)}}

        body = json.dumps(wf)
        if sheet_id:
            body = body.replace("REPLACE_WITH_SPREADSHEET_ID", sheet_id)
        if chat_id:
            body = body.replace("REPLACE_WITH_TELEGRAM_CHAT_ID", chat_id)

        for placeholder in ("REPLACE_WITH_SPREADSHEET_ID",
                            "REPLACE_WITH_TELEGRAM_CHAT_ID"):
            if placeholder in body:
                pending.append(f"{path.name}: {placeholder}")

        wf = json.loads(body)
        if wf["name"] in known:
            wf["id"] = known[wf["name"]]

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump([wf], fh)
            tmp = fh.name
        sh("docker", "cp", tmp, f"{CONTAINER}:/tmp/_wf.json")
        result = in_n8n("n8n import:workflow --input=/tmp/_wf.json 2>&1 | tail -2;"
                        " rm -f /tmp/_wf.json")
        verb = "updated" if wf.get("id") else "created"
        print(f"  {path.name}: {verb} -> {result.strip().splitlines()[-1]}")
        pathlib.Path(tmp).unlink(missing_ok=True)

        if args.activate or wf["name"] in was_active:
            wid = wf.get("id") or existing_workflow_ids().get(wf["name"])
            if wid:
                in_n8n(f"n8n update:workflow --id={wid} --active=true 2>&1 | tail -1")
                verb = "activated" if args.activate else "re-activated"
                print(f"    {verb} {wid}")

    if pending:
        print("\n  still placeholder, set these in .env and re-run:")
        for item in sorted(set(pending)):
            print(f"    {item}")
        print("    N8N_SPREADSHEET_ID=...   TELEGRAM_CHAT_ID=...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
