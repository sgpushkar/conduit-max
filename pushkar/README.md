# Pushkar · Agent orchestration and integration

Read the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) first. Record what you will reuse before proposing new files. Pushkar coordinates integration after independent testing and review.

Own the typed LangGraph workflow, integration adapters, shared contracts and end-to-end release gates. Carry the unassigned backend safety, verification, identity and delivery work through coordinated integration. Other owners implement and test their own modules.

**Current state** — Planning only at main b17961c. The proposed module and tests do not exist yet. Start with [coding instructions](AGENT_INSTRUCTIONS.md) and [implementation plan](IMPLEMENTATION_PLAN.md) after approval.

## First handoff

Take Yash’s coverage and rescan adapter, Soham’s broker and analysis ports, and Sukant’s event/report projections. Exercise each with synthetic envelopes before importing production services. Keep an adapter per module and a single state-transition authority.

## Working documents

- [Task sequence](TASK_BREAKDOWN.md) tracks P01 through P12.
- [Ownership](FILE_OWNERSHIP.md) defines the edit boundary on main.
- [Integration guide](INTEGRATION_GUIDE.md) contains the common contract, independent setup and production handoff.
- [Test gates](TESTING_AND_ACCEPTANCE.md) define proof for acceptance.
- [Implementation log](IMPLEMENTATION_LOG.md) records decisions, blockers and test evidence.

Use the [team overview](../TEAM_IMPLEMENTATION_OVERVIEW.md) to coordinate dependencies. Roadmap numbers refer to future production integration. Local work may use contract fixtures while upstream modules are pending.
