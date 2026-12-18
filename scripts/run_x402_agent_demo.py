#!/usr/bin/env python3
"""Sample AI agent that pays HTTP 402 services through the Agent Guardrail contract on Stellar Testnet.

Run:  .venv/bin/python scripts/run_x402_agent_demo.py            (all three scenarios)
      .venv/bin/python scripts/run_x402_agent_demo.py --scenario valid|over-limit|not-allowlisted

Scenarios:
  valid            -> 402 -> precheck (simulation) -> pay through the contract -> retry with tx hash -> 200 + data
  over-limit       -> service asks 35 XLM > 30 XLM per-transaction limit -> blocked at precheck, NOT signed
  not-allowlisted  -> unknown service asks payment to an address outside the allowlist -> blocked at precheck, NOT signed

The test agent key is read from the Stellar CLI identity file (default ~/.config/stellar/identity/ag_x402.toml),
outside the project directory. Testnet only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import requests
from stellar_sdk import Keypair, Network, SorobanServer, TransactionBuilder, scval

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
import chain  # noqa: E402

DEPLOY = json.loads((ROOT / "deployments" / "testnet.json").read_text())
CONTRACT = DEPLOY["contract_id"]
REJECT_LOG = ROOT / "data" / "rejections.jsonl"
RUN_LOG = ROOT / "data" / "x402_agent_runs.jsonl"
SERVICE = os.environ.get("X402_URL", "http://127.0.0.1:8788")
KEY_FILE = Path(os.environ.get("AGENT_KEY_FILE", str(Path.home() / ".config" / "stellar" / "identity" / "ag_x402.toml")))

SCENARIOS = {
    "valid": "/v1/market-brief",
    "valid-price": "/v1/xlm-price",
    "over-limit": "/v1/premium-report",
    "not-allowlisted": "/v1/suspicious-feed",
}


def load_key(path: Path) -> Keypair:
    for line in path.read_text().splitlines():
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip().strip('"')
        if k == "secret_key":
            return Keypair.from_secret(v)
        if k == "seed_phrase":
            return Keypair.from_mnemonic_phrase(v)
    raise RuntimeError(f"no key found in {path}")


def log_jsonl(path: Path, row: dict):
    path.parent.mkdir(exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def pay_via_guardrail(kp: Keypair, merchant: str, amount: int) -> str:
    srv = SorobanServer(chain.RPC_URL)
    agent = kp.public_key
    src = srv.load_account(agent)
    tx = (TransactionBuilder(src, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=1000)
          .append_invoke_contract_function_op(CONTRACT, "pay", [
              scval.to_address(agent), scval.to_address(merchant), scval.to_int128(amount)])
          .set_timeout(60).build())
    tx = srv.prepare_transaction(tx)  # simulation; raises on contract error so nothing is sent
    tx.sign(kp)
    resp = srv.send_transaction(tx)
    if resp.status == "ERROR":
        raise RuntimeError(f"send failed: {resp}")
    for _ in range(40):
        time.sleep(1.5)
        g = srv.get_transaction(resp.hash)
        st = str(g.status)
        if "SUCCESS" in st:
            return resp.hash
        if "FAILED" in st:
            raise RuntimeError(f"transaction failed on-chain: {resp.hash}")
    raise RuntimeError(f"confirmation timeout: {resp.hash}")


def run_scenario(name: str, kp: Keypair, service: str = SERVICE, verbose: bool = True) -> dict:
    path = SCENARIOS[name]
    agent = kp.public_key
    steps: list[str] = []

    def say(msg: str):
        steps.append(msg)
        if verbose:
            print(msg, flush=True)

    say(f"=== Scenario {name}: GET {path}")
    r = requests.get(service + path, timeout=30)
    say(f"1) Server answered HTTP {r.status_code} {r.reason}")
    if r.status_code != 402:
        return {"scenario": name, "ok": False, "steps": steps, "error": "expected 402"}
    req = r.json()["accepts"][0]
    invoice = req["extra"]["invoiceId"]
    merchant, amount = req["payTo"], int(req["amount"])
    say(f"   Payment requirement: {amount / chain.STROOP:g} XLM to {merchant} (invoice {invoice}), network {req['network']}")

    code = chain.check_payment(CONTRACT, agent, agent, merchant, amount)
    if code != 0:
        reason = chain.ERRORS.get(code, f"code {code}")
        say(f"2) Precheck (simulate check): BLOCKED - {reason} (code {code}). Not signed, no funds moved.")
        row = {"time_ict": chain.now_ict(), "agent": agent, "merchant": merchant, "amount": amount,
               "code": code, "reason": reason, "submitted": False, "source": f"x402:{name}", "resource": path}
        log_jsonl(REJECT_LOG, row)
        say("3) Recorded in the warning log (data/rejections.jsonl).")
        result = {"scenario": name, "ok": True, "blocked": True, "code": code, "reason": reason,
                  "resource": path, "merchant": merchant, "amount": amount, "steps": steps, "time_ict": chain.now_ict()}
        log_jsonl(RUN_LOG, {k: v for k, v in result.items() if k != "steps"})
        return result

    say("2) Precheck (simulate check): allowed.")
    tx = pay_via_guardrail(kp, merchant, amount)
    say(f"3) Paid through the Agent Guardrail contract. Transaction: {tx}")
    r2 = requests.get(service + path, headers={"X-PAYMENT-TX": tx, "X-INVOICE-ID": invoice}, timeout=60)
    say(f"4) Retried with X-PAYMENT-TX -> HTTP {r2.status_code} {r2.reason}")
    body = r2.json()
    if r2.status_code == 200:
        say(f"   Server verified on-chain: {body['receipt']['reason']} (Horizon cross-check: {body['receipt'].get('horizon_confirmed')})")
        say(f"   Unlocked data: {json.dumps(body['data'], ensure_ascii=False)}")
    else:
        say(f"   Rejected: {body}")
    result = {"scenario": name, "ok": r2.status_code == 200, "blocked": False, "tx": tx, "resource": path,
              "merchant": merchant, "amount": amount, "http_status": r2.status_code, "steps": steps,
              "time_ict": chain.now_ict(), "response": body}
    log_jsonl(RUN_LOG, {k: v for k, v in result.items() if k not in ("steps", "response")})
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", choices=list(SCENARIOS) + ["all"], default="all")
    ap.add_argument("--service", default=SERVICE)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    kp = load_key(KEY_FILE)
    names = ["valid", "over-limit", "not-allowlisted"] if a.scenario == "all" else [a.scenario]
    out = [run_scenario(n, kp, a.service, verbose=not a.json) for n in names]
    if a.json:
        print(json.dumps(out, ensure_ascii=False, default=str))
    else:
        print("\nSummary:")
        for o in out:
            if o.get("blocked"):
                print(f" - {o['scenario']}: blocked ({o['reason']}), no transaction")
            else:
                print(f" - {o['scenario']}: HTTP {o.get('http_status')} tx={o.get('tx')}")
    sys.exit(0 if all(o.get("ok") for o in out) else 1)


if __name__ == "__main__":
    main()
