# WattWise UI/UX Brief

**Status:** As-built reference for the current React interface
**Implementation:** `frontend/src/App.jsx`, `frontend/src/components/`, `frontend/src/context/ConnectionContext.jsx`, `frontend/src/styles/main.css`

## Design principles and visual identity

The UI prioritizes scannable bill values, clear actions, and separation between extracted candidates, confirmed records, observed history, and estimates. `main.css` uses a dark navy sidebar, a light blue-gray page background, white cards, dark blue primary actions, and gold active-state accents. Key colors are background `#f4f7fc`, navy `#0b1736`, primary blue `#123b8a`, gold `#f5b82e`, and border `#e8edf5`. DM Sans is the base font; Manrope is used for selected headings and numeric emphasis.

The existing hierarchy is page title/description, card title/helper text, then labeled data or controls. Preserve clear labels, compact explanatory copy, and explicit unavailable/estimate status. This brief describes the current product UI rather than proposing new screens.

## Navigation and page structure

The shared shell provides Dashboard (`/`), Bill Management (`/bills`), Connections (`/connections`), Insights (`/insights`), and PDF reports (`/reports`). The desktop shell has a fixed left sidebar, top bar with active connection selector and local-workspace status, content area, footer, and a floating “Ask WattWise” launcher.

Bill Management currently stacks four sections vertically: Read a bill, Bill calculator, Saved bill history, and Compare bills. It does not currently have reader/calculator/history/compare subtabs. Insights is a separate page with local button tabs for Analytics, Recommendations, Consumption prediction, and Future bill estimate. The active Insights tab uses bold blue text and a gold underline.

## Dashboard layout

The Dashboard title includes an Add a bill action. Four KPI cards show saved bill count, latest available amount, latest usage, and billing period. Below, two cards show observed consumption trend and a recent-bills table with a link to bill history. Dashboard summary uses the selected connection and prompts selection for an individual summary. Loading, empty records, and API errors have text states. The dashboard does not currently have a monthly-comparison panel.

## Bill Management layout

The page displays these sections in order:

1. **Read a bill:** PDF/JPG/JPEG/PNG picker, 10 MB helper text, extraction action, editable candidate fields, warnings, expandable extracted text, connection selection/creation, identifier confirmation, and save action. Match suggestions and account/contract conflict warnings are part of this flow. Backend limits additionally include 20 PDF pages and 25 million image pixels.
2. **Bill calculator:** inputs for usage, per-unit rate, fixed charges, taxes, and adjustments; a result breakdown; save action when a connection is selected.
3. **Saved bill history:** connection-scoped list/search and bill actions. Wide tables scroll within `.table-wrap`.
4. **Compare bills:** select two saved bills, submit comparison, review available differences and provider warning when returned, and see a usage chart.

Changing the global selected connection reloads history and clears selected comparison records/result. Reader/calculator inputs and outputs are component state while the Bill Management component remains mounted.

## Connections

The Connections page pairs its add/edit form with a connection list. The form supports a name, optional consumer/account/contract identifiers, and an optional typed identifier. Connection cards show masked identifier values, bill count, latest billing month, and available latest amount. Actions show details, edit, or request delete confirmation. The details section supports moving a bill; a separate Unassigned bills table supports assignment. Deleting a connection requires confirmation and retains its bills as unassigned.

## Insights and visualization

Insights is scoped to one selected connection and has four tabs:

- **Analytics:** saved-month, average-observed-usage, and missing-period metrics; monthly usage and bill amount charts; yearly observed summaries when available.
- **Recommendations:** personalized observations and general suggestions shown as separate items with explanatory reasons/status.
- **Consumption prediction:** estimate from the latest three consecutive confirmed months, or an insufficient-history explanation.
- **Future bill estimate:** user-provided rate and optional charges, estimate breakdown, and assumptions.

With no selected connection, Insights prompts the user to choose one and does not calculate a combined prediction. Predictions and future amounts are estimates.

`Charts.jsx` uses Recharts `AreaChart` for usage and `BarChart` for saved bill amount, with axes, grid lines, and hover tooltips. Dashboard labels usage as observed saved data. Keep billing periods and units visible and distinguish missing periods from zero usage; do not imply gap filling.

