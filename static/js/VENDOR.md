# Vendored front-end assets

## `chart.umd.min.js` — Chart.js 4.4.1

| | |
|---|---|
| Upstream | `https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js` |
| Version | 4.4.1 |
| Size | 205 399 bytes |
| SHA-256 | `d2af8974e95271638772e9e9524db5b9a6f58d6ec2d5d781400447b4a31c681e` |
| SRI (SHA-384) | `sha384-9nhczxUqK87bcKHh20fSQcTGD4qq5GhayNYSYWqwBkINBhOfQLg/P5HG5lF1urn4` |
| Licence | MIT |
| Retrieved | 2026-08-15 |

### Why it is vendored rather than loaded from a CDN

The dashboard figures in the manuscript are screenshots of pages this library
renders. A CDN reference makes the rendered output depend on a third-party host
being reachable and serving the same bytes at capture time — neither of which a
reader reproducing the study can verify or control. Holding the file in the
repository makes the figure pipeline self-contained and the version auditable.

### Re-verifying

PowerShell:

```powershell
(Get-FileHash static\js\chart.umd.min.js -Algorithm SHA256).Hash.ToLower()
```

POSIX:

```bash
sha256sum static/js/chart.umd.min.js
```

Both must print the SHA-256 above.

## Still loaded from a CDN — `fonts.googleapis.com`

`templates/base.html` still pulls the **Quicksand** and **Nunito** families from
Google Fonts. This is a known remaining external dependency and it is *not*
version-pinned, because the Google Fonts CSS endpoint has no version parameter.

It affects text metrics, so a capture made when the fonts fail to load will differ
from one made when they succeed. It does not affect any emission value. Vendoring
the two families (as WOFF2 plus a local `@font-face` block) would remove the last
network dependency from the figure pipeline; that is left as a follow-up because
it was outside the pinning item's stated scope.
