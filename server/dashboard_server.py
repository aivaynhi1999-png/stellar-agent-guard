#!/usr/bin/env python3
"""Agent Guardrail & Payment Monitor — máy chủ bảng theo dõi (chỉ đọc chuỗi).

- Đọc trạng thái hợp đồng Agent Guardrail trên Stellar Testnet bằng mô phỏng (không tốn phí, không cần khóa).
- Đọc sự kiện hợp đồng (paid / funded / policy_changed) qua RPC getEvents.
- Đọc sổ cái mới nhất và các khoản thanh toán gần đây qua Horizon Testnet.
- Cho phép "kiểm tra trước" một khoản chi của tác nhân (hàm check, chỉ mô phỏng) và ghi lại các lần bị từ chối
  vào nhật ký cục bộ (vì hợp đồng hoàn tác mọi thay đổi khi từ chối, nên lần từ chối không nằm trên chuỗi).
- Nút demo: tác nhân thử nghiệm (khóa TESTNET nằm ngoài thư mục dự án) thử chi; nếu mô phỏng báo lỗi thì
  KHÔNG gửi giao dịch, chỉ ghi vào nhật ký từ chối.

Máy chủ không bao giờ ký giao dịch quản trị và không giữ khóa tiền thật.
"""
from __future__ import annotations

import json
import sys
import os
import threading
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from stellar_sdk import (
    Address, Keypair, Network, SorobanServer, TransactionBuilder, scval, xdr,
)
from stellar_sdk.exceptions import PrepareTransactionException

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
REJECT_LOG = DATA / "rejections.jsonl"
DEPLOY = json.loads((ROOT / "deployments" / "testnet.json").read_text())

RPC_URL = os.environ.get("SOROBAN_RPC", "https://soroban-testnet.stellar.org")
HORIZON_URL = os.environ.get("HORIZON_URL", "https://horizon-testnet.stellar.org")
CONTRACT = DEPLOY["contract_id"]
READ_SOURCE = DEPLOY["accounts"]["funder"]["public"]  # chỉ dùng làm nguồn khi mô phỏng đọc
DEMO_ENABLED = os.environ.get("DEMO_ENABLED", "1") == "1"
AGENT_KEY_FILE = Path(os.environ.get(
    "AGENT_KEY_FILE", str(Path.home() / ".config" / "stellar" / "identity" / "ag_agent.toml")))
PORT = int(os.environ.get("PORT", "8787"))
ICT = timezone(timedelta(hours=7))
STROOP = 10_000_000

ERRORS = {
    0: "OK",
    1: "Already initialized",
    2: "Not initialized",
    3: "Wallet paused (emergency stop)",
    4: "Invalid amount",
    5: "Agent not registered",
    6: "Agent disabled",
    7: "Recipient not on allowlist",
    8: "Exceeds per-transaction spending limit",
    9: "Exceeds agent's daily spending limit",
    10: "Exceeds wallet's daily spending limit",
    11: "Rate limited (too many payments in the time window)",
    12: "Insufficient wallet balance",
    13: "Invalid config",
    14: "Cannot pay the contract itself",
}

server = SorobanServer(RPC_URL)
_lock = threading.Lock()
_cache: dict = {"t": 0, "data": None}


def now_ict() -> str:
    return datetime.now(ICT).strftime("%Y-%m-%d %H:%M:%S ICT")


def to_ict(iso_utc: str) -> str:
    try:
        d = datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
        return d.astimezone(ICT).strftime("%H:%M:%S %d/%m")
    except Exception:
        return iso_utc


def http_json(url: str, payload: dict | None = None, timeout: int = 20):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json", "User-Agent": "agent-guardrail-dashboard/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def addr_str(v):
    if isinstance(v, Address):
        return v.address
    return str(v)


def simulate(fn: str, args=None):
    src = server.load_account(READ_SOURCE)
    tx = (TransactionBuilder(src, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=100)
          .append_invoke_contract_function_op(CONTRACT, fn, args or [])
          .set_timeout(30).build())
    sim = server.simulate_transaction(tx)
    if sim.error:
        raise RuntimeError(sim.error)
    return scval.to_native(sim.results[0].xdr)


