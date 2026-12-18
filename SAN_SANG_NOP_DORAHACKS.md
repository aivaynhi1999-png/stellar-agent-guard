# Bản nháp nội dung nộp bài DoraHacks — Stellar Hacks: Full Orbit

Trạng thái: Li đã duyệt bước cuối lúc 00:25 ICT 19/12/2026. Kho GitHub công khai đã tạo. **CHƯA nộp lên DoraHacks.**
Hạn nộp: 03:00 ICT ngày 30/12/2026.

## Các ô cần điền trên DoraHacks

**Project name**
Agent Guardrail

**Tagline / short description**
On-chain spending limits for AI agents that pay HTTP 402 APIs on Stellar, with a live monitor of verified and blocked payments.

**Category / tracks**
Agent payments (không có chủ đề bắt buộc). Liên quan hai ý tưởng mức Medium của ban tổ chức: "Agent wallet with real limits" và "Agent payments dashboard".

**Description (English)**

AI agents are beginning to pay for APIs per request. If an agent holds an ordinary wallet key, a malicious paid endpoint, a prompt injection, or a retry loop can drain it.

Agent Guardrail puts the budget inside a Soroban contract and lets the owner set the rules the agent cannot bypass: a daily limit for the wallet, a per-transaction limit, per-agent daily limits, an allowlist of recipients, a burst limit, and an emergency pause. Agents can only call `pay`, and a free `check` lets them refuse a suspicious payment request before signing.

On top of the contract we built an HTTP 402 paid API and a sample AI agent:
1. The agent calls the API and receives `402 Payment Required` with the price, recipient and invoice.
2. The agent pre-checks the policy by simulation. If the request breaks a rule (price above the per-transaction limit, or payment to an address outside the allowlist), it stops before signing and writes a warning.
3. Otherwise it pays through the guardrail contract on Testnet.
4. It retries with the transaction hash. The service verifies the transaction itself through Soroban RPC and Horizon (success, correct contract and function, recipient, amount, `paid` event, created after the invoice, hash not reused) and only then returns `200 OK` with the data.

A dashboard shows the remaining budget, contract events, verified 402 payments, blocked attempts and refused proofs, and can run each scenario live.

All of this runs on Stellar Testnet. Contract: CDT34EHSWLKQHKRD7ONCILOITYEUUHYL734RVBYQ7RNNPWIAZRDAKEZD. Six HTTP 402 purchases were verified on-chain (hashes in the README). Tests: 20/20 contract unit tests and 15/15 end-to-end tests pass.

Honest scope: the 402 flow uses a transaction-hash proof. It follows the HTTP 402 pattern but is not wire-compatible with the standard x402 exact scheme (signed authorization entries plus facilitator). MPP channels are not implemented. Blocked attempts are logged off-chain because a rejected call reverts.

**What makes it different**
- Limits are enforced by the contract, not by the agent's own code.
- Pre-check before signing, so a malicious 402 request costs nothing.
- The paid service verifies guardrail payments on-chain and rejects replayed or mismatched proofs.

**Tech stack**
Rust, soroban-sdk 30.1.0, Stellar CLI 30.1.0, Python 3 (stellar-sdk 17), HTML/JS dashboard, Stellar Testnet.

**Links**
- GitHub repository: https://github.com/aivaynhi1999-png/stellar-agent-guard
- Live demo link: [CHƯA CÓ — bản demo hiện chỉ chạy trên máy chủ nội bộ]
- Demo video: không bắt buộc; [chưa quay]
- Contract: https://stellar.expert/explorer/testnet/contract/CDT34EHSWLKQHKRD7ONCILOITYEUUHYL734RVBYQ7RNNPWIAZRDAKEZD

**Transaction hashes to list (Testnet)**
- Deploy: 00b363577559953ec9a11d65edc89b6be5a9fa05090f3fe6f321554a0558f70f
- 402 purchase 1: 5edf002433aa8017f5895f7238ca8c84cf7a122b2f32f827bf08c1e7fcce9631
- 402 purchase 2: 59a97dc33ddf743ff6badf7214be35edda2d954f33d5f175384b780718c14bc3
- 402 purchase 3: ad8022b17a11fdd62d38ed47a58d58c958875e2c92e0be213e649e6ec08c1feb
- 402 purchase 4: c57f5234d85238deaf34e84aa815d7b6dbbb55830e77825326d0dd3afc810f0d
- 402 purchase 5: 5f7d9e21a714486b3e94478931698b9107b57f5d3991ddc7bf1b3ff6c079c267
- 402 purchase 6: 127cb107e3543b5ce609c940cd6a7d1ccd8af9a49f9c6fcd1515d725350ea6a2

## Việc cần Li duyệt / làm ở bước cuối
1. (Xong) Kho GitHub công khai đã tạo và đẩy mã: https://github.com/aivaynhi1999-png/stellar-agent-guard
2. Đăng nhập DoraHacks bằng tài khoản của Li, đăng ký hackathon nếu chưa, dán nội dung trên và liên kết kho mã.
3. Nếu thắng: xác minh danh tính Didit (giấy tờ + selfie trực tiếp) trong 14 ngày; nếu nhận XLM về OKX thì điền đúng memo.

## Kiểm tra trước khi nộp
- [ ] Kho mã công khai, có README và AGENTS.md
- [ ] Không có khóa bí mật trong kho (git status + quét mẫu khóa)
- [ ] Liên kết hợp đồng và mã giao dịch mở được trên Stellar Expert Testnet
- [ ] Nộp trước 03:00 ICT 30/12/2026
