# Security boundaries

This is a local synthetic learning lab. Keep its UI/API on loopback and use fictional records. Do not proxy it, expose it publicly or enter real company/personal data.

The preview supplies a synthetic operator. Its principal/authorization seam is not production login, MFA, account provisioning or revocation. A future verified identity adapter needs separate engineering and acceptance before real use.

Unknown API fields, bounded inputs, policy decisions and transaction checks reduce specific errors; passing tests do not establish a general security guarantee. Audit guards cover the exercised statements in a disposable database. The harness uses its database owner; a separately restricted production role is not tested. An owner/admin who can alter schema or triggers is outside that guard. The default API does not persist across restart.

No submit, approval, proposal issue, document upload or external accounting route is provided. Pricing policies remain unconfirmed and tax undetermined. The database harness creates disposable resources and must never target a shared or business database.

Keep private paths, live addresses, credentials, tokens, customer data, logs and whole database captures out of issues or screenshots. Share a small fictional reproduction and identify the tested source version. No public security-report inbox has been configured for this learning candidate.
