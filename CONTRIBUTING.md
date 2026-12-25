# Contributing

FixItLab is proprietary software (see [LICENSE](LICENSE)); publishing the source does not
grant a right to reuse it. Bug reports and content corrections are welcome. Please ask at
fixitlab.admin@gmail.com before writing a pull request.

## Reporting a problem

Open a [GitHub issue](https://github.com/pthirupati/fixitlab-desktop/issues) with the app
version, operating system, the lab or lesson, the steps, what you expected and what
happened. Do not include passwords, keys or personal data. Security problems go to the
private channels in [SECURITY.md](SECURITY.md), never to a public issue.

## Developing

Setup and layout are in the [README](README.md). `make setup` once, `make dev` to run.

Before opening a pull request:

```
cd backend && DJANGO_SETTINGS_MODULE=config.settings_desktop .venv/bin/python manage.py test desktop apps.interviews apps.tutorials apps.certifications
cd frontend && npm run lint && npx vitest run
cd desktop-app && node --test test/*.test.js
python tools/validate_scenarios.py          # after changing scenarios/
```

- A scored lab must fail before the fix and pass after it (`tools/verify_labs.py`).
- Say in the pull request what you ran and what you could not test.
- Keep secrets out of commits; the secret scan reads the whole history. Credentials that a
  lab invents on purpose go in `.gitleaks.toml` as exact values.
- Add user-visible changes to [CHANGELOG.md](CHANGELOG.md).
