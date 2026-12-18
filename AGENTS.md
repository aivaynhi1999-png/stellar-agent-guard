# AGENTS.md — run instructions for judges

One command (starts the HTTP 402 service and the dashboard, then runs the sample agent):

```bash
python3 -m venv .venv && .venv/bin/pip install "stellar-sdk==17.0.2" requests
./scripts/run_demo.sh
```

- Dashboard: http://127.0.0.1:8787
- HTTP 402 service: http://127.0.0.1:8788 (GET /v1/market-brief returns 402)
- Contract on Testnet: CDT34EHSWLKQHKRD7ONCILOITYEUUHYL734RVBYQ7RNNPWIAZRDAKEZD

Tests:

```bash
(cd contracts && cargo test)
.venv/bin/python -m unittest discover -s tests -v
```

The paying scenarios need a Testnet agent key registered in the contract. Keys are not stored in this repository; see "How to run" in README.md.
No environment variable contains a secret.
