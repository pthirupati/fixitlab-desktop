#!/usr/bin/env python3
"""Does progress survive an upgrade from an old release, and a restore of its backup? (.github/workflows/upgrade.yml)

    upgrade_check.py learn  <work>    run from the OLD release's backend/: install, record progress, export a backup
    upgrade_check.py verify <work>    run from THIS backend/: upgrade that data folder, then restore into a new one

<work> holds the data folder, the backup file and what was recorded. The catalogue to use comes from
FIXITLAB_CATALOG_DB and the release's version from FIXITLAB_APP_VERSION.
"""
import json
import os
import subprocess
import sys
from pathlib import Path


def setup(data_dir: Path) -> None:
    os.environ["FIXITLAB_DATA_DIR"] = str(data_dir)
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_desktop"
    sys.path.insert(0, os.getcwd())
    import django

    django.setup()


def snapshot(user) -> dict:
    """The learner's records, by lab slug so that two installs can be compared."""
    from apps.account_data.models import UserNote, UserPreference
    from apps.accounts.models import Profile
    from apps.labs.models import LabSession
    from apps.progress.models import UserAchievement, UserScenarioProgress
    from apps.question_bank.models import Bookmark
    from apps.tutorials.models import TutorialProgress

    return {
        "labs": {p.scenario.slug: [p.attempts, p.completed, p.best_score]
                 for p in UserScenarioProgress.objects.filter(user=user).select_related("scenario")},
        "bookmarks": sorted(Bookmark.objects.filter(user=user).values_list("scenario__slug", flat=True)),
        "notes": sorted([n.title, n.body] for n in UserNote.objects.filter(user=user, deleted_at__isnull=True)),
        "preference": UserPreference.objects.filter(user=user, key="upgrade-check").values_list("value", flat=True).first(),
        "xp": Profile.objects.get(user=user).xp,
        "achievements": sorted(UserAchievement.objects.filter(user=user).values_list("achievement", flat=True)),
        "tutorials": {p.tutorial.slug: p.completed_sections
                      for p in TutorialProgress.objects.filter(user=user).select_related("tutorial")},
        "sessions": LabSession.objects.filter(user=user).count(),
    }


def learn(work: Path) -> None:
    setup(work / "data")
    from django.conf import settings
    from django.core.management import call_command

    from apps.account_data.models import UserNote, UserPreference
    from apps.accounts.models import Profile
    from apps.labs.models import LabSession
    from apps.progress.models import UserAchievement, UserScenarioProgress
    from apps.question_bank.models import Bookmark, Scenario
    from apps.tutorials.models import Tutorial, TutorialProgress
    from desktop import lifecycle, seed
    from desktop.backup import export_backup
    from desktop.local_user import ensure_local_user

    assert seed.install_bundled_catalog(), "the old release found no catalogue to install"
    lifecycle.backup_before_upgrade()
    call_command("migrate", interactive=False, verbosity=0)
    user = ensure_local_user()
    labs = list(Scenario.objects.filter(is_active=True).order_by("slug"))
    solved = labs[:: max(1, len(labs) // 200)]  # spread over every technology
    for i, lab in enumerate(solved):
        UserScenarioProgress.objects.create(user=user, scenario=lab, attempts=1 + i % 3, completed=True, best_score=50 + i % 50)
    for lab in solved[:5]:
        Bookmark.objects.create(user=user, scenario=lab)
        LabSession.objects.create(user=user, scenario=lab, status="COMPLETED")
    UserNote.objects.create(user=user, title="before the upgrade", body="df -h first")
    UserPreference.objects.create(user=user, key="upgrade-check", value="kept")
    Profile.objects.update_or_create(user=user, defaults={"xp": 4321})
    UserAchievement.objects.create(user=user, achievement=UserAchievement.ACHIEVEMENT_CHOICES[0][0])
    TutorialProgress.objects.create(user=user, tutorial=Tutorial.objects.order_by("slug").first(), completed_sections=[1, 2])

    (work / "recorded.json").write_text(json.dumps(snapshot(user), sort_keys=True))
    (work / "backup.json").write_text(json.dumps(export_backup(user, settings.FIXITLAB_APP_VERSION)))
    print(f"recorded progress on {len(solved)} of {len(labs)} labs with {settings.FIXITLAB_APP_VERSION}")


def upgrade(work: Path) -> None:
    """Start the new release on the old data folder, the way desktop/run_server.py does."""
    setup(work / "data")
    from django.conf import settings

    from desktop import jobs, run_server, seed
    from desktop.local_user import ensure_local_user

    assert run_server.prepare_database(), "the old data folder did not open"
    assert seed.catalog_needs_refresh(), "the newer catalogue was not noticed"
    seed.refresh_catalog(jobs.Job(id="u", kind="catalog-refresh"))
    before, after = json.loads((work / "recorded.json").read_text()), snapshot(ensure_local_user())
    for key in before:
        assert json.loads(json.dumps(after[key])) == before[key], f"{key} changed in the upgrade"
    copy = Path(settings.DATA_DIR) / "backups" / f"before-{settings.FIXITLAB_APP_VERSION}.sqlite3"
    assert copy.is_file(), "no copy of the database was kept before upgrading"
    print(f"upgrade kept {len(after['labs'])} lab records and everything beside them")


def restore(work: Path) -> None:
    """A new computer: fresh install of this release, then restore the old release's backup file."""
    setup(work / "fresh")
    from apps.question_bank.models import Scenario
    from desktop import run_server
    from desktop.backup import restore_backup
    from desktop.local_user import ensure_local_user

    assert run_server.prepare_database()
    user = ensure_local_user()
    result = restore_backup(user, json.loads((work / "backup.json").read_text()))
    before, after = json.loads((work / "recorded.json").read_text()), snapshot(user)
    known = set(Scenario.objects.filter(slug__in=before["labs"]).values_list("slug", flat=True))
    gone = sorted(set(before["labs"]) - known)
    assert after["labs"] == {s: v for s, v in before["labs"].items() if s in known}, "lab records differ after restore"
    assert not gone, f"labs of the old release that this one no longer has, so a restore drops them: {gone}"
    for key in ("bookmarks", "notes", "preference", "xp", "achievements", "tutorials", "sessions"):
        assert json.loads(json.dumps(after[key])) == before[key], f"{key} differs after restore: {after[key]!r}"
    print(f"restore brought back {len(after['labs'])} lab records; skipped={result['skipped']}")


if __name__ == "__main__":
    step, folder = sys.argv[1], Path(sys.argv[2]).resolve()
    if step == "verify":  # two data folders need two processes: settings are read once
        for part in ("upgrade", "restore"):
            subprocess.run([sys.executable, __file__, part, str(folder)], check=True)  # noqa: S603
    else:
        {"learn": learn, "upgrade": upgrade, "restore": restore}[step](folder)
