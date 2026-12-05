# BriefReady Supabase Migrations

Versioned PostgreSQL migrations for BriefReady's database layer, following [DATABASE_ARCHITECTURE.md](../docs/DATABASE_ARCHITECTURE.md).

## Migrations

- `migrations/20261205185300_initial_schema.sql` — Creates the 3 trigger functions, 9 core/link tables, composite foreign keys, strict `chk_projects_ownership_claim_state` XOR constraint, indexes, and triggers. Requires PostgreSQL 15+ (standard on Supabase).

## Applying Later (Manual / CI Step)

1. Link your target Supabase project (`supabase link --project-ref <project-ref>`).
2. Review pending migrations (`supabase db diff` / `supabase migration list`).
3. Apply migrations (`supabase db push`) or execute via the Supabase SQL Editor.

*(No live database changes are applied automatically by the backend application.)*
