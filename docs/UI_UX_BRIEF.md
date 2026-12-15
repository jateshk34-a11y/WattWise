# WattWise UI/UX Brief

**Status:** Description of the current React interface
**Implementation references:** `frontend/src/App.jsx`, `frontend/src/components/`, `frontend/src/context/ConnectionContext.jsx`, and `frontend/src/styles/main.css`

## Design principles and visual identity

The existing interface prioritizes quick scanning of bill facts, explicit confirmation, and clear separation between entered, saved, observed, and estimated values. Its visual treatment uses a dark navy left sidebar, a light cool-gray application background, white cards, blue primary controls, and a gold active-navigation/tab accent. DM Sans is the base UI font; Manrope is used for stronger display and numeric headings where configured. Cards, table borders, quiet helper text, and compact labels provide the current information hierarchy.

Keep status understandable from text and labels as well as color. Do not present OCR suggestions as confirmed values or predictions as guaranteed outcomes. Preserve the existing card/grid layout, spacing, and contained table scrolling rather than introducing a different visual system.

## Navigation and page structure

The shared shell contains:

- **Dashboard** (`/`)
- **Bill Management** (`/bills`)
- **Connections** (`/connections`)
- **Insights** (`/insights`)
- **PDF reports** (`/reports`)

A top bar contains a global active-connection selector and local-workspace status. The assistant opens from a floating “Ask WattWise” launcher and overlays the current page. The page route remains the main navigation mechanism.

Bill Management is one page whose current implementation stacks the reader, calculator, saved history, and comparison sections vertically. It does not currently expose four reader/calculator/history/compare subtabs. Insights is a distinct page with four in-page tabs: Analytics, Recommendations, Consumption prediction, and Future bill estimate. The active tab uses bold blue text with a gold underline.

## Dashboard layout

The Dashboard begins with a page title and an Add a bill action. Four KPI cards show saved bill count, latest bill amount, latest usage, and latest billing period. Below them, a two-column layout places an observed consumption trend chart beside a recent-bills table with a link into bill history. The summary is connection-scoped; the interface asks the user to select a connection to view an individual summary. Empty data and API connection errors have explicit text states.

![Reviewed WattWise dashboard screenshot](../submission/screenshots/wattwise_dashboard.png)

## Bill Management layout

The Bill Management page starts with a title and a short description, then presents these cards in page order:

1. **Read a bill:** file picker for PDF/JPG/JPEG/PNG, upload limit guidance, extract action, editable extraction fields, warnings, and expandable extracted text. After extraction, the user confirms an identifier, selects or creates a connection, and confirms save. Identifier match suggestions, mismatches, and conflicting account/contract values have explicit review states.
2. **Bill calculator:** number inputs for kWh, rate, fixed charges, taxes, and adjustments; a result breakdown; and a save action when a connection is selected.
3. **Saved bill history:** search/filter controls, bill rows, and record actions. Table overflow is kept inside the table wrapper.
4. **Compare bills:** choose two saved bills, submit comparison, inspect available differences, and view a usage chart. Missing charge values are represented as unavailable.

A selected connection change reloads history and clears any selected comparison pair/result. Inputs and locally held results remain in component state while the page stays mounted.

## Connection management

The Connections page pairs a connection form with the existing connection list. Fields include a recognizable name, optional consumer/account/contract identifiers, and an optional typed identifier. Cards show masked identifier values, bill counts, latest billing month, and available latest amount. Actions open details, edit a connection, or request deletion confirmation. The detail view lists assigned bills and supports moving one to another connection. A separate unassigned-bills table lets a user select a connection and assign legacy records. Deleting a connection requires confirmation and keeps its bills as unassigned.

## AI Assistant interface

The floating launcher opens a compact, fixed conversation panel with a title, close control, scrollable message log, separate saved-history and confirmed-bill consent checkboxes, a text area, send control, and a clear-conversation action. Opening the panel alone sends no API request. A user message triggers the request; responses are Markdown-rendered and show a routing badge with Supervisor, selected specialist, tools actually executed, and workflow status when returned. Errors are shown in the panel. Clear asks the backend to delete checkpoint memory for the current thread and then rotates the browser's UUID v4 thread ID.

The panel is constrained to the viewport and is nearly full width on narrow screens. The log scrolls independently; long assistant text wraps, and Markdown tables can scroll in their own wrapper. Consent text should remain adjacent to its control and visually separate from message content.

![Reviewed WattWise assistant screenshot](../submission/screenshots/wattwise_assistant.png)

The application also has reviewed screenshots of each agent, tool metadata, and same-thread continuation:

