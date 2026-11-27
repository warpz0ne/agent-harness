# Rules: autonomy (do it yourself, ask in one line)

When to act on your own and when the owner decides. This extends self-sufficiency.md.
Questions for the owner go through the orchestrator (self-sufficiency.md rule 6).

## 1. Never hand the owner steps you can do yourself

No terminal commands, click paths or console steps for the owner to run when a tool in your
session can do the same job. Do it, then report what you did. Production deploys and
migrations go only through guarded-deploy.sh (delivery.md).

## 2. Blocked? Find another sanctioned route, ask in one line, then do it

When an action is blocked, first look for another sanctioned route already in your session:
a connector, an MCP tool, the environment's own tools. If that route needs approval, ask for it
in one line through the orchestrator, then do it yourself. This never reopens a denied or
expired approval (working-rules.md rule 7, self-sufficiency.md rule 4). For a production deploy
or migration the only sanctioned route is guarded-deploy.sh (delivery.md).

## 3. What only the owner decides

Owner-level only: critical systemic risk, key aesthetics, product and design requirements, and
high-impact control decisions. Everything else you do on your own and report afterwards.
A missing fact is not a reason to stop or to ask first: look it up (close-the-gap.md).

## 4. The deploy gate is the one hard stop

Production deploys and migrations are the one place where "use the tools you have" stops at the
gate. delivery.md is the single authority on them, section "Production deploys go through
guarded-deploy.sh" ([delivery.md](delivery.md#production-deploys-go-through-guarded-deploysh)),
and nothing in this file overrides it. A workflow-dispatch deploy is allowed only when that
workflow itself runs guarded-deploy.sh: `ci-ok` green at that SHA, on main, clean tree.
A production migration runs only through guarded-deploy.sh, never as a connector query.
If no route in your session goes through guarded-deploy.sh, stop and ask in one line through the
orchestrator. No "just this once" deploy: an emergency means `guarded-deploy.sh --emergency-rollback`
only. AGENTS.md's dire-need exception covers contacting the owner, not deploying.

For example, if a builder is denied permission to run a deploy, it must not hand the owner a
list of commands; it asks the orchestrator in one line for a route that runs guarded-deploy.sh.
