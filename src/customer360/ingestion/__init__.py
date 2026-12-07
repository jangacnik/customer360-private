# ======================================================================
# STUDY NOTES (local study branch only, not for main)
# ======================================================================
# WHAT: ingestion/ implements ingest_event: parse -> redact -> read text with the LLM -> resolve
#   unlinked tickets -> map to DataPoints -> save to the customer's Cognee dataset.
# ======================================================================

"""Event ingestion: raw record to redacted, typed DataPoints and edges."""
