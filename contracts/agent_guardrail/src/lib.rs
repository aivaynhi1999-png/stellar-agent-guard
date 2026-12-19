#![no_std]
//! Agent Guardrail — a Soroban contract wallet that enforces spending limits for AI agents on Stellar.
//!
//! The owner deposits tokens into the contract and sets the policy:
//!   * a daily limit and a per-transaction limit;
//!   * an allowlist of recipients;
//!   * one or more agent keys allowed to spend, each with its own optional daily limit;
//!   * a burst window: at most N payments per M seconds per agent.
//! Agents can only call `pay`. A `pay` that breaks the policy returns an error and reverts, so no
//! on-chain `rejected` event is recorded; clients pre-check with `check` (simulation) and log blocks locally.

use soroban_sdk::{
    contract, contracterror, contractevent, contractimpl, contracttype, token, Address, Env, Symbol,
    Vec,
};

const DAY: u64 = 86_400;
const TTL_THRESHOLD: u32 = 17_280 * 7;
const TTL_EXTEND: u32 = 17_280 * 30;
const MAX_WINDOW_LOG: u32 = 200;

#[contracterror]
#[derive(Copy, Clone, Debug, Eq, PartialEq, PartialOrd, Ord)]
#[repr(u32)]
pub enum Error {
    AlreadyInitialized = 1,
    NotInitialized = 2,
    Paused = 3,
    InvalidAmount = 4,
    UnknownAgent = 5,
    AgentDisabled = 6,
    MerchantNotAllowed = 7,
    OverPerTxLimit = 8,
    OverAgentDailyLimit = 9,
    OverGlobalDailyLimit = 10,
    RateLimited = 11,
    InsufficientBalance = 12,
    InvalidConfig = 13,
    SelfPayment = 14,
}

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Config {
    pub owner: Address,
    pub token: Address,
    pub daily_limit: i128,
    pub per_tx_limit: i128,
    pub max_payments_per_window: u32,
    pub window_secs: u64,
    pub paused: bool,
}

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AgentInfo {
    pub enabled: bool,
    pub daily_limit: i128, // 0 = dùng hạn mức chung
    pub label: Symbol,
}

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct DaySpend {
    pub day: u64,
    pub spent: i128,
}

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AgentStatus {
    pub enabled: bool,
    pub daily_limit: i128,
    pub spent_today: i128,
    pub remaining_today: i128,
}

#[contracttype]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Status {
    pub day: u64,
    pub daily_limit: i128,
    pub per_tx_limit: i128,
    pub spent_today: i128,
    pub remaining_today: i128,
    pub balance: i128,
    pub paused: bool,
    pub total_paid: i128,
    pub payments_ok: u32,
    pub payments_rejected: u32,
}

#[contracttype]
#[derive(Clone)]
pub enum DataKey {
    Config,
    Agent(Address),
    Agents,
    Merchant(Address),
    Merchants,
    GlobalDay,
    AgentDay(Address),
    AgentWindow(Address),
    TotalPaid,
    OkCount,
    RejectCount,
}

// ---------- Events ----------
#[contractevent]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Paid {
    #[topic]
    pub agent: Address,
    #[topic]
    pub merchant: Address,
    pub amount: i128,
    pub spent_today: i128,
    pub remaining_today: i128,
}

#[contractevent]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Rejected {
    #[topic]
    pub agent: Address,
    #[topic]
    pub merchant: Address,
    pub amount: i128,
    pub code: u32,
}

#[contractevent]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PolicyChanged {
    #[topic]
    pub what: Symbol,
    pub a: i128,
    pub b: i128,
}

#[contractevent]
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Funded {
    #[topic]
    pub from: Address,
    pub amount: i128,
}

// ---------- helpers ----------
fn today(env: &Env) -> u64 {
    env.ledger().timestamp() / DAY
}

fn cfg(env: &Env) -> Result<Config, Error> {
    env.storage()
        .instance()
        .get(&DataKey::Config)
        .ok_or(Error::NotInitialized)
}

fn save_cfg(env: &Env, c: &Config) {
    env.storage().instance().set(&DataKey::Config, c);
    env.storage()
        .instance()
        .extend_ttl(TTL_THRESHOLD, TTL_EXTEND);
}

fn owner_auth(env: &Env) -> Result<Config, Error> {
    let c = cfg(env)?;
    c.owner.require_auth();
    Ok(c)
}

fn day_spent(env: &Env, key: &DataKey) -> i128 {
    let d: Option<DaySpend> = env.storage().persistent().get(key);
    match d {
        Some(s) if s.day == today(env) => s.spent,
        _ => 0,
    }
}

