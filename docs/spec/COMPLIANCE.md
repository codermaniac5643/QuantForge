# QuantForge — Site compliance checklist

**Document:** `docs/spec/COMPLIANCE.md`
**Purpose:** Where each of the 14 "don't get sued" checks is met, so a change that breaks one is easy to see.

These are drafts written from what the code does. They are not legal advice. Before QuantForge is opened to the public, a lawyer should read `web/ui/src/pages/Legal.tsx`, and the operator's own name and contact route must be added (the pages say "ask whoever runs this QuantForge" until then).

| # | Check | Status | Where |
|---|---|---|---|
| 1 | Privacy policy | Done | `#/legal/privacy` |
| 2 | Terms and conditions | Done | `#/legal/terms` |
| 3 | Cookie policy | Done | `#/legal/cookies`; sign-in page says which cookies it sets |
| 4 | Cookie consent | Not needed today | Only strictly necessary cookies (`qf_session`, `qf_csrf`). Add an opt-in banner before any other cookie is set |
| 5 | Refund policy | Done | `#/legal/refunds` (nothing is charged yet; terms are added with paid plans) |
| 6 | Form consent | Done for upload | The import form needs a ticked box: right to use the paper and its text going to the model provider |
| 7 | Only necessary data | Done | No name, email or payment details collected; listed in the privacy policy |
| 8 | Analytics tracking | None exists | Stated in the privacy policy. Adding any tracker means updating the policy and cookie consent first |
| 9 | Third-party embeds | None exist | The chart page is a same-origin frame. Stated in `#/legal/notices` |
| 10 | Accessibility | Statement done, audit not | `#/legal/accessibility` lists known gaps (chart canvas); no outside audit yet |
| 11 | No fake reviews | None exist | No reviews or testimonials in the app. Stated in notices |
| 12 | No hidden fees | Done | Plans page shows no price; refunds page promises full price before payment |
| 13 | No unsupported claims | Done | A simulated-money notice is in the footer of every screen; marks come from openable backtests |
| 14 | Image copyright | Done | No stock images; fonts and chart library credited in `#/legal/notices` |

## Keeping it true

- A new third party that receives data (another model provider, a price feed, analytics) goes into the privacy policy in the same change.
- A new cookie or storage key goes into the cookie policy in the same change.
- A paid plan needs the price, what it includes and how to cancel on the Plans page, and refund terms on the refunds page, before payment is built.
