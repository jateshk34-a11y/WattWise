# WattWise Product Requirements Document

**Status:** Product requirements grounded in the current repository implementation
**Product:** WattWise local electricity bill management and energy insights

## 1. Product overview

WattWise is a local-first web application for capturing electricity bill data, organizing confirmed records by connection, reviewing past usage, and exploring deterministic analysis. A React 18 and Vite frontend uses a FastAPI and Pydantic backend. SQLite stores connection and confirmed bill history. An optional Groq-backed LangGraph assistant routes user questions to a Bill Analysis Agent or Energy Insights Agent and can call existing WattWise services through LangChain tools.

Uploaded bills are processed by the backend reader/OCR service. Extracted fields remain suggestions until reviewed and confirmed. Predictions and future bill calculations are estimates, not promises or official utility results.

## 2. Problem statement

Electricity bills contain periods, identifiers, usage, and charge details that are difficult to review and compare over time, particularly when a person manages more than one connection. Manual transcription can also introduce errors. WattWise provides a place to review extracted candidates, correct them, save confirmed records, and inspect observed history without treating OCR or estimates as authoritative.

## 3. Product goals and scope

### Goals

- Reduce repeated manual entry by extracting candidate fields from supported bill files.
- Keep saved records tied to an explicitly selected electricity connection.
- Make confirmed values, missing history, analysis, and estimates distinguishable.
- Provide transparent calculations and comparisons using user-entered or saved inputs.
- Let users choose whether confirmed bill details or saved history are shared with the assistant.
- Keep the core UI usable on desktop and narrow mobile screens.

### In scope

- Local bill upload and extraction for PDF, JPG/JPEG, and PNG within backend validation limits.
- User review, correction, confirmation, and saving of bill values.
- Multiple named connections and typed connection identifiers.
- Bill calculation, history search, bill comparison, analytics, recommendations, and consumption estimates.
- Locally generated PDF reports for saved bills.
- Optional conversational assistant, two specialist agents, request-scoped consent, and persistent local thread checkpoints.

### Out of scope

- Utility-provider account access, automatic bill retrieval, payments, or official tariff lookup.
- Authentication, multi-user authorization, cloud sync, or a hosted service guarantee.
- Guaranteed consumption predictions or guaranteed future payable amounts.
- Replacing the user's review of OCR output or inventing missing taxes, rates, and billing rules.

## 4. Target users

- People who want to keep and review their own electricity bills and usage over time.
- Household organizers who keep records for multiple named electricity connections.

The application has no implemented role or account system; these are usage contexts, not authenticated user roles.

## 5. Core features

1. **Bill reader:** Upload a PDF/image; backend validation and local text/OCR extraction return candidate fields, confidence/status information, and warnings. Users can inspect extracted text and edit candidates.
2. **Confirmation and save:** User confirms the relevant connection identifier, selects or creates a connection, reviews field values, and saves the bill. The backend accepts confirmed field structures and stores allowlisted bill values.
3. **Connections and history:** Create, edit, select, and delete named connections; keep typed identifiers; inspect or assign unassigned bills; list/search saved bill records for the selected connection.
4. **Calculation and comparison:** Calculate a bill from supplied kWh, rate, fixed charges, taxes, and adjustments. Compare two selected saved bills and show available usage/charge differences. Missing values remain unavailable.
5. **Analytics and recommendations:** Review saved usage and bill trends, missing periods, yearly summaries, personalized observations from consecutive saved periods, and separately labeled general suggestions.
6. **Consumption prediction and future estimate:** Estimate next-period kWh using the latest three consecutive confirmed months. An optional future bill estimate uses that prediction and a user-provided rate plus optional user-provided charges.
7. **PDF reports:** Generate and download a report for an available saved bill.
8. **Assistant:** Send questions through `/api/assistant/chat`; a Supervisor selects either the Bill Analysis Agent or Energy Insights Agent. Agents can call tools bound to existing backend services. The UI displays routing/tool metadata and offers separate bill/history consent controls. A SQLite LangGraph checkpointer retains conversation state by UUID v4 thread until cleared.

## 6. User stories and acceptance criteria

### US-1: Review an uploaded bill

**As a bill manager, I want to extract and correct bill fields so that I can save a reviewed record.**

Acceptance criteria:

- The upload accepts supported PDF/JPG/JPEG/PNG files that pass type, size, and content validation.
- Extraction results are presented as editable candidate fields with any warnings; extracted text can be opened for manual review.
- A bill is not saved as confirmed merely because OCR returned a value.
- The user confirms the connection identifier and selects or creates a connection before assigning the bill.
- A successful save appears in that connection's bill history; validation, duplicate, and API errors are shown without implying success.

