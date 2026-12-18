use super::*;
use soroban_sdk::{
    testutils::{Address as _, Events as _, Ledger as _},
    token::{StellarAssetClient, TokenClient},
    Env,
};

const DAY_S: u64 = 86_400;
const U: i128 = 10_000_000; // 1 token (7 chữ số thập phân)

struct Ctx {
    env: Env,
    id: Address,
    token: Address,
    owner: Address,
    agent: Address,
    m1: Address,
    m2: Address,
}

fn setup(daily: i128, per_tx: i128, max_win: u32, win: u64) -> Ctx {
    let env = Env::default();
    env.mock_all_auths();
    env.ledger().set_timestamp(1_766_000_000);
    let owner = Address::generate(&env);
    let agent = Address::generate(&env);
    let m1 = Address::generate(&env);
    let m2 = Address::generate(&env);
    let issuer = Address::generate(&env);
    let sac = env.register_stellar_asset_contract_v2(issuer);
    let token = sac.address();
    let id = env.register(
        AgentGuardrail,
        (
            owner.clone(),
            token.clone(),
            daily,
            per_tx,
            max_win,
            win,
        ),
    );
    let c = AgentGuardrailClient::new(&env, &id);
    c.set_agent(&agent, &true, &0, &Symbol::new(&env, "bot1"));
    c.allow_merchant(&m1);
    StellarAssetClient::new(&env, &token).mint(&owner, &(1_000 * U));
    c.deposit(&owner, &(500 * U));
    Ctx { env, id, token, owner, agent, m1, m2 }
}

fn client<'a>(c: &'a Ctx) -> AgentGuardrailClient<'a> {
    AgentGuardrailClient::new(&c.env, &c.id)
}

fn bal(c: &Ctx, a: &Address) -> i128 {
    TokenClient::new(&c.env, &c.token).balance(a)
}

#[test]
fn init_and_status() {
    let c = setup(100 * U, 40 * U, 0, 0);
    let s = client(&c).status();
    assert_eq!(s.daily_limit, 100 * U);
    assert_eq!(s.remaining_today, 100 * U);
    assert_eq!(s.balance, 500 * U);
    assert!(!s.paused);
    assert_eq!(bal(&c, &c.owner), 500 * U);
}

#[test]
fn pay_ok_updates_balances_and_limits() {
    let c = setup(100 * U, 40 * U, 0, 0);
    let rem = client(&c).pay(&c.agent, &c.m1, &(25 * U));
    assert_eq!(rem, 75 * U);
    assert_eq!(bal(&c, &c.m1), 25 * U);
    let s = client(&c).status();
    assert_eq!(s.spent_today, 25 * U);
    assert_eq!(s.total_paid, 25 * U);
    assert_eq!(s.payments_ok, 1);
}

#[test]
fn rejects_merchant_not_in_allowlist() {
    let c = setup(100 * U, 40 * U, 0, 0);
    let r = client(&c).try_pay(&c.agent, &c.m2, &(5 * U));
    assert_eq!(r, Err(Ok(Error::MerchantNotAllowed)));
    assert_eq!(client(&c).check(&c.agent, &c.m2, &(5 * U)), 7);
    assert_eq!(bal(&c, &c.m2), 0);
}

#[test]
fn blocked_merchant_cannot_be_paid() {
    let c = setup(100 * U, 40 * U, 0, 0);
    client(&c).block_merchant(&c.m1);
    assert!(!client(&c).is_merchant_allowed(&c.m1));
    let r = client(&c).try_pay(&c.agent, &c.m1, &(5 * U));
    assert_eq!(r, Err(Ok(Error::MerchantNotAllowed)));
}

#[test]
fn per_tx_limit_enforced() {
    let c = setup(100 * U, 40 * U, 0, 0);
    let r = client(&c).try_pay(&c.agent, &c.m1, &(40 * U + 1));
    assert_eq!(r, Err(Ok(Error::OverPerTxLimit)));
    client(&c).pay(&c.agent, &c.m1, &(40 * U));
}

#[test]
fn global_daily_limit_enforced_and_resets_next_day() {
    let c = setup(100 * U, 0, 0, 0);
    client(&c).pay(&c.agent, &c.m1, &(60 * U));
    client(&c).pay(&c.agent, &c.m1, &(40 * U));
    let r = client(&c).try_pay(&c.agent, &c.m1, &1);
    assert_eq!(r, Err(Ok(Error::OverGlobalDailyLimit)));
    // sang ngày mới (UTC) hạn mức đặt lại
    let t = c.env.ledger().timestamp();
    c.env.ledger().set_timestamp(t + DAY_S);
    assert_eq!(client(&c).status().spent_today, 0);
    client(&c).pay(&c.agent, &c.m1, &(100 * U));
    assert_eq!(bal(&c, &c.m1), 200 * U);
}

#[test]
fn agent_daily_limit_enforced() {
    let c = setup(100 * U, 0, 0, 0);
    let a2 = Address::generate(&c.env);
    client(&c).set_agent(&a2, &true, &(10 * U), &Symbol::new(&c.env, "bot2"));
    client(&c).pay(&a2, &c.m1, &(10 * U));
    let r = client(&c).try_pay(&a2, &c.m1, &1);
    assert_eq!(r, Err(Ok(Error::OverAgentDailyLimit)));
    let st = client(&c).agent_status(&a2);
    assert_eq!(st.remaining_today, 0);
    // tác nhân khác vẫn chi được trong hạn mức chung
    client(&c).pay(&c.agent, &c.m1, &(50 * U));
}

