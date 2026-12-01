-- P1: keep what the model said when a complaint is sent to human review.
-- The shared `cases` table (core migration 002) has no column for it, and the
-- "never drop a complaint, preserve the raw text" rule needs one.
-- Nullable on purpose: only human_review cases fill it.
ALTER TABLE cases ADD COLUMN IF NOT EXISTS raw_output TEXT;