def contract_status():
    st = simulate("status")
    cfg = simulate("get_config")
    agents = [addr_str(a) for a in simulate("list_agents")]
    merchants = [addr_str(a) for a in simulate("list_merchants")]
    agent_rows = []
    for a in agents:
        try:
            s = simulate("agent_status", [scval.to_address(a)])
            agent_rows.append({"address": a, **{k: (int(v) if isinstance(v, int) else v) for k, v in s.items()}})
        except Exception as e:  # tác nhân đã bị xóa
            agent_rows.append({"address": a, "error": str(e)[:120]})
    return {
        "status": {k: (addr_str(v) if isinstance(v, Address) else v) for k, v in st.items()},
        "config": {k: (addr_str(v) if isinstance(v, Address) else v) for k, v in cfg.items()},
        "agents": agent_rows,
        "merchants": merchants,
    }


EVENTS_FILE = DATA / "events_cache.json"


def _load_event_cache() -> dict:
    if EVENTS_FILE.exists():
        try:
            return json.loads(EVENTS_FILE.read_text())
        except Exception:
            pass
    dep_ledger = DEPLOY.get("deploy_ledger", 1)
    return {"cursor_ledger": dep_ledger - 1, "events": []}


def _decode_event(e: dict) -> dict:
    topics = [scval.to_native(xdr.SCVal.from_xdr(t)) for t in e["topic"]]
    val = scval.to_native(xdr.SCVal.from_xdr(e["value"]))
    kind = str(topics[0]) if topics else "?"
    row = {
        "id": e["id"],
        "kind": kind,
        "contract": e.get("contractId"),
        "ledger": e["ledger"],
        "time_utc": e["ledgerClosedAt"],
        "time_ict": to_ict(e["ledgerClosedAt"]),
        "tx": e["txHash"],
        "topics": [addr_str(t) for t in topics[1:]],
        "detail": {k: (int(v) if isinstance(v, int) else addr_str(v)) for k, v in val.items()} if isinstance(val, dict) else (int(val) if isinstance(val, int) else str(val)),
    }
    if kind == "paid" and len(topics) > 2:
        row["agent"], row["merchant"] = addr_str(topics[1]), addr_str(topics[2])
    if kind == "funded" and len(topics) > 1:
        row["from"] = addr_str(topics[1])
    if kind == "transfer" and len(topics) > 2:
        row["from"], row["to"] = addr_str(topics[1]), addr_str(topics[2])
        if isinstance(val, dict):
            row["detail"] = {"amount": int(val.get("amount", 0))}
        else:
            row["detail"] = {"amount": int(val)}
    return row


def refresh_events() -> list:
    """Bộ lập chỉ mục tăng dần: lưu sự kiện vào tệp cục bộ nên không mất khi RPC chỉ giữ ~24 giờ."""
    with _lock:
        cache = _load_event_cache()
    latest = http_json(RPC_URL, {"jsonrpc": "2.0", "id": 1, "method": "getLatestLedger"})["result"]["sequence"]
    start = max(1, int(cache["cursor_ledger"]) + 1)
    # RPC chỉ phục vụ khoảng 17.2k sổ cái gần nhất (~24 giờ)
    start = max(start, latest - 17_000)
    contracts = [CONTRACT, DEPLOY["token"]["contract"]]
    cursor, got = None, []
    for _ in range(20):
        pg = {"limit": 200}
        if cursor:
            pg["cursor"] = cursor
        params = {"filters": [{"type": "contract", "contractIds": contracts}], "pagination": pg}
        if not cursor:
            params["startLedger"] = start
        res = http_json(RPC_URL, {"jsonrpc": "2.0", "id": 1, "method": "getEvents", "params": params})
        if "error" in res:
            raise RuntimeError(res["error"])
        evs = res["result"].get("events", [])
        got.extend(evs)
        cursor = res["result"].get("cursor")
        if len(evs) < 200 or not cursor:
            break
    rows = []
    for e in got:
        r = _decode_event(e)
        if r["contract"] == CONTRACT:
            rows.append(r)
        elif r["kind"] == "transfer" and CONTRACT in (r.get("from"), r.get("to")):
            rows.append(r)
    with _lock:
        cache = _load_event_cache()
        seen = {x["id"] for x in cache["events"]}
        for r in rows:
            if r["id"] not in seen:
                cache["events"].append(r)
        cache["cursor_ledger"] = max(int(cache["cursor_ledger"]), latest - 2)
        cache["events"].sort(key=lambda r: r["id"])
        EVENTS_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1))
        return list(cache["events"])


