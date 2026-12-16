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

Skyfall floats at the top of the active display. A blue orb opens the controls. The task stays visible while the user selects a mode or provider. During dictation, the orb sits above the listening label and a circular Stop control.

## Layout

Both native composers start at 510 × 58 logical pixels. Keep the top edge fixed while the bar expands for settings, scrollable activity or an editable draft. Give the user a way to move the bar clear of their work.

Use Segoe UI on Windows and system type on macOS. Set the task at 16, supporting text at 13 and compact controls at 12–14. Use dark neutral ink and soft white surfaces on Windows. Respect the system appearance on Mac. Reserve the horizon and shooting star for the website and app branding.

## Controls

- **Composer** contains the orb, task, current mode, microphone, send and minimize controls.
- **Listening** shows the orb, a status label and a stop square. On Windows, finishing creates an editable draft. On Mac the microphone follows the configured speech settings.
- **Activity** shows task steps and a reachable Stop control. Keep the bar keyboard accessible.
- **Controls** expose the mode, provider and screen scope. Keep setup out of the way until requested.

## Do's and Don'ts

### Do

- **Do** name the destination and selected display before sharing. Keep Cancel as the default.
- **Do** return a reused task to Preview.

### Don't

- **Don't** describe Preview as screen-free. In Windows, the offline demo skips capture.
- **Don't** rely on color alone to distinguish Preview from Drive.
