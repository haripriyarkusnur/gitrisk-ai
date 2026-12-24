# Security

| Threat | Protection |
|---|---|
| Forged webhooks | HMAC-SHA256 is verified on the raw body, in constant time, before parsing. |
| Replayed webhooks | Delivery ids are stored. Older events cannot move a pull request back. |
| Stolen GitHub credentials | The app key signs 9-minute tokens that fetch 1-hour installation tokens, kept in memory only. |
| Claiming someone else's installation | The installation id in the redirect is not trusted. The user's own GitHub authorization must list it, the `state` is signed and tied to the user, and one organization owns each installation. |
| Reading another tenant's data | One function decides which repositories a user can see, and every lookup uses it. Others get 404. Neo4j keys contain the organization, repository and commit. |
| Leaks between repositories in one organization | Restricted repositories need a grant. Their incidents stay out of other repositories' reports. |
| Malicious repository content | Code is parsed, never run. Archives are read in memory and never unpacked to disk, with size limits. |
| Prompt injection | The LLM gets facts, not source. It cannot call tools or change the risk, components, incidents or tests. Drafts naming anything outside the evidence are rejected. |
| Injected markup in GitHub comments | Markup, links and mentions in untrusted text are escaped. |
| Password attacks | scrypt hashes, a login limit, and equal work for unknown emails. |
| Session theft | HTTP-only, SameSite=Lax cookies, Secure in production, valid for 12 hours. |
| Stolen coverage token | It can only upload coverage for one repository. Only its hash is stored, and creating a new one disables it. |
| Weak deployment | Production refuses to start with the development secret. |

Audit events record who requested each analysis, for which commit, and every configuration change.

## What leaves the system

With an LLM configured, the provider receives the pull request title, file, function and argument names, argument values in changed calls, and incident titles and causes. With OpenAI embeddings, incident text is sent too. Leave both unset to send nothing.

## Known gaps

- Sign-in uses passwords. Add single sign-on before wide use.
- Signing out clears the cookie but does not revoke a copied session, which stays valid for up to 12 hours.
- Source code is not stored, but reports hold file and function names. Encrypt the database volume.

## GitHub App permissions

Checks: write. Contents: read. Metadata: read. Pull requests: write (only needed for comments).
