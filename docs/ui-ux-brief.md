# WattWise UI/UX Brief

**Status:** Current React interface direction  
**Implementation:** `frontend/src/App.jsx`, `frontend/src/components/`, `frontend/src/styles/`

## Experience direction

Clear, dependable, data-focused. Preserve the approved light palette and restrained energy-green accent. Prioritize confirmed values, readable copy, and clear form actions over decorative effects.

## Visual tokens

| Token | Value | Use |
|---|---|---|
| Background | `#F5F7F9` | Page background. |
| Surface | `#FFFFFF` | Cards, form surfaces, panels. |
| Sidebar | `#263746` | Wide-screen navigation. |
| Primary | `#176B63` | Primary actions, selected navigation. |
| Heading | `#1D2935` | Titles and key text. |
| Body text | `#596775` | Supporting copy/labels. |
| Border | `#DFE5EA` | Separators and control/card borders. |
| Charts | Usage `#2878A8`; bill `#C58A3A`; previous `#84919D`; comparison `#39877B`; estimate `#7665A5`; alert `#C45C55` | Distinguish chart series/status. |

Use DM Sans for interface text and Manrope for display/value emphasis where available. Keep body copy, labels, tables, and buttons readable. Cards use consistent inner gutters (20px wide, 16px narrow). Long text and identifiers wrap; grid/flex children shrink.

## Shared application frame

- Desktop: expandable/collapsible sidebar, top bar with active connection selector and workspace status, centered page content, footer, and assistant launcher.
- Narrow screen: bottom navigation, full-width page area, and enough bottom space for navigation/assistant controls.
- Main content responds to actual width remaining after the sidebar. Do not rely on viewport-only breakpoints when the sidebar consumes space.
- Avoid page-level horizontal scrolling and clipped content. Tables can scroll inside a bounded table wrapper where needed.

## Page hierarchy

| Page | Information order |
|---|---|
| Dashboard | Page title/actions → metric cards → monthly usage and bill trend cards. |
| Bill Management | Page title → reader → calculator → saved history → comparison. |
| Connections | Page title → connection form/list → match and unassigned-bill workflows. |
| Analyze | Page title → history summary → metric cards → usage/bill charts → optional yearly table. |
| Recommendations | Page title → patterns/guidance → separated recommendation items. |
| Consumer Prediction | Page title → “Plan ahead” explanation → method and result/insufficient-history card. |
| Future Bill Estimates | Page title → breakdown/assumptions → input form → approximate result. |
| Assistant | Floating launcher → dialog panel with conversation, consent checkboxes, input, send, clear. |

## Interaction states

- Loading indicators/skeletons communicate pending work.
- Empty states explain what data is missing and the next user action.
- Validation errors sit beside relevant controls; retain safe inputs.
- Success messages confirm saves, assignments, and calculations.
- Destructive actions require confirmation.
- AI consent identifies data categories; no context is sent before opt-in.
- Estimates are labeled approximate, and missing values are not shown as observed zeroes.

## Responsive and accessibility guidance

- Stack charts/forms when the content column is narrow; reduce metric grid columns based on available width.
- Allow titles/actions to wrap. Apply `min-width:0` to grid/flex children and `overflow-wrap` to long text.
- Do not hide text to solve overflow. Keep table scrolling local to the table wrapper.
- Preserve keyboard focus indicators, semantic heading order, labeled inputs, and accessible names for icon-only controls.
- Do not convey status by color alone. Use text for confidence, alerts, estimates, and empty states.
- Preserve metric/count-up animations and reduced-motion support; motion must not block access to values.
