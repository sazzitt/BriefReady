---
name: "BriefReady Luxury Black & Cream"
description: "Editorial luxury SaaS design system pairing a deep-black sidebar (#171717) with warm cream (#F3EFE5) and frosted ivory (#FFFDF8) surfaces, champagne (#C5AE83), muted olive (#78816B), and terracotta (#A66F52) accents."
---

## Overview

BriefReady is an enterprise AI SaaS workspace that transforms unstructured client emails, discovery call notes, and chat threads into structured requirements, clarification questions, actionable project briefs, and tracked deliverables.

The visual identity pairs a timeless **Luxury Black & Cream** editorial aesthetic with Light Glassmorphism—inspired by Linear's usability, Notion's calm clarity, and modern editorial print design. A deep-black navigation rail (`#171717`) anchors the workspace against warm cream (`#F3EFE5`) and frosted ivory (`#FFFDF8`) surfaces, accented with champagne (`#C5AE83`), muted olive (`#78816B`), and terracotta (`#A66F52`).

## Colors

The palette is strictly restrained—no purple, no neon, and no glowing gradients.

- **Primary Black (`#171717` & `#252525`):** Deep-black sidebar background, primary action buttons, and high-authority headings.
- **Warm Cream & Ivory (`#F3EFE5`, `#EAE4D8`, `#FFFDF8`):** Main application canvas (`#F3EFE5`), secondary recessed panels (`#EAE4D8`), and elevated/frosted ivory cards (`#FFFDF8`).
- **Champagne (`#C5AE83`):** Active sidebar indicator, subtle editorial highlights, and progress accents.
- **Muted Olive (`#78816B`) & Terracotta (`#A66F52`):** Semantic status indicators for verified/completed states (olive) and pending/clarification states (terracotta).

```yaml
colors:
  primary: "#171717"
  on-primary: "#FFFDF8"
  primary-container: "#EAE4D8"
  on-primary-container: "#20201E"
  secondary: "#C5AE83"
  on-secondary: "#171717"
  secondary-container: "#F4EFE4"
  on-secondary-container: "#20201E"
  surface: "#F3EFE5"
  on-surface: "#20201E"
  surface-container-low: "#EAE4D8"
  surface-container: "#FFFDF8"
  surface-container-high: "#F9F6EE"
  on-surface-variant: "#6F6D66"
  outline: "#DED8CC"
  outline-variant: "#E8E2D6"
  sidebar: "#171717"
  sidebar-surface: "#252525"
  on-sidebar: "#F3EFE5"
  on-sidebar-variant: "#A8A298"
  success: "#78816B"
  on-success: "#151414"
  success-container: "#EAEFE4"
  on-success-container: "#373E2E"
  warning: "#A66F52"
  on-warning: "#121111"
  warning-container: "#F5EAE3"
  on-warning-container: "#5A331F"
  error: "#9B3B2E"
  on-error: "#FFFDF8"
  error-container: "#F6E7E4"
  on-error-container: "#5B1E16"
```

## Typography

**Inter** drives all interface headlines, navigation, forms, and long-form project brief reading. **Source Code Pro** is used for requirement IDs, character counters, and technical metadata. All numeric metrics, percentages, and counters use `tabular-nums`.

```yaml
typography:
  display-lg:
    fontFamily: "Inter"
    fontSize: 36px
    fontWeight: 600
    lineHeight: 44px
    letterSpacing: -0.75px
  display-lg-mobile:
    fontFamily: "Inter"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 36px
    letterSpacing: -0.5px
  headline-lg:
    fontFamily: "Inter"
    fontSize: 24px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: -0.4px
  headline-md:
    fontFamily: "Inter"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 26px
    letterSpacing: -0.2px
  title-md:
    fontFamily: "Inter"
    fontSize: 15px
    fontWeight: 500
    lineHeight: 22px
    letterSpacing: -0.1px
  body-lg:
    fontFamily: "Inter"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-md:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Inter"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
  label-sm:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.3px
  mono-sm:
    fontFamily: "Source Code Pro"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
```

## Layout & Spacing

BriefReady uses a persistent application shell: a collapsible `256px` deep-black left sidebar (`#171717`) paired with a `64px` frosted-ivory sticky top bar (`#FFFDF8` at 80% opacity with backdrop blur) and a spacious warm cream (`#F3EFE5`) main workspace.

Spacing follows a strict `4px` base unit (`8px` primary rhythm). On tablet and mobile viewports (`< 1024px`), the left sidebar collapses into a slide-over drawer, multi-column grids collapse to single-column stacks, and page padding steps down from `32px` to `16px`.

```yaml
spacing:
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 32px
  2xl: 48px
```

## Elevation & Depth

Hierarchy is established through **Light Glassmorphism**, **warm tonal layering**, and **soft natural shadows**:

- **Base Canvas (`#F3EFE5`):** Warm, matte cream ground with generous whitespace.
- **Deep-Black Sidebar (`#171717`):** Crisp architectural anchor separated from the cream canvas by a subtle hairline.
- **Frosted Ivory Header & Floating Panels:** `rgba(255, 253, 248, 0.82)` with `backdrop-filter: blur(12px)` and `1px solid #DED8CC` warm-neutral borders.
- **Content Cards (`#FFFDF8`):** Clean off-white cards with `1px solid #DED8CC` borders and restrained natural shadows (`0 2px 12px rgba(23, 23, 23, 0.04)`).

## Shapes

Corners are architectural and restrained—avoiding excessive pill-shaped badges. Status badges and tags use `6px–8px` (`sm`) corners, buttons and inputs use `8px–10px` (`DEFAULT`), and primary cards use `12px–14px` (`md`/`lg`). Circular avatars and status dots remain `full`.

```yaml
rounded:
  sm: 6px
  DEFAULT: 8px
  md: 10px
  lg: 14px
  xl: 16px
  full: 9999px
```

## Motion & Micro-interaction

Interactions are understated and immediate. Hover and focus transitions complete in `120ms` using `ease-out`; drawer and panel transitions complete in `220ms`. Only `transform`, `opacity`, `background-color`, and `border-color` are animated.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 220ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

- **Tone:** Editorial, calm, and authoritative. Write for senior product leads and enterprise agencies.
- **Capitalisation:** Sentence case for headings, form labels, and descriptions; Title Case for product sections (`Project Request`, `Results Dashboard`, `Project Brief`, `Deliverables Checklist`, `Clarification Questions`).
- **Action Labels:** Specific verb-object phrases (`Analyze & Generate Plan`, `Load sample request`, `Export Brief`, `Resolve Question`).
- **Numbers & Counters:** Always use `tabular-nums` for character limits (`0 / 20,000`), completion percentages (`68%`), and requirement counts.

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
