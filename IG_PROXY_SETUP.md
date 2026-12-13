# IG_PROXY — buying it and wiring it up, start to finish

Read [`INSTAGRAM.md`](INSTAGRAM.md) first if you have not: it explains why the login fails from a
cloud host. This file is only the purchase-and-configure part.

Time: about 15 minutes, plus DNS-free waiting. Cost: one small residential plan (see §6).

---

## 1. What you are buying — the checklist

Print this and tick it off on the provider's page. If any line is missing, it is the wrong product.

| Must have | Why |
|---|---|
| **Residential** (or mobile) IPs | Datacenter ranges are pre-flagged by Instagram; a residential IP is treated like a normal person |
| **Sticky session** (IP stays for minutes to hours) | A new IP per request is itself a signal; the account must see one stable address |
| **Country: India** (ideally the city the account normally uses) | An account that has only ever logged in from India appearing in another country is an "impossible travel" flag |
| **HTTP or SOCKS5 with username + password** | The bot calls `client.set_proxy()` with a URL; SOCKS5 must be `socks5h://` so DNS resolves through the proxy |
| **One dedicated IP for this account** | A shared/rotating pool is the highest-risk setup |
| Optional: small bandwidth plan | DM polling is light traffic — see §6 |

Do **not** buy: "datacenter", "ISP proxy" marketed as datacenter, "rotating per request",
"shared pool", or anything sold per-request.

---

## 2. Providers worth looking at

I have not tested these, so this is a shortlist, not a recommendation: **Bright Data**, **Oxylabs**,
**Decodo** (formerly Smartproxy), **IPRoyal**, **SOAX**, **Proxy-Cheap**.

Compare on: residential + sticky sessions + India + username/password auth + minimum plan price.

---

## 3. Buying it (the flow is the same everywhere)

1. Sign up, pick the **residential** product (not datacenter, not "ISP").
2. In the dashboard, find the section usually called **Residential → Proxies / Endpoints /
   Sub-users**.
3. Create **one** endpoint (a "sub-user" or "proxy user") for this bot. Write down:
   - the **host** and **port** (e.g. `gate.example.com:8000`)
   - the **proxy username** and **proxy password** — these are NOT your provider login
4. Set the **country to India**. If the provider supports city or ASN targeting, pick the city the
   account normally logs in from. If targeting is done in the *username* (some providers append
   `-country-in` or `_session-abc123` to the username), copy it exactly as shown — that string is
   what makes the session sticky.
5. Copy the connection string the dashboard shows. It will be in one of these shapes:

```
host:port:username:password            -> convert (see below)
username:password@host:port            -> convert (see below)
http://username:password@host:port     -> use as is
socks5://username:password@host:port   -> change socks5 to socks5h
```

Conversion, both directions:

```
provider gives:  gate.example.com:8000:avenor:Str0ngPass
Render wants:    http://avenor:Str0ngPass@gate.example.com:8000
```

**If the password contains `@ : / ? # [ ] %`** it must be percent-encoded, or the URL parses
wrong and you will see `ConnectProxyError` or `AuthRequiredProxyError`:

| character | encoded |
|---|---|
| `@` | `%40` |
| `:` | `%3A` |
| `/` | `%2F` |
| `?` | `%3F` |
| `#` | `%23` |
| `%` | `%25` |

---

## 4. Wiring it into Render

Dashboard → service **`avenor-ai`** → **Environment** → *Add Environment Variable*:

| Key | Value |
|---|---|
| `IG_PROXY` | `http://USERNAME:PASSWORD@HOST:PORT` |

That is the only new variable. `IG_USERNAME` / `IG_PASSWORD` are already there, and the channel
switches itself on because those credentials exist. Nothing else to set — the session and pause
files move to `/var/data` by themselves if you ever mount a Render Disk there.

Save → Render redeploys automatically.

**Never put the proxy URL in this repository, in a commit, or in a chat message.** It is a
credential: Render's environment is the only place it belongs. The bot prints it redacted
(`http://avenor:***@gate.example.com:8000`) in every log line and in `/ig`.

---

## 5. First run — what to watch

1. **Render → Logs**, look for:
   ```
   instagram: using proxy http://avenor:***@gate.example.com:8000
   instagram: polling Direct every 600s as @avenor.ai (auto-reply ON, proxy http://avenor:***@…)
   ```
   If you instead see `off: no IG_PROXY on a datacenter host`, the variable did not save.
2. **Telegram → `/ig status`**. Check three lines:
   - `proxy: http://avenor:***@gate.example.com:8000` — the URL was accepted
   - `state: READY` — logged in
   - `account: @avenor.ai · logged in`
3. **If Instagram still asks for a check** (possible on the very first login even with a clean IP):
   open the Instagram app on the phone the account normally uses, approve the login/security
   prompt, then send **`/ig reset`** in Telegram. One approval — do not redeploy in a loop.
4. Then test for real: DM the account from another account and watch for the reply.

### If it does not work — read the exact line

| Log / `/ig` shows | What it means | Fix |
|---|---|---|
| `ConnectProxyError` | host/port wrong, or the proxy is down | re-copy host and port |
| `AuthRequiredProxyError` | proxy username/password wrong | re-copy the *proxy* user, not the provider login |
| `IG_PROXY is not a valid proxy URL` | missing scheme, or a special character in the password | add `http://`, percent-encode (§3) |
| `ProxyAddressIsBlocked` / `SentryBlock` | Instagram refuses that IP | ask the provider for a new sticky IP, then `/ig reset` |
| `BadPassword` (password is definitely right) | the IP is still distrusted | confirm the proxy is actually residential and in India |
| `PleaseWaitFewMinutes` | too much too fast for this IP/account | wait an hour, keep `IG_DAILY_CAP` low |
| `ChallengeRequired` | Instagram wants the owner | approve in the app, `/ig reset` |
| `paused (challenge, … min left, /ig reset)` | the circuit breaker is doing its job | finish the check, then `/ig reset` |

The bot never retries a refused login on its own — that is deliberate, and it is what keeps the
account alive. `/ig reset` is the only way past a pause.

---

## 6. Cost and bandwidth, realistically

- Residential is billed per GB and costs several dollars per GB; mobile costs tens per GB.
- This bot polls Direct every 600 s (`IG_POLL_S`) and reads one page of threads. That is a few
  hundred small requests a day — **well under 1 GB a month**, so the smallest plan is enough and
  you are really paying the monthly minimum, not the bandwidth.
- Mobile proxies are the safest IP class and the most expensive. Buy them only if residential keeps
  getting challenged.
- Keep `IG_DAILY_CAP` (default 20) and `IG_PER_THREAD_DAY` (default 3) low for the first two weeks.
  Volume, not the proxy, is what gets a young account restricted.

---

## 7. House rules

- One account, one proxy, one IP. Do not reuse this proxy for anything else.
- Do not rotate the proxy during a challenge, a password reset, or a re-login.
- Rotate only when the IP is genuinely dead (`ProxyAddressIsBlocked`, or
  `PleaseWaitFewMinutes` persisting for over 30 minutes on a normal request rate).
- Never share the proxy URL, the account password, or a session file with anyone — including a
  paid "unban" service.
