# Astro Security Boundaries

## Scope

Astro currently provides authenticated knowledge lookup, configured translation/search providers, and an optional device-controller interface. It does not host a general-purpose code execution or autonomous tool-using model. Provider and controller responses are untrusted inputs.

## Allowed Operations

- Return knowledge records that match the validated response schema.
- Translate supported user text through the configured Google Translation endpoint.
- Search through the configured Google Custom Search endpoint or an explicitly configured HTTPS scraper host.
- Execute a device command only after account provisioning, HMAC verification, nonce/timestamp checks, and server-side scope, target, and action authorization.
- Process ordinary text and arithmetic expressions. User-provided code, scripts, SQL, markup payloads, encoded executable data, binary-like input, and unsupported structured values are rejected.

## Prohibited Operations

- Execute user- or provider-supplied code, SQL, shell commands, or scripts.
- Fetch an arbitrary URL supplied in user input, a search result, or provider output.
- Follow redirects for Google or Supabase API requests.
- Return or persist provider output that fails the strict response schema or safety inspection.
- Run device actions from the Web client. Device-control scopes are provisioned only for native clients and configured targets/actions.
- Put service-role, Google, SMTP, or device signing secrets in Flutter assets, source control, or client-visible configuration.

## Enforcement

- The API interceptor checks request size, JSON format, recursively scans values with depth/item limits, and records blocked requests.
- Rate limits, progressive temporary blocks, nonce replay protection, short-lived device credentials, and audit records apply at the backend.
- Supabase URLs must be HTTPS Supabase project origins or exact hosts configured by the operator. Google requests use fixed HTTPS hosts. Redirects are disabled.
- Provider/cache output must match the answer/results schema and pass content checks before it can be returned or stored. Device-controller output is separately inspected.
- Invalid outputs are withheld, recorded, and passed to the configured alert mailer.
- The local security dashboard must bind to loopback (`127.0.0.1`) and its data API requires the local admin token.

## Incident Response

On a denied or suspicious request, Astro rejects the request, records an audit/security event, increments the subject's strike/block state, and attempts an email alert when SMTP is configured. The service does not attempt retaliatory actions or run an autonomous counterattack.

## Production Operations Checklist

- Store secrets only in the deployment platform's secret manager. Rotate credentials immediately if they were exposed, and verify old keys are revoked.
- Rotation procedure: issue replacement Supabase service-role, Google, chat-provider, SMTP, and static device credentials; update Render; redeploy and verify `/health`; then revoke the old credentials. Remove exposed secrets from repository history only with a coordinated history rewrite after rotating them. User sign-out revokes database-provisioned credentials, not entries in `ASTRO_DEVICE_KEYS`.
- Restrict Google keys to the required APIs, and configure provider quotas/billing alerts.
- Keep `ASTRO_TRUST_PROXY=0` unless the deployment proxy is explicitly configured to overwrite forwarding headers. Never trust client-supplied forwarding headers directly.
- Keep `ASTRO_CORS_ORIGINS` limited to exact HTTPS origins. Keep Supabase row-level security enabled; only the backend service-role credential may access private knowledge tables.
- Before enabling an external chat provider, review its data-processing and retention terms. Chat messages and recent conversation context are sent to that provider; users are warned not to submit passwords or highly sensitive information.
- When a chat model is configured, moderation is required by default. Astro screens the user message before model processing and screens the generated answer before storage or return. A moderation outage fails closed with a temporary service error. The moderation provider receives the text; confirm its multilingual coverage, data handling, and retention terms before enabling.
- Configure automated encrypted backups for both the persistent SQLite volume and Supabase. Store backups in a separate account/location from production and alert on missed/failed backup runs; a persistent disk is not a backup.
- Perform a restore drill at least quarterly in an isolated staging environment and record the date, backup identifier, and restore result.
- Use separate staging and production projects, keys, databases, and deployment services. Staging data must be synthetic.
- Run the repository's secret scan and dependency review on every change; investigate and patch findings before release.
- Before public launch, commission an independent test with written authorization and a defined scope covering authentication, account isolation, rate limits, device-command authorization, provider egress, deployment configuration, and backup recovery. Retest after high-severity fixes.
- Review logs and security alerts regularly. Logs must not contain access tokens, provider keys, device secrets, or unnecessary conversation content.

## Limitations

These controls are defensive application checks, not a guarantee of immunity and not a substitute for an independent penetration test, dependency scanning, infrastructure review, backups, and incident-response monitoring. The current service has no general-purpose generative model; if one is added, it must receive no unrestricted tools and its output must continue to pass server-side validation before any side effect.
