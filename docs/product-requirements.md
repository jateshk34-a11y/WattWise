# WattWise Product Requirements

**Status:** Current product baseline

## Product summary

WattWise helps consumers organize electricity bills by connection, confirm values extracted from bills, compare periods, and understand observed usage. It labels estimates clearly and lets users control whether confirmed data is shared with the assistant.

## Problem and goals

Bills contain provider-specific identifiers, periods, and charges that are difficult to track across months or household meters. WattWise provides a local workspace for confirmed records and transparent derived insights.

Goals:

1. Make bill records easy to capture, review, find, and manage.
2. Keep confirmed facts distinct from OCR suggestions, general guidance, and estimates.
3. Show observed trends without inventing missing history.
4. Let the user choose what saved context the AI assistant receives.
5. Keep all pages readable and usable at desktop, laptop, and narrow widths.

## Users

- **Home consumer:** wants to retain bills, check extracted values, and understand month-to-month differences.
- **Household organizer:** manages multiple meters/accounts and needs separate connection histories, identifier matching, and reports.

## Primary journeys

### Set up a connection

Open Connections → enter a connection name and primary consumer identifier → optionally add typed identifiers → save and select the connection → edit or explicitly confirm deletion when needed.

### Read a bill

Open Bill Management → upload an accepted PDF/image → request local extraction → review and edit candidate fields → confirm values → save to selected connection → review the record in history.

### Understand history

Select a connection → review dashboard totals/trends → inspect Analyze for observed monthly/yearly values → inspect Recommendations for personalized observations and general guidance → inspect Consumer Prediction and its history prerequisite.

### Estimate a future bill

Open Future Bill Estimates → review predicted consumption → enter the bill rate and optional charges → review the approximate total and assumptions.

### Ask the assistant

Open WattWise Assistant → choose whether to include the latest confirmed bill or sanitized history → ask a question → review an answer grounded in allowed data. Opening the panel alone sends no request.

## Feature requirements

| Feature | User outcome |
|---|---|
| Dashboard | See saved-bill count, latest available usage/amount/period, and trends for selected connection. |
| Bill Management | Read, review, calculate, save, search, compare, and delete confirmed bills. |
| Connections | Maintain connections and typed identifiers; match and assign unassigned bills. |
| Analyze | Review observed usage, bill trends, yearly summaries, and missing periods. |
| Recommendations | Read deterministic observations and clearly labeled general suggestions. |
| Consumer Prediction | See a deterministic next-period consumption estimate or why history is insufficient. |
| Future Bill Estimates | Calculate an explicitly approximate bill from prediction and user inputs. |
| Assistant | Ask electricity questions with optional, consented confirmed context. |
| PDF report | Download an on-demand report for a saved bill. |

## Product rules and non-goals

- OCR output is provisional until confirmed; only confirmed allowlisted values are saved.
- Missing/unconfirmed values are unavailable, not zero.
- Estimates are approximate. No trained ML model or tariff engine is present.
- General advice is not household-specific evidence.
- Never invent tariff, fee, usage, appliance, or provider facts.
- No authentication, cloud sync, utility login, automatic import, payment, or persistent assistant history is currently provided.

## Success criteria

No numeric business targets or product telemetry are currently defined. Acceptance is based on successful user journeys, connection-scoped data, understandable empty/insufficient-history states, responsive layouts without page-level horizontal overflow, and passing repository checks.
