# Safety

## Software (always)

- Default `dry_run: true` in `configs/safety.yaml`.
- Soft workspace AABB, skill allowlist, rate limit, software e-stop flag.
- Models propose `move_to` / `grab` / `release` / `hold_position` only.

## Hardware (Phase 2)

- Physical **power kill-switch on desk** before live motion.
- Hobby arm SKU TBD — bring-up only after sim skills + calibration path exist.
- Never unsupervised motion near people; soldering “third hand” still needs human oversight.
