# Soham · Deployment and infrastructure inspection

Read the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) first. Record what you will reuse before proposing new files. Pushkar coordinates integration after independent testing and review.

Own the standalone deployment agent, owner enrollment protocol, outbound HTTPS broker adapter, six-domain read-only evidence collection and infrastructure analysis. Supply scoped host advice to Pushkar. No host modification capability is authorized.

**Current state** — Planning only at main b17961c. The proposed module and tests do not exist yet. Start with [coding instructions](AGENT_INSTRUCTIONS.md) and [implementation plan](IMPLEMENTATION_PLAN.md) after approval.

## First handoff

Receive repository declarations from Yash through the graph. Supply Pushkar an immutable registry, owner/target protocol and inspector and infra_analyzer adapters. Give Sukant sanitized enrollment, offline, scope-denial and proposal examples. Pushkar owns all production schema, route and worker wiring.

## Working documents

- [Task sequence](TASK_BREAKDOWN.md) tracks S01 through S09.
- [Ownership](FILE_OWNERSHIP.md) defines the edit boundary on main.
- [Integration guide](INTEGRATION_GUIDE.md) contains the common contract, independent setup and production handoff.
- [Test gates](TESTING_AND_ACCEPTANCE.md) define proof for acceptance.
- [Implementation log](IMPLEMENTATION_LOG.md) records decisions, blockers and test evidence.

Use the [team overview](../TEAM_IMPLEMENTATION_OVERVIEW.md) to coordinate dependencies. Roadmap numbers refer to future production integration. Local work may use contract fixtures while upstream modules are pending.
