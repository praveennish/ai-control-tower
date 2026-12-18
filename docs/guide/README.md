# How AI Control Tower works — the explained guide

This guide explains the system in plain prose, one diagram at a time. Each chapter starts from a
picture, walks through it arrow by arrow — what happens, in what order, and *why it was designed that
way* — and only then points to the code. Read a chapter with its diagram and you should understand the
whole flow; open the code only when you want the exact detail.

The rest of `docs/` is the **record**: requirements, API decisions, high-level designs, ADRs and build
notes, each saying what was decided and when. This guide is the **explanation**. When the two differ,
the record and the code win, and the guide is a bug to fix.

## Chapters

| # | Chapter | You will understand |
|---|---|---|
| 1 | [The big picture](01-big-picture.md) | What problem this solves, every box on the architecture diagram, and the one idea that shapes the design: two separate paths |
| 2 | [The journey of one request](02-request-journey.md) | Everything that happens between a bank app sending a prompt and getting an answer, check by check |
| 3 | [Signed policy and failing closed](03-signed-policy.md) | How the Control Tower's decisions reach every gateway, why they are signed, and why the gateway refuses traffic when its policy is too old |
| 4 | [Onboarding and the catalog](04-onboarding-and-catalog.md) | How an application, a model and a route come into existence, and why nothing works until someone owns and approves it |
| 5 | [The kill switch](05-kill-switch.md) | How an operator stops a consumer, a model or all AI traffic within seconds |
| 6 | [The spend cap](06-spend-cap.md) | How the gateway guarantees a daily budget is never exceeded, even under concurrency |
| 7 | [Seeing everything: telemetry](07-telemetry.md) | How one request can be followed through traces, metrics and logs |
| 8 | [How we know it works: testing](08-testing.md) | The test levels, and how they caught real bugs |

## Words used throughout

- **Bank app / consumer** — any application or agent that wants to call an AI model.
- **Alias** — the logical model name an app asks for, such as `bank-chat-standard`. Apps never name a
  real provider model; the platform decides what sits behind an alias.
- **Route** — the versioned mapping from an alias to real provider models (version 1, 2, …).
- **Policy bundle** — the signed snapshot of everything the gateway needs to decide: who may call,
  which aliases exist, what is suspended, how much may be spent.
- **Fail closed** — when the system cannot be sure a request is allowed, it refuses it.
