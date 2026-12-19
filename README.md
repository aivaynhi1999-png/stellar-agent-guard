# Agent Guardrail — spending limits for AI agents that pay HTTP 402 services on Stellar

![Agent Guardrail dashboard on Stellar Testnet](docs/dashboard-testnet-x402.png)

**Demo video (English, narrated):** [Agent Guardrail for Stellar Soroban — Stellar Hacks: Full Orbit Demo](https://youtu.be/110j8DubXd4)

Agent Guardrail is a Soroban smart contract that holds a budget for AI agents and enforces the owner's spending policy on-chain, plus a small HTTP 402 ("Payment Required") service and a live dashboard that show the policy working on Stellar **Testnet**.

Built for **Stellar Hacks: Full Orbit** (DoraHacks). Everything below runs on Testnet with free test XLM from Friendbot. No real funds are involved.

## The problem

AI agents are starting to pay for APIs and data per request (x402, MPP). Giving an agent a normal wallet key means one bad prompt, a malicious "paid" endpoint, or a retry loop can drain the wallet. The owner needs limits that the agent cannot talk its way around.

## What it does

- **On-chain policy (the contract).** The owner deposits a SEP-41 token (XLM here) into the contract and sets:
  - a daily limit for the whole wallet and a per-transaction limit;
  - one or more registered agents, each with its own optional daily limit, which can be disabled;
  - an allowlist of recipients;
  - a burst limit (at most N payments per time window per agent);
  - an emergency pause.
  An agent can only call `pay`. The contract checks every rule before moving funds, emits a `paid` event, and resets daily counters at 00:00 UTC.
- **Pre-check.** `check(agent, merchant, amount)` returns 0 or the error code without a signature, so an agent can refuse a bad payment request before signing anything.
- **HTTP 402 service.** A demo API that answers `402 Payment Required` with a payment requirement (price in test XLM, recipient, invoice). After the agent pays through the guardrail, it retries with the transaction hash. The service verifies the payment itself on-chain (Soroban RPC and Horizon) before returning `200 OK` and the data.
- **Sample agent.** Calls the API, handles the 402, pre-checks the policy, pays through the contract only if allowed, and retries with the proof.
- **Dashboard.** Shows balances, limits, remaining daily budget, agents, allowlist, contract events, token flows, verified 402 payments, blocked attempts, and refused proofs. It has buttons to run each scenario.

## Architecture

```
 AI agent (scripts/run_x402_agent_demo.py)
    | 1. GET /v1/market-brief
    v
 HTTP 402 service (server/x402_service.py) -- 402 + PAYMENT-REQUIRED (price, payTo, invoice)
    ^
    | 2. simulate check(agent, payTo, amount)  --> blocked? log warning, do NOT sign
    | 3. pay(agent, payTo, amount)  ----------> Agent Guardrail contract (policy enforced on-chain)
    | 4. GET again + X-PAYMENT-TX + X-INVOICE-ID
    v
 HTTP 402 service verifies on-chain (RPC status, invoked contract + function, recipient,
 amount, "paid" event, tx after invoice, hash not reused; cross-checked with Horizon) --> 200 + data

 Dashboard (server/dashboard_server.py + web/index.html) reads contract state, events (RPC), Horizon
```

| Path | Purpose |
| --- | --- |
| `contracts/agent_guardrail/src/lib.rs` | Soroban contract (Rust, soroban-sdk 30.1.0) |
| `contracts/agent_guardrail/src/test.rs` | 20 unit tests |
| `server/chain.py` | Read-only Testnet helpers (simulation, tx decoding) |
| `server/x402_service.py` | HTTP 402 paid API with on-chain verification |
| `server/dashboard_server.py` | Dashboard API (read-only, plus demo buttons) |
| `web/index.html` | Dashboard UI |
| `docs/dashboard-testnet-x402.png` | Dashboard screenshot (Testnet, HTTP 402 flow) |
| `scripts/run_x402_agent_demo.py` | Sample agent, three scenarios |
| `scripts/run_demo.sh` | One-command demo |
| `tests/test_x402_e2e.py` | 15 end-to-end tests against Testnet |
| `deployments/testnet.json` | Contract ID, accounts, transaction hashes |

## Testnet deployment

- Network: Stellar Testnet
- **Agent Guardrail contract:** [`CDT34EHSWLKQHKRD7ONCILOITYEUUHYL734RVBYQ7RNNPWIAZRDAKEZD`](https://stellar.expert/explorer/testnet/contract/CDT34EHSWLKQHKRD7ONCILOITYEUUHYL734RVBYQ7RNNPWIAZRDAKEZD)
- Token: test XLM (native SAC) `CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC`
- Policy: wallet daily limit 100 XLM, per-transaction limit 30 XLM, burst limit 30 payments per hour per agent (initially 5; raised so repeated demo runs are not blocked).
- Agents: `bot_research` (60 XLM/day), `x402_agent` (20 XLM/day).

### Verified HTTP 402 payments (agent paid through the guardrail, service verified, returned 200)

| Time (ICT, UTC+7) | Resource | Amount | Transaction |
| --- | --- | --- | --- |
| 19/12 00:17:31 | /v1/market-brief | 0.1 XLM | [`5edf0024…e9631`](https://stellar.expert/explorer/testnet/tx/5edf002433aa8017f5895f7238ca8c84cf7a122b2f32f827bf08c1e7fcce9631) |
| 19/12 00:17:41 | /v1/xlm-price | 0.05 XLM | [`59a97dc3…4bc3`](https://stellar.expert/explorer/testnet/tx/59a97dc33ddf743ff6badf7214be35edda2d954f33d5f175384b780718c14bc3) |
| 19/12 00:18:31 | /v1/market-brief | 0.1 XLM | [`ad8022b1…1feb`](https://stellar.expert/explorer/testnet/tx/ad8022b17a11fdd62d38ed47a58d58c958875e2c92e0be213e649e6ec08c1feb) |
| 19/12 00:18:51 | /v1/market-brief | 0.1 XLM | [`c57f5234…0f0d`](https://stellar.expert/explorer/testnet/tx/c57f5234d85238deaf34e84aa815d7b6dbbb55830e77825326d0dd3afc810f0d) |
| 19/12 00:19:30 | /v1/market-brief | 0.1 XLM | [`5f7d9e21…c267`](https://stellar.expert/explorer/testnet/tx/5f7d9e21a714486b3e94478931698b9107b57f5d3991ddc7bf1b3ff6c079c267) |
| 19/12 00:21:17 | /v1/market-brief | 0.1 XLM | [`127cb107…a6a2`](https://stellar.expert/explorer/testnet/tx/127cb107e3543b5ce609c940cd6a7d1ccd8af9a49f9c6fcd1515d725350ea6a2) |

### Setup and direct contract payments

| Step | Transaction |
| --- | --- |
| Upload contract wasm | [`fcff7404…bf65`](https://stellar.expert/explorer/testnet/tx/fcff740493fafe46805c0bffd55275794ffbf9b59c5a9ac58cb51a002749bf65) |
| Deploy contract | [`00b36357…f70f`](https://stellar.expert/explorer/testnet/tx/00b363577559953ec9a11d65edc89b6be5a9fa05090f3fe6f321554a0558f70f) |
| Register agent bot_research (60 XLM/day) | [`23b969f3…ef86`](https://stellar.expert/explorer/testnet/tx/23b969f365eb8f624bd137db409c3199a52f7573d57e806fc70494de5dadef86) |
| Allowlist merchant | [`956bc785…b4e`](https://stellar.expert/explorer/testnet/tx/956bc78572c9fa7a8f7b92c840fda370ff7d0b6182be8d66b4d5cc95792bdb4e) |
| Owner deposits 200 test XLM | [`37101a43…dc39`](https://stellar.expert/explorer/testnet/tx/37101a436a2612aef267577d98af004ca26829f69173afd7b1143c884df4dc39) |
| Agent pays 25 XLM | [`749955a7…442c`](https://stellar.expert/explorer/testnet/tx/749955a7606ec787d457f16c5b77d4fb2e862d61b93e5e937f0c3b0de49a442c) |
| Agent pays 30 XLM | [`651f5686…a95c`](https://stellar.expert/explorer/testnet/tx/651f56868a6c9243e28be2af34e95bb803bff32261410b0374c9795b55e4a95c) |
| Agent pays 4 XLM (dashboard demo) | [`96039281…86e1`](https://stellar.expert/explorer/testnet/tx/960392813f5e83f29bf9b0a7c106af7b7cdd185b6815720f6cc4ef295e2286e1) |
| Register agent x402_agent (20 XLM/day) | [`f35204d2…384a`](https://stellar.expert/explorer/testnet/tx/f35204d25b06610b924082632dfd841cb162de75f3a6c60a454d02c988c7384a) |

Blocked attempts have **no transaction hash**: the agent simulates `check` first and never signs, and a `pay` that breaks the policy fails simulation and is not submitted. They are recorded in `data/rejections.jsonl` and shown on the dashboard. Examples: service asking 35 XLM (error #8, over per-transaction limit); unknown service asking payment to a non-allowlisted address (error #7).

## How to run

Requirements: Python 3.10+ and network access to Stellar Testnet. Rust + Stellar CLI are only needed to rebuild or redeploy the contract.

```bash
python3 -m venv .venv && .venv/bin/pip install "stellar-sdk==17.0.2" requests
./scripts/run_demo.sh
```

This starts the 402 service (port 8788) and the dashboard (http://127.0.0.1:8787), then runs the sample agent through all scenarios.

The sample agent signs with the Testnet key of `x402_agent`. The key shipped with this demo is **not** in the repository. To run the paying scenarios yourself, create your own Testnet agent:

```bash
stellar keys generate my_agent --network testnet --fund
# the contract owner must register it: set_agent(my_agent, true, daily_limit, label)
AGENT_KEY_FILE=~/.config/stellar/identity/my_agent.toml .venv/bin/python scripts/run_x402_agent_demo.py
```

Without a registered agent key you can still open the dashboard, call the 402 endpoints (they answer 402), and run the read-only checks.

Environment variables (no secrets): `PORT` (dashboard, default 8787), `X402_PORT` (default 8788), `X402_URL`, `AGENT_KEY_FILE`, `DEMO_ENABLED` (set 0 to hide demo buttons).

### Tests

```bash
cd contracts && cargo test            # 20 unit tests
cd .. && .venv/bin/python -m unittest discover -s tests -v   # 15 end-to-end tests on Testnet
```

Rebuild the contract: `cd contracts && stellar contract build` (Stellar CLI 30+, Rust 1.92; Rust 1.91 is rejected by the CLI).

## Scope and limitations (please read)

- **Testnet only.** Not audited. Not for real funds.
- **Not full standard x402.** The standard x402 "exact" scheme on Stellar uses signed Soroban authorization entries and a facilitator that submits the transaction. This project implements the HTTP 402 request/response pattern with a **transaction-hash proof**: the agent submits the guardrail `pay` itself and the service verifies that transaction. It is not wire-compatible with standard x402 clients or facilitators. MPP channels are not implemented.
- **Blocked attempts are not stored on-chain.** A rejected `pay` reverts, so rejections are logged locally by the agent/dashboard.
- **Invoices live in memory** in the 402 service; restarting it invalidates open invoices. Used transaction hashes are persisted to prevent replay.
- **Demo data.** The unlocked "market brief" is sample text; `/v1/xlm-price` returns a public OKX ticker value.
- **Daily limits reset at 00:00 UTC** (07:00 ICT).
- All code in this repository was written during the hackathon submission period.

## License

MIT
