# WattWise Product Requirements

**Status:** Current product baseline based on the repository implementation.

## Product summary

WattWise is a local-first electricity bill and usage workspace. People can extract candidate bill fields, review and confirm them, organize saved bills by connection, inspect history and analytics, calculate and compare values, download reports, and optionally ask a consent-controlled assistant. A React + Vite frontend calls FastAPI; SQLite stores bill history and separate assistant checkpoints.

## Problem statement

Electricity bills contain periods, identifiers, usage, and charge values that can be difficult to transcribe and compare over time, especially when a person manages several connections. WattWise provides a structured place to review extraction candidates, save confirmed values, and understand observed history without treating OCR suggestions or estimates as authoritative.

## Product goals and scope

### Goals

1. Make bill capture, review, correction, and finding saved records straightforward.
2. Keep bills separated by selected connection.
3. Distinguish confirmed records, missing data, observed analysis, general suggestions, and estimates.
4. Use deterministic Python services for calculations and analysis.
5. Let users control which bill/history context is shared with assistant tools.

### In scope

- Local extraction of PDF, JPG/JPEG, and PNG bills within the backend validation limits.
- Editable OCR candidates, extracted-text review, user confirmation, and saving confirmed values.
- Multiple named connections, typed identifiers, identifier matching, and assignment of unassigned bills.
- Bill calculations, saved history, comparisons, analytics, recommendations, consumption predictions, and future bill estimates.
- On-demand PDF report generation for saved bills.
- Optional LangGraph Supervisor, Bill Analysis Agent, Energy Insights Agent, LangChain tools, consent controls, and SQLite conversation checkpoints.

### Out of scope

- Utility login, automatic bill import, payments, official tariff lookup, authentication, or cloud sync.
- Guaranteed predictions or future payable amounts.
- Assuming missing OCR values, taxes, rates, provider rules, or bill data.

## Target users

- Individuals who want to retain and review their electricity bills and usage over time.
- Household organizers who need separate records for multiple named connections.

These are usage contexts, not authenticated account roles. No user login or role system is implemented.

## Core features

1. **Bill reader:** Upload a supported file; backend validation and local PDF/OCR processing return editable candidate fields, confidence/verification information, and warnings.
2. **Review and confirmation:** Inspect extracted text, edit candidates, confirm the required identifier, select or create a connection, and save confirmed values.
3. **Connections and history:** Create/edit/select connections and typed identifiers; view or assign unassigned bills; search and manage saved history.
4. **Bill calculation and comparison:** Calculate using supplied usage/rate/charge inputs; compare two saved bills and show available differences.
5. **Usage analytics and recommendations:** Display observed trends, missing periods, yearly summaries, rule-based personal observations, and separately labeled general suggestions.
6. **Consumption and future bill estimates:** Estimate kWh from the latest three consecutive confirmed periods; calculate a possible future amount using a user-provided rate and optional charges.
7. **PDF reports:** Generate a report for an available saved bill on demand.
8. **AI assistant:** Route questions through a LangGraph Supervisor to Bill Analysis or Energy Insights; bound tools call existing services. The UI displays selected agent and actual tool metadata. Separate controls govern bill-detail and history consent; a SQLite checkpointer retains graph state by UUID v4 thread ID until cleared.

## User stories and acceptance criteria

### Capture and confirm a bill

**As a bill manager, I want to edit extracted values so I can verify the record before saving it.**

- A supported, valid upload returns candidate values and any warnings or extracted text.
- The user can edit candidates and must confirm the identifier before assigning the bill.
- Missing/invalid required data, identifier conflicts, and duplicate periods show an error and do not imply that a save succeeded.
- A successful save appears in the selected connection's history.

### Organize several connections

**As a household organizer, I want to keep each connection's bill history separate.**

- The shared connection selector changes the context used across Dashboard, Bill Management, Insights, Reports, and assistant requests.
- Existing connection actions include create, edit, view, identifier matching, bill assignment, and explicit deletion confirmation.
- Deleting a connection leaves its bills unassigned rather than deleting the records.

### Compare bills and understand usage

**As a bill manager, I want to compare saved values and inspect observed trends.**

- Comparison requires two saved bills in a connection scope.
- Only values returned by the comparison service are displayed; unavailable values are not presented as zero.
- Analytics identify observed periods and missing history.
- Recommendations separate personal observations from general suggestions.

### Review a future estimate

**As a bill manager, I want to see the inputs and limits behind an estimate.**

- Consumption estimation requires the latest three consecutive confirmed periods and reports when they are unavailable.
- Future amount estimation requires a user-supplied rate; optional charges are entered explicitly.
- Results are called estimates and are not described as guaranteed or official provider bills.

### Ask the assistant with consent

**As a user, I want to choose whether saved bill details or history are available to the assistant.**

- Opening the panel sends no request; submitting a message does.
- Bill details and saved history have separate consent controls; history tools also require a selected connection.
- The response displays the agent and actual tools when returned by the API.
- Follow-up requests use the same UUID v4 thread ID; Clear requests deletion of the checkpoint for that thread.
- A bill/history answer is not presented as verified when relevant tool execution is missing.

## Functional requirements