def contract_events(limit: int = 60):
    allev = refresh_events()
    guard = [r for r in allev if r["contract"] == CONTRACT]
    guard.sort(key=lambda r: r["ledger"], reverse=True)
    return guard[:limit]


def token_flows(limit: int = 30):
    allev = refresh_events()
    flows = [r for r in allev if r["contract"] != CONTRACT and r["kind"] == "transfer"]
    flows.sort(key=lambda r: r["ledger"], reverse=True)
    return flows[:limit]


def horizon_overview():
    led = http_json(f"{HORIZON_URL}/ledgers?order=desc&limit=1")["_embedded"]["records"][0]
    ops = []
    for name in ("owner", "agent"):
        acc = DEPLOY["accounts"][name]["public"]
        recs = http_json(f"{HORIZON_URL}/accounts/{acc}/operations?order=desc&limit=15")["_embedded"]["records"]
        for o in recs:
            ops.append({
                "account": name,
                "type": o["type"],
                "ok": o.get("transaction_successful"),
                "tx": o.get("transaction_hash"),
                "time_ict": to_ict(o.get("created_at", "")),
                "created_at": o.get("created_at", ""),
            })
    ops.sort(key=lambda r: r["created_at"], reverse=True)
    return {
        "ledger": led["sequence"],
        "closed_at_ict": to_ict(led["closed_at"]),
        "tx_success": led.get("successful_transaction_count"),
        "tx_failed": led.get("failed_transaction_count"),
        "ops": led.get("operation_count"),
        "protocol": led.get("protocol_version"),
        "account_operations": ops[:25],
        "token_flows": token_flows(),
    }


def read_rejections(limit=50):
    if not REJECT_LOG.exists():
        return []
    rows = [json.loads(l) for l in REJECT_LOG.read_text().splitlines() if l.strip()]
    return rows[::-1][:limit]


def log_rejection(row: dict):
    with _lock:
        with REJECT_LOG.open("a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def precheck(agent: str, merchant: str, amount_stroops: int):
    code = int(simulate("check", [scval.to_address(agent), scval.to_address(merchant), scval.to_int128(amount_stroops)]))
    return {"code": code, "ok": code == 0, "reason": ERRORS.get(code, f"Error code {code}")}


X402_LEDGER = DATA / "x402_ledger.jsonl"
X402_URL = os.environ.get("X402_URL", "http://127.0.0.1:8788")


def read_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def x402_summary(rejections: list) -> dict:
    rows = read_jsonl(X402_LEDGER)
    verified = [r for r in rows if r.get("verified")][::-1]
    refused = [r for r in rows if not r.get("verified")][::-1]
    blocked = [r for r in rejections if str(r.get("source", "")).startswith("x402")]
    try:
        health = http_json(f"{X402_URL}/health", timeout=3)
        up = bool(health.get("ok"))
    except Exception:
        up = False
    return {
        "service_url": X402_URL,
        "service_up": up,
        "verified": verified[:30],
        "verified_count": len(verified),
        "verified_total_stroops": sum(int(r.get("amount") or 0) for r in verified),
        "proofs_refused": refused[:20],
        "proofs_refused_count": len(refused),
        "blocked_count": len(blocked),
        "blocked": blocked[:20],
    }


def run_x402_scenario(scenario: str) -> dict:
    import subprocess
    if scenario not in ("valid", "valid-price", "over-limit", "not-allowlisted", "all"):
        raise ValueError("invalid scenario")
    cmd = [sys.executable, str(ROOT / "scripts" / "run_x402_agent_demo.py"), "--scenario", scenario, "--json"]
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=240)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        raise RuntimeError((p.stderr or p.stdout or "no result")[-400:])
    with _lock:
        _cache["t"] = 0
    return {"results": out}


def snapshot():
    with _lock:
        if _cache["data"] and time.time() - _cache["t"] < 4:
            return _cache["data"]
    data = {"updated_ict": now_ict(), "contract_id": CONTRACT, "network": "Stellar Testnet",
            "deployment": DEPLOY, "errors": ERRORS, "demo_enabled": DEMO_ENABLED}
    for key, fn in (("guardrail", contract_status), ("events", contract_events), ("horizon", horizon_overview)):
        try:
            data[key] = fn()
        except Exception as e:
            data[key] = None
            data.setdefault("warnings", []).append(f"{key}: {str(e)[:200]}")
    data["rejections"] = read_rejections()
    data["x402"] = x402_summary(data["rejections"])
    with _lock:
        _cache["t"] = time.time()
        _cache["data"] = data
    return data


