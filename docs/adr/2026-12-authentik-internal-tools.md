# ADR: authentik as the login for internal tools

- Status: accepted
- Date: 2026-12-24
- Decided by: Marcel Tuinstra
- Amends: [Auth0 as Central Identity Provider](2026-02-auth0-central-idp.md)

## Context

The February 2026 decision made Auth0 the central identity provider and the
default for new services. Internal tools such as Megafoon need a login for a
handful of people, with passkeys and without a subscription.

## Decision

- New internal tools use one shared, self-hosted authentik at
  `login.tuinstra.dev`, connected through OpenID Connect.
- Tools that use Auth0 today stay as they are. Nothing is migrated by this
  decision.
- A product with customer accounts needs its own decision. authentik no longer
  offers separate tenants, so real separation would need a second installation.

## Rules

- Login is by passkey only, with a fingerprint, face or PIN. There is no
  password login and nobody can sign up.
- Every application is bound to its own group. In authentik an application
  without a binding is open to every account.
- Tools check the group themselves too, and recognize people by the `sub`
  claim, never by e-mail address.
- authentik has no access to Docker on its host and publishes no host ports.
- Settings are files in `infra/authentik`. Secrets are generated on the server
  and are never in this repository.
- Security updates are installed quickly. authentik published several critical
  and high advisories during 2026.

## Consequences

- No license costs, but updates and outages are our own work.
- While authentik is down nobody can log in again. Existing sessions in the
  tools continue.
- Accounts and passkeys live only in its database. They cannot be rebuilt from
  this repository.
- Passkeys belong to the address `login.tuinstra.dev`. The server may move, the
  address may not change.

## Alternatives considered

- **Auth0 for internal tools too:** no server to maintain, but a subscription
  and an outside dependency for a few people.
- **Passkeys in each tool:** no shared service, but every tool stores accounts
  and passkeys itself.
- **Keycloak:** separates users per realm. Not needed for internal tools.
