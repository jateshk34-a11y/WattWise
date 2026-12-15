# WattWise Backend Schema

**Status:** As built  
**Storage:** SQLite initialized in `backend/services/bill_history.py`  
**Default:** `backend/data/bill_history.sqlite3`; override using `WATTWISE_DATABASE_PATH`.

## Entity relationship

```mermaid
erDiagram
  CONNECTIONS ||--o{ CONNECTION_IDENTIFIERS : has
  CONNECTIONS ||--o{ BILL_RECORDS : groups
  CONNECTIONS {
    integer id PK
    text connection_name
    text consumer_number
    text normalized_consumer_number UK
    text account_number
    text contract_number
    text primary_identifier_type
    text primary_identifier_value
    text created_at
    text updated_at
  }
  CONNECTION_IDENTIFIERS {
    integer id PK
    integer connection_id FK
    text identifier_type
    text identifier_value
    text normalized_value
    text provider_key
    text created_at
  }
  BILL_RECORDS {
    integer id PK
    text provider
    text billing_period
    real units_consumed_kwh
    real electricity_charges
    real fixed_charges
    real taxes
    real adjustments
    real total_payable
    text created_at
    integer connection_id FK
    text extra_fields_json
  }
```

## Tables

### `connections`

| Column | Type and rule | Description |
|---|---|---|
| `id` | Integer primary key, autoincrement | Connection ID. |
| `connection_name` | Text, required | User-facing label. |
| `consumer_number` | Text, required | Primary/legacy consumer number. |
| `normalized_consumer_number` | Text, required, unique | Normalized duplicate-detection value. |
| `account_number`, `contract_number` | Nullable text | Optional legacy identifiers. |
| `primary_identifier_type` | Required text, default `Consumer Number` | Designated primary identifier type. |
| `primary_identifier_value` | Nullable text | Display value for primary identifier; backfilled from consumer number if missing. |
| `created_at`, `updated_at` | Required text | ISO timestamps. |

### `connection_identifiers`

| Column | Type and rule | Description |
|---|---|---|
| `id` | Integer primary key, autoincrement | Identifier-row ID. |
| `connection_id` | Required FK to `connections(id)`, `ON DELETE CASCADE` | Owner. |
| `identifier_type`, `identifier_value`, `normalized_value` | Required text | Type, original display value, normalized matching value. |
| `provider_key` | Required text, default empty string | Provider-scoped matching key. |
| `created_at` | Required text | ISO timestamp. |
| Unique constraint | `(connection_id, provider_key, identifier_type, normalized_value)` | Avoid duplicate typed identifiers for the connection/provider. |

### `bill_records`

| Column | Type and rule | Description |
|---|---|---|
| `id` | Integer primary key, autoincrement | Bill ID. |
| `provider` | Nullable text | Confirmed provider if supplied. |
| `billing_period` | Required text | Validated billing period, normally `YYYY-MM`. |
| `units_consumed_kwh` | Required real, check `>= 0` | Confirmed consumption. |
| `electricity_charges`, `fixed_charges`, `taxes`, `total_payable` | Nullable real; check nonnegative when present | Confirmed amounts. |
| `adjustments` | Nullable real | Signed confirmed adjustment. |
| `created_at` | Required text | ISO timestamp. |
| `connection_id` | Nullable FK to connections, `ON DELETE SET NULL` | Owning connection; null supports unassigned/legacy bills. |
| `extra_fields_json` | Required text, default `{}` | JSON object for allowed optional confirmed details. |

Partial unique index `idx_bill_records_connection_period` covers `(connection_id, billing_period)` only where `connection_id IS NOT NULL`.

### Extra bill field allowlist

The storage allowlist is: `invoice_number`, `customer_number`, `meter_number`, `issue_date`, `reading_date`, `due_date`, `previous_meter_reading`, `current_meter_reading`, `additional_surcharge`, `surcharge_phl`, `electricity_duty`, `sales_tax`, `taxes_and_duties`, `outstanding_balance`, `previous_balance`, `other_charges`, `arrears`, `amount_due`, `amount_payable_before_due_date`, `amount_payable_after_due_date`, and `late_payment_surcharge`. Reader candidates outside this list are not persisted in bill history. Values need `verification_status = "user_confirmed"`.

## API request models

Defined in `backend/app/schemas/api.py`:

- `BillCalculationRequest`: finite nonnegative consumption/rate/fixed charges/taxes; finite signed adjustment; unknown fields forbidden.
- `ConfirmedField`: `value` plus `verification_status`.
- `SaveBillRequest`: required confirmed billing month and consumption; optional confirmed provider/charges/connection; allowlisted `extra_fields`; unknown fields forbidden.
- `ConnectionCreateRequest`: connection name (1–100 chars), optional consumer number (3–120 if supplied), optional account/contract values, up to 20 typed identifiers.
- `ConnectionUpdateRequest`: optional connection name/consumer/account/contract values with length validation.
- `ConnectionDeleteRequest`: confirmation boolean model; current route uses a query confirmation flag.
- `ConnectionAssignmentRequest`: positive connection ID.
- `CompareRequest`: positive previous/current bill IDs and optional positive connection ID.
- `EstimateRequest`: finite nonnegative rate, optional finite nonnegative fixed charges/taxes, optional finite signed adjustment.
- `AssistantRequest`: question, at most 20 messages, optional context fields/consent flags and connection ID. The graph creates trusted context server-side; client context payloads are not treated as trusted evidence.

## API routes

All routes use `/api` prefix.

| Method | Route | Method | Route |
|---|---|---|---|
| GET | `/health` | GET | `/dashboard` |
| POST | `/bills/read` | GET/POST | `/connections` |
| GET | `/connections/match` | GET | `/connections/unassigned-bills` |
| GET/PATCH/DELETE | `/connections/{id}` | GET | `/connections/{id}/bills` |
| GET | `/connections/{id}/analytics` | GET | `/connections/{id}/predictions/consumption` |
| POST | `/bills/calculate` | GET/POST | `/bills` |
| GET/DELETE | `/bills/{id}` | POST | `/bills/{id}/connection` |
| GET | `/analytics` | GET | `/recommendations` |
| POST | `/bills/compare` | POST | `/predictions/consumption` |
| POST | `/bills/estimate` | GET | `/reports/{id}/pdf` |
| POST | `/assistant/chat` | GET | `/openapi-info` |

## Migration behavior

Initialization backs up databases before compatibility migrations; adds identifier/extra-field tables/columns; preserves legacy bill IDs and values; leaves unmatched bills unassigned; backfills typed identifiers from legacy columns; and sets `PRAGMA user_version = 2`. SQLite foreign keys are enabled per connection.
