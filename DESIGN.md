---
name: ClipHarness
description: Local launch-webcast telemetry for an unattended gaming Shorts pipeline.
colors:
  broadcast-black: "#05070a"
  deck-black: "#0a0e13"
  signal-white: "#f4f6f8"
  steel: "#8a93a0"
  log-grey: "#c9ced5"
  go-green: "#37e28a"
  go-green-hover: "#5ff0a5"
  hold-amber: "#ffb020"
  abort-red: "#ff4d3d"
  rule: "rgba(244,246,248,.12)"
  rule-hi: "rgba(244,246,248,.28)"
  track-rule: "rgba(244,246,248,.42)"
typography:
  display:
    fontFamily: "Martian Mono, ui-monospace, Consolas, monospace"
    fontSize: "clamp(34px, 4.2vw, 58px)"
    fontWeight: 300
    lineHeight: 1.05
    letterSpacing: "-0.02em"
    fontFeature: "\"tnum\" 1"
  headline:
    fontFamily: "Saira Condensed, Arial Narrow, Segoe UI, sans-serif"
    fontSize: "26px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0.08em"
  wordmark:
    fontFamily: "Saira Condensed, Arial Narrow, Segoe UI, sans-serif"
    fontSize: "22px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0.14em"
  title:
    fontFamily: "Saira Condensed, Arial Narrow, Segoe UI, sans-serif"
    fontSize: "18px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0.14em"
  readout:
    fontFamily: "Saira, Segoe UI, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 500
    lineHeight: 1.2
  body:
    fontFamily: "Saira, Segoe UI, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.5
    fontFeature: "\"tnum\" 1"
  label:
    fontFamily: "Saira Condensed, Arial Narrow, Segoe UI, sans-serif"
    fontSize: "13px"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: "0.16em"
  figures:
    fontFamily: "Martian Mono, ui-monospace, Consolas, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.65
rounded:
  none: "0px"
  lamp: "50%"
spacing:
  hair: "6px"
  xs: "10px"
  sm: "18px"
  md: "26px"
  gutter: "28px"
  section: "44px"
  gutter-mobile: "16px"
components:
  button:
    backgroundColor: "transparent"
    textColor: "{colors.signal-white}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "10px 14px"
  button-hover:
    backgroundColor: "transparent"
    textColor: "{colors.signal-white}"
  button-go:
    backgroundColor: "{colors.go-green}"
    textColor: "{colors.broadcast-black}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "10px 14px"
  button-go-hover:
    backgroundColor: "{colors.go-green-hover}"
    textColor: "{colors.broadcast-black}"
  button-small:
    backgroundColor: "transparent"
    textColor: "{colors.signal-white}"
    rounded: "{rounded.none}"
    padding: "7px 10px"
  badge-standby:
    backgroundColor: "transparent"
    textColor: "{colors.steel}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "6px 10px"
  badge-live:
    backgroundColor: "transparent"
    textColor: "{colors.go-green}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "6px 10px"
  clock:
    backgroundColor: "{colors.broadcast-black}"
    textColor: "{colors.signal-white}"
    typography: "{typography.display}"
    padding: "26px 28px 24px 0"
  readout:
    backgroundColor: "{colors.broadcast-black}"
    textColor: "{colors.signal-white}"
    typography: "{typography.readout}"
    padding: "18px 0 16px 24px"
  dialog:
    backgroundColor: "{colors.deck-black}"
    textColor: "{colors.signal-white}"
    rounded: "{rounded.none}"
    width: "min(880px, 94vw)"
---

# Design System: ClipHarness

## Overview

**Creative North Star: "The Launch Webcast"**

The dashboard is the telemetry overlay of a launch broadcast: a black field, white figures, steel captions, and a single horizontal row of stage events with a playhead gliding along it. The pipeline is the vehicle; a harvest is a launch. The creator reads it the way a viewer reads a webcast lower third: state first (LIVE or STANDBY), then the running stage, then the T-minus clocks, then the Shorts and any faults.

Everything is drawn with rules, not containers. Sections are separated by 1px hairlines; the stage track is a 2px line. There are no cards, no panels, no shadows, no glow, no glass, and no gradients. Colour carries meaning only: green says go, amber says hold, red says abort, and nothing else is coloured. Density is moderate: big light-weight clock figures against small condensed caps labels, with generous air between bands.

Motion is functional telemetry: the playhead and the completed portion of the track glide (0.9s, expo-out) when the stage advances, the clocks tick every second, and the live lamp beats. All of it stops under reduced motion.

**Key Characteristics:**
- Broadcast-black ground, white figures, steel secondary text.
- Three signal colours with fixed meanings, nothing decorative.
- Hairline rules and bands instead of cards or panels; square corners everywhere.
- Saira for reading, Saira Condensed caps for labels and actions, Martian Mono Light for every clock, figure and log line.
- Signature: a ten-event stage strip with a gliding playhead, captioned with stage, detail, video and T+ elapsed.

## Colors

A near-black broadcast field with one white, one steel, and three signal colours that each mean exactly one thing.