### US-2: Keep bills separate by connection

**As a household organizer, I want to select among named connections and see their own saved records.**

Acceptance criteria:

- The shared connection selector changes the context used by Dashboard, Bill Management, Insights, Reports, and Assistant requests.
- The Connections screen supports create, edit, details, identifier management, assignment of unassigned bills, and explicit delete confirmation.
- Deleting a connection does not delete its bill records; they remain unassigned.

### US-3: Calculate a bill from supplied values

**As a bill manager, I want a calculation based on values I enter.**

Acceptance criteria:

- The calculator submits kWh, per-unit rate, fixed charges, taxes, and adjustments to the backend calculation endpoint.
- Invalid numeric inputs produce an error; the UI does not imply an official provider tariff was used.
- A calculated bill can be saved to a selected connection after the user provides a billing month.

### US-4: Compare saved months

**As a bill manager, I want to compare two bills from one connection.**

Acceptance criteria:

- The user must select exactly two saved records and a connection before comparison.
- The API validates the pair and returns calculated differences only for available values.
- The result includes a usage comparison chart; unavailable amounts are labeled unavailable rather than zero.

### US-5: Understand usage and estimates

**As a bill manager, I want to see my saved usage patterns and understand the limits of predictions.**

Acceptance criteria:

- Insights are scoped to a selected connection; the interface does not combine multiple connections into a prediction.
- Analytics identify observed records, missing periods, and partial yearly totals.
- Recommendations distinguish personalized observations from general suggestions.
- Consumption prediction requires at least three consecutive saved months and explains when history is insufficient.
- A future bill estimate requires a user-entered rate, labels its result as an estimate, and states its assumptions.

### US-6: Ask a consent-controlled assistant

**As a user, I want to ask a question and control which saved bill context is shared.**

Acceptance criteria:

- Opening the assistant does not send a request; sending a nonblank message does.
- Bill details and saved history have separate consent controls; applicable bill context is allowlisted and history access is gated by consent and connection scope.
- The response shows the selected agent, actual executed tools, workflow status, and answer when returned.
- Further messages reuse the UUID v4 thread; Clear requests backend checkpoint deletion and starts a new thread ID.
- If a required tool does not run or relevant data is unavailable, the assistant does not present a personalized result as verified.

## 7. Functional requirements

- **FR-1 Upload validation:** Accept only PDF, JPG/JPEG, or PNG with valid file signatures and readable content. Current reader limits are 10 MB per upload, 20 PDF pages, and 25 million image pixels; users must follow backend validation messages.
- **FR-2 Extraction:** Return field candidates and extraction warnings for user review. Extraction is not equivalent to confirmation.
- **FR-3 Confirmed storage:** Save records only from user-confirmed fields and enforce billing period, numeric, duplicate-period, and connection constraints through backend validation.
- **FR-4 Connections:** Maintain connection records and typed identifiers; list, match, update, delete, retrieve details, and assign bills through existing API endpoints.
- **FR-5 Bill tools:** Provide calculation, listing/search, save, detail, delete, assignment, and two-bill comparison actions.
- **FR-6 Analytics:** Return observed monthly/yearly summaries, trend series, missing periods, and connection-scoped metrics from saved records.
- **FR-7 Recommendations:** Return personalized observations only when supported by the required consecutive saved periods, plus clearly separated general suggestions.
- **FR-8 Estimates:** Predict usage from the three latest consecutive saved months; calculate a future amount only using the supplied rate and optional charges. Explain insufficiency and reliability limitations.
- **FR-9 Reports:** Generate downloadable PDF report content from validated, confirmed, allowlisted bill data.
- **FR-10 Assistant:** Validate request question and UUID v4 thread ID, validate connection scope, apply consent checks, route to one specialist, collect actual tool names and answer/status, and return an `AssistantResponse`.
- **FR-11 Conversation memory:** Persist LangGraph state in a local SQLite checkpointer keyed by `thread_id`; allow a thread to be cleared. The browser stores the current thread ID in session storage.
- **FR-12 UI states:** Show loading, empty, success, validation, and API failure states where implemented; preserve local table scrolling and narrow-screen layouts.

## 8. Non-functional requirements

