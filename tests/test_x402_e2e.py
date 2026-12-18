#!/usr/bin/env python3
"""End-to-end tests for the HTTP 402 flow through Agent Guardrail on Stellar Testnet.

Run:  .venv/bin/python -m unittest discover -s tests -v

The tests talk to the real Stellar Testnet and spend a few test XLM from the test agent
(x402_agent, 0.1 XLM per successful purchase). If the x402 service or the dashboard is not
running, the tests start them on ports 18788 / 18787 and stop them afterwards.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))
sys.path.insert(0, str(ROOT / "scripts"))
import chain  # noqa: E402
import run_x402_agent_demo as demo  # noqa: E402

DEPLOY = json.loads((ROOT / "deployments" / "testnet.json").read_text())
CONTRACT = DEPLOY["contract_id"]
MERCHANT = DEPLOY["accounts"]["merchant"]["public"]
ROGUE = DEPLOY["accounts"]["other"]["public"]

_procs: list[subprocess.Popen] = []
SERVICE = os.environ.get("X402_URL", "http://127.0.0.1:8788")
DASH = os.environ.get("DASH_URL", "http://127.0.0.1:8787")


def _up(url: str) -> bool:
    try:
        return requests.get(url + "/health" if "8788" in url or "18788" in url else url + "/api/health", timeout=3).ok
    except Exception:
        return False


def _start(script: str, env: dict, url_health: str):
    p = subprocess.Popen([sys.executable, str(ROOT / script)], cwd=str(ROOT), env={**os.environ, **env},
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _procs.append(p)
    for _ in range(30):
        if _up(url_health):
            return
        time.sleep(0.5)
    raise RuntimeError(f"cannot start {script}")


def setUpModule():
    global SERVICE, DASH
    if not _up(SERVICE):
        SERVICE = "http://127.0.0.1:18788"
        if not _up(SERVICE):
            _start("server/x402_service.py", {"X402_PORT": "18788"}, SERVICE)
    if not _up(DASH):
        DASH = "http://127.0.0.1:18787"
        if not _up(DASH):
            _start("server/dashboard_server.py", {"PORT": "18787", "X402_URL": SERVICE}, DASH)


def tearDownModule():
    for p in _procs:
        p.terminate()


def new_invoice(path: str):
    r = requests.get(SERVICE + path, timeout=30)
    return r, r.json()["accepts"][0] if r.status_code == 402 else None


class TestDecoding(unittest.TestCase):
    """Offline checks on real recorded Testnet transactions (no new transaction)."""

    def test_decode_stage1_pay(self):
        info = chain.fetch_transaction("749955a7606ec787d457f16c5b77d4fb2e862d61b93e5e937f0c3b0de49a442c")
        self.assertEqual(info["status"], "SUCCESS")
        self.assertEqual(info["invocation"]["contract"], CONTRACT)
        self.assertEqual(info["invocation"]["function"], "pay")
        self.assertTrue(any(e["merchant"] == MERCHANT and e["amount"] == 250_000_000 for e in info["paid_events"]))

    def test_decode_deposit_is_not_pay(self):
        info = chain.fetch_transaction("37101a436a2612aef267577d98af004ca26829f69173afd7b1143c884df4dc39")
        self.assertEqual(info["invocation"]["function"], "deposit")
        self.assertEqual(info["paid_events"], [])


class TestPaymentRequired(unittest.TestCase):
    def test_catalog(self):
        r = requests.get(SERVICE + "/v1/catalog", timeout=10)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["resources"]), 4)

    def test_402_shape_and_header(self):
        import base64
        r, req = new_invoice("/v1/market-brief")
        self.assertEqual(r.status_code, 402)
        self.assertIn("PAYMENT-REQUIRED", r.headers)
        hdr = json.loads(base64.b64decode(r.headers["PAYMENT-REQUIRED"]))
        self.assertEqual(hdr["accepts"][0]["extra"]["invoiceId"], req["extra"]["invoiceId"])
        self.assertEqual(req["network"], "stellar:testnet")
        self.assertEqual(req["payTo"], MERCHANT)
        self.assertEqual(req["extra"]["guardrailContract"], CONTRACT)
        self.assertEqual(int(req["amount"]), 1_000_000)
        self.assertEqual(r.headers.get("X-INVOICE-ID"), req["extra"]["invoiceId"])

    def test_unknown_resource(self):
        self.assertEqual(requests.get(SERVICE + "/v1/none", timeout=10).status_code, 404)


class TestProofVerification(unittest.TestCase):
    def _claim(self, path, tx, invoice=None):
        if invoice is None:
            _, req = new_invoice(path)
            invoice = req["extra"]["invoiceId"]
        return requests.get(SERVICE + path, headers={"X-PAYMENT-TX": tx, "X-INVOICE-ID": invoice}, timeout=60)

    def test_reject_malformed_hash(self):
        r = self._claim("/v1/market-brief", "deadbeef")
        self.assertEqual(r.status_code, 402)
        self.assertIn("invalid", r.json()["reason"])

    def test_reject_unknown_hash(self):
        r = self._claim("/v1/market-brief", "0" * 64)
        self.assertEqual(r.status_code, 402)

    def test_reject_non_pay_transaction(self):
        r = self._claim("/v1/market-brief", "37101a436a2612aef267577d98af004ca26829f69173afd7b1143c884df4dc39")
        self.assertEqual(r.status_code, 402)
        self.assertIn("not a pay call", r.json()["reason"])

    def test_reject_wrong_amount(self):
        # stage-1 payment of 25 XLM cannot pay a 0.1 XLM invoice
        r = self._claim("/v1/market-brief", "749955a7606ec787d457f16c5b77d4fb2e862d61b93e5e937f0c3b0de49a442c")
        self.assertEqual(r.status_code, 402)
        self.assertIn("amount", r.json()["reason"])

    def test_reject_missing_invoice(self):
        r = requests.get(SERVICE + "/v1/market-brief", headers={"X-PAYMENT-TX": "5edf002433aa8017f5895f7238ca8c84cf7a122b2f32f827bf08c1e7fcce9631"}, timeout=30)
        self.assertEqual(r.status_code, 402)


class TestAgentScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kp = demo.load_key(demo.KEY_FILE)

    def test_valid_purchase_unlocks_data(self):
        res = demo.run_scenario("valid", self.kp, SERVICE, verbose=False)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["http_status"], 200)
        self.assertEqual(len(res["tx"]), 64)
        receipt = res["response"]["receipt"]
        self.assertTrue(receipt["verified"])
        self.assertTrue(receipt["horizon_confirmed"])
        self.assertEqual(receipt["merchant"], MERCHANT)
        info = chain.fetch_transaction(res["tx"])
        self.assertEqual(info["status"], "SUCCESS")
        self.assertEqual(info["invocation"]["function"], "pay")
        # replay of the same proof on a fresh invoice must fail
        _, req = new_invoice("/v1/market-brief")
        r = requests.get(SERVICE + "/v1/market-brief", headers={
            "X-PAYMENT-TX": res["tx"], "X-INVOICE-ID": req["extra"]["invoiceId"]}, timeout=30)
        self.assertEqual(r.status_code, 402)
        self.assertIn("already used", r.json()["reason"])
        TestAgentScenarios.valid_tx = res["tx"]

    def test_over_limit_blocked_before_signing(self):
        before = len(_rejections())
        res = demo.run_scenario("over-limit", self.kp, SERVICE, verbose=False)
        self.assertTrue(res["blocked"])
        self.assertEqual(res["code"], 8)
        self.assertNotIn("tx", res)
        rows = _rejections()
        self.assertGreater(len(rows), before)
        self.assertEqual(rows[-1]["code"], 8)
        self.assertFalse(rows[-1]["submitted"])

    def test_not_allowlisted_blocked_before_signing(self):
        res = demo.run_scenario("not-allowlisted", self.kp, SERVICE, verbose=False)
        self.assertTrue(res["blocked"])
        self.assertEqual(res["code"], 7)
        self.assertEqual(res["merchant"], ROGUE)
        self.assertNotIn("tx", res)


class TestDashboard(unittest.TestCase):
    def test_snapshot_has_x402_and_guardrail(self):
        d = requests.get(DASH + "/api/snapshot", timeout=60).json()
        self.assertEqual(d["contract_id"], CONTRACT)
        self.assertIsNotNone(d["guardrail"])
        self.assertGreaterEqual(d["x402"]["verified_count"], 1)
        self.assertGreaterEqual(d["x402"]["blocked_count"], 2)
        self.assertTrue(d["x402"]["service_up"])

    def test_index_served(self):
        r = requests.get(DASH + "/", timeout=10)
        self.assertEqual(r.status_code, 200)
        self.assertIn("x402box", r.text)


def _rejections():
    p = ROOT / "data" / "rejections.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


if __name__ == "__main__":
    unittest.main(verbosity=2)
