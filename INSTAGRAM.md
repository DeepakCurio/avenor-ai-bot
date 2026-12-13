# Instagram: why it breaks, and how to run it without losing the account

This file exists because the private-API route (`ig_dm.py`) fails in one specific way that looks
like a password problem and is not: **the IP address**.

---

## 1. The failure you will actually hit

Render, AWS, GCP, Azure, Hetzner and DigitalOcean publish their address ranges, and Instagram's
risk model has scored them for years. A first login from one of those ranges is challenged
(`challenge_required`) within seconds — before anything is automated, before any message is sent.
The library's own documentation says the same thing: a datacenter ASN is flagged immediately
because no real person logs in from one, and datacenter IPs "will not pass the first challenge"
(instagrapi: *Best Practices*, *challenge_required*, *proxy_address_is_blocked* guides).

So the symptom on Render is one of these, and none of them is the password:

| Log line | What it really means |
|---|---|
| `ChallengeRequired: challenge_required` | Instagram wants the owner to prove it is them, from the app |
| `BadPassword` even though the password is right | Instagram distrusts the network, not the credential |
| `PleaseWaitFewMinutes` | This IP/account is being throttled |
| `ProxyAddressIsBlocked` / `SentryBlock` | The address itself is refused |
| `AccountSuspended` | The account is under enforcement — see section 5 |

A second, quieter problem: on a free Render service the disk is wiped on every deploy, so the
saved session and the Android device identity are lost, and every deploy looks like a brand-new
phone logging in from a brand-new IP. That pattern is exactly what the risk model looks for.

---

## 2. The three layers this repo now has

1. **Proxy support (`IG_PROXY`).** Set a residential or mobile proxy and the bot calls
   `client.set_proxy()` **before** login and re-applies it after loading the session, because a
   session is fingerprinted together with the IP it was created on. One stable IP per account —
   rotating per request is itself a flagged signal.
2. **A datacenter guard.** With no `IG_PROXY` on a cloud host, the bot refuses to log in and says
   why. It will not spend a login attempt (and add to the account's history) to learn something
   already known. `IG_ALLOW_DATACENTER_LOGIN=true` overrides this — only do that on a residential
   connection, e.g. a home server.
3. **A persistent pause (circuit breaker).** Every failure is classified and parked on disk with
   a fixed cooldown and the exact next step, so a redeploy cannot replay the login:

| Instagram's answer | Pause | What you do |
|---|---|---|
| `AccountSuspended` | until `/ig reset` | Appeal in the app (section 5) |
| `ChallengeRequired` | 6 h | Approve the check in the app, then `/ig reset` |
| `TwoFactorRequired` | 6 h | Set `IG_TOTP_SEED`, then `/ig reset` |
| `BadPassword` | 3 h | Check credentials, set a proxy, `/ig reset` |
| `PleaseWaitFewMinutes` / `RateLimitError` | 1 h | Wait; review the proxy if it repeats |
| `FeedbackRequired` | 12 h | Do not repeat the blocked action |
| `ProxyAddressIsBlocked` / `SentryBlock` | 6 h | Change `IG_PROXY`, `/ig reset` |
| `LoginRequired` | until `/ig reset` | Session expired; one clean login |

The owner gets one Telegram message per pause with that instruction. `/ig status` shows the pause
and the time left; `/ig reset` clears it.

---

## 3. Setting it up properly

Buying and wiring the proxy is its own walkthrough: [`IG_PROXY_SETUP.md`](IG_PROXY_SETUP.md).

1. **A residential or mobile proxy** with sticky sessions, one IP dedicated to this account. Match
   the country the account normally logs in from. Datacenter proxies do not work, however cheap.
2. In Render → Environment there are exactly **three** settings, because the switches derive
   themselves from the credentials:
   - `IG_USERNAME`, `IG_PASSWORD` — the account. Present = channel on, auto-reply on.
   - `IG_PROXY` = `http://user:pass@host:port` (or `socks5h://…`) — the one that decides whether
     this works at all.
   - Optional: a Render Disk mounted at `/var/data`. The session and the pause state are written
     there automatically when it exists; without a disk they live next to the code and every
     deploy logs in again.
3. Deploy, then watch the log for `instagram: using proxy socks5h://user:***@…`. The password is
   never printed.
4. First login may still ask for a check — approve it in the app **from the same phone the account
   normally uses**, then `/ig reset`. One approval, not a loop.

---

## 4. What never to do

- Do not redeploy repeatedly to "try again". Each attempt during an open check is another signal.
- Do not rotate the proxy in the middle of a challenge or a password reset.
- Do not raise `IG_DAILY_CAP` to make up for lost time. A brand-new account sending 50 DMs in an
  hour is the single most reliable way to get restricted.
- Do not put the same proxy on several accounts.

---

## 5. If the account is suspended

1. **Stop everything first.** Remove the bot's access, change the password, turn on 2FA. Every
   failed automated attempt against a suspended account is extra signal, and it can turn a
   temporary suspension into a permanent one.
2. **Appeal from the app, not from here.** Open Instagram, log in with the exact account, read the
   notice and use the review/appeal control it shows ("Disagree with the decision"). Instagram's
   own guidance is to follow the on-screen instructions; there is no official email or form that
   replaces it.
3. **Watch the deadline.** For profiles disabled over business messaging, Meta states you have
   **30 days** to disagree before the account is permanently disabled. Read the deadline on your
   own notice; if it shows none, treat 30 days as the working deadline.
4. **Keep it factual and single.** One appeal, truthful details, no repeated contradictory
   submissions, no paid "unban" service — Meta's terms treat misuse of the appeals channel as a
   violation, and those services are a credential risk.
5. **Timelines.** Automated triage is usually minutes to 24 hours; a human review typically runs
   days to a few weeks. Any site quoting a guaranteed success rate is guessing.
6. Only after the account is restored: fix the cause (proxy, session persistence, lower volume)
   before switching the channel back on.

---

## 6. How brands actually solve this

They do not run a password login from a cloud server. They use the **official Instagram API with
Instagram Login**:

- The account must be an Instagram **professional** account (business or creator).
- **Standard Access is enough** when the app only serves an account you own or manage — no App
  Review. App Review (plus Business Verification) is only for serving other businesses' accounts.
- Messaging needs the `instagram_business_basic` and `instagram_business_manage_messages`
  permissions, an Instagram User access token, and a **webhook server** — Instagram pushes the
  message instead of the bot polling for it.
- Rules: you can only reply **after** the person messages you, inside a standard messaging window
  that is **24 hours** for most actions (up to 7 days after a Click-to-Direct ad). Group messaging
  is not supported. Rate limits are per professional account — 100 calls/second for text sends.
- Nothing here risks a ban, because it is the sanctioned path.

The trade-off is honest: the official route needs a Meta app, a public HTTPS webhook, a
professional account, and it cannot start a conversation. The private route needs none of that but
can lose the account. If this account matters, the official route is the answer — the messaging
layer here would become a webhook receiver instead of a poller.

Third option: a hosted private-API provider (the instagrapi README itself points at one) keeps the
account-and-proxy problem off your server, at a monthly cost and with the same terms problem.

---

## 7. What is still true

This channel uses an unofficial API. It breaks Instagram's terms of use, whatever proxy is in
front of it, and no amount of engineering changes that. The guards above make it *survivable*, not
*safe*.
