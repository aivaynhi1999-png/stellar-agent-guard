#!/usr/bin/env python3
"""Dich vu API tra phi theo kieu HTTP 402 cho tac nhan AI, thanh toan qua hop dong Agent Guardrail.

Luong (theo mo hinh x402: may chu tra 402 kem yeu cau thanh toan, khach tra tien roi gui lai yeu cau kem bang chung):
  1. Tac nhan goi GET /v1/<tai nguyen>  -> 402 Payment Required + yeu cau thanh toan (base64 trong header PAYMENT-REQUIRED).
  2. Tac nhan kiem tra truoc bang ham check cua hop dong (mo phong), roi goi pay tren hop dong Agent Guardrail.
  3. Tac nhan goi lai kem header X-PAYMENT-TX = ma giao dich va X-INVOICE-ID.
  4. May chu tu xac minh tren chuoi (Soroban RPC + Horizon): giao dich thanh cong, goi dung ham pay cua dung hop dong,
     dung nguoi nhan, dung so tien, co su kien paid, giao dich phat sinh sau khi hoa don duoc tao, va ma giao dich
     chua tung duoc dung. Dat het moi tra 200 va mo du lieu.

Day la bien the "bang chung bang ma giao dich" cua HTTP 402 cho hop dong gioi han chi tieu; KHONG phai ban cai dat
day du dac ta x402 chuan (von dung chu ky muc uy quyen Soroban va ben trung gian facilitator). Xem README.

Chi chay tren Stellar Testnet. May chu khong giu khoa bi mat nao.
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chain  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
DEPLOY = json.loads((ROOT / "deployments" / "testnet.json").read_text())
CONTRACT = DEPLOY["contract_id"]
MERCHANT = DEPLOY["accounts"]["merchant"]["public"]
ROGUE = DEPLOY["accounts"]["other"]["public"]
TOKEN = DEPLOY["token"]["contract"]
LEDGER_FILE = DATA / "x402_ledger.jsonl"
PORT = int(os.environ.get("X402_PORT", "8788"))
INVOICE_TTL = 600  # giay

RESOURCES = {
    "/v1/market-brief": {
        "price": 1_000_000, "pay_to": MERCHANT, "service": "market-brief",
        "description": "Short market brief (sample data for the demo)",
    },
    "/v1/xlm-price": {
        "price": 500_000, "pay_to": MERCHANT, "service": "xlm-price",
        "description": "Reference XLM price from a public ticker",
    },
    "/v1/premium-report": {
        "price": 350_000_000, "pay_to": MERCHANT, "service": "premium-report",
        "description": "Premium report priced at 35 XLM, above the 30 XLM per-transaction limit",
    },
    "/v1/suspicious-feed": {
        "price": 1_000_000, "pay_to": ROGUE, "service": "suspicious-feed",
        "description": "Unknown service asking to be paid at an address outside the allowlist",
    },
}

_lock = threading.Lock()
_invoices: dict[str, dict] = {}
_used_tx: set[str] = set()


def _load_used():
    if LEDGER_FILE.exists():
        for line in LEDGER_FILE.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                if row.get("tx"):
                    _used_tx.add(row["tx"])


_load_used()


def append_ledger(row: dict):
    with _lock:
        with LEDGER_FILE.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def paid_payload(resource: str) -> dict:
    if resource == "/v1/xlm-price":
        try:
            t = chain.http_json("https://www.okx.com/api/v5/market/ticker?instId=XLM-USDT")["data"][0]
            return {"asset": "XLM-USDT", "last": t["last"], "source": "OKX public ticker", "as_of": chain.now_ict()}
        except Exception:
            return {"asset": "XLM-USDT", "last": None, "note": "price unavailable right now"}
    return {
        "brief": "Sample brief: unlocked only after a payment through Agent Guardrail was verified on-chain.",
        "sample_data": True,
        "served_at": chain.now_ict(),
    }


def make_invoice(resource: str) -> dict:
    r = RESOURCES[resource]
    inv = {
        "invoice_id": secrets.token_hex(12),
        "resource": resource,
        "amount": r["price"],
        "pay_to": r["pay_to"],
        "created": time.time(),
        "expires": time.time() + INVOICE_TTL,
        "paid": False,
    }
    with _lock:
        for k in [k for k, v in _invoices.items() if v["expires"] < time.time() - 3600]:
            _invoices.pop(k, None)
        _invoices[inv["invoice_id"]] = inv
    return inv


def payment_required_body(inv: dict) -> dict:
    r = RESOURCES[inv["resource"]]
    return {
        "x402Version": 1,
        "error": "payment_required",
        "accepts": [{
            "scheme": "guardrail-txhash",
            "network": "stellar:testnet",
            "asset": TOKEN,
            "asset_code": "XLM",
            "amount": str(inv["amount"]),
            "amount_xlm": inv["amount"] / chain.STROOP,
            "payTo": inv["pay_to"],
            "resource": inv["resource"],
            "description": r["description"],
            "maxTimeoutSeconds": INVOICE_TTL,
            "extra": {
                "invoiceId": inv["invoice_id"],
                "guardrailContract": CONTRACT,
                "payFunction": "pay(agent, merchant, amount)",
                "precheckFunction": "check(agent, merchant, amount)",
                "proofHeader": "X-PAYMENT-TX",
                "invoiceHeader": "X-INVOICE-ID",
            },
        }],
    }


def verify_payment(inv: dict, tx_hash: str) -> tuple[bool, str, dict]:
    """Verify the payment proof on-chain. Returns (ok, reason, details)."""
    if not tx_hash or len(tx_hash) != 64 or any(c not in "0123456789abcdef" for c in tx_hash.lower()):
        return False, "invalid transaction hash", {}
    tx_hash = tx_hash.lower()
    with _lock:
        if tx_hash in _used_tx:
            return False, "transaction hash already used for another unlock (replay protection)", {}
    if inv["expires"] < time.time():
        return False, "invoice expired", {}
    try:
        info = chain.fetch_transaction(tx_hash)
    except Exception as e:
        return False, f"cannot read transaction from RPC: {str(e)[:120]}", {}
    if info.get("status") == "NOT_FOUND":
        return False, "transaction not found on testnet", {}
    if info.get("status") != "SUCCESS":
        return False, f"transaction not successful ({info.get('status')})", info
    try:
        hz = chain.horizon_transaction(tx_hash)
        if not hz.get("successful"):
            return False, "Horizon reports failed transaction", info
        info["horizon_confirmed"] = True
    except Exception as e:
        return False, f"cannot cross-check with Horizon: {str(e)[:120]}", info
    call = info.get("invocation")
    if not call or call["contract"] != CONTRACT or call["function"] != "pay":
        return False, "transaction is not a pay call on the Agent Guardrail contract", info
    args = call["args"]
    agent, merchant, amount = chain.addr_str(args[0]), chain.addr_str(args[1]), int(args[2])
    if merchant != inv["pay_to"]:
        return False, "recipient in transaction does not match payment requirement", info
    if amount != inv["amount"]:
        return False, "amount in transaction does not match the price", info
    paid = [e for e in info.get("paid_events", []) if e["contract"] == CONTRACT
            and e["merchant"] == inv["pay_to"] and e["amount"] == inv["amount"] and e["agent"] == agent]
    if not paid:
        return False, "no matching paid event on the contract", info
    created = int(info.get("created_at") or 0)
    if created + 5 < int(inv["created"]):
        return False, "transaction predates the invoice", info
    info.update({"agent": agent, "merchant": merchant, "amount": amount})
    return True, "verified on-chain", info


class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, obj: dict, headers: dict | None = None):
        b = json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/health":
            return self._send(200, {"ok": True, "service": "x402-guardrail", "contract": CONTRACT, "time_ict": chain.now_ict()})
        if path == "/v1/catalog":
            return self._send(200, {"resources": [
                {"path": p, "price_xlm": r["price"] / chain.STROOP, "pay_to": r["pay_to"], "description": r["description"]}
                for p, r in RESOURCES.items()]})
        if path not in RESOURCES:
            return self._send(404, {"error": "unknown resource"})

        tx_hash = self.headers.get("X-PAYMENT-TX")
        invoice_id = self.headers.get("X-INVOICE-ID")
        if not tx_hash:
            inv = make_invoice(path)
            body = payment_required_body(inv)
            hdr = base64.b64encode(json.dumps(body).encode()).decode()
            return self._send(402, body, {"PAYMENT-REQUIRED": hdr, "X-INVOICE-ID": inv["invoice_id"]})

        with _lock:
            inv = _invoices.get(invoice_id or "")
        if not inv or inv["resource"] != path:
            return self._send(402, {"error": "missing or wrong X-INVOICE-ID for this resource"})
        with _lock:
            if inv["paid"]:
                return self._send(402, {"error": "invoice already used"})
        ok, reason, info = verify_payment(inv, tx_hash)
        if not ok:
            append_ledger({"time_ict": chain.now_ict(), "resource": path, "invoice": inv["invoice_id"],
                           "tx": None, "claimed_tx": tx_hash[:80], "verified": False, "reason": reason})
            return self._send(402, {"error": "payment_invalid", "reason": reason})
        with _lock:
            if tx_hash.lower() in _used_tx:
                return self._send(402, {"error": "payment_invalid", "reason": "transaction hash already used"})
            inv["paid"] = True
            _used_tx.add(tx_hash.lower())
        row = {"time_ict": chain.now_ict(), "resource": path, "service": RESOURCES[path]["service"],
               "invoice": inv["invoice_id"], "tx": tx_hash.lower(), "verified": True, "reason": reason,
               "agent": info.get("agent"), "merchant": info.get("merchant"), "amount": info.get("amount"),
               "ledger": info.get("ledger"), "horizon_confirmed": info.get("horizon_confirmed", False)}
        append_ledger(row)
        resp = base64.b64encode(json.dumps({"success": True, "transaction": tx_hash.lower()}).encode()).decode()
        return self._send(200, {"paid": True, "receipt": row, "data": paid_payload(path)}, {"X-PAYMENT-RESPONSE": resp})


if __name__ == "__main__":
    print(f"[{chain.now_ict()}] x402 guardrail service: http://127.0.0.1:{PORT}  contract={CONTRACT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
