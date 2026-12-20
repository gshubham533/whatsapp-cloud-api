# Contributing to whatsapp-cloud-api

Thanks for helping out! Bug reports, fixes, new features, docs and examples are all welcome.

## Reporting a bug or asking for a feature

Open an [issue](https://github.com/gshubham533/whatsapp-cloud-api/issues/new). For bugs, please include:

- your Python and `whatsapp-cloud-api` versions
- a minimal code snippet that reproduces the problem
- the full error, or the Graph API response (remove access tokens and phone numbers first)

## Setting up for development

```bash
git clone https://github.com/gshubham533/whatsapp-cloud-api.git
cd whatsapp-cloud-api
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The package lives in `src/whatsapp_cloud_api`, tests in `tests/`, and runnable examples in `examples/`.

## Making a change

1. Fork the repo and create a branch from `main` (for example `fix/list-validation`).
2. Make your change and add or update tests. HTTP calls are mocked with [`responses`](https://github.com/getsentry/responses), so tests never hit the real API.
3. Run `pytest` and make sure everything passes.
4. Update `README.md` if you changed public behaviour, and add a line to `CHANGELOG.md`.
5. Open a pull request describing what changed and why.

## Code style

- Keep the public API typed: the package ships `Typing :: Typed`.
- New message types are pydantic models and should enforce WhatsApp's limits, so invalid input fails before any request is sent.
- Don't break existing `send_*` method signatures; older code depends on them.

## Questions

Not sure about something? Open an issue and ask before you start on a large change.