fn set_day_spent(env: &Env, key: &DataKey, spent: i128) {
    env.storage().persistent().set(
        key,
        &DaySpend {
            day: today(env),
            spent,
        },
    );
    env.storage()
        .persistent()
        .extend_ttl(key, TTL_THRESHOLD, TTL_EXTEND);
}

fn bump_counter(env: &Env, key: &DataKey) {
    let n: u32 = env.storage().instance().get(key).unwrap_or(0);
    env.storage().instance().set(key, &(n + 1));
}

fn list_push(env: &Env, key: &DataKey, a: &Address) {
    let mut v: Vec<Address> = env
        .storage()
        .persistent()
        .get(key)
        .unwrap_or(Vec::new(env));
    if !v.contains(a) {
        v.push_back(a.clone());
        env.storage().persistent().set(key, &v);
    }
}

fn list_remove(env: &Env, key: &DataKey, a: &Address) {
    let v: Vec<Address> = env
        .storage()
        .persistent()
        .get(key)
        .unwrap_or(Vec::new(env));
    let mut out = Vec::new(env);
    for x in v.iter() {
        if x != *a {
            out.push_back(x);
        }
    }
    env.storage().persistent().set(key, &out);
}

/// Kiểm tra toàn bộ chính sách. Trả về (spent_global_hôm_nay, spent_agent_hôm_nay).
fn check_policy(
    env: &Env,
    c: &Config,
    agent: &Address,
    merchant: &Address,
    amount: i128,
) -> Result<(i128, i128, AgentInfo), Error> {
    if c.paused {
        return Err(Error::Paused);
    }
    if amount <= 0 {
        return Err(Error::InvalidAmount);
    }
    if *merchant == env.current_contract_address() {
        return Err(Error::SelfPayment);
    }
    let info: AgentInfo = env
        .storage()
        .persistent()
        .get(&DataKey::Agent(agent.clone()))
        .ok_or(Error::UnknownAgent)?;
    if !info.enabled {
        return Err(Error::AgentDisabled);
    }
    let allowed: bool = env
        .storage()
        .persistent()
        .get(&DataKey::Merchant(merchant.clone()))
        .unwrap_or(false);
    if !allowed {
        return Err(Error::MerchantNotAllowed);
    }
    if c.per_tx_limit > 0 && amount > c.per_tx_limit {
        return Err(Error::OverPerTxLimit);
    }
    let g = day_spent(env, &DataKey::GlobalDay);
    let a = day_spent(env, &DataKey::AgentDay(agent.clone()));
    if info.daily_limit > 0 && a + amount > info.daily_limit {
        return Err(Error::OverAgentDailyLimit);
    }
    if g + amount > c.daily_limit {
        return Err(Error::OverGlobalDailyLimit);
    }
    // Cửa sổ chống vòng lặp
    if c.max_payments_per_window > 0 {
        let now = env.ledger().timestamp();
        let log: Vec<u64> = env
            .storage()
            .temporary()
            .get(&DataKey::AgentWindow(agent.clone()))
            .unwrap_or(Vec::new(env));
        let mut recent = 0u32;
        for t in log.iter() {
            if now.saturating_sub(t) < c.window_secs {
                recent += 1;
            }
        }
        if recent >= c.max_payments_per_window {
            return Err(Error::RateLimited);
        }
    }
    let bal = token::Client::new(env, &c.token).balance(&env.current_contract_address());
    if bal < amount {
        return Err(Error::InsufficientBalance);
    }
    Ok((g, a, info))
}

#[contract]
pub struct AgentGuardrail;

#[contractimpl]
impl AgentGuardrail {
    /// Khởi tạo một lần khi triển khai.
    pub fn __constructor(
        env: Env,
        owner: Address,
        token: Address,
        daily_limit: i128,
        per_tx_limit: i128,
        max_payments_per_window: u32,
        window_secs: u64,
    ) -> Result<(), Error> {
        if env.storage().instance().has(&DataKey::Config) {
            return Err(Error::AlreadyInitialized);
        }
        if daily_limit <= 0 || per_tx_limit < 0 || max_payments_per_window > MAX_WINDOW_LOG {
            return Err(Error::InvalidConfig);
        }
        if max_payments_per_window > 0 && window_secs == 0 {
            return Err(Error::InvalidConfig);
        }
        save_cfg(
            &env,
            &Config {
                owner,
                token,
                daily_limit,
                per_tx_limit,
                max_payments_per_window,
                window_secs,
                paused: false,
            },
        );
        Ok(())
    }

