# Yash · Repository analysis and security scanning

Read the [preservation policy](../TEAM_IMPLEMENTATION_OVERVIEW.md#existing-application-preservation-policy) first. Record what you will reuse before proposing new files. Pushkar coordinates integration after independent testing and review.

Own static inventory, Semgrep adaptation, offline dependency evidence, secrets and configuration checks, normalized findings, and repeatable rescans. Supply evidence to Pushkar without deciding whether a patch is verified.

**Current state** — Planning only at main b17961c. The proposed module and tests do not exist yet. Start with [coding instructions](AGENT_INSTRUCTIONS.md) and [implementation plan](IMPLEMENTATION_PLAN.md) after approval.

## First handoff

Give Pushkar the scanner and rescan port with stable location fields. Give Soham sanitized declared ports, routes and config references through RepoContext. Give Sukant coverage examples and separate severity and confidence. No module reads another developer’s live workspace.

## Working documents

- [Task sequence](TASK_BREAKDOWN.md) tracks Y01 through Y08.
- [Ownership](FILE_OWNERSHIP.md) defines the edit boundary on main.
- [Integration guide](INTEGRATION_GUIDE.md) contains the common contract, independent setup and production handoff.
- [Test gates](TESTING_AND_ACCEPTANCE.md) define proof for acceptance.
- [Implementation log](IMPLEMENTATION_LOG.md) records decisions, blockers and test evidence.

Use the [team overview](../TEAM_IMPLEMENTATION_OVERVIEW.md) to coordinate dependencies. Roadmap numbers refer to future production integration. Local work may use contract fixtures while upstream modules are pending.
