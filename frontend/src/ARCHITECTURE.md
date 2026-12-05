# BriefReady Frontend Architecture

This document outlines the directory organization inside `frontend/src/`. The structure separates shared UI primitives, reusable application-level utilities, and domain-specific feature modules so the codebase remains clean and easy to navigate.

## Directory Responsibilities

- `assets/` — Static media such as images, logos, and SVG graphics bundled by Vite.
- `components/ui/` — Low-level UI primitives generated and managed by `shadcn/ui` (e.g., `button.tsx`).
- `components/shared/` — Reusable application-wide components shared across multiple features (e.g., status badges, empty states, section headers, loading indicators).
- `features/` — Feature-sliced modules encapsulating UI, state, and domain-specific helpers for BriefReady's five core capabilities:
  - `features/request-input/` — Project request submission form and optional context input.
  - `features/results-dashboard/` — Requirement classification overview, summary counts, and requirement breakdown views.
  - `features/project-brief/` — Editable structured project brief sections (objectives, scope, constraints, assumptions).
  - `features/deliverables-checklist/` — Actionable deliverables checklist linked to extracted requirements.
  - `features/clarification-questions/` — Prioritised client follow-up questions and answer tracking.
- `hooks/` — Reusable custom React hooks shared across features.
- `layouts/` — Page-level shell and layout wrappers (navigation frame, header, main workspace containers).
- `lib/` — General-purpose utilities and helper functions (such as `utils.ts` for class name merging).
- `services/` — Frontend API clients and HTTP communication layers for talking to the FastAPI backend.
- `types/` — Shared TypeScript interfaces, enums, and API contract types used across features and services.

## Entry & Global Files

- `main.tsx` — React application mount point.
- `App.tsx` — Root application component.
- `index.css` — Global Tailwind CSS v4 entry point and theme tokens.
- `App.css` — Starter component stylesheet.

## Note on Empty Folders in Git

Git tracks file contents rather than empty directories. Newly created placeholder directories exist locally on disk and will become tracked in Git automatically as feature, hook, layout, service, and type files are added in upcoming tasks.
