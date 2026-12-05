# Link collection visibility

**Status: verification pending. Do not enable `GET /api/v1/links` until an authorized collection scope is confirmed.** This design task does not add a route or change OpenAPI.

## Evidence and open questions

The supplied route inventory lists `POST /api/v1/links`, per-link read, stats, and delete routes, and the public redirect `GET /{code}`. It does not list a collection GET. Route names alone do not establish an authorization policy or an ownership model. No implementation, persistence schema, migrations, or tests were supplied, so the following are unverified; missing evidence is not proof that a policy or owner field is absent.

| Area | Evidence to record from the repository before enabling listing |
| --- | --- |
| Collection policy | Cite the authorization policy and its tests. Record which authenticated or explicitly authorized callers may list and the exact record scope each receives. If no collection-specific rule exists, record what was checked before selecting the owner-only fallback. Do not infer collection permissions from per-link reads, stats, deletes, or redirects. |
| Trusted ownership | Trace the server-verified principal from authentication through link creation to the persisted ownership relation, including any tenant namespace needed to disambiguate identities. Cite the write and read paths and record how legacy or ownerless records are represented. A caller-supplied owner identifier, a link code, or a target URL does not verify ownership. |
| Lifecycle | Trace creation and deletion through the storage layer and check for expiration, disabling, or restoration if supported. Record which stored states the collection policy permits and how missing or legacy state is handled. If links are hard-deleted, they are absent from the collection; if rows are retained, do not treat their presence as permission to list them. Verify retained-state behavior with persisted fixtures. |

## Required decision (FR-1)

1. Apply the service's authentication and authorization conventions. Public redirect access never grants listing, even for the same link code.
2. If an existing collection policy is confirmed, use only the scope it grants to the caller. An explicit denial, or failure to resolve the scope that policy requires, must not trigger a broader fallback.
3. If review confirms there is no collection-specific rule, require authentication and restrict listing to links whose verified persisted ownership matches the caller's verified identity. Exclude rows with missing or unverifiable ownership under this fallback. If the service cannot establish a trusted owner scope for the caller at all, deny listing rather than issuing an unscoped query.
4. Apply the confirmed scope and lifecycle predicates in the data-access query before ordering, offset, and limit. A caller with a valid scope and no matching rows receives an empty collection; a caller without an authorized scope receives the applicable service-standard authentication or authorization error.

Before enabling the route, record the source references and conclusions above and verify that unauthorized callers are denied and out-of-scope rows neither appear nor consume page positions. If neither confirmed policy nor verified ownership supplies a scope, listing remains denied.