### Primary
- **Go Green** (`go-green`): live and nominal. The LIVE badge and its lamp, the live stage name and tick on the strip, the playhead, the primary action button (Run harvest now, Publish), the focus ring, "DUE" on a clock, uploaded Shorts, success notes, and "All systems nominal." Hover lifts to **Go Green Lit** (`go-green-hover`).

### Secondary
- **Hold Amber** (`hold-amber`): waiting, not wrong. "HOLD" on the post clock, the queue count of Shorts waiting, Shorts in `ready` or `review`, and WARNING log lines.

### Tertiary
- **Abort Red** (`abort-red`): faults only. The fault count badge, fault titles, QC and upload issues, Offline / Not registered readouts, ERROR log lines and error notes.

### Neutral
- **Broadcast Black** (`broadcast-black`): the page ground, the ink colour on green buttons, and the hollow fill of an unreached stage tick.
- **Deck Black** (`deck-black`): the one raised surface, the report dialog. Its backdrop is broadcast black at 75%.
- **Signal White** (`signal-white`): primary text, clock figures, completed stage ticks and the completed track line, button hover border.
- **Steel** (`steel`): every label, caption, timestamp, id, fact line and secondary readout; the parked playhead and the reached-last-run ticks.
- **Log Grey** (`log-grey`): body text of the event log only, so a screen of INFO lines sits one step below signal white.
- **Rule** (`rule`) and **Rule Hi** (`rule-hi`): hairlines between bands, and the borders of buttons, badges and dialog. **Track Rule** (`track-rule`) is the unreached 2px stage line.

### Named Rules
**The Signal Grammar Rule.** Green is go, amber is hold, red is abort. A colour is never used for decoration, branding or emphasis; if an element is coloured, it is reporting a state.

**The Red Is Earned Rule.** Abort red appears only when something has actually failed and has not been resolved by a later success. An empty fault list reads "All systems nominal." in green, never an empty red frame.

## Typography

**Display Font:** Martian Mono, weight 300 (with ui-monospace, Consolas)
**Body Font:** Saira (with Segoe UI, system-ui)
**Label Font:** Saira Condensed, weights 600 and 700, always uppercase (with Arial Narrow, Segoe UI)

**Character:** A technical sans for reading, its condensed cut for broadcast caps, and a light monospace for anything that is a number or a machine string. The body sets tabular figures globally so values never jitter as they tick.

### Hierarchy
- **Display** (300, clamp(34px, 4.2vw, 58px), 1.05, -0.02em): the NEXT HARVEST and NEXT POST T-minus clocks. The "T−" prefix is set at 0.42em in steel.
- **Headline** (Condensed 700, 26px, 0.08em caps; 22px under 760px): the strip caption's stage name, e.g. "05 Vision review".
- **Wordmark** (Condensed 700, 22px, 0.14em caps): "ClipHarness" in the top bar.
- **Title** (Condensed 700, 18px, 0.14em caps): section heads (Faults, Shorts, Event log), 44px above, 18px below.
- **Readout** (Saira 500, 18px, 1.2): the four readout values; their sub-line is 12px steel.
- **Body** (Saira 400, 15px, 1.5): titles, fault details, caption detail (16px). Secondary text is 13px steel.
- **Label** (Condensed 600, 12-15px, 0.08-0.16em caps): clock labels and readout terms (0.16em), badges (0.14em), buttons (0.1em), stage names on the strip (15px, 0.1em), Short states (12px, 0.14em).
- **Figures** (Martian Mono 400, 11-12px): stage numbers, Short ids (CH-007), fact lines (score, seconds, LUFS), fault ages, the event log (12px/1.65), report code blocks.

### Named Rules
**The Figures Are Mono Rule.** Every clock, count-down, id, score, duration and log line is set in Martian Mono. Prose and readout values stay in Saira.

**The Caps Are Condensed Rule.** Uppercase text is always Saira Condensed with positive tracking; Saira itself is never set in caps.

## Layout

A single centred column, max 1440px, with 28px side gutters (16px under 760px) and 64px bottom padding. The page stacks as horizontal bands, each closed by a 1px rule:

1. **Top bar** (min 64px): wordmark, state badge, mode text, fault badge, then the two actions pushed right. A status note sits right-aligned under it.
2. **Deck**: a 1fr / 1fr / 1.2fr grid of two clocks and a 2 x 2 readout grid, divided by vertical hairlines.
3. **Stage strip**: the full-width ten-event track (34px top, 26px bottom), with the caption 26px below.
4. **Faults**, **Shorts**, **Event log**, each under a title.

Shorts flow in an auto-fill grid (min 196px columns, 28px row gap, 18px column gap). Each Short is a 9:16 video (max 440px tall) over its id, state, title, facts, issues and bottom-aligned actions, so action rows line up across a row.

Responsive: under 1100px the readouts drop to a full row of four beneath the clocks. Under 760px the bar wraps, the clocks stack with horizontal rules between them, readouts go 2 x 2, and the strip hides its stage names (ticks and numbers stay, the caption carries the stage).

## Elevation & Depth

