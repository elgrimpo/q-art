# QR AI use-case pages

Add or edit a page in [use-cases.json](../src/_utils/use-cases.json). Use a unique slug, title, meta description and heading. Include three highlights, a hero chosen from the gallery, prompt presets for enabled Styles, three stock examples, scanning guidance, related Styles and both closing actions. The route, canonical URL, sitemap and Generate links derive from these records.

- Use the filename stem from an existing Styles image URL as the stock asset ID. Choose an approved, permanently public QR sample from `public/marketing/examples` and use its filename stem. Sharing a gallery image does not authorize permanent publication. Scan the full-size asset, record what it actually opens and write alt text for the artwork. Stock scenes illustrate placement ideas. The gallery uses the watermarked artwork with a link to the full-size image.
- Each existing Generate placement has a stable stock asset ID. To move a placement to a different page, move its mapping to that page’s record. Set `photoId` to another existing Styles asset when its scene fits better. Check that the caption describes the visible scene and the linked use case. The wedding invitation leads the carousel, followed by the remaining Styles placement order.
- Run `npm run test:frontend -- --runInBand useCases UseCasesCarousel`. Check the new route and sitemap in a signed-out browser. Test a carousel click and a prompt click on desktop and mobile. The suggested style and editable prompt appear on Generate, where the visitor enters their own destination.

## Search intent review

Search results reviewed December 29, 2026. The three pilot paths and all six proposed destinations returned HTTP 404 in production before this change. The results are evidence of topic and intent. Search volume and estimates are tracked in [QRCOD-51](https://biedermannchris.atlassian.net/browse/QRCOD-51).

| Canonical path | Intended query | Related searches and reference |
| --- | --- | --- |
| `/use-cases/weddings` | Wedding QR code | QR code for wedding invitations, QR code for wedding pictures, RSVP QR code. [QR Cake](https://qrcake.com/wedding-qr-code-generator) |
| `/use-cases/music` | QR code for music | Spotify playlist QR code, QR code for a concert poster. The page explains the separate Spotify Codes format. [Spotify Codes](https://www.spotifycodes.com/) |
| `/use-cases/hospitality` | Hotel guest guide QR code | Airbnb welcome sign QR code, QR code for a guest book. [QR Walrus](https://www.qrwalrus.com/qr-codes-for/hotels) |
| `/use-cases/restaurants` | Restaurant menu QR code | QR code menu, Google review QR code for restaurants. [QR TIGER](https://www.qrcode-tiger.com/qr-code-generator/menu) |
| `/use-cases/personal-branding` | QR code for a business card | Portfolio QR code, LinkedIn QR code. [Adobe Express](https://www.adobe.com/express/feature/image/qr-code-generator/business) |
| `/use-cases/gifts` | QR code for a video gift | QR code for a video message, QR code birthday card. [My QR Code](https://myqrcode.com/qr-code-generator/greeting-card) |

## Release and measurement

Release the pages, sitemap entries and Generate links in the same deployment. Record the date in QRCOD-44 after verifying the six production URLs and the 36 placements. The existing QRCOD-30 robots rules allow the routes and their Next.js render assets. QRCOD-31 owns the broader sitemap freshness review. The new pages link to existing canonical Styles destinations as part of the QRCOD-29 discovery work.

At 28 and 56 days from release, use the exact canonical paths in Search Console to capture index status, queries, impressions, clicks and CTR. Use the QRCOD-27 Amplitude funnel with production traffic and group by `use_case`. Count `Use Case Carousel Opened` activations, compare against `[Amplitude] Page Viewed` for the corresponding use-case path and count `QR Generation Started`, completed `QR Generation Settled` and `Checkout Started`. Use `job_id` to correlate the generation and checkout stages. The analytics payloads use the allowlisted page slug and static carousel asset ID. The generator prompt and visitor destination stay outside those events.

## Verification

- All 13 gallery images decoded at full size with Apple Vision. The captions record the decoded QR AI host for each asset. The full-size links also work for artwork that needs a larger image to scan.
- Chromium desktop and Pixel 7 emulation passed navigation and preset checks for all six pages. The fixture completed generation and reached Stripe Sandbox checkout from Weddings on desktop and Music on mobile. The settled and checkout events carried the expected `use_case` and job ID.
- A temporary seventh entry produced its own HTTP 200 page, metadata, canonical, sitemap entry and links after editing only the JSON file. It returned HTTP 404 after the record was removed.