## AI Assistant interface

A floating launcher opens a fixed conversation panel over the current page. The panel contains a heading/close control, scrollable message log, separate bill and history consent checkboxes, message input, send control, and clear-conversation action. Opening the panel sends no request. Answers are Markdown-rendered and show a routing badge with the selected specialist, actual executed tools, and workflow status when provided. Errors are shown inside the panel.

Clear requests backend deletion of the current checkpoint and rotates the browser's UUID v4 thread ID. The current visible chat messages are React state; the UI does not fetch/replay saved checkpoint messages after a new page state. On narrow screens the panel is constrained to the viewport; long text wraps and Markdown tables have their own horizontal scrolling region.

## Responsive behavior

- Desktop: fixed 248 px sidebar, main content in remaining space, four KPI columns, paired cards, and multi-column forms.
- At 1,000 px and below: sidebar/gutters shrink, KPI cards reduce to two columns, form grids reduce columns, and paired cards stack.
- At 650 px and below: sidebar becomes a top region, nav links scroll horizontally, content becomes full width, form fields stack, and chat controls move closer to viewport edges.
- Body minimum width is 320 px. Long text wraps; tables scroll locally instead of forcing page-wide horizontal overflow.

## Accessibility and feedback

- Keep semantic headings, labels associated with form fields, the named global connection selector, and accessible names on assistant open/close controls.
- Loading uses `role="status"` and `aria-live`; inputs and text areas receive focus border styling.
- Retain explanatory text for warnings, empty states, and estimates so color is not the only indicator.
- Keep chart titles, units, billing periods, table headings, and nearby numeric values clear. Do not claim screen-reader chart equivalence that the implementation does not provide.
- Insights tabs are current ordinary buttons, not a complete ARIA tablist with arrow-key handling.

## Important interactions and error states

- **Upload:** unsupported, oversized, malformed, or unreadable files produce errors. Extraction may return warnings or missing fields; the user can inspect text and edit candidates.
- **Save/assign:** missing identifier confirmation/connection, identifier mismatch, conflicting account/contract values, invalid required fields, and duplicate period block saving and show a message.
- **History/comparison:** loading/API errors and empty history have visible states. Compare requires two selected saved records and a connection.
- **Connections:** deletion uses browser confirmation; unassigned bills require a selected destination before assignment.
- **Insights:** no connection and insufficient/nonconsecutive prediction history are described instead of showing a combined or unsupported prediction.
- **Assistant:** bill/history consent remains off until explicitly enabled. Request errors and failure to clear thread memory are surfaced in the panel.
- **Reports:** loading, API error, and empty saved-bill states appear on the page; each available report is generated when downloaded.

## Implemented user journeys

### Upload, review, confirm, and save

```mermaid
flowchart TD
  A[Choose supported file] --> B[Extract through backend]
  B --> C{Valid and readable?}
  C -- No --> D[Show error or warnings]
  C -- Yes --> E[Review/edit candidates and extracted text]
  E --> F[Confirm bill identifier]
  F --> G[Select or create connection]
  G --> H{Record checks pass?}
  H -- No --> I[Show mismatch/validation message]
  H -- Yes --> J[Save confirmed fields to bill history]
```

### Select a connection, review history, compare

```mermaid
flowchart LR
  A[Choose connection in shared selector] --> B[Load scoped bill history]
  B --> C[Search/review saved bills]
  C --> D[Select two records]
  D --> E[POST /api/bills/compare]
  E --> F[Show available differences and usage chart]
```

### Review insights and estimate

```mermaid
flowchart TD
  A[Select one connection] --> B[Load analytics, recommendations, prediction]
  B --> C{Choose Insights tab}
  C --> D[Analytics: observed values and missing periods]
  C --> E[Recommendations: personal observations plus general tips]
  C --> F[Prediction: three consecutive confirmed months required]
  C --> G[Future bill estimate]
  G --> H[Enter rate and optional charges]
  H --> I[Show estimate and assumptions]
```
