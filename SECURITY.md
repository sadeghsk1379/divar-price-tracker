# Security Policy

## Supported versions

| Version | Supported |
|---------|-----------|
| 1.x     | Yes       |

## Reporting a vulnerability

Email **sadeghsargazi2000@gmail.com** with the details. Do not open a public
issue for a security problem.

Please include: what you found, how to reproduce it, and what an attacker could
do with it. You will get a response within 72 hours. If the report is valid you
will be credited in the changelog unless you ask not to be.

## What counts as a vulnerability here

This tool runs a local HTTP server, parses untrusted HTML from Divar, and writes
an HTML dashboard. The realistic attack surface:

- **Path traversal in the local server.** The dashboard server must not serve
  files outside the project directory. Requests containing `..`, absolute paths,
  encoded separators, or Windows drive letters are all in scope.
- **HTML injection into the dashboard.** Listing titles come from strangers. A
  title containing `<script>` must be escaped before it reaches `report.html`.
- **Arbitrary file read or write** driven by a malicious listing field.
- **Command execution** through any input that ends up in a shell call.
- **Credential or proxy leakage** in generated output or logs.

## What is out of scope

- Divar or Torob changing their HTML and breaking the scraper — that is a bug,
  not a vulnerability.
- Rate limiting or IP blocking by Divar — the tool deliberately scrapes slowly,
  and running it faster is your choice and your problem.
- The dashboard being reachable on `0.0.0.0`. It binds to loopback by default.
  If you expose it to a network, that is a configuration decision outside the
  threat model.
- Anything requiring an attacker to already have local code execution.

## Safe defaults we commit to

- The HTTP server binds to `127.0.0.1` only.
- No telemetry, no analytics, no outbound calls except to Divar and Torob.
- No credentials are stored; the tool never authenticates anywhere.
- Generated HTML escapes all listing-derived text.
