# Contributing to RoyoTerra

Thank you for helping build an open, universal 3D digital twin engine!

## Principles

1. **Zero mandatory accounts or private dependencies.** Default providers must run anonymously over open HTTPS with clear licenses.
2. **Honest provenance.** Never present estimated or inferred geometry as measured truth. Always label new outputs `real`, `estimated`, or `inferred` and record dataset licenses in `SourceAttribution`.
3. **Adaptive modularity (ACA).** New data sources belong under `royoterra/providers/` returning standardized typed contracts so they can be swapped via configuration without coupling the core fusion engine or viewer.
4. **Universal by default.** Never hardcode logic for a single city or country; use presets and regional profiles.

## Local Development

```bash
uv venv .venv && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest
ruff check royoterra tests

cd viewer && npm install && npm run build
```

Pull requests should keep `pytest`, `ruff check`, and `viewer` builds green.
