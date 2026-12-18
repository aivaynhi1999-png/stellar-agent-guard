"""Tiện ích đọc chuỗi Stellar Testnet dùng chung (chỉ đọc, không giữ khóa)."""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timedelta, timezone

from stellar_sdk import Address, Network, StrKey, SorobanServer, TransactionBuilder, TransactionEnvelope, scval, xdr

RPC_URL = "https://soroban-testnet.stellar.org"
HORIZON_URL = "https://horizon-testnet.stellar.org"
ICT = timezone(timedelta(hours=7))
STROOP = 10_000_000

ERRORS = {
    0: "Hợp lệ",
    1: "Đã khởi tạo rồi",
    2: "Chưa khởi tạo",
    3: "Ví đang tạm dừng khẩn cấp",
    4: "Số tiền không hợp lệ",
    5: "Tác nhân không được đăng ký",
    6: "Tác nhân đang bị tắt",
    7: "Người nhận không nằm trong danh sách duyệt",
    8: "Vượt hạn mức mỗi giao dịch",
    9: "Vượt hạn mức ngày của tác nhân",
    10: "Vượt hạn mức ngày của cả ví",
    11: "Chi quá dày (giới hạn số lần trong cửa sổ thời gian)",
    12: "Số dư trong ví không đủ",
    13: "Cấu hình không hợp lệ",
    14: "Không được tự trả cho chính hợp đồng",
}
ERRORS_EN = {
    0: "ok", 1: "already initialized", 2: "not initialized", 3: "paused", 4: "invalid amount",
    5: "unknown agent", 6: "agent disabled", 7: "recipient not allowlisted", 8: "over per-transaction limit",
    9: "over agent daily limit", 10: "over wallet daily limit", 11: "rate limited", 12: "insufficient balance",
    13: "invalid config", 14: "self payment",
}


def now_ict() -> str:
    return datetime.now(ICT).strftime("%Y-%m-%d %H:%M:%S ICT")


def http_json(url: str, payload: dict | None = None, timeout: int = 20):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={
        "Content-Type": "application/json", "User-Agent": "agent-guardrail/0.2"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def rpc(method: str, params: dict | None = None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    res = http_json(RPC_URL, body)
    if "error" in res:
        raise RuntimeError(res["error"])
    return res["result"]


def addr_str(v) -> str:
    return v.address if isinstance(v, Address) else str(v)


def simulate_call(contract: str, fn: str, args=None, source: str | None = None):
    srv = SorobanServer(RPC_URL)
    src = srv.load_account(source)
    tx = (TransactionBuilder(src, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=100)
          .append_invoke_contract_function_op(contract, fn, args or []).set_timeout(30).build())
    sim = srv.simulate_transaction(tx)
    if sim.error:
        raise RuntimeError(sim.error)
    return scval.to_native(sim.results[0].xdr)


def check_payment(contract: str, source: str, agent: str, merchant: str, amount: int) -> int:
    return int(simulate_call(contract, "check", [
        scval.to_address(agent), scval.to_address(merchant), scval.to_int128(amount)], source))


def decode_invocation(envelope_xdr: str) -> dict | None:
    """Lấy hợp đồng, tên hàm và tham số của lời gọi hợp đồng trong một giao dịch."""
    env = TransactionEnvelope.from_xdr(envelope_xdr, Network.TESTNET_NETWORK_PASSPHRASE)
    tx = env.transaction
    inner = getattr(tx, "inner_transaction", None) or tx
    ops = inner.operations
    if len(ops) != 1:
        return None
    op = ops[0]
    ihf = getattr(op, "host_function", None)
    if ihf is None:
        return None
    ic = ihf.invoke_contract
    if ic is None:
        return None
    return {
        "contract": Address.from_xdr_sc_address(ic.contract_address).address,
        "function": ic.function_name.sc_symbol.decode(),
        "args": [scval.to_native(a) for a in ic.args],
        "source": inner.source.account_id,
    }


def decode_paid_events(contract_events_xdr: list) -> list[dict]:
    out = []
    for group in contract_events_xdr or []:
        for e_xdr in group:
            ev = xdr.ContractEvent.from_xdr(e_xdr)
            if ev.contract_id is None:
                continue
            cid = StrKey.encode_contract(ev.contract_id.contract_id.hash)
            body = ev.body.v0
            topics = [scval.to_native(t) for t in body.topics]
            if not topics or str(topics[0]) != "paid":
                continue
            val = scval.to_native(body.data)
            out.append({
                "contract": cid,
                "agent": addr_str(topics[1]) if len(topics) > 1 else None,
                "merchant": addr_str(topics[2]) if len(topics) > 2 else None,
                "amount": int(val.get("amount")) if isinstance(val, dict) else int(val),
            })
    return out


def fetch_transaction(tx_hash: str) -> dict:
    """Đọc giao dịch từ Soroban RPC (trạng thái + sự kiện) và giải mã lời gọi."""
    res = rpc("getTransaction", {"hash": tx_hash})
    info = {"status": res.get("status"), "ledger": res.get("ledger"), "created_at": res.get("createdAt")}
    if res.get("envelopeXdr"):
        info["invocation"] = decode_invocation(res["envelopeXdr"])
    ev = res.get("events") or {}
    info["paid_events"] = decode_paid_events(ev.get("contractEventsXdr"))
    return info


def horizon_transaction(tx_hash: str) -> dict:
    return http_json(f"{HORIZON_URL}/transactions/{tx_hash}")
