---
name: Skyfall
description: Windows task workspace, Mac menu bar app and responsive guides
colors:
  primary: "#2756cf"
  primary-hover: "#173eab"
  selected: "#e9f0ff"
  selected-ink: "#214eb6"
  status: "#14605f"
  stop: "#ab3029"
  ink: "#17284a"
  muted: "#536480"
  canvas: "#f6f8fc"
  surface: "#ffffff"
  border: "#cdd7e8"
  night: "#102555"
  mint: "#a4fff2"
typography:
  title:
    fontFamily: "Segoe UI"
    fontSize: "27px"
    fontWeight: 700
  heading:
    fontFamily: "Segoe UI"
    fontSize: "16px"
    fontWeight: 600
  body:
    fontFamily: "Segoe UI"
    fontSize: "14px"
  muted:
    fontFamily: "Segoe UI"
    fontSize: "13px"
  web-body:
    fontFamily: "Plus Jakarta Sans, -apple-system, BlinkMacSystemFont, Segoe UI, Inter, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "17px"
    lineHeight: 1.6
rounded:
  control: "8px"
  editor: "12px"
  horizon: "16px"
spacing:
  row: "10px"
  stack: "12px"
  gutter: "28px"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.surface}"
    rounded: "{rounded.control}"
    padding: "10px 20px"
  button-primary-hover:
    backgroundColor: "{colors.primary-hover}"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "8px 12px"
  button-stop:
    backgroundColor: "{colors.stop}"
    textColor: "{colors.surface}"
    rounded: "{rounded.control}"
    padding: "8px 12px"
  nav-selected:
    backgroundColor: "{colors.selected}"
    textColor: "{colors.selected-ink}"
    rounded: "{rounded.control}"
    padding: "11px"
  draft:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.editor}"
    padding: "10px"
  horizon:
    textColor: "{colors.surface}"
    rounded: "{rounded.horizon}"
    height: "134px"
---

# Design System: Skyfall

## Overview

**Creative North Star: Mountain horizon**

A white shooting star with mint trails marks the workspace. The mountain skyline sits behind the task title, with the brightest peaks on the right so the words stay legible on the left.

Below the skyline, the Windows workspace follows the task from model selection to draft, action and activity. The Mac app uses native controls. The homepage pairs the same horizon with an example plan.

**Key characteristics**

- A fixed white navigation rail beside a pale blue work area.
- A single blue action that gives way to a red Stop button.
- A written description of what the selected mode can do.

## Colors

The tokens above describe Windows unless marked for the web. Navy text and muted blue instructions sit on white or pale blue. Teal identifies session and activity labels. On the homepage, mint highlights Get Skyfall against the night sky. Use the light and dark pairs in `docs/style.css` and `Theme.Palette` for theme changes.

## Typography

Windows uses Segoe UI. The draft shares the section heading’s size at regular weight. Activity uses body text. The Mac app uses system type at 13 pt for body text and 11 pt for monospaced details. The homepage uses Plus Jakarta Sans with tight tracking on the main heading (−0.04em).

## Layout

The Windows window opens at 1000 × 720 with a 195px rail. Pages scroll independently down to the 740 × 480 minimum. Leave the model field flexible and give Activity more vertical room than the draft.

The homepage spans 90% of the viewport up to 1120px. Its columns stack at 800px and the example tightens at 530px. Guides use a 760px reading column with local scrolling for wide tables.

## Elevation & Depth

Windows separates controls with thin borders. The homepage casts soft shadows under the example and screenshot. Mac floating surfaces switch from tinted material to solid fills for Reduce Transparency or Increase Contrast.

## Shapes

Use the smallest Windows radius for buttons and selectors, the middle radius for multiline text and the largest for the horizon. Keep the shooting star inside its rounded blue square.

## Components

- **Navigation** pairs a line icon with a label. The current page has a pale blue fill and semibold text.
- **Task controls** show the provider, model, display and sharing scope for a real task. The offline demo hides the model, display and mode selectors and locks the sample text.
- **Actions** use an outlined secondary button and a filled primary button. Hover darkens the primary fill. Keyboard focus uses a 2px blue border, darker on the primary button. During a run, setup controls lock and Stop replaces the start action.
- **Activity** pairs a short status with a read-only log for plans, results and errors.

## Do's and Don'ts

### Do

- **Do** name the destination and selected display before sharing. Keep Cancel as the default.
- **Do** return a reused task to Preview.

### Don't

- **Don't** describe Preview as screen-free. In Windows, the offline demo skips capture.
- **Don't** rely on color alone to distinguish Preview from Drive.
