# Feature notes

- OCR accepts PDF, JPG, JPEG, and PNG (10 MB cap) and processes documents locally.
- Extracted fields require user confirmation to save. SQLite stores only the
  existing allowlisted confirmed values.
- The calculator accepts user supplied rates, charges, taxes, and adjustments.
- Analytics show saved observations and gaps; estimates are labeled explicitly.
- Assistant history context is off by default and derived server-side only when
  the user opts in. No upload or raw OCR text is passed to the assistant.
- The assistant requires local Groq configuration and makes no call on panel open.
- PDFs are generated on demand and are not retained by the API.