- **FR-1 Upload:** Accept validated PDF/JPG/JPEG/PNG files. Current limits: 10 MB, 20 PDF pages, 25 million image pixels.
- **FR-2 Extract and review:** Return candidate fields, confidence/verification information, warnings, and extracted text where available; keep values editable until the user confirms.
- **FR-3 Save:** Validate billing period, numeric values, required fields, connection assignment, confirmation status, and duplicate periods before saving.
- **FR-4 Connections:** Create, list, match, view, update, delete, and assign through the implemented API routes; retain bills as unassigned after connection deletion.
- **FR-5 Bill operations:** List/search, retrieve, delete, calculate, and compare saved bill records using backend validation/services.
- **FR-6 Analytics and recommendations:** Report observed usage/bill summaries and missing periods; separate implemented personalized observations from general tips.
- **FR-7 Predictions:** Use the arithmetic mean of the latest three consecutive confirmed monthly usages; return an insufficient-history status when needed.
- **FR-8 Future estimates:** Use predicted usage and user-provided rate/optional charges; state assumptions and never imply an official tariff calculation.
- **FR-9 Reports:** Generate PDF bytes on demand from validated saved bill data and return them for download.
- **FR-10 Assistant:** Validate question, thread, connection and scope; apply consent; select a specialist; collect answer, actual executed tools, status, and safe errors.
- **FR-11 Memory:** Persist graph state in a separate local SQLite checkpointer keyed by UUID v4 thread; expose thread deletion.

## Non-functional requirements

- **Local processing/storage:** Uploaded files are processed by the local backend. Confirmed bill data and assistant checkpoints use separate SQLite files by default.
- **Data integrity:** Pydantic schemas and domain services validate bill periods, finite numeric values, connection identifiers, and confirmed data.
- **Clarity:** Label observed/saved data and estimates. Missing values and periods must not be represented as zero observations.
- **Responsive use:** The existing UI has a 320 px minimum body width and adapts grids/navigation at configured breakpoints.
- **Maintainability:** Keep deterministic calculations and analytics in Python services; assistant tools call those services rather than inventing numeric results.
- **Configuration:** Model-backed assistant calls require the local Groq integration configuration. Do not expose secret values in source or documentation.

## Privacy and consent

- The assistant has separate opt-ins for confirmed bill details and saved history.
- Confirmed bill context is allowlisted and connection/history tools require the applicable consent and scope.
- The React client does not send raw uploaded OCR text as bill context.
- Assistant questions are sanitized for common identifiers before entering persistent graph state.
- SQLite persistence is local by default but is not encryption, authentication, or cloud access control.
- Clearing an assistant thread deletes its checkpoint; it does not delete bill records.

## Limitations and assumptions

- OCR accuracy and field coverage vary by layout and legibility; the user must review and confirm values.
- The predictor is a deterministic three-month mean, not a trained model or guarantee of future usage.
- Future bill calculations rely on supplied inputs and do not provide official tariffs, tax treatment, utility rules, or guaranteed amounts.
- Recommendations are limited to coded history rules and general suggestions; they do not infer appliances or causes.
- The active `/api/assistant/chat` route passes `calculation_inputs=None`. Although a conditional `calculate_submitted_values` tool exists, it is not bound through this endpoint.
- `AssistantRequest` declares some calculation/historical context fields not currently forwarded by the route; documented behavior follows the active route.
- No numeric business targets or product telemetry are implemented.

## User flows

### Upload, review, confirm, save

```mermaid
flowchart TD
  A[Choose PDF or image] --> B[POST /api/bills/read]
  B --> C{Supported, within limits, readable?}
  C -- No --> D[Show upload or extraction error]
  C -- Yes --> E[Review and edit candidates/warnings]
  E --> F[Confirm bill identifier]
  F --> G[Select or create connection]
  G --> H{Required values and assignment valid?}
  H -- No --> I[Show validation or mismatch message]
  H -- Yes --> J[POST /api/bills with confirmed fields]
  J --> K[Save record in SQLite history]
```

### Assistant request

```mermaid
sequenceDiagram
  actor User
  participant UI as React Assistant
  participant API as FastAPI
  participant Graph as LangGraph Supervisor
  participant Agent as Selected specialist
  participant Tool as LangChain tool
  participant Service as WattWise service
  participant Store as Bill/checkpoint SQLite
  User->>UI: Submit question and consent choices
  UI->>API: POST /api/assistant/chat with thread and connection
  API->>API: Validate scope and sanitize consented bill fields
  API->>Graph: Execute with UUID v4 thread_id
  Graph->>Store: Restore checkpoint
  Graph->>Graph: Structured routing decision
  Graph->>Agent: Bill Analysis or Energy Insights
  Agent->>Tool: Invoke a relevant bound tool
  Tool->>Service: Call deterministic service
  Service->>Store: Read saved records when required
  Store-->>Service: Confirmed records
  Service-->>Tool: Result
  Tool-->>Agent: Tool observation
  Agent-->>Graph: Response messages
  Graph->>Store: Persist updated checkpoint
  Graph-->>API: Answer, agent, actual tools, status
  API-->>UI: AssistantResponse JSON
  UI-->>User: Render response and routing metadata
```