    // ---------- quản trị (chỉ owner) ----------
    pub fn set_limits(
        env: Env,
        daily_limit: i128,
        per_tx_limit: i128,
        max_payments_per_window: u32,
        window_secs: u64,
    ) -> Result<(), Error> {
        let mut c = owner_auth(&env)?;
        if daily_limit <= 0 || per_tx_limit < 0 || max_payments_per_window > MAX_WINDOW_LOG {
            return Err(Error::InvalidConfig);
        }
        if max_payments_per_window > 0 && window_secs == 0 {
            return Err(Error::InvalidConfig);
        }
        c.daily_limit = daily_limit;
        c.per_tx_limit = per_tx_limit;
        c.max_payments_per_window = max_payments_per_window;
        c.window_secs = window_secs;
        save_cfg(&env, &c);
        PolicyChanged {
            what: Symbol::new(&env, "limits"),
            a: daily_limit,
            b: per_tx_limit,
        }
        .publish(&env);
        Ok(())
    }

    pub fn set_paused(env: Env, paused: bool) -> Result<(), Error> {
        let mut c = owner_auth(&env)?;
        c.paused = paused;
        save_cfg(&env, &c);
        PolicyChanged {
            what: Symbol::new(&env, "paused"),
            a: if paused { 1 } else { 0 },
            b: 0,
        }
        .publish(&env);
        Ok(())
    }

    pub fn set_agent(
        env: Env,
        agent: Address,
        enabled: bool,
        daily_limit: i128,
        label: Symbol,
    ) -> Result<(), Error> {
        owner_auth(&env)?;
        if daily_limit < 0 {
            return Err(Error::InvalidConfig);
        }
        env.storage().persistent().set(
            &DataKey::Agent(agent.clone()),
            &AgentInfo {
                enabled,
                daily_limit,
                label,
            },
        );
        list_push(&env, &DataKey::Agents, &agent);
        PolicyChanged {
            what: Symbol::new(&env, "agent"),
            a: daily_limit,
            b: if enabled { 1 } else { 0 },
        }
        .publish(&env);
        Ok(())
    }

    pub fn remove_agent(env: Env, agent: Address) -> Result<(), Error> {
        owner_auth(&env)?;
        env.storage()
            .persistent()
            .remove(&DataKey::Agent(agent.clone()));
        list_remove(&env, &DataKey::Agents, &agent);
        Ok(())
    }

    pub fn allow_merchant(env: Env, merchant: Address) -> Result<(), Error> {
        owner_auth(&env)?;
        env.storage()
            .persistent()
            .set(&DataKey::Merchant(merchant.clone()), &true);
        list_push(&env, &DataKey::Merchants, &merchant);
        PolicyChanged {
            what: Symbol::new(&env, "allow"),
            a: 1,
            b: 0,
        }
        .publish(&env);
        Ok(())
    }

    pub fn block_merchant(env: Env, merchant: Address) -> Result<(), Error> {
        owner_auth(&env)?;
        env.storage()
            .persistent()
            .set(&DataKey::Merchant(merchant.clone()), &false);
        list_remove(&env, &DataKey::Merchants, &merchant);
        PolicyChanged {
            what: Symbol::new(&env, "allow"),
            a: 0,
            b: 0,
        }
        .publish(&env);
        Ok(())
    }

    /// Rút tiền về ví owner (ví dụ khi dừng khẩn cấp).
    pub fn withdraw(env: Env, to: Address, amount: i128) -> Result<(), Error> {
        let c = owner_auth(&env)?;
        if amount <= 0 {
            return Err(Error::InvalidAmount);
        }
        token::Client::new(&env, &c.token).transfer(
            &env.current_contract_address(),
            &to,
            &amount,
        );
        Ok(())
    }

    // ---------- nạp tiền (bất kỳ ai) ----------
    pub fn deposit(env: Env, from: Address, amount: i128) -> Result<(), Error> {
        let c = cfg(&env)?;
        from.require_auth();
        if amount <= 0 {
            return Err(Error::InvalidAmount);
        }
        token::Client::new(&env, &c.token).transfer(
            &from,
            &env.current_contract_address(),
            &amount,
        );
        Funded { from, amount }.publish(&env);
        Ok(())
    }