def load_agent_key() -> Keypair:
    for line in AGENT_KEY_FILE.read_text().splitlines():
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip().strip('"')
        if k == "secret_key":
            kp = Keypair.from_secret(v)
            break
        if k == "seed_phrase":
            kp = Keypair.from_mnemonic_phrase(v)
            break
    else:
        raise RuntimeError("test agent key not found")
    expected = DEPLOY["accounts"]["agent"]["public"]
    if kp.public_key != expected:
        raise RuntimeError("key does not match the test agent")
    return kp


def demo_pay(merchant: str, amount_stroops: int):
    """Tác nhân thử nghiệm chi tiền. Kiểm tra trước; nếu vi phạm thì không gửi."""
    kp = load_agent_key()
    agent = kp.public_key
    chk = precheck(agent, merchant, amount_stroops)
    base = {"time_ict": now_ict(), "agent": agent, "merchant": merchant, "amount": amount_stroops}
    if not chk["ok"]:
        row = {**base, "code": chk["code"], "reason": chk["reason"], "submitted": False, "source": "demo"}
        log_rejection(row)
        return {"submitted": False, **chk, "agent": agent}
    src = server.load_account(agent)
    tx = (TransactionBuilder(src, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=1000)
          .append_invoke_contract_function_op(CONTRACT, "pay", [
              scval.to_address(agent), scval.to_address(merchant), scval.to_int128(amount_stroops)])
          .set_timeout(60).build())
    tx = server.prepare_transaction(tx)
    tx.sign(kp)
    resp = server.send_transaction(tx)
    h = resp.hash
    for _ in range(30):
        time.sleep(2)
        g = server.get_transaction(h)
        st = str(g.status)
        if "SUCCESS" in st:
            with _lock:
                _cache["t"] = 0
            return {"submitted": True, "ok": True, "tx": h, "agent": agent, "reason": "Payment succeeded"}
        if "FAILED" in st:
            row = {**base, "code": -1, "reason": "Transaction failed on-chain", "submitted": True, "tx": h, "source": "demo"}
            log_rejection(row)
            return {"submitted": True, "ok": False, "tx": h, "reason": "Transaction failed on-chain"}
    return {"submitted": True, "ok": None, "tx": h, "reason": "Waiting for confirmation"}


class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # gọn log
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _file(self, path: Path, ctype: str):
        if not path.exists():
            self.send_error(404)
            return
        b = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            return self._file(WEB / "index.html", "text/html; charset=utf-8")
        if u.path == "/api/snapshot":
            return self._json(snapshot())
        if u.path == "/api/health":
            return self._json({"ok": True, "time_ict": now_ict(), "contract_id": CONTRACT})
        if u.path == "/api/check":
            q = parse_qs(u.query)
            try:
                agent = q.get("agent", [DEPLOY["accounts"]["agent"]["public"]])[0]
                merchant = q["merchant"][0].strip()
                amount = int(round(float(q["amount"][0]) * STROOP))
                res = precheck(agent, merchant, amount)
                if not res["ok"] and q.get("log", ["0"])[0] == "1":
                    log_rejection({"time_ict": now_ict(), "agent": agent, "merchant": merchant,
                                   "amount": amount, "code": res["code"], "reason": res["reason"],
                                   "submitted": False, "source": "precheck"})
                return self._json(res)
            except Exception as e:
                return self._json({"error": str(e)[:300]}, 400)
        self.send_error(404)

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/api/demo/pay":
            if not DEMO_ENABLED:
                return self._json({"error": "demo disabled"}, 403)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(n) or b"{}")
                merchant = body["merchant"].strip()
                Address(merchant)  # kiểm tra định dạng
                amount = int(round(float(body["amount"]) * STROOP))
                return self._json(demo_pay(merchant, amount))
            except Exception as e:
                return self._json({"error": str(e)[:300]}, 400)
        if u.path == "/api/demo/x402":
            if not DEMO_ENABLED:
                return self._json({"error": "demo disabled"}, 403)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(n) or b"{}")
                return self._json(run_x402_scenario(body.get("scenario", "all")))
            except Exception as e:
                return self._json({"error": str(e)[:400]}, 400)
        self.send_error(404)


if __name__ == "__main__":
    print(f"[{now_ict()}] Agent Guardrail dashboard: http://127.0.0.1:{PORT}  contract={CONTRACT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
