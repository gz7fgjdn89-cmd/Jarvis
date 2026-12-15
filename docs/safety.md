# Safety

## Software (always)

- Default `dry_run: true` in `configs/safety.yaml` (arm + desktop).
- Soft workspace AABB, skill allowlist, rate limit, software e-stop flag.
- Models propose `move_to` / `grab` / `release` / `hold_position` only.

## Desktop automation (Phase 1)

Configured under `configs/safety.yaml` → `desktop:`:

| Flag | Default | Meaning |
|------|---------|---------|
| `dry_run` | `true` | Log intended focus/type/click; do not drive the OS (pending held for confirm) |
| `require_confirm` | `true` | When live (`dry_run: false`), HUD Confirm / chat `confirm`/`yes`/`approve` before each action |
| `block_privilege_escalation` | `true` | Refuse Win/Alt system hotkeys; never `runas` / UAC |
| `allowlisted_actions` | focus/type/click/search/hotkey | Soft allowlist |
| `max_actions_per_minute` | `20` | Rate limit |

Live input uses **pyautogui** with FAILSAFE (mouse corner abort). Jarvis never requests elevation.

## Hardware (Phase 2)

- Physical **power kill-switch on desk** before live motion.
- Hobby arm SKU TBD — bring-up only after sim skills + calibration path exist.
- Never unsupervised motion near people; soldering “third hand” still needs human oversight.