    // ---------- tác nhân chi tiền ----------
    /// The agent pays `amount` to `merchant`. If the policy is violated, the call returns an
    /// error and the whole invocation reverts, so no `rejected` event is stored on-chain.
    /// Clients should pre-check with `check` / simulation to avoid signing a payment that will fail.
    pub fn pay(env: Env, agent: Address, merchant: Address, amount: i128) -> Result<i128, Error> {
        let c = cfg(&env)?;
        agent.require_auth();
        match check_policy(&env, &c, &agent, &merchant, amount) {
            Ok((g, a, _)) => {
                token::Client::new(&env, &c.token).transfer(
                    &env.current_contract_address(),
                    &merchant,
                    &amount,
                );
                let g2 = g + amount;
                set_day_spent(&env, &DataKey::GlobalDay, g2);
                set_day_spent(&env, &DataKey::AgentDay(agent.clone()), a + amount);
                if c.max_payments_per_window > 0 {
                    let key = DataKey::AgentWindow(agent.clone());
                    let mut log: Vec<u64> =
                        env.storage().temporary().get(&key).unwrap_or(Vec::new(&env));
                    log.push_back(env.ledger().timestamp());
                    while log.len() > c.max_payments_per_window + 1 {
                        log.pop_front();
                    }
                    env.storage().temporary().set(&key, &log);
                }
                let total: i128 = env
                    .storage()
                    .instance()
                    .get(&DataKey::TotalPaid)
                    .unwrap_or(0);
                env.storage()
                    .instance()
                    .set(&DataKey::TotalPaid, &(total + amount));
                bump_counter(&env, &DataKey::OkCount);
                let remaining = c.daily_limit - g2;
                Paid {
                    agent,
                    merchant,
                    amount,
                    spent_today: g2,
                    remaining_today: remaining,
                }
                .publish(&env);
                Ok(remaining)
            }
            // Lưu ý: trả lỗi sẽ hoàn tác toàn bộ thay đổi trạng thái của lời gọi,
            // nên lần bị từ chối KHÔNG được lưu on-chain; bảng theo dõi lấy các lần
            // bị từ chối từ kết quả mô phỏng (simulateTransaction) phía máy chủ.
            Err(e) => Err(e),

        }
    }

    /// Kiểm tra trước (không cần chữ ký, không đổi trạng thái): 0 = hợp lệ, khác 0 = mã lỗi.
    pub fn check(env: Env, agent: Address, merchant: Address, amount: i128) -> u32 {
        match cfg(&env) {
            Ok(c) => match check_policy(&env, &c, &agent, &merchant, amount) {
                Ok(_) => 0,
                Err(e) => e as u32,
            },
            Err(e) => e as u32,
        }
    }

    // ---------- đọc ----------
    pub fn get_config(env: Env) -> Result<Config, Error> {
        cfg(&env)
    }

    pub fn status(env: Env) -> Result<Status, Error> {
        let c = cfg(&env)?;
        let spent = day_spent(&env, &DataKey::GlobalDay);
        Ok(Status {
            day: today(&env),
            daily_limit: c.daily_limit,
            per_tx_limit: c.per_tx_limit,
            spent_today: spent,
            remaining_today: (c.daily_limit - spent).max(0),
            balance: token::Client::new(&env, &c.token).balance(&env.current_contract_address()),
            paused: c.paused,
            total_paid: env
                .storage()
                .instance()
                .get(&DataKey::TotalPaid)
                .unwrap_or(0),
            payments_ok: env.storage().instance().get(&DataKey::OkCount).unwrap_or(0),
            payments_rejected: env
                .storage()
                .instance()
                .get(&DataKey::RejectCount)
                .unwrap_or(0),
        })
    }

    pub fn agent_status(env: Env, agent: Address) -> Result<AgentStatus, Error> {
        let c = cfg(&env)?;
        let info: AgentInfo = env
            .storage()
            .persistent()
            .get(&DataKey::Agent(agent.clone()))
            .ok_or(Error::UnknownAgent)?;
        let spent = day_spent(&env, &DataKey::AgentDay(agent));
        let limit = if info.daily_limit > 0 {
            info.daily_limit
        } else {
            c.daily_limit
        };
        Ok(AgentStatus {
            enabled: info.enabled,
            daily_limit: limit,
            spent_today: spent,
            remaining_today: (limit - spent).max(0),
        })
    }

    pub fn is_merchant_allowed(env: Env, merchant: Address) -> bool {
        env.storage()
            .persistent()
            .get(&DataKey::Merchant(merchant))
            .unwrap_or(false)
    }

    pub fn list_agents(env: Env) -> Vec<Address> {
        env.storage()
            .persistent()
            .get(&DataKey::Agents)
            .unwrap_or(Vec::new(&env))
    }

    pub fn list_merchants(env: Env) -> Vec<Address> {
        env.storage()
            .persistent()
            .get(&DataKey::Merchants)
            .unwrap_or(Vec::new(&env))
    }
}

#[cfg(test)]
mod test;