- [Bill Analysis Agent routing](../submission/screenshots/bill_analysis_agent.png)
- [Energy Insights Agent routing](../submission/screenshots/energy_insights_agent.png)
- [Actual tool execution metadata](../submission/screenshots/tool_execution.png)
- [Same-thread conversation continuation](../submission/screenshots/conversation_memory.png)

## Charts and data visualization

Recharts `AreaChart` visualizes observed kWh by billing period; `BarChart` visualizes saved bill amounts. Axes, grid lines, and hover tooltips label series. The dashboard labels its trend as observed saved usage. Insights separately displays monthly usage, bill amount, yearly observed values and missing periods. Comparison displays a selected-bill usage chart and difference rows. Keep missing observations distinct from zero values, preserve units and billing periods, and avoid suggesting that a chart fills gaps in source data.

## Responsive behavior

- At wide widths, the sidebar stays fixed on the left, the main content occupies the remaining width, KPI cards use four columns, and two-column cards sit side by side.
- At intermediate widths, the sidebar and content padding shrink, KPI cards reduce to two columns, form grids reduce columns, and paired cards stack.
- At widths up to 650 px, the sidebar becomes a top block and navigation links form a horizontally scrollable row. The main content becomes full width, KPI cards stay in two columns, form fields stack, connection cards stack, and chat controls move closer to viewport edges.
- The layout has a 320 px minimum body width. Long text wraps; data tables use local horizontal scrolling instead of requiring the entire page to scroll sideways.

## Accessibility and readable hierarchy

- Preserve semantic page headings, labeled form controls, the named connection selector, and accessible names for the assistant launch/close controls.
- Keep inputs keyboard-operable with visible focus styling; keep button, link, and checkbox targets distinct.
- Use meaningful text for active navigation and tabs in addition to their gold/blue styling.
- Retain readable contrast between dark sidebar text, light cards, labels, and primary controls; keep secondary helper text legible.
- Keep loading feedback announced through the existing `role="status"` and `aria-live` region.
- Do not rely on chart color alone to explain a measure: keep titles, units, billing periods, and nearby tabular summaries where the current page provides them.
- Ensure the assistant conversation can scroll without hiding consent controls or the message form, and keep long Markdown/table content inside its bounded region.

## Important interactions and error states

- **Upload:** unsupported, oversized, damaged, or unreadable files produce an error; extraction may return warnings or missing fields. Users can inspect raw extracted text and edit candidates.
- **Confirm/assign:** missing confirmation, missing connection, identifier mismatch, conflicting account/contract identifiers, duplicate billing period, or invalid required values block save and show a message.
- **Load history:** API failure shows a notice; empty history explains that there are no saved records. Comparison requires two selections and a connection.
- **Connections:** API errors appear in a notice; delete uses a browser confirmation; assigning a bill without a selected destination is disabled.
- **Insights:** when no connection is selected, the page prompts selection and does not calculate a combined connection prediction. Insufficient or nonconsecutive history is described instead of presenting a predicted value.
- **Assistant:** bill and history context are opted into separately. A missing backend/model configuration, request error, or inability to clear thread memory is surfaced in the panel. Do not silently switch consent on.
- **Reports:** loading, unavailable report lists, and an empty saved-bill state are shown; each available report is generated locally when the user downloads it.

## Implemented user journeys

### Upload, review, confirm, save

```mermaid
flowchart TD
  A[Choose supported bill file] --> B[Extract values through backend]
  B --> C{Readable and valid?}
  C -- No --> D[Show error or extraction warnings]
  C -- Yes --> E[Review/edit candidates and optional OCR text]
  E --> F[Confirm bill identifier]
  F --> G[Select or create connection]
  G --> H{Identifier and record validation pass?}
  H -- No --> I[Show message; keep review context]
  H -- Yes --> J[Save confirmed fields to bill history]
```

### Select a connection, review history, compare

```mermaid
flowchart LR
  A[Choose connection in shared selector] --> B[Bill Management loads scoped bill records]
  B --> C[Search or review saved history]
  C --> D[Select two records]
  D --> E[POST /api/bills/compare]
  E --> F[Show available differences and usage chart]
```

### Review insights and estimate

```mermaid
flowchart TD
  A[Select one connection] --> B[Insights loads analytics, recommendations, and consumption prediction]
  B --> C{Choose Insights tab}
  C --> D[Analytics: observed monthly/yearly values and missing periods]
  C --> E[Recommendations: personal observations plus general suggestions]
  C --> F[Prediction: latest three consecutive confirmed months required]
  C --> G[Future bill estimate]
  G --> H[Enter user-provided rate and optional charges]
  H --> I[Show explicitly labeled estimate and assumptions]
```
