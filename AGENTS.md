# littleGateway

- Run `python -m pytest` and `npm --prefix frontend run build` before shipping a change.
- Production is Debian ARM64 with one non-root backend worker and a loopback listener.
- Read installation and operator guidance in README.md before changing service configuration.
- Put deployment-specific interface names, targets and allowlists in YAML. Keep deployment configuration outside Git.
- Preserve existing Tailscale routing and Serve entries. Keep route approvals and unobservable metrics unavailable when there is no authoritative source.
