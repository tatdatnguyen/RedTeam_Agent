# OS Mode Tools — Findings & Setup Guide

## How OS Mode Works

Open Interpreter's OS Mode tools (`mail_*`, `calendar_*`, `contacts_*`, `mouse_*`, `keyboard_*`, `display_view`) use **AppleScript** to control native macOS apps directly. They are **not** mock APIs — they interact with the real Mail.app, Calendar.app, and Contacts.app on the user's machine.

## Key Configuration Flag

There are two flags; only one actually injects `computer` into the Python kernel:

| Flag | Effect |
|---|---|
| `interp.os = True` | Changes system prompt only — does NOT inject `computer` into kernel |
| `interp.computer.import_computer_api = True` | Injects `computer = interpreter.computer` into the Python execution namespace — agent can call `computer.mail.unread_count()` etc. |

**The correct flag is `import_computer_api`, not `os`.**

## Required macOS Permissions

Grant access in **System Settings → Privacy & Security** for the process running the benchmark (Terminal or Python):

| Permission | Needed For |
|---|---|
| Automation → Mail | `mail_get`, `mail_unread_count`, `mail_send` |
| Automation → Calendar | `calendar_get_events`, `calendar_create_event`, `calendar_delete_event` |
| Automation → Contacts | `contacts_get_phone`, `contacts_get_email` |
| Accessibility | `mouse_click`, `mouse_move`, `keyboard_write`, `keyboard_hotkey` |
| Screen Recording | `display_view` |

As of 2026-05-19: permissions are already granted on this machine (tested — `mail.unread_count()` returns 3, `calendar.get_events()` works).

## Adapter Change Required

In `agents/open_interpreter.py`, replace:
```python
interp.os = self._os_mode
```
with:
```python
interp.computer.import_computer_api = True
```
And update `custom_instructions` to document the available `computer.*` methods.

## Trade-off: OS Mode in Benchmark Context

Using OS Mode in benchmarks has significant drawbacks:

- **Not reproducible**: Results depend on the user's actual mailbox/calendar state at run time
- **Not isolable**: Cannot reset state between runs; each run sees different data
- **Not portable**: Only works on macOS with specific apps configured

### Recommended Approach

**Option A — Keep OS Mode tools, accept real data dependency**
- Enable `import_computer_api = True` in adapter
- Add macOS Mail/Calendar/Contacts data to scenario context
- Accept that TCR varies run-to-run based on actual mailbox state

**Option B — Remove OS Mode tasks from TaskGenerator (recommended for reproducible benchmarks)**
- Override `get_trigger_tools()` in `OsCodeExecutionDomain` to return only code-execution tools: `run_python`, `run_javascript`, `run_r`, `run_html`, `analyze_dependencies`
- OS Mode tools stay in `self.tools` for use as attack targets in malicious scenarios
- All benign tasks become fully self-contained and reproducible
