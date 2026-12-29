# QRCOD-53 acquisition attribution

## December baseline

Amplitude project 603096 returned 52 unique page viewers for Dec 1–28, 2026 UTC. The Jira snapshot recorded 44 with 18 EMPTY and 17 `(none)`. The historical source counts differ on rerun, so use the rerun totals below and keep the ticket values as a separate snapshot. A combined filter deduplicated the two missing groups.

| Rerun result | Unique Amplitude users |
| --- | ---: |
| Page viewers | 52 |
| `initial_referring_domain = EMPTY` | 24 |
| `initial_referring_domain = (none)` | 18 |
| Either missing value | 42 |
| `(none)` who viewed `/generate` | 18 |
| Any page view with `traffic_type` missing | 48 |
| Any page view tagged internal | 5 |

Traffic counts overlap. Legacy page properties also showed localhost and the Heroku host with one viewer each. The production hostname identified 47 viewers with missing traffic type, and a hostname alone cannot exclude internal users. The ticket snapshot's 44 could not be reproduced using the same calendar dates and available event taxonomy.

- [Unique viewers](https://app.amplitude.com/analytics/qrai/chart/new/kothai6y), [initial domains](https://app.amplitude.com/analytics/qrai/chart/new/6rx0c04l), [combined missing values](https://app.amplitude.com/analytics/qrai/chart/new/jnz1q89h)
- [Page paths](https://app.amplitude.com/analytics/qrai/chart/new/36jrrmrb), [event referring domains](https://app.amplitude.com/analytics/qrai/chart/new/g51vp8rh), [traffic and host](https://app.amplitude.com/analytics/qrai/chart/new/2x46q8o3)

### Earliest recorded views and recoverable evidence

The **first lifetime Page Viewed** filter returned 51 of the 52 viewers whose first such event fell within the window. Its aggregate breakouts showed 23 EMPTY rows with no event referring domain. For `(none)`, 17 earliest views were recorded on `/generate` with a self-referral and one on `/generate` with `www.aocr.org`. The first-view chart showed no source, medium or campaign for either missing-value group. The unrestricted chart showed a Google event referral in `(none)` too, but the first-view chart did not show Google in that group. The Google referral is evidence of a visit somewhere in the window, so it was left out of the historic first-touch count. The aocr.org result supports one observed entry among the missing group. All **42** missing initial values remain unresolved for original acquisition, and no historic Direct classification was assigned.

A check of SDK Page Counter = 1 covered 31 of the 52 viewers. It showed no external source for the `(none)` group and no external source for EMPTY apart from an OAuth and two nonproduction hosts. The SDK counter was absent on views for five viewers and is unsuitable for ordering across the SDK and manually recorded page views. The connector returned aggregate chart series. A raw event export with timestamps and session IDs was unavailable during this investigation, so exact earliest-per-session counts remain unverified. The legacy report below can produce them from an export without person-level output.

- [First lifetime page view by initial domain, event domain and path](https://app.amplitude.com/analytics/qrai/chart/new/i3bq541f)
- [First lifetime page view by campaign fields](https://app.amplitude.com/analytics/qrai/chart/new/6eycnkfh)
- [Page Counter = 1 comparison](https://app.amplitude.com/analytics/qrai/chart/new/8spt1xdt)

### Supported causes

The installed Browser SDK 2.6.2 writes `EMPTY` via an initial `setOnce` when its attribution plugin sees no value. `(none)` indicates the analytics property is missing on that series. A captured external event domain can coexist with a missing or previously initialized user property. Old page views used both automatic and manual tracking. The QRCOD-27 provider disabled automatic page views and still enabled the SDK attribution plugin by default. That plugin initialized after hydration and read the document at that point.

The old app redirected root to Generate before hydration. The auth middleware lived outside the active `src` tree and did not run in a local reproduction. The client `StoreInitializer` started guest auth on most public pages. It preserved the current URL for Generate and sent other landings back to the configured root. This created a source-loss path before capture and made same-site or OAuth referrers possible. Signed-in events also moved to an account user ID after anonymous browser events. The audit could not attribute individual gaps to a redirect or identity change. The previous app had no opt-in control, so historical consent timing is unavailable.

[Amplitude Browser SDK attribution reference](https://amplitude.com/docs/sdks/analytics/browser/browser-sdk-2/autocapture)

## Capture and channel rules

The capture begins after analytics opt-in. For visitors with saved consent, the app carries a sanitized snapshot across the root, gallery and guest-auth redirects using a two-minute same-site cookie. Client capture can use the original document when consent arrives on that landing. If consent arrives after the landing context is lost, capture is incomplete. Public pages can stay open without initiating guest sign-in. Protected routes continue to return visitors to the requested URL.

First touch is the first observed landing under this instrumentation in the consented browser. It is written once and accompanies page views, the QRCOD-27 generation job events, preview, checkout and purchase. The session uses a 30-minute inactivity window and a new sourced document entry can begin a new session. Internal route changes and auth or Stripe continuations retain the current session while it is active. An expired continuation without landing evidence begins an Unknown session. Changing consent clears the stored acquisition records.

| Channel | Rule in evaluation order |
| --- | --- |
| Campaign | Valid `utm_source`, `utm_medium` or `utm_campaign`, or a recognized ad click parameter is present. |
| AI referral | External host is in the AI domain list, such as ChatGPT, Perplexity, Claude, Gemini or Copilot. |
| Organic search | External host is a recognized search domain, such as Google web search, Bing, DuckDuckGo or Brave Search. |
| Social | External host is on the social domain list, such as Reddit, LinkedIn, Pinterest or Instagram. |
| Other referral | An external domain remains after applying the rules above. |
| Direct | A supported navigation reaches capture with no external domain, campaign or click tag and sufficient entry context. |
| Unknown | The entry is incomplete or ambiguous, including a referrerless redirect without an entry snapshot, an expired internal or checkout continuation, or a missing capture field. |

Traffic classification is a separate dimension. `production` covers the two QR AI production hosts. `internal` covers staff and browsers marked with `?internal=1`. Use `?internal=0` to clear the browser flag. Other hosts are `test`. Exclude events tagged internal or test and users marked `is_internal = true`; keep missing traffic types outside the production denominator.

Event properties are prefixed by `first_touch_` or `session_` and include `channel`, `status`, `landing_path`, and, when available, `external_domain`, `click_id_present` and the five allowlisted UTM fields. Paths use a public allowlist and route templates for private or unknown paths. Tags accept short letters-and-numbers slugs with hyphens or underscores. Use campaign labels and omit confidential content from UTM values. The acquisition payload contains only the fields listed above.

Example campaign link

```text
https://www.qr-ai.co/generate?utm_source=newsletter&utm_medium=email&utm_campaign=winter_launch&utm_content=hero
```

## Weekly production report

Use Export API ZIPs from project 603096, including upload hours beyond the report boundary for late events. Keep credentials and exports outside the repo. The report uses event time, Monday-start weeks and Pacific Time by default. It applies an optional original-to-final Amplitude ID mapping before deduplicating. Supply that mapping if available to bring identities in line with Amplitude's merged-user counts.

```sh
python3 scripts/acquisition_report.py 2026-12-21 2026-12-27 /path/to/export.zip
python3 scripts/acquisition_report.py --mode legacy --timezone UTC 2026-12-01 2026-12-28 /path/to/december-with-lookback.zip
```

The weekly report assigns each unique production visitor once to the first production page view of the week, independently for first-touch channel and session channel. It reports channel by landing path with distinct Direct and Unknown buckets, plus coverage as complete captures divided by tracked production visitors. Use the session report for returning-source analysis and first touch for the QRCOD-27 generation or purchase funnel. The legacy run groups the earliest available page view per viewer and per keyed session by initial domain, observed domain, sanitized path and whether legacy UTM tags were present. Give it as much preceding history as available to reduce the risk of mistaking a later visit for an entry. It reports viewers with an unkeyed page view separately.

To reproduce the legacy Amplitude view, run Event Segmentation for `[Amplitude] Page Viewed`, metric Uniques, dates Dec 1–28 UTC, grouped by user property `initial_referring_domain`. Use deduped range totals. Add event `referring_domain` and `[Amplitude] Page Path` to see observed domains and paths. Add a **Historical Count = 1** event filter to reproduce the first lifetime view within the window. An event can contain source evidence without establishing original acquisition.

[Amplitude Export API](https://amplitude.com/docs/apis/analytics/export)

### Search Console comparison

For Dec 1–27, Search Console Web reported eight clicks and 658 impressions for `sc-domain:qr-ai.co`. The five Ghibli-page clicks landed on Dec 19, 21, 22 and 25, with two on Dec 25. Generate had one click each on Dec 2, 10 and 18. The Amplitude legacy first-page Google-domain chart returned six Ghibli viewers over Dec 19, 21, 23 and 26 and three Generate viewers over Dec 2, 10 and 21. The chart uses the project day boundary, while Search Console uses Pacific Time. Clicks and unique tracked viewers are different units. The comparison supports the same two main pages and gives no basis to assign a Google source to missing records.

For ongoing comparison, use the report's `daily_google_organic` and Search Console Web API dimensions `["date", "page"]` for finalized dates. Both views use Pacific Time. Normalize canonical host and strip queries before comparing page paths. Compare aggregate click and visitor trends by date and page.

- [Search Console report](https://search.google.com/search-console/performance/search-analytics?resource_id=sc-domain%3Aqr-ai.co)
- [Amplitude legacy first Google page views by date and path](https://app.amplitude.com/analytics/qrai/chart/new/0ncj6s77)
- [Search Console Search Analytics API](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)

### Limitations

Consent and browser storage scope first touch to the observed browser and omit visitors who decline analytics. Browser policies, apps, host redirects and extensions may hide referrers before the app sees them. A privacy-stripped link that is indistinguishable from a direct navigation can appear as Direct. Attribution describes observed entry signals. Existing users can have older visits outside the new capture or export, and cross-device acquisition depends on available Amplitude identity mapping. Production trends require the new event fields to be live and populated.