#[test]
fn unknown_or_disabled_agent_rejected() {
    let c = setup(100 * U, 0, 0, 0);
    let stranger = Address::generate(&c.env);
    assert_eq!(
        client(&c).try_pay(&stranger, &c.m1, &U),
        Err(Ok(Error::UnknownAgent))
    );
    client(&c).set_agent(&c.agent, &false, &0, &Symbol::new(&c.env, "bot1"));
    assert_eq!(
        client(&c).try_pay(&c.agent, &c.m1, &U),
        Err(Ok(Error::AgentDisabled))
    );
    client(&c).remove_agent(&c.agent);
    assert_eq!(
        client(&c).try_pay(&c.agent, &c.m1, &U),
        Err(Ok(Error::UnknownAgent))
    );
}

#[test]
fn paused_blocks_payments_until_unpaused() {
    let c = setup(100 * U, 0, 0, 0);
    client(&c).set_paused(&true);
    assert_eq!(
        client(&c).try_pay(&c.agent, &c.m1, &U),
        Err(Ok(Error::Paused))
    );
    client(&c).set_paused(&false);
    client(&c).pay(&c.agent, &c.m1, &U);
}

#[test]
fn zero_or_negative_amount_rejected() {
    let c = setup(100 * U, 0, 0, 0);
    assert_eq!(
        client(&c).try_pay(&c.agent, &c.m1, &0),
        Err(Ok(Error::InvalidAmount))
    );
    assert_eq!(
        client(&c).try_pay(&c.agent, &c.m1, &-5),
        Err(Ok(Error::InvalidAmount))
    );
}

#[test]
fn rate_limit_window() {
    let c = setup(1_000 * U, 0, 3, 600);
    for _ in 0..3 {
        client(&c).pay(&c.agent, &c.m1, &U);
    }
    assert_eq!(
        client(&c).try_pay(&c.agent, &c.m1, &U),
        Err(Ok(Error::RateLimited))
    );
    let t = c.env.ledger().timestamp();
    c.env.ledger().set_timestamp(t + 601);
    client(&c).pay(&c.agent, &c.m1, &U);
}

#[test]
fn insufficient_balance() {
    let c = setup(10_000 * U, 0, 0, 0);
    client(&c).withdraw(&c.owner, &(499 * U));
    assert_eq!(
        client(&c).try_pay(&c.agent, &c.m1, &(2 * U)),
        Err(Ok(Error::InsufficientBalance))
    );
}

#[test]
fn self_payment_rejected() {
    let c = setup(100 * U, 0, 0, 0);
    client(&c).allow_merchant(&c.id);
    assert_eq!(
        client(&c).try_pay(&c.agent, &c.id, &U),
        Err(Ok(Error::SelfPayment))
    );
}

#[test]
fn owner_can_change_limits() {
    let c = setup(100 * U, 40 * U, 0, 0);
    client(&c).set_limits(&(10 * U), &(5 * U), &0, &0);
    let s = client(&c).status();
    assert_eq!(s.daily_limit, 10 * U);
    assert_eq!(
        client(&c).try_pay(&c.agent, &c.m1, &(6 * U)),
        Err(Ok(Error::OverPerTxLimit))
    );
    assert_eq!(
        client(&c).try_set_limits(&0, &0, &0, &0),
        Err(Ok(Error::InvalidConfig))
    );
}

#[test]
fn admin_functions_require_owner_auth() {
    let c = setup(100 * U, 40 * U, 0, 0);
    client(&c).set_paused(&true);
    let auths = c.env.auths();
    assert_eq!(auths[0].0, c.owner);
}

#[test]
fn pay_requires_agent_auth() {
    let c = setup(100 * U, 40 * U, 0, 0);
    client(&c).pay(&c.agent, &c.m1, &U);
    let auths = c.env.auths();
    assert_eq!(auths[0].0, c.agent);
}

#[test]
fn lists_agents_and_merchants() {
    let c = setup(100 * U, 40 * U, 0, 0);
    assert_eq!(client(&c).list_agents().len(), 1);
    assert_eq!(client(&c).list_merchants().len(), 1);
    client(&c).allow_merchant(&c.m1); // không trùng lặp
    assert_eq!(client(&c).list_merchants().len(), 1);
}

#[test]
fn withdraw_returns_funds_to_owner() {
    let c = setup(100 * U, 40 * U, 0, 0);
    client(&c).withdraw(&c.owner, &(100 * U));
    assert_eq!(bal(&c, &c.owner), 600 * U);
    assert_eq!(client(&c).status().balance, 400 * U);
}

#[test]
fn paid_event_emitted() {
    let c = setup(100 * U, 40 * U, 0, 0);
    client(&c).pay(&c.agent, &c.m1, &U);
    let evs = c.env.events().all();
    assert!(!evs.events().is_empty());
}

#[test]
fn cannot_pay_without_auth_when_enforced() {
    let c = setup(100 * U, 40 * U, 0, 0);
    c.env.set_auths(&[]);
    let r = client(&c).try_pay(&c.agent, &c.m1, &U);
    assert!(r.is_err());
}
