# WattWise Technical Requirement Document

**Status:** As-built baseline. This document describes current repository behavior, not unimplemented promises.

## Purpose and scope

WattWise is a local-first electricity-bill workspace. The primary interface is React 18 + Vite. A FastAPI service validates requests and calls Python domain services. SQLite stores connections and confirmed bills. Local OCR processes bill images/PDFs. A request-scoped LangGraph workflow provides optional AI assistance.

Included capabilities: connection management; local bill OCR followed by human review; bill calculation, history, search, comparison, deletion, and assignment; dashboard and analytics; recommendations; deterministic consumption prediction; future bill estimate; on-demand PDF report; optional assistant.

Excluded: utility account integrations, automatic bill retrieval/payment, cloud synchronization, authentication/multi-user access, tariff lookup, trained ML prediction, transcript browsing/search, storing source uploads, and retaining generated reports.

## Runtime requirements

| Area | As-built requirement |
|---|---|
| Client | React 18, React Router, Vite, Recharts. |
| API | Python FastAPI, Pydantic v2; JSON, multipart uploads, PDF streaming. |
| Database | SQLite, default `backend/data/bill_history.sqlite3`; `WATTWISE_DATABASE_PATH` overrides. |
| Development | Vite port 5173 proxies `/api` to FastAPI port 8001; `WATTWISE_API_URL` changes proxy target. |
| Uploads | PDF, JPG, JPEG, PNG, maximum 10 MiB. |
| Assistant | LangGraph StateGraph + LangChain/Groq integration; local credentials/configuration required. |
| Legacy UI | Optional Streamlit fallback under `backend/legacy_streamlit/`; same services/database. |

## Functional requirements

### FR-01 Connections

Users can create, list, view, update, match, and delete connections. Typed identifiers retain their displayed values and use normalized values for matching. Deleting a connection leaves its bill records and clears their connection reference.

### FR-02 Bill reading and confirmation

The API accepts local OCR uploads up to 10 MiB. It returns extracted candidate values with verification/confidence metadata. Users review/edit before save. Only fields marked `user_confirmed` and accepted by the storage allowlist are persisted as confirmed values.

### FR-03 Bill history and calculations

The calculator validates finite values; consumption, rate, fixed charges, and taxes are nonnegative while adjustments may be signed. History supports listing/filter, comparison, detail, confirmed deletion, and assigning unassigned records. Duplicate billing periods are prevented per assigned connection; cross-connection comparison is rejected.

### FR-04 Insights

Dashboard and analytics derive from confirmed saved records. Missing values are unavailable, not zero. Recommendations separate deterministic observations from general guidance. Consumption prediction is the arithmetic mean of the latest three consecutive confirmed monthly records and returns an insufficient-history explanation if those records are unavailable.

### FR-05 Estimates and reports

Future bill estimates use predicted consumption and a user-entered rate plus optional amounts. Blank optional amounts are excluded and identified as unsupplied; results are approximate. PDF reports are generated on demand and streamed without retention.

### FR-06 Assistant

Opening the assistant does not call the model. Conversation state is persisted in a separate SQLite LangGraph checkpointer, keyed by a UUID v4 thread ID, until the user clears that thread. The visible message list is held in React state and is not replayed from the checkpointer after a page reload. The user separately consents to including the latest confirmed bill or a sanitized history summary. Context is prepared server-side; raw uploads/OCR text are not passed to the assistant. Python services remain the source for calculation results.

## Quality and security requirements

- Responsive content must fit the area remaining after the sidebar; flex/grid children can shrink, long text wraps, and cards have consistent inner padding. Tables may scroll only inside a bounded table wrapper.
- Preserve the approved light palette and metric-card animation, plus reduced-motion behavior.
- Provide loading, empty, validation, and API error states without fabricated records.
- Validate at API and service boundaries; strict Pydantic models forbid unknown fields where configured.
- Keep the database local/configurable; compatibility migrations back up and preserve legacy rows.
- Do not commit `.env` or log model keys, raw uploads, or sensitive bill context.
- Require explicit confirmation for destructive actions and explicit consent for optional assistant context.

## Limitations

This is a local single-user workspace with no authentication boundary. OCR requires human verification. Prediction/recommendations depend on confirmed history. The assistant depends on local model configuration and provider availability. See `backend/README.md` for setup and test commands.