Flat. There are no shadows anywhere. Depth is a matter of tone and rule weight: the page is broadcast black, the one modal (the report dialog) steps up to deck black with a rule-hi border over a 75% black backdrop. Hierarchy otherwise comes from type size and the three rule strengths (12%, 28%, 42% white).

### Named Rules
**The No Glow Rule.** Nothing glows, blurs or floats. A live state is shown by colour and a beating lamp, never by a halo or shadow.

## Shapes

Square. Buttons, badges, videos, the dialog and the report table all have 0 radius and 1px borders. The only round forms are signal instruments: the 8px badge lamp and the stage ticks (14px hollow rings with a 2px border; 20px and filled green when live). The playhead is an 18px-wide, 12px-tall solid triangle pointing up at the live tick.

## Components

### Buttons
Outlined broadcast controls, never filled except the one go action.
- **Shape:** square (0), 1px rule-hi border.
- **Standard:** transparent, signal white Condensed 600 caps at 13px, 0.1em tracking, 10px 14px padding.
- **Go:** go-green fill and border, broadcast-black text. Used once per context: Run harvest now in the bar, Publish on a waiting Short.
- **Hover / Focus:** standard hover brightens the border to signal white; go hover lifts the fill to go-green-hover. Transitions 0.2s on the system ease. Focus is a 2px go-green outline at 3px offset on every focusable element.
- **Disabled:** 40% opacity, not-allowed cursor. All actions disable while a run is busy, with an explanatory title and status note.
- **Small:** 7px 10px at 12px for the dialog Close; 7px 8px at 11px, 0.08em, no wrap, inside Short action rows.

### Badges
- **Style:** Condensed 600 13px caps, 0.14em, 6px 10px, 1px border, with an 8px round lamp.
- **Standby:** steel text, steel lamp, rule-hi border. Also reads "No signal" when the server is unreachable.
- **Live:** go-green text and lamp, border at 55% green; the lamp beats (opacity to 25% over 1.4s).
- **Fault count:** abort-red text, 60% red border, no lamp; links to the Faults section and is hidden when there are none.

### Clocks and Readouts
- **Clock:** steel label (Condensed 13px, 0.16em), display figures 10px below, steel 13px absolute time 8px below. Shows "T−hh:mm:ss", or "DUE" in green, or "HOLD" in amber when a post is due with nothing waiting.
- **Readout:** a definition-list cell, steel Condensed 12px term over an 18px Saira value and a 12px steel sub-line. Values take signal colours only when reporting state (Online, Offline, N waiting).

### Stage Strip (signature)
Ten events spaced evenly between 5% and 95% of the width, each a caps name over a mono number over a tick on the 2px track. Reached events turn signal white and the track fills white up to the live event; the live event goes green and enlarges; the green playhead sits under it. Track fill and playhead glide 0.9s on the system ease; ticks change over 0.5s. In standby the playhead parks steel at event 01, events reached by the last run stay white with steel ticks, and the caption reads Standby with the next harvest and the last run's reach. The caption runs stage (headline, green), detail (16px), game and video (13px steel), and "Run elapsed T+" in mono green.

### Shorts
No card chrome: a bordered 9:16 video (pure black letterbox), then a mono id with a coloured caps state, a 500-weight title, a mono fact line, red issue lines, a steel provenance line with a source link, and the action row. Native video controls appear only on hover or focus.

### Fault List
A ruled list (rule above, rule under each item, 12px vertical padding). Each item has an abort-red Condensed caps title with a mono steel age, the detail in 14px body, and a steel fix line. Studio screenshots sit under their item at max 320px with a rule border.

### Event Log
A pre block, max 760px wide and 380px tall, rule on top, Martian Mono 12px/1.65 in log grey. ERROR lines are red, WARNING amber, DEBUG steel. It stays pinned to the bottom only if the reader was already there.

### Report Dialog
Deck-black modal, min(880px, 94vw), max 86vh, rule-hi border, square. Header row with a caps title and a small Close button over a rule; the markdown body uses Condensed headings, ruled tables at 12px and mono code blocks on broadcast black.

## Do's and Don'ts

### Do:
- **Do** separate every band with a 1px rule (rgba(244,246,248,.12)) and let type size carry hierarchy.
- **Do** set every number that changes (clocks, counts, ids, scores, ages) in Martian Mono with tabular figures.
- **Do** colour an element only to report go, hold or abort, using go-green, hold-amber and abort-red exactly.
- **Do** keep one go-green filled button per context; every other action is an outlined button.
- **Do** say what is true in words when a clock has no countdown: DUE, HOLD, Standby, No signal.
- **Do** honour prefers-reduced-motion by removing all transitions and the lamp beat.

### Don't:
- **Don't** use cards, panels, tinted section backgrounds, glass or blur; the system is rules on black.
- **Don't** add shadows, glows or halos, including on the live state.
- **Don't** round corners on buttons, badges, media or dialogs; round shapes are reserved for lamps and stage ticks.
- **Don't** use abort red for anything that has not failed, or amber for decoration.
- **Don't** set Saira (non-condensed) in uppercase, or set figures in a proportional face.
- **Don't** show invented metrics or placeholder activity; an empty state says so in steel.