- **Local processing and storage:** Bill extraction is performed by local backend services. Confirmed records and assistant checkpoints are separate SQLite stores by default.
- **Data integrity:** Use backend Pydantic/service validation for bill periods, numeric values, connection IDs, identifiers, and confirmed-field status. Do not silently treat missing bill values as zero.
- **Clarity:** Label usage analytics as based on saved/observed records, separate general advice from personalized observations, and identify predictions/financial outputs as estimates.
- **Responsive design:** Support a minimum 320 px viewport; desktop uses a sidebar and content area, while narrow layouts make navigation horizontally scrollable and stack major grids/forms.
- **Maintainability:** Keep deterministic calculations and analysis in backend services; assistant tools bind to those services rather than replacing the calculation logic with model arithmetic.
- **Availability/configuration:** The model-backed assistant depends on local configuration for the Groq integration. Other supported local app functions remain API-dependent; the README documents local startup configuration.

## 9. Privacy and consent requirements

- The user must explicitly enable bill-detail or saved-history consent in the assistant before those categories are used for a request.
- Bill tools receive only selected confirmed bill fields; raw OCR text and bill identifiers are not supplied as assistant bill facts.
- Saved-history tools require both history consent and a selected connection.
- The assistant sanitizes common identifiers from user questions before storing them in graph conversation state.
- Connection identifiers are masked in relevant UI summaries, but bill contents and database files remain local application data and should be protected by the device owner.
- Local SQLite storage is not encryption or account-level access control. Do not describe the application as encrypted, authenticated, or cloud-backed.
- Clearing conversation sends a request to delete checkpoints for that thread; it does not delete bills.

## 10. Limitations and assumptions

- OCR quality depends on document legibility, layout, installed OCR/PDF dependencies, and available text. Users must verify every value before saving.
- Supported extraction uploads have backend validation limits; this is not universal bill-provider recognition.
- The consumption predictor is deterministic: arithmetic mean of the latest three consecutive confirmed months. It is an estimate, not a guarantee.
- Future bill amounts require user-supplied rates/charges and do not reproduce official provider rules, tariff schedules, taxes, or adjustments.
- Recommendations are rule-based and use saved history; general suggestions are not personalized evidence.
- The assistant is optional and model-backed. Model output can be incomplete; relevant factual claims should be grounded in successful tool results, and unavailable facts must be stated as unavailable.
- The API schema declares some contextual fields beyond those currently forwarded by the chat route. Product behavior is the active route implementation, not every schema field.
- This PRD describes current repository behavior; it does not promise deployment, telemetry, service-level availability, authentication, or a formal regulatory/compliance certification.

## User flows

### Bill upload, review, confirm, save

```mermaid
flowchart TD
  A[Choose PDF or image] --> B[POST /api/bills/read]
  B --> C{File valid and readable?}
  C -- No --> D[Show upload or extraction error]
  C -- Yes --> E[Display candidate fields, warnings, and extracted text]
  E --> F[User reviews and edits values]
  F --> G[Confirm connection identifier]
  G --> H[Select or create connection]
  H --> I{Assignment checks pass?}
  I -- No --> J[Show mismatch or validation message]
  I -- Yes --> K[POST /api/bills with confirmed fields]
  K --> L[Save to local SQLite history]
```

### Assistant request, routing, tool use, response

```mermaid
sequenceDiagram
  actor User
  participant UI as React Assistant
  participant API as FastAPI /api/assistant/chat
  participant Graph as LangGraph Supervisor
  participant Agent as Selected specialist
  participant Tool as Bound LangChain tool
  participant Service as WattWise service
  participant DB as SQLite stores
  User->>UI: Send question and consent choices
  UI->>API: POST question, thread_id, selected connection, consent
  API->>API: Validate schema, connection, scope, and allowed bill fields
  API->>Graph: execute_assistant_request
  Graph->>DB: Restore checkpoint by UUID v4 thread_id
  Graph->>Graph: Structured route decision
  Graph->>Agent: Bill Analysis or Energy Insights
  Agent->>Tool: Invoke relevant bound tool
  Tool->>Service: Call deterministic service with validated inputs
  Service->>DB: Read saved bill records when needed
  DB-->>Service: Confirmed records
  Service-->>Tool: Calculated or analyzed result
  Tool-->>Agent: Tool result
  Agent-->>Graph: Agent messages and answer
  Graph->>DB: Persist updated checkpoint for same thread
  Graph-->>API: Answer, selected agent, actual tools, status
  API-->>UI: AssistantResponse JSON
  UI-->>User: Render answer and routing/tool metadata
```
