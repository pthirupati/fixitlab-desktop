"""Distinct per-dataset tasks for the academy topics whose ten labs used to share one set of tests.

Dataset 1 keeps the original task in data_science_academy_catalog; datasets 2-10 are here, one task each,
for troubleshoot-datetime, production-visualization, security-statistics, automation-notebooks and
observability-exports.
Every case is one visible or hidden test (the first two are visible). Pure standard library.
"""
from __future__ import annotations

VARIANTS: dict[tuple[str, int], dict] = {}


def _task(topic, n, title, sigs, symptom, instructions, ref, cases, hints):
    stub = "\n\n".join(
        f'def {sig}:\n    """{doc}"""\n    raise NotImplementedError(\'implement {sig.split("(")[0]}\')\n'
        for sig, doc in sigs
    )
    assert len(hints) == 5 and len(cases) >= 6, (topic, n)
    hints = [hints[0], hints[1] + " All of it goes in solution.py.", *hints[2:]]
    VARIANTS[(topic, n)] = dict(
        fn=sigs[0][0].split("(")[0], title=title, stub=stub, reference=ref.lstrip("\n"), symptom=symptom,
        instructions=instructions.strip("\n") + "\n", visible=cases[:2], hidden=cases[2:], hints=list(hints),
    )


def _raises(call, exc="ValueError"):
    return f"try:\n    {call}\n    ok = False\nexcept {exc}:\n    ok = True\nassert ok"


# ═══ troubleshoot-datetime ═══════════════════════════════════════════════════
T = "troubleshoot-datetime"

_task(T, 2, "Fix SLA clocks in the support tickets feed",
      [("resolution_minutes(opened, closed)", "Whole minutes between two ISO-8601 timestamps."),
       ("sla_breaches(tickets, limit_minutes, now)", "ticket_ids that exceeded the limit, oldest first.")],
      "Tickets closed from another office show negative resolution times, and still-open tickets never breach.",
      """
The support tickets feed records each event in the agent's local zone. Implement:

  resolution_minutes(opened, closed) -> int
     - both are ISO-8601 with an offset or Z; a value with no offset is UTC
     - whole minutes elapsed (seconds are floored); closed before opened raises ValueError

  sla_breaches(tickets, limit_minutes, now) -> list of ticket_id
     - tickets are {'ticket_id', 'opened_on', 'closed_on'}; closed_on None means still open (measure up to now)
     - a ticket breaches when its elapsed minutes are MORE than limit_minutes
     - order the ids by the instant the ticket was opened, oldest first
""",
      """
from datetime import datetime, timezone


def _instant(text):
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def resolution_minutes(opened, closed):
    seconds = (_instant(closed) - _instant(opened)).total_seconds()
    if seconds < 0:
        raise ValueError("closed before opened")
    return int(seconds // 60)


def sla_breaches(tickets, limit_minutes, now):
    late = [t for t in tickets
            if resolution_minutes(t["opened_on"], t["closed_on"] or now) > limit_minutes]
    return [t["ticket_id"] for t in sorted(late, key=lambda t: _instant(t["opened_on"]))]
""",
      [("offsets are compared as instants", "assert resolution_minutes('2024-03-10T10:00:00+05:30', '2024-03-10T05:00:00Z') == 30"),
       ("open tickets are measured up to now", "t = [{'ticket_id': 'T1', 'opened_on': '2024-03-10T00:00:00Z', 'closed_on': None}]\nassert sla_breaches(t, 60, '2024-03-10T02:00:00Z') == ['T1']"),
       ("seconds are floored", "assert resolution_minutes('2024-03-10T00:00:00Z', '2024-03-10T00:01:59Z') == 1"),
       ("no offset means UTC", "assert resolution_minutes('2024-03-10 00:00:00', '2024-03-10T01:00:00+00:00') == 60"),
       ("closed before opened is an error", _raises("resolution_minutes('2024-03-10T02:00:00Z', '2024-03-10T01:00:00Z')")),
       ("exactly on the limit is not a breach", "t = [{'ticket_id': 'T1', 'opened_on': '2024-03-10T00:00:00Z', 'closed_on': '2024-03-10T01:00:00Z'}]\nassert sla_breaches(t, 60, '2024-03-11T00:00:00Z') == []\nassert sla_breaches(t, 59, '2024-03-11T00:00:00Z') == ['T1']"),
       ("oldest instant first, not oldest text", "t = [{'ticket_id': 'B', 'opened_on': '2024-03-10T08:00:00+00:00', 'closed_on': None},\n     {'ticket_id': 'A', 'opened_on': '2024-03-10T09:00:00+05:30', 'closed_on': None}]\nassert sla_breaches(t, 1, '2024-03-12T00:00:00Z') == ['A', 'B']")],
      ["A ticket opened 10:00 in India and closed 05:00 UTC lasted 30 minutes, not minus five hours. Elapsed time is a difference between instants, not between clock readings.",
       "Make every timestamp an aware datetime before subtracting; mixing naive and aware datetimes raises TypeError. An open ticket uses `now` as its end.",
       "datetime.fromisoformat reads offsets (turn a trailing 'Z' into '+00:00'); .replace(tzinfo=timezone.utc) fills in a missing zone.",
       "resolution_minutes is total_seconds() // 60, raising ValueError when negative. sla_breaches keeps tickets with minutes > limit_minutes and sorts them by the parsed opened_on, not the string.",
       "late = [t for t in tickets if resolution_minutes(t['opened_on'], t['closed_on'] or now) > limit_minutes], then sorted(late, key=lambda t: _instant(t['opened_on']))."])

_task(T, 3, "Fix time windows in the sensor readings feed",
      [("window_start(ts, minutes)", "Start of the UTC window containing ts."),
       ("downsample(readings, minutes)", "Mean temp_c per window.")],
      "Five-minute temperature averages drift because each device rounds its own local clock.",
      """
The sensor readings feed arrives from loggers in several time zones. Implement:

  window_start(ts, minutes) -> 'YYYY-MM-DDTHH:MMZ'
     - ts is ISO-8601 with an offset or Z (no offset = UTC), or epoch seconds (int/float)
     - windows are `minutes` wide and aligned to UTC midnight (1970-01-01T00:00Z)
     - minutes must be a positive integer that divides 1440, else ValueError

  downsample(readings, minutes) -> {window_start: mean temp_c}
     - readings are {'taken_on', 'temp_c'}; temp_c None is ignored (a window with only None values is omitted)
     - means rounded to 2 decimals; keys sorted
""",
      """
from datetime import datetime, timezone


def window_start(ts, minutes):
    if minutes <= 0 or 1440 % minutes:
        raise ValueError("minutes must divide a day")
    if isinstance(ts, (int, float)):
        epoch = ts
    else:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        epoch = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
    size = minutes * 60
    start = int(epoch // size) * size
    return datetime.fromtimestamp(start, tz=timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def downsample(readings, minutes):
    buckets = {}
    for r in readings:
        if r["temp_c"] is None:
            continue
        buckets.setdefault(window_start(r["taken_on"], minutes), []).append(r["temp_c"])
    return {k: round(sum(v) / len(v), 2) for k, v in sorted(buckets.items())}
""",
      [("floors to the window", "assert window_start('2024-03-10T08:07:59Z', 5) == '2024-03-10T08:05Z'"),
       ("local offsets are converted first", "assert window_start('2024-03-10T01:10:00+05:30', 60) == '2024-03-09T19:00Z'"),
       ("epoch seconds are accepted", "assert window_start(899, 15) == '1970-01-01T00:00Z' and window_start(900.5, 15) == '1970-01-01T00:15Z'"),
       ("a boundary starts its own window", "assert window_start('2024-03-10T08:05:00Z', 5) == '2024-03-10T08:05Z'"),
       ("the width must divide a day", "for bad in (0, -5, 7):\n    try:\n        window_start(0, bad)\n        raise SystemExit('accepted')\n    except ValueError:\n        pass"),
       ("means per window, sorted, None ignored", "r = downsample([{'taken_on': '2024-03-10T08:06:00Z', 'temp_c': 30}, {'taken_on': '2024-03-10T13:31:00+05:30', 'temp_c': 10},\n                {'taken_on': '2024-03-10T08:03:00Z', 'temp_c': 11}, {'taken_on': '2024-03-10T08:07:00Z', 'temp_c': None}], 5)\nassert r == {'2024-03-10T08:00Z': 10.5, '2024-03-10T08:05Z': 30.0}, r\nassert list(r) == sorted(r)"),
       ("an all-None window is omitted", "assert downsample([{'taken_on': 0, 'temp_c': None}], 5) == {}")],
      ["Two loggers reading at the same moment must land in the same window, whatever their wall clocks say. Bucket instants, not clock text.",
       "Turn every input into seconds since the epoch; flooring a number to a multiple of the window size is then simple arithmetic.",
       "An aware datetime has .timestamp(); datetime.fromtimestamp(x, tz=timezone.utc) converts back for formatting.",
       "start = int(epoch // (minutes * 60)) * minutes * 60. Reject minutes <= 0 or 1440 % minutes. In downsample skip None before creating the bucket.",
       "downsample: buckets.setdefault(window_start(r['taken_on'], minutes), []).append(r['temp_c']), then {k: round(sum(v)/len(v), 2) for k, v in sorted(buckets.items())}."])

_task(T, 4, "Fix access-log times in the web hits feed",
      [("parse_log_time(line)", "UTC time of one web-server access-log line."),
       ("hits_per_hour(lines)", "Hit counts per UTC hour.")],
      "The traffic graph is shifted by the servers' UTC offset and one bad line kills the report.",
      """
The web hits feed is raw Common Log Format, e.g.
  10.0.0.1 - - [10/Mar/2024:23:55:36 -0700] "GET /cart HTTP/1.1" 200 512

  parse_log_time(line) -> 'YYYY-MM-DDTHH:MM:SSZ'
     - read the bracketed stamp 'DD/Mon/YYYY:HH:MM:SS +HHMM' and convert it to UTC
     - return None when the line has no bracketed stamp or the stamp is invalid (never raise)

  hits_per_hour(lines) -> {'YYYY-MM-DDTHH': count}
     - bucket by UTC hour, keys sorted, unparseable lines skipped
""",
      """
import re
from datetime import datetime, timezone


def parse_log_time(line):
    m = re.search(r"\\[([^\\]]+)\\]", line or "")
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1), "%d/%b/%Y:%H:%M:%S %z")
    except ValueError:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hits_per_hour(lines):
    counts = {}
    for line in lines:
        stamp = parse_log_time(line)
        if stamp:
            counts[stamp[:13]] = counts.get(stamp[:13], 0) + 1
    return dict(sorted(counts.items()))
""",
      [("a negative offset moves forward", "assert parse_log_time('10.0.0.1 - - [10/Mar/2024:23:55:36 -0700] \"GET / HTTP/1.1\" 200 5') == '2024-03-11T06:55:36Z'"),
       ("a half-hour offset", "assert parse_log_time('h - - [10/Mar/2024:00:10:00 +0530] \"GET /\" 200 1') == '2024-03-09T18:40:00Z'"),
       ("no stamp is None", "assert parse_log_time('garbage') is None and parse_log_time('') is None"),
       ("an impossible date is None", "assert parse_log_time('h [31/Feb/2024:10:00:00 +0000] x') is None"),
       ("counts per UTC hour, sorted", "L = ['a [10/Mar/2024:10:59:59 +0000] x', 'b [10/Mar/2024:12:00:00 +0200] x', 'c [10/Mar/2024:09:00:00 +0000] x', 'junk']\nr = hits_per_hour(L)\nassert r == {'2024-03-10T09': 1, '2024-03-10T10': 2}, r\nassert list(r) == sorted(r)"),
       ("no lines, no hours", "assert hits_per_hour([]) == {} and hits_per_hour(['x']) == {}")],
      ["The stamp carries its own offset (-0700, +0530). Grouping on the printed hour ignores it, so servers in different zones disagree about the same moment.",
       "Extract only the text between the square brackets, parse it with its offset, convert to UTC, then format.",
       "re.search(r'\\[([^\\]]+)\\]', line) finds the stamp; strptime with '%d/%b/%Y:%H:%M:%S %z' parses month names and offsets.",
       "Return None both when the regex misses and when strptime raises ValueError. The hour key is the first 13 characters of the UTC text.",
       "dt = datetime.strptime(m.group(1), '%d/%b/%Y:%H:%M:%S %z').astimezone(timezone.utc); counts[stamp[:13]] = counts.get(stamp[:13], 0) + 1."])

_task(T, 5, "Fix overnight waits in the hospital visits feed",
      [("wait_minutes(arrived, seen)", "Minutes from arrival to being seen, across midnight."),
       ("shift_of(stamp)", "Which shift (date, 'day'|'night') a local timestamp belongs to.")],
      "Patients arriving before midnight show waits of -1400 minutes, and night-shift totals are split over two dates.",
      """
The hospital visits feed is in ward local time (no zones).

  wait_minutes(arrived, seen) -> int
     - both are 'HH:MM' (24h). If seen is earlier on the clock than arrived, it is the NEXT day
     - equal times are 0; anything that is not a valid 'HH:MM' raises ValueError

  shift_of(stamp) -> (date, shift)
     - stamp is 'YYYY-MM-DD HH:MM'
     - 'day' shift is 08:00 up to but not including 20:00
     - 'night' is 20:00 up to 08:00 and is dated by the day it STARTED (03:00 on the 11th -> night of the 10th)
""",
      """
from datetime import datetime, timedelta


def wait_minutes(arrived, seen):
    a = datetime.strptime(arrived, "%H:%M")
    s = datetime.strptime(seen, "%H:%M")
    return int((s - a).total_seconds() // 60) % 1440


def shift_of(stamp):
    dt = datetime.strptime(stamp, "%Y-%m-%d %H:%M")
    if 8 <= dt.hour < 20:
        return (dt.strftime("%Y-%m-%d"), "day")
    if dt.hour < 8:
        dt -= timedelta(days=1)
    return (dt.strftime("%Y-%m-%d"), "night")
""",
      [("wait across midnight", "assert wait_minutes('23:50', '00:20') == 30"),
       ("small hours belong to yesterday's night", "assert shift_of('2024-03-11 03:00') == ('2024-03-10', 'night')"),
       ("same-day wait and zero", "assert wait_minutes('09:15', '10:45') == 90 and wait_minutes('07:00', '07:00') == 0"),
       ("invalid clock values are errors", "for bad in (('25:00', '10:00'), ('10:00', 'soon'), ('', '10:00')):\n    try:\n        wait_minutes(*bad)\n        raise SystemExit('accepted')\n    except ValueError:\n        pass"),
       ("shift boundaries", "assert shift_of('2024-03-10 08:00') == ('2024-03-10', 'day')\nassert shift_of('2024-03-10 19:59') == ('2024-03-10', 'day')\nassert shift_of('2024-03-10 20:00') == ('2024-03-10', 'night')\nassert shift_of('2024-03-10 07:59') == ('2024-03-09', 'night')"),
       ("month and leap-year rollback", "assert shift_of('2024-03-01 00:30') == ('2024-02-29', 'night')\nassert shift_of('2024-01-01 01:00') == ('2023-12-31', 'night')")],
      ["A clock has no date: 00:20 after 23:50 is 30 minutes later, not 23.5 hours earlier. Work out what the raw subtraction gives and how to wrap it.",
       "Modular arithmetic handles the wrap: a day has 1440 minutes. For shifts, decide the shift from the hour, then decide which date owns it.",
       "datetime.strptime(x, '%H:%M') validates the input for you and raises ValueError on rubbish; timedelta(days=1) steps back across month ends.",
       "wait = difference_in_minutes % 1440. Day is 8 <= hour < 20; otherwise night, and when hour < 8 subtract one day before formatting.",
       "return int((s - a).total_seconds() // 60) % 1440  and, in shift_of: if dt.hour < 8: dt -= timedelta(days=1)."])

_task(T, 6, "Fix delivery due dates in the parcels feed",
      [("due_date(shipped_on, sla_days, holidays=())", "Due date counting working days only."),
       ("late_parcels(parcels, sla_days, holidays=())", "parcel_ids delivered after their due date.")],
      "Parcels shipped on Friday are reported late on Monday because weekends are counted as delivery days.",
      """
The parcels feed promises delivery in N working days.

  due_date(shipped_on, sla_days, holidays=()) -> 'YYYY-MM-DD'
     - dates are 'YYYY-MM-DD'; count sla_days WORKING days after the ship date (the ship date itself never counts)
     - Saturdays, Sundays and any date in holidays are not working days
     - sla_days 0 means the first working day on or after the ship date; negative raises ValueError

  late_parcels(parcels, sla_days, holidays=()) -> list of parcel_id, in input order
     - parcels are {'parcel_id', 'shipped_on', 'delivered_on'}; delivered_on None is never counted late
     - late means delivered strictly after the due date
""",
      """
from datetime import date, timedelta


def due_date(shipped_on, sla_days, holidays=()):
    if sla_days < 0:
        raise ValueError("sla_days must be >= 0")
    off = set(holidays)

    def working(d):
        return d.weekday() < 5 and d.isoformat() not in off

    day, left = date.fromisoformat(shipped_on), sla_days
    if left == 0:
        while not working(day):
            day += timedelta(days=1)
    while left:
        day += timedelta(days=1)
        if working(day):
            left -= 1
    return day.isoformat()


def late_parcels(parcels, sla_days, holidays=()):
    return [p["parcel_id"] for p in parcels
            if p["delivered_on"] and p["delivered_on"] > due_date(p["shipped_on"], sla_days, holidays)]
""",
      [("the weekend is skipped", "assert due_date('2024-03-08', 2) == '2024-03-12'"),
       ("delivered on the due date is on time", "p = [{'parcel_id': 1, 'shipped_on': '2024-03-08', 'delivered_on': '2024-03-11'}, {'parcel_id': 2, 'shipped_on': '2024-03-08', 'delivered_on': '2024-03-12'}]\nassert late_parcels(p, 1) == [2]"),
       ("holidays are skipped", "assert due_date('2024-03-07', 2, holidays=['2024-03-08']) == '2024-03-12'"),
       ("zero days lands on a working day", "assert due_date('2024-03-09', 0) == '2024-03-11' and due_date('2024-03-11', 0) == '2024-03-11'"),
       ("shipping on a weekend", "assert due_date('2024-03-09', 1) == '2024-03-11'"),
       ("negative SLA is an error", _raises("due_date('2024-03-08', -1)")),
       ("undelivered parcels are not listed", "assert late_parcels([{'parcel_id': 'x', 'shipped_on': '2024-01-01', 'delivered_on': None}], 1) == []")],
      ["Ship Friday with a 2-day promise: the due date is Tuesday. Adding 2 calendar days gives Sunday, which no courier meant.",
       "Walk forward one day at a time and only spend a day of the SLA when that day is a working day.",
       "date.fromisoformat parses the text, .weekday() is 5 or 6 at the weekend, timedelta(days=1) advances, .isoformat() formats.",
       "Keep a counter of working days still to spend. Treat sla_days == 0 separately (roll forward off weekends/holidays). ISO dates compare correctly as strings.",
       "while left: day += timedelta(days=1); if day.weekday() < 5 and day.isoformat() not in holidays: left -= 1. late: delivered_on and delivered_on > due_date(...)."])

_task(T, 7, "Fix deadline checks in the quiz attempts feed",
      [("is_on_time(submitted, deadline, grace_seconds=0)", "Did a submission beat the deadline?"),
       ("latest_on_time(attempts, deadline)", "Each student's last attempt that was on time.")],
      "Students abroad are marked late although they submitted before the deadline, and resubmissions pick the wrong attempt.",
      """
Quiz attempts carry ISO-8601 timestamps with the student's offset (or Z).

  is_on_time(submitted, deadline, grace_seconds=0) -> bool
     - True when the submitted instant <= deadline + grace_seconds
     - either value without an offset raises ValueError: a naive time cannot be judged

  latest_on_time(attempts, deadline) -> {student: attempt_id}
     - attempts are {'attempt_id', 'student', 'submitted_on'}
     - for each student, the on-time attempt with the latest instant (no grace); a tie keeps the higher attempt_id
     - students with no on-time attempt are absent
""",
      """
from datetime import datetime, timedelta


def _aware(text):
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp has no offset: %r" % text)
    return dt


def is_on_time(submitted, deadline, grace_seconds=0):
    return _aware(submitted) <= _aware(deadline) + timedelta(seconds=grace_seconds)


def latest_on_time(attempts, deadline):
    best = {}
    for a in attempts:
        if not is_on_time(a["submitted_on"], deadline):
            continue
        key = (_aware(a["submitted_on"]), a["attempt_id"])
        if a["student"] not in best or key > best[a["student"]]:
            best[a["student"]] = key
    return {s: k[1] for s, k in best.items()}
""",
      [("offsets are honoured", "assert is_on_time('2024-03-11T02:00:00+05:30', '2024-03-10T23:59:00Z') is True"),
       ("a later clock text can be earlier", "a = [{'attempt_id': 1, 'student': 'mo', 'submitted_on': '2024-03-10T20:00:00Z'}, {'attempt_id': 2, 'student': 'mo', 'submitted_on': '2024-03-10T22:00:00+05:00'}]\nassert latest_on_time(a, '2024-03-10T23:59:00Z') == {'mo': 1}"),
       ("the deadline itself and grace", "assert is_on_time('2024-03-10T12:00:00Z', '2024-03-10T12:00:00Z') is True\nassert is_on_time('2024-03-10T12:00:30Z', '2024-03-10T12:00:00Z') is False\nassert is_on_time('2024-03-10T12:00:30Z', '2024-03-10T12:00:00Z', 30) is True"),
       ("naive times are refused", _raises("is_on_time('2024-03-10T12:00:00', '2024-03-10T12:00:00Z')")),
       ("late attempts never win", "a = [{'attempt_id': 1, 'student': 'a', 'submitted_on': '2024-03-10T10:00:00Z'}, {'attempt_id': 2, 'student': 'a', 'submitted_on': '2024-03-10T13:00:00Z'}, {'attempt_id': 3, 'student': 'b', 'submitted_on': '2024-03-10T13:00:00Z'}]\nassert latest_on_time(a, '2024-03-10T12:00:00Z') == {'a': 1}"),
       ("ties keep the higher attempt_id", "a = [{'attempt_id': 9, 'student': 'a', 'submitted_on': '2024-03-10T10:00:00Z'}, {'attempt_id': 4, 'student': 'a', 'submitted_on': '2024-03-10T15:30:00+05:30'}]\nassert latest_on_time(a, '2024-03-10T12:00:00Z') == {'a': 9}")],
      ["'02:00+05:30 on the 11th' is 20:30 UTC on the 10th, so it beats a 23:59Z deadline. Compare instants, never the text.",
       "Aware datetimes compare correctly across offsets. Refuse naive input explicitly, because guessing a zone would be unfair to someone.",
       "datetime.fromisoformat (after replacing 'Z' with '+00:00'), then check .tzinfo; timedelta(seconds=grace_seconds) extends the deadline.",
       "For latest_on_time keep, per student, the pair (instant, attempt_id) and replace it only when the new pair is bigger; tuple comparison handles the tie.",
       "key = (_aware(a['submitted_on']), a['attempt_id']); if a['student'] not in best or key > best[a['student']]: best[a['student']] = key."])

_task(T, 8, "Fix value dates in the transactions feed",
      [("value_date(posted_on, offset_minutes, cutoff='17:00')", "The banking day a transaction settles."),
       ("totals_by_value_date(txns, offset_minutes)", "Sum of amounts per value date.")],
      "Card payments made on Friday evening are booked to Friday, so the ledger never matches the bank.",
      """
The transactions feed is stamped in UTC; the bank books in its own zone, `offset_minutes` ahead of UTC.

  value_date(posted_on, offset_minutes, cutoff='17:00') -> 'YYYY-MM-DD'
     - posted_on is ISO-8601 with an offset or Z (no offset = UTC); convert to bank local time first
     - at or after the cutoff the transaction belongs to the next day
     - a value date on Saturday or Sunday moves to the following Monday

  totals_by_value_date(txns, offset_minutes) -> {date: total}
     - txns are {'posted_on', 'amount'}; totals rounded to 2 decimals; keys sorted
""",
      """
from datetime import datetime, timedelta, timezone


def value_date(posted_on, offset_minutes, cutoff="17:00"):
    dt = datetime.fromisoformat(posted_on.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local = dt.astimezone(timezone(timedelta(minutes=offset_minutes)))
    day = local.date()
    if local.strftime("%H:%M") >= cutoff:
        day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day.isoformat()


def totals_by_value_date(txns, offset_minutes):
    out = {}
    for t in txns:
        day = value_date(t["posted_on"], offset_minutes)
        out[day] = out.get(day, 0) + t["amount"]
    return {d: round(out[d], 2) for d in sorted(out)}
""",
      [("after cutoff on Friday settles Monday", "assert value_date('2024-03-08T12:00:00Z', 330) == '2024-03-11'"),
       ("before cutoff settles the same day", "assert value_date('2024-03-07T11:00:00Z', 330) == '2024-03-07'"),
       ("the cutoff minute is already late", "assert value_date('2024-03-07T11:30:00Z', 330) == '2024-03-08'"),
       ("a custom cutoff", "assert value_date('2024-03-07T11:00:00Z', 0, cutoff='11:00') == '2024-03-08' and value_date('2024-03-07T10:59:00Z', 0, cutoff='11:00') == '2024-03-07'"),
       ("weekend mornings move to Monday", "assert value_date('2024-03-09T01:00:00Z', 0) == '2024-03-11' and value_date('2024-03-10T01:00:00Z', 0) == '2024-03-11'"),
       ("the zone decides the local day", "assert value_date('2024-03-05T02:00:00Z', -300) == '2024-03-05' and value_date('2024-03-05T20:00:00Z', 600) == '2024-03-06'"),
       ("totals per value date, sorted", "t = [{'posted_on': '2024-03-09T09:00:00Z', 'amount': 0.2}, {'posted_on': '2024-03-07T09:00:00Z', 'amount': 5}, {'posted_on': '2024-03-11T09:00:00Z', 'amount': 0.1}]\nr = totals_by_value_date(t, 0)\nassert r == {'2024-03-07': 5, '2024-03-11': 0.3} and list(r) == sorted(r), r")],
      ["Friday 17:30 in the bank's city is, for the ledger, Monday's money. Three rules apply in order: local time, cutoff, weekend.",
       "Convert to the bank's zone before reading the date or the time; a UTC date can be a different day.",
       "timezone(timedelta(minutes=offset_minutes)) builds the bank zone; zero-padded 'HH:MM' strings compare correctly; date.weekday() >= 5 is a weekend.",
       "day = local.date(); if local time >= cutoff add one day; then while day.weekday() >= 5 add one day. Sum amounts in a dict and round at the end.",
       "local = dt.astimezone(timezone(timedelta(minutes=offset_minutes))); if local.strftime('%H:%M') >= cutoff: day += timedelta(days=1)."])

_task(T, 9, "Find missing intervals in the meter reads feed",
      [("missing_slots(stamps, minutes)", "Expected read times that never arrived."),
       ("completeness(stamps, minutes)", "Percentage of expected reads present.")],
      "Billing under-charges because silent meters leave holes that nobody notices.",
      """
Meter reads should arrive every `minutes` minutes. stamps are ISO-8601 with an offset or Z (no offset = UTC),
in any order and possibly repeated.

  missing_slots(stamps, minutes) -> list of 'YYYY-MM-DDTHH:MMZ'
     - expected slots run from the earliest to the latest stamp in steps of `minutes`
     - a slot is present when some stamp is the same instant; return the missing ones in time order

  completeness(stamps, minutes) -> float
     - present expected slots / all expected slots * 100, rounded to 1 decimal
     - no stamps -> 0.0

  minutes <= 0 raises ValueError in both.
""",
      """
from datetime import datetime, timezone


def _epoch(text):
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return int((dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp())


def _slots(stamps, minutes):
    if minutes <= 0:
        raise ValueError("minutes must be positive")
    seen = {_epoch(s) for s in stamps}
    expected = range(min(seen), max(seen) + 1, minutes * 60) if seen else range(0)
    return seen, expected


def missing_slots(stamps, minutes):
    seen, expected = _slots(stamps, minutes)
    return [datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%MZ") for t in expected if t not in seen]


def completeness(stamps, minutes):
    seen, expected = _slots(stamps, minutes)
    if not expected:
        return 0.0
    return round(100 * sum(1 for t in expected if t in seen) / len(expected), 1)
""",
      [("one hole", "assert missing_slots(['2024-03-10T00:30:00Z', '2024-03-10T00:00:00Z'], 15) == ['2024-03-10T00:15Z']"),
       ("completeness of a gappy day", "assert completeness(['2024-03-10T00:00:00Z', '2024-03-10T03:00:00Z'], 60) == 50.0"),
       ("the same instant in another zone is not a gap", "s = ['2024-03-10T00:00:00Z', '2024-03-10T06:00:00+05:30', '2024-03-10T01:00:00Z']\nassert missing_slots(s, 30) == []"),
       ("duplicates do not count twice", "s = ['2024-03-10T00:00:00Z'] * 3 + ['2024-03-10T02:00:00Z']\nassert completeness(s, 60) == 66.7"),
       ("off-grid stamps fill nothing", "s = ['2024-03-10T00:00:00Z', '2024-03-10T00:14:00Z', '2024-03-10T00:30:00Z']\nassert missing_slots(s, 15) == ['2024-03-10T00:15Z'] and completeness(s, 15) == 66.7"),
       ("empty input", "assert missing_slots([], 15) == [] and completeness([], 15) == 0.0"),
       ("the interval must be positive", _raises("missing_slots(['2024-03-10T00:00:00Z'], 0)"))],
      ["A gap is something that is not there, so you cannot find it by looking at rows. Generate the timetable you expected and subtract what arrived.",
       "Turn stamps into epoch seconds and put them in a set: repeats and different offsets collapse automatically.",
       "range(first, last + 1, minutes * 60) enumerates the expected slots; `t not in seen` picks the holes.",
       "Both functions share the set and the range. completeness counts expected slots found in the set, not len(stamps), so off-grid reads do not inflate it.",
       "expected = range(min(seen), max(seen) + 1, minutes * 60); missing = [fmt(t) for t in expected if t not in seen]; percent = round(100 * hits / len(expected), 1)."])

_task(T, 10, "Fix match durations in the matches feed",
      [("parse_duration(text)", "Seconds from any of the feed's duration formats."),
       ("overlapping(matches)", "Pairs of matches that ran on one server at the same time.")],
      "Match lengths are mixed formats and the scheduler double-books servers without noticing.",
      """
The matches feed writes durations as '754', '12:34', '1:02:05' or '1h2m5s'.

  parse_duration(text) -> int seconds
     - plain digits = seconds; 'M:SS'; 'H:MM:SS'; or any non-empty ordered subset of '<n>h<n>m<n>s'
     - in the colon forms every part after the first must be two digits below 60
     - anything else raises ValueError

  overlapping(matches) -> list of (match_id, match_id)
     - matches are {'match_id', 'server', 'played_on', 'duration'}; played_on is ISO-8601 with offset or Z
     - two matches overlap when they are on the same server and their time ranges share more than an instant
     - each pair is ordered by start time (ties by match_id); the list is sorted the same way
""",
      """
import re
from datetime import datetime


def parse_duration(text):
    text = text.strip()
    if re.fullmatch(r"\\d+", text):
        return int(text)
    m = re.fullmatch(r"(\\d+):([0-5]\\d)(?::([0-5]\\d))?", text)
    if m:
        parts = [int(p) for p in m.groups() if p is not None]
        total = 0
        for p in parts:
            total = total * 60 + p
        return total
    m = re.fullmatch(r"(?:(\\d+)h)?(?:(\\d+)m)?(?:(\\d+)s)?", text)
    if text and m:
        h, mi, s = (int(p or 0) for p in m.groups())
        return h * 3600 + mi * 60 + s
    raise ValueError("bad duration: %r" % text)


def overlapping(matches):
    spans = []
    for m in matches:
        start = datetime.fromisoformat(m["played_on"].replace("Z", "+00:00")).timestamp()
        spans.append((start, m["match_id"], start + parse_duration(m["duration"]), m["server"]))
    spans.sort(key=lambda s: (s[0], s[1]))
    return [(a[1], b[1]) for i, a in enumerate(spans) for b in spans[i + 1:]
            if a[3] == b[3] and b[0] < a[2] and b[2] > a[0]]
""",
      [("the four formats", "assert [parse_duration(x) for x in ('754', '12:34', '1:02:05', '1h2m5s')] == [754, 754, 3725, 3725]"),
       ("same server, shared time", "m = [{'match_id': 'b', 'server': 's1', 'played_on': '2024-03-10T10:10:00Z', 'duration': '10:00'}, {'match_id': 'a', 'server': 's1', 'played_on': '2024-03-10T10:00:00Z', 'duration': '15:00'}]\nassert overlapping(m) == [('a', 'b')]"),
       ("partial unit forms", "assert parse_duration('45s') == 45 and parse_duration('2h') == 7200 and parse_duration('1h30s') == 3630"),
       ("junk is rejected", "for bad in ('', '1:75', '1:5', 'm5', '5s2m', 'abc', '-3'):\n    try:\n        parse_duration(bad)\n        raise SystemExit('accepted ' + bad)\n    except ValueError:\n        pass"),
       ("back-to-back is not an overlap", "m = [{'match_id': 1, 'server': 's', 'played_on': '2024-03-10T10:00:00Z', 'duration': '600'}, {'match_id': 2, 'server': 's', 'played_on': '2024-03-10T10:10:00Z', 'duration': '600'}]\nassert overlapping(m) == []"),
       ("different servers and offsets", "m = [{'match_id': 1, 'server': 's', 'played_on': '2024-03-10T10:00:00Z', 'duration': '1h'}, {'match_id': 2, 'server': 't', 'played_on': '2024-03-10T10:00:00Z', 'duration': '1h'}, {'match_id': 3, 'server': 's', 'played_on': '2024-03-10T16:00:00+05:30', 'duration': '1m'}]\nassert overlapping(m) == [(1, 3)]"),
       ("a long match overlaps several", "m = [{'match_id': i, 'server': 's', 'played_on': '2024-03-10T%s:00Z' % t, 'duration': d} for i, t, d in ((1, '10:00', '1h'), (2, '10:05', '60'), (3, '10:30', '60'))]\nassert overlapping(m) == [(1, 2), (1, 3)]")],
      ["First make every duration a number; then an overlap is a question about two [start, end) ranges on the same server.",
       "Try the formats one at a time with full-string matching so partial junk cannot sneak through. Sorting by start time makes the pair order natural.",
       "re.fullmatch for r'\\d+', r'(\\d+):([0-5]\\d)(?::([0-5]\\d))?' and r'(?:(\\d+)h)?(?:(\\d+)m)?(?:(\\d+)s)?'; fold colon parts with total * 60 + part.",
       "The unit regex also matches the empty string, so require non-empty text. Ranges a and b overlap when b.start < a.end and b.end > a.start (strict).",
       "spans = sorted((start, id, start + secs, server)); pairs = [(a[1], b[1]) for i, a in enumerate(spans) for b in spans[i+1:] if a[3] == b[3] and b[0] < a[2] and b[2] > a[0]]."])

# ═══ production-visualization ═════════════════════════════════════════════════
P = "production-visualization"

_task(P, 2, "SLA bucket chart for support tickets",
      [("bucket_counts(values, edges)", "Counts per resolution-time bucket."),
       ("cumulative_percent(counts)", "Running percentage for the Pareto line.")],
      "The SLA chart puts a ticket resolved in exactly 60 minutes in the '>60' bar and the running total ends at 99.9%.",
      """
Chart minutes_to_resolve as SLA buckets. edges are the bucket upper limits, e.g. [30, 60, 240].

  bucket_counts(values, edges) -> list of (label, count), len(edges) + 1 bars
     - buckets are RIGHT-closed: '<=30', '31-60', '61-240', '>240' (labels use the edge numbers;
       a middle label is '<previous edge + 1>-<edge>')
     - None values are ignored; edges must be non-empty and strictly increasing, else ValueError

  cumulative_percent(counts) -> list of floats
     - running total as a percentage of the total, 1 decimal; computed from running COUNTS
       (not by adding rounded percentages); all zeros when the total is 0
""",
      """
import bisect


def bucket_counts(values, edges):
    if not edges or any(b <= a for a, b in zip(edges, edges[1:])):
        raise ValueError("edges must be strictly increasing")
    labels = ["<=%s" % edges[0]]
    labels += ["%s-%s" % (a + 1, b) for a, b in zip(edges, edges[1:])]
    labels.append(">%s" % edges[-1])
    counts = [0] * (len(edges) + 1)
    for v in values:
        if v is not None:
            counts[bisect.bisect_left(edges, v)] += 1
    return list(zip(labels, counts))


def cumulative_percent(counts):
    total, running, out = sum(counts), 0, []
    for c in counts:
        running += c
        out.append(round(100 * running / total, 1) if total else 0.0)
    return out
""",
      [("labelled right-closed buckets", "assert bucket_counts([5, 30, 31, 60, 61, 999], [30, 60, 240]) == [('<=30', 2), ('31-60', 2), ('61-240', 1), ('>240', 1)]"),
       ("running percentage", "assert cumulative_percent([1, 1, 2]) == [25.0, 50.0, 100.0]"),
       ("None is ignored and empty buckets remain", "assert bucket_counts([None, 100], [30, 60]) == [('<=30', 0), ('31-60', 0), ('>60', 1)]"),
       ("a single edge", "assert bucket_counts([1, 10, 11], [10]) == [('<=10', 2), ('>10', 1)]"),
       ("edges must increase", "for bad in ([], [5, 5], [9, 3]):\n    try:\n        bucket_counts([1], bad)\n        raise SystemExit('accepted')\n    except ValueError:\n        pass"),
       ("the line always ends at 100", "assert cumulative_percent([1, 1, 1]) == [33.3, 66.7, 100.0]"),
       ("no tickets", "assert cumulative_percent([0, 0]) == [0.0, 0.0] and cumulative_percent([]) == []")],
      ["SLA promises say 'within 60 minutes', so 60 belongs to the lower bar. Decide which side of each edge is closed before writing code.",
       "Make one counter per bar (edges + 1), find the bar for each value, and build the labels from neighbouring edges.",
       "bisect.bisect_left(edges, v) returns the right-closed bucket index directly.",
       "Accumulate counts first and divide each running total by the grand total; rounding the shares and adding them drifts away from 100.",
       "counts[bisect.bisect_left(edges, v)] += 1; labels = ['<=30'] + ['%s-%s' % (a+1, b) ...] + ['>%s' % edges[-1]]; out.append(round(100 * running / total, 1))."])

_task(P, 3, "Downsampled line chart for sensor readings",
      [("envelope(values, points)", "(min, max) per chunk so spikes survive downsampling."),
       ("axis_limits(values, pad=0.1)", "Y-axis range with headroom.")],
      "The 10,000-point temperature chart is downsampled by taking every Nth value, so the overheating spike disappears.",
      """
Shrink a temp_c series for plotting without hiding spikes.

  envelope(values, points) -> list of (low, high)
     - split the series into `points` consecutive chunks whose sizes differ by at most 1
       (chunk i is values[i*n//points : (i+1)*n//points])
     - each chunk becomes (min, max) of its non-None values, or None if it has none
     - if len(values) <= points every value is its own chunk; points < 1 raises ValueError

  axis_limits(values, pad=0.1) -> (low, high)
     - min and max of the non-None values widened on each side by pad * (max - min), rounded to 3 decimals
     - a flat series is widened by 1 on each side; no data -> (0, 1)
""",
      """
def envelope(values, points):
    if points < 1:
        raise ValueError("points must be >= 1")
    n = len(values)
    points = min(points, n)
    out = []
    for i in range(points):
        chunk = [v for v in values[i * n // points:(i + 1) * n // points] if v is not None]
        out.append((min(chunk), max(chunk)) if chunk else None)
    return out


def axis_limits(values, pad=0.1):
    present = [v for v in values if v is not None]
    if not present:
        return (0, 1)
    lo, hi = min(present), max(present)
    extra = (hi - lo) * pad if hi != lo else 1
    return (round(lo - extra, 3), round(hi + extra, 3))
""",
      [("a spike survives", "assert envelope([20, 21, 99, 20, 21, 20], 2) == [(20, 99), (20, 21)]"),
       ("padded axis", "assert axis_limits([10, 30]) == (8.0, 32.0)"),
       ("uneven chunks cover everything", "assert envelope([1, 2, 3, 4, 5], 2) == [(1, 2), (3, 5)] and envelope(list(range(10)), 3) == [(0, 2), (3, 5), (6, 9)]"),
       ("short series are kept", "assert envelope([4, 7], 10) == [(4, 4), (7, 7)] and envelope([], 3) == []"),
       ("gaps stay gaps", "assert envelope([None, None, 5, None], 2) == [None, (5, 5)]"),
       ("points must be positive", _raises("envelope([1], 0)")),
       ("flat and empty axes", "assert axis_limits([21.5, 21.5]) == (20.5, 22.5) and axis_limits([None]) == (0, 1) and axis_limits([0, None, 10], pad=0) == (0, 10)")],
      ["Taking every Nth reading throws away whatever happened in between. A chart needs the extremes of each slice, not one sample of it.",
       "Cut the series into equal-as-possible slices and keep two numbers per slice. Handle the short-series case so you never make empty slices.",
       "Integer arithmetic i*n//points gives chunk boundaries with no gaps and no overlaps; min()/max() need a non-empty list, so filter None first.",
       "Set points = min(points, len(values)) after validating it. For the axis, a zero range would give a zero-height chart, so use 1 as the padding then.",
       "for i in range(points): chunk = [v for v in values[i*n//points:(i+1)*n//points] if v is not None]; out.append((min(chunk), max(chunk)) if chunk else None)."])

_task(P, 4, "Latency percentile panel for web hits",
      [("percentiles(values, wanted=(50, 95, 99))", "Nearest-rank latency percentiles."),
       ("apdex(values, target_ms)", "Apdex score of the load times.")],
      "The latency panel shows the average load time, which stays green while one user in twenty waits seconds.",
      """
Build the numbers behind a latency panel from load_ms.

  percentiles(values, wanted=(50, 95, 99)) -> {'p50': v, ...}
     - nearest-rank method: the value at position ceil(p/100 * n) (1-based) of the sorted non-None values
     - p must satisfy 0 < p <= 100, else ValueError; no data -> every entry None

  apdex(values, target_ms) -> float rounded to 2 decimals, or None with no data
     - satisfied: v <= target_ms; tolerating: v <= 4 * target_ms; otherwise frustrated
     - score = (satisfied + tolerating / 2) / n
""",
      """
import math


def percentiles(values, wanted=(50, 95, 99)):
    data = sorted(v for v in values if v is not None)
    out = {}
    for p in wanted:
        if not 0 < p <= 100:
            raise ValueError("percentile out of range: %r" % p)
        out["p%s" % p] = data[math.ceil(p * len(data) / 100) - 1] if data else None
    return out


def apdex(values, target_ms):
    data = [v for v in values if v is not None]
    if not data:
        return None
    ok = sum(1 for v in data if v <= target_ms)
    meh = sum(1 for v in data if target_ms < v <= 4 * target_ms)
    return round((ok + meh / 2) / len(data), 2)
""",
      [("nearest rank on 1..100", "assert percentiles(list(range(1, 101))) == {'p50': 50, 'p95': 95, 'p99': 99}"),
       ("apdex with all three classes", "assert apdex([100, 200, 500, 5000], 200) == 0.62"),
       ("unsorted input, small sample", "assert percentiles([900, 100, 300], wanted=(50, 100)) == {'p50': 300, 'p100': 900}"),
       ("always an observed value", "assert percentiles([10, 20], wanted=(50, 51)) == {'p50': 10, 'p51': 20}"),
       ("no data", "assert percentiles([None], wanted=(50,)) == {'p50': None} and apdex([], 100) is None"),
       ("p out of range", "for bad in (0, 101):\n    try:\n        percentiles([1], wanted=(bad,))\n        raise SystemExit('accepted')\n    except ValueError:\n        pass"),
       ("apdex boundaries are inclusive", "assert apdex([200, 800], 200) == 0.75 and apdex([801], 200) == 0.0 and apdex([None, 1], 200) == 1.0")],
      ["An average hides the tail. p95 answers 'how slow was it for the unlucky 5%', which is what users complain about.",
       "Sort once, then each percentile is just an index. Apdex is a count of two classes of requests, with tolerating ones worth half.",
       "math.ceil(p * n / 100) is the 1-based nearest rank; subtract 1 for the list index. Multiply before dividing to avoid float surprises.",
       "Filter None before sorting. Return None entries for no data rather than indexing an empty list.",
       "data[math.ceil(p * len(data) / 100) - 1]; score = (satisfied + tolerating / 2) / len(data), rounded to 2."])

_task(P, 5, "Ward-by-hour heatmap for hospital visits",
      [("heatmap(visits, wards)", "Visit counts per ward and hour of arrival."),
       ("shade(matrix, levels=4)", "Map counts to colour levels.")],
      "The heatmap has ragged rows: quiet hours are missing, so the colours are drawn under the wrong time.",
      """
Turn arrivals into a fixed-size grid.

  heatmap(visits, wards) -> list of rows, one per ward in the given order, each with 24 counts (hour 0-23)
     - visits are {'ward', 'arrived_on'} with arrived_on 'YYYY-MM-DD HH:MM'
     - visits for wards not in the list, or with arrived_on None, are ignored

  shade(matrix, levels=4) -> same shape, integers 0..levels
     - 0 stays 0; a non-zero count c gets ceil(c / largest_count * levels)
     - an all-zero matrix stays all zero; levels < 1 raises ValueError
""",
      """
import math


def heatmap(visits, wards):
    grid = {w: [0] * 24 for w in wards}
    for v in visits:
        if v["ward"] in grid and v["arrived_on"]:
            grid[v["ward"]][int(v["arrived_on"][11:13])] += 1
    return [grid[w] for w in wards]


def shade(matrix, levels=4):
    if levels < 1:
        raise ValueError("levels must be >= 1")
    top = max((c for row in matrix for c in row), default=0)
    return [[math.ceil(c * levels / top) if c else 0 for c in row] for row in matrix]
""",
      [("every ward gets 24 cells", "g = heatmap([{'ward': 'er', 'arrived_on': '2024-03-10 23:15'}], ['icu', 'er'])\nassert [len(r) for r in g] == [24, 24] and g[1][23] == 1 and sum(g[0]) == 0"),
       ("colour levels", "assert shade([[0, 1, 5, 10]]) == [[0, 1, 2, 4]]"),
       ("hours accumulate across days", "v = [{'ward': 'er', 'arrived_on': d} for d in ('2024-03-10 00:05', '2024-03-11 00:59', '2024-03-11 01:00')]\nassert heatmap(v, ['er'])[0][:3] == [2, 1, 0]"),
       ("unknown wards and missing times are ignored", "v = [{'ward': 'xx', 'arrived_on': '2024-03-10 01:00'}, {'ward': 'er', 'arrived_on': None}]\nassert heatmap(v, ['er']) == [[0] * 24]"),
       ("rows are independent lists", "g = heatmap([], ['a', 'b'])\ng[0][0] = 5\nassert g[1][0] == 0"),
       ("the maximum is taken over the whole grid", "assert shade([[2, 0], [8, 4]], levels=4) == [[1, 0], [4, 2]]"),
       ("zero grid and bad levels", "assert shade([[0, 0]]) == [[0, 0]] and shade([]) == []\ntry:\n    shade([[1]], 0)\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok")],
      ["A heatmap is a rectangle: an hour with no patients is a zero cell, not a missing one.",
       "Create the full grid of zeros first, then add visits into it. Colour levels are relative to the busiest cell of all wards.",
       "[0] * 24 per ward (a new list for each); int(arrived_on[11:13]) is the hour; max over a generator with default=0 copes with empty input.",
       "Never write [[0]*24]*len(wards): every row would be the same list. Use ceil so a single visit is still visible.",
       "grid = {w: [0]*24 for w in wards}; grid[v['ward']][hour] += 1; shade = [[math.ceil(c * levels / top) if c else 0 for c in row] for row in matrix]."])

_task(P, 6, "Stacked depot chart for parcels",
      [("stacked_series(parcels)", "One series per weight class, one column per depot."),
       ("to_percent(chart)", "Convert each column to percentages.")],
      "The stacked bar misaligns colours because depots with no heavy parcels have shorter series.",
      """
Stack parcel counts by weight class per depot. Classes by weight_kg: 'light' (< 2), 'medium' (< 10), 'heavy' (>= 10).

  stacked_series(parcels) -> {'categories': [depot, ...], 'series': {'light': [...], 'medium': [...], 'heavy': [...]}}
     - parcels are {'depot', 'weight_kg'}; rows with weight_kg None are ignored
     - categories are the depots that have at least one weighed parcel, sorted
     - every series has one count per category (zeros included), in class order light, medium, heavy

  to_percent(chart) -> a new chart of the same shape where each column is percentages with 1 decimal
     - the input chart must not change; an all-zero column stays zero
""",
      """
CLASSES = ("light", "medium", "heavy")


def stacked_series(parcels):
    rows = [p for p in parcels if p["weight_kg"] is not None]
    depots = sorted({p["depot"] for p in rows})
    series = {c: [0] * len(depots) for c in CLASSES}
    for p in rows:
        w = p["weight_kg"]
        cls = "light" if w < 2 else "medium" if w < 10 else "heavy"
        series[cls][depots.index(p["depot"])] += 1
    return {"categories": depots, "series": series}


def to_percent(chart):
    totals = [sum(col) for col in zip(*chart["series"].values())]
    series = {name: [round(100 * v / t, 1) if t else 0 for v, t in zip(vals, totals)]
              for name, vals in chart["series"].items()}
    return {"categories": list(chart["categories"]), "series": series}
""",
      [("aligned series", "p = [{'depot': 'pune', 'weight_kg': 1}, {'depot': 'delhi', 'weight_kg': 25}]\nassert stacked_series(p) == {'categories': ['delhi', 'pune'], 'series': {'light': [0, 1], 'medium': [0, 0], 'heavy': [1, 0]}}"),
       ("columns become percentages", "c = {'categories': ['a'], 'series': {'light': [1], 'medium': [1], 'heavy': [2]}}\nassert to_percent(c)['series'] == {'light': [25.0], 'medium': [25.0], 'heavy': [50.0]}"),
       ("class boundaries", "p = [{'depot': 'g', 'weight_kg': w} for w in (1.99, 2, 9.99, 10)]\nassert stacked_series(p)['series'] == {'light': [1], 'medium': [2], 'heavy': [1]}"),
       ("unweighed parcels do not create a column", "assert stacked_series([{'depot': 'goa', 'weight_kg': None}])['categories'] == []"),
       ("series keep class order", "assert list(stacked_series([])['series']) == ['light', 'medium', 'heavy']"),
       ("input chart is untouched", "c = {'categories': ['a', 'b'], 'series': {'light': [1, 0], 'medium': [0, 0], 'heavy': [1, 0]}}\nout = to_percent(c)\nassert c['series']['light'] == [1, 0] and out['series'] == {'light': [50.0, 0], 'medium': [0.0, 0], 'heavy': [50.0, 0]} and out['categories'] is not c['categories']")],
      ["Chart libraries stack series by position. Every series must have exactly one number for every depot, even when that number is 0.",
       "Fix the list of columns first, allocate zero-filled series of that length, then count into them.",
       "sorted({p['depot'] ...}) gives the columns; depots.index(depot) gives the position; zip(*series.values()) walks the chart column by column.",
       "Order the class tests small to large (< 2, < 10, else). Column totals come from all three series at the same index; guard a zero total.",
       "series = {c: [0]*len(depots) for c in ('light','medium','heavy')}; totals = [sum(col) for col in zip(*chart['series'].values())]."])

_task(P, 7, "Grade distribution pie for quiz attempts",
      [("grade_counts(scores)", "How many attempts fall in each grade."),
       ("pie_slices(counts)", "Start/end angles for each non-empty grade.")],
      "The grade pie leaves a visible crack and a score of 90 is shown as a B.",
      """
Grades from score (0-100): A >= 90, B >= 80, C >= 70, D >= 60, F below 60.

  grade_counts(scores) -> {'A': n, 'B': n, 'C': n, 'D': n, 'F': n} (all five keys, that order)
     - None means not submitted and is ignored; a score outside 0..100 raises ValueError

  pie_slices(counts) -> list of (label, start_deg, end_deg)
     - skip labels with a zero count; keep the dict's order
     - each slice starts exactly where the previous one ended; the first starts at 0, the last ends at 360
     - angles are rounded to 2 decimals from the running COUNT (no accumulated rounding error)
     - a total of zero -> []
""",
      """
def grade_counts(scores):
    out = {g: 0 for g in "ABCDF"}
    for s in scores:
        if s is None:
            continue
        if not 0 <= s <= 100:
            raise ValueError("score out of range: %r" % s)
        out["A" if s >= 90 else "B" if s >= 80 else "C" if s >= 70 else "D" if s >= 60 else "F"] += 1
    return out


def pie_slices(counts):
    total, running, out = sum(counts.values()), 0, []
    for label, n in counts.items():
        if not n:
            continue
        start = round(360 * running / total, 2)
        running += n
        out.append((label, start, round(360 * running / total, 2)))
    return out
""",
      [("boundaries go up", "assert grade_counts([90, 89.5, 80, 70, 60, 59]) == {'A': 1, 'B': 2, 'C': 1, 'D': 1, 'F': 1}"),
       ("slices are contiguous", "assert pie_slices({'A': 1, 'B': 1, 'C': 2}) == [('A', 0.0, 90.0), ('B', 90.0, 180.0), ('C', 180.0, 360.0)]"),
       ("None is ignored, all keys present", "r = grade_counts([None, 100, 0])\nassert r == {'A': 1, 'B': 0, 'C': 0, 'D': 0, 'F': 1} and list(r) == list('ABCDF')"),
       ("out-of-range scores are errors", "for bad in (-1, 101):\n    try:\n        grade_counts([bad])\n        raise SystemExit('accepted')\n    except ValueError:\n        pass"),
       ("no crack with sevenths", "s = pie_slices({'A': 1, 'B': 1, 'C': 1, 'D': 1, 'E': 1, 'F': 1, 'G': 1})\nassert s[-1][2] == 360.0 and all(a[2] == b[1] for a, b in zip(s, s[1:]))"),
       ("empty grades are skipped", "assert pie_slices({'A': 0, 'B': 3}) == [('B', 0.0, 360.0)] and pie_slices({'A': 0}) == []")],
      ["Two things to get right: which grade an exact boundary belongs to, and why adding rounded angles one by one leaves a gap.",
       "Test the grade thresholds from highest to lowest. For angles, track how many attempts have been drawn and derive each angle from that.",
       "{g: 0 for g in 'ABCDF'} keeps the order; round(360 * running / total, 2) gives an edge that both neighbouring slices share.",
       "Validate 0 <= score <= 100 after skipping None. The start of a slice is computed before adding its count, the end after.",
       "start = round(360*running/total, 2); running += n; out.append((label, start, round(360*running/total, 2)))."])

_task(P, 8, "Top accounts chart for transactions",
      [("top_with_other(txns, n)", "Largest account types plus an 'Other' bar."),
       ("short_label(amount)", "Compact axis label such as 1.5K.")],
      "The spend chart has forty unreadable bars and axis labels like 1250000.0.",
      """
Make the amount chart readable.

  top_with_other(txns, n) -> list of (name, total)
     - txns are {'account_type', 'amount'}; sum per account_type (rounded to 2 decimals)
     - the n largest totals, largest first (ties by name), then ('Other', sum of the rest) if anything is left
     - n < 1 raises ValueError

  short_label(amount) -> str
     - below 1,000: the number; thousands 'K', millions 'M', billions 'B'
     - one decimal, with a trailing '.0' removed ('2K', '1.5M'); negatives keep the '-'
     - a value that would round to '1000K' is shown as '1M' (and likewise for M -> B)
""",
      """
def top_with_other(txns, n):
    if n < 1:
        raise ValueError("n must be >= 1")
    totals = {}
    for t in txns:
        totals[t["account_type"]] = totals.get(t["account_type"], 0) + t["amount"]
    ranked = sorted(((k, round(v, 2)) for k, v in totals.items()), key=lambda kv: (-kv[1], kv[0]))
    out = ranked[:n]
    if ranked[n:]:
        out.append(("Other", round(sum(v for _, v in ranked[n:]), 2)))
    return out


def short_label(amount):
    sign, x = "-" if amount < 0 else "", abs(amount)
    units = ["", "K", "M", "B"]
    i = 0
    while i < 3 and round(x, 1) >= 1000:
        x /= 1000
        i += 1
    text = "%.1f" % x
    if text.endswith(".0"):
        text = text[:-2]
    return sign + text + units[i]
""",
      [("top two plus Other", "t = [{'account_type': k, 'amount': v} for k, v in (('card', 5), ('savings', 50), ('current', 20), ('card', 5), ('loan', 1))]\nassert top_with_other(t, 2) == [('savings', 50), ('current', 20), ('Other', 11)]"),
       ("compact labels", "assert [short_label(v) for v in (950, 2000, 1500000, 2500000000)] == ['950', '2K', '1.5M', '2.5B']"),
       ("no Other when nothing is left", "assert top_with_other([{'account_type': 'a', 'amount': 1}], 3) == [('a', 1)] and top_with_other([], 1) == []"),
       ("ties are ordered by name", "t = [{'account_type': k, 'amount': 7} for k in ('b', 'a', 'c')]\nassert top_with_other(t, 2) == [('a', 7), ('b', 7), ('Other', 7)]"),
       ("n must be positive", _raises("top_with_other([], 0)")),
       ("rounding rolls over to the next unit", "assert short_label(999999) == '1M' and short_label(999999999) == '1B' and short_label(1049) == '1K'"),
       ("negatives and small values", "assert short_label(-1500) == '-1.5K' and short_label(0) == '0' and short_label(12.5) == '12.5'")],
      ["A readable chart shows the few things that matter and folds the tail into one bar; a readable axis uses K and M.",
       "Sum per account_type, rank once, slice. For labels, keep dividing by 1000 while the value still rounds to 1000 or more.",
       "sorted(..., key=lambda kv: (-kv[1], kv[0])) ranks with name tie-break; '%.1f' % x then strip a trailing '.0'.",
       "Test round(x, 1) >= 1000 rather than x >= 1000, otherwise 999999 prints as '1000K'. Handle the sign separately with abs().",
       "while i < 3 and round(x, 1) >= 1000: x /= 1000; i += 1. Append ('Other', sum(ranked[n:])) only when ranked[n:] is not empty."])

_task(P, 9, "Multi-feeder line series for meter reads",
      [("pivot_series(reads)", "Aligned daily totals per feeder."),
       ("fill_gaps(series)", "Linear interpolation of interior gaps.")],
      "Feeder lines are drawn against different dates, so a missing day shifts one line left.",
      """
Prepare a multi-line chart of kwh.

  pivot_series(reads) -> {'x': [date, ...], 'series': {feeder: [total or None, ...]}}
     - reads are {'feeder', 'read_on' ('YYYY-MM-DD'), 'kwh'}; kwh None is ignored
     - x is every calendar day from the first to the last date that has data
     - each feeder has one entry per x: the day's total rounded to 3 decimals, or None when it reported nothing
     - feeders sorted by name

  fill_gaps(series) -> new list
     - a run of None between two numbers is filled by linear interpolation, rounded to 3 decimals
     - leading and trailing None stay None
""",
      """
from datetime import date, timedelta


def pivot_series(reads):
    totals = {}
    for r in reads:
        if r["kwh"] is None:
            continue
        key = (r["feeder"], r["read_on"])
        totals[key] = totals.get(key, 0) + r["kwh"]
    days = sorted({d for _, d in totals})
    x = []
    if days:
        day = date.fromisoformat(days[0])
        while day.isoformat() <= days[-1]:
            x.append(day.isoformat())
            day += timedelta(days=1)
    feeders = sorted({f for f, _ in totals})
    return {"x": x, "series": {f: [round(totals[(f, d)], 3) if (f, d) in totals else None for d in x]
                               for f in feeders}}


def fill_gaps(series):
    out = list(series)
    known = [i for i, v in enumerate(series) if v is not None]
    for a, b in zip(known, known[1:]):
        for i in range(a + 1, b):
            out[i] = round(series[a] + (series[b] - series[a]) * (i - a) / (b - a), 3)
    return out
""",
      [("lines share one date axis", "r = [{'feeder': 'f2', 'read_on': '2024-03-03', 'kwh': 4}, {'feeder': 'f1', 'read_on': '2024-03-01', 'kwh': 1}]\nassert pivot_series(r) == {'x': ['2024-03-01', '2024-03-02', '2024-03-03'], 'series': {'f1': [1, None, None], 'f2': [None, None, 4]}}"),
       ("interior gaps are interpolated", "assert fill_gaps([2, None, None, 8]) == [2, 4.0, 6.0, 8]"),
       ("same-day reads are summed", "r = [{'feeder': 'f', 'read_on': '2024-03-01', 'kwh': 0.1}, {'feeder': 'f', 'read_on': '2024-03-01', 'kwh': 0.2}]\nassert pivot_series(r)['series'] == {'f': [0.3]}"),
       ("month boundaries and zero", "r = [{'feeder': 'f', 'read_on': '2024-02-28', 'kwh': 0}, {'feeder': 'f', 'read_on': '2024-03-01', 'kwh': 1}]\nassert pivot_series(r) == {'x': ['2024-02-28', '2024-02-29', '2024-03-01'], 'series': {'f': [0, None, 1]}}"),
       ("None reads and empty input", "assert pivot_series([{'feeder': 'f', 'read_on': '2024-03-01', 'kwh': None}]) == {'x': [], 'series': {}}"),
       ("edges stay empty", "v = [None, 1, None, 2, None]\nassert fill_gaps(v) == [None, 1, 1.5, 2, None] and v == [None, 1, None, 2, None]\nassert fill_gaps([None, None]) == [None, None]")],
      ["Lines can only be compared when they share one x axis with every day on it, including days on which nobody reported.",
       "Aggregate into {(feeder, date): total}, build the full date range, then look each pair up.",
       "date.fromisoformat and timedelta(days=1) build the axis; for gaps, collect the indexes of known points and work on each neighbouring pair.",
       "Use `key in totals`, not truthiness, so a real 0 kwh is not turned into None. Interpolation: a + (b - a) * steps_done / gap_length.",
       "for a, b in zip(known, known[1:]): for i in range(a+1, b): out[i] = round(series[a] + (series[b]-series[a]) * (i-a) / (b-a), 3)."])

_task(P, 10, "Sparkline and ticks for matches",
      [("sparkline(values)", "Unicode block sparkline."),
       ("nice_ticks(top, max_ticks=5)", "Round axis ticks from 0 to at least top.")],
      "The duration chart has axis ticks like 0, 437.4, 874.8 and no inline trend for each map.",
      """
Small chart helpers for duration_s.

  sparkline(values) -> str, one character per value using '▁▂▃▄▅▆▇█'
     - the minimum maps to '▁', the maximum to '█', others to index round((v - min) / (max - min) * 7)
     - None shows as a space; a flat series uses '▁'; no values -> ''

  nice_ticks(top, max_ticks=5) -> list of ints starting at 0
     - the step is the smallest of 1, 2, 5, 10, 20, 50, 100, ... for which the ticks 0, step, ... reaching
       the first multiple >= top number at most max_ticks
     - top <= 0 -> [0]; max_ticks < 2 raises ValueError
""",
      """
def sparkline(values):
    blocks = "▁▂▃▄▅▆▇█"
    present = [v for v in values if v is not None]
    lo = min(present, default=0)
    span = max(present, default=0) - lo
    return "".join(" " if v is None else blocks[round((v - lo) / span * 7) if span else 0] for v in values)


def nice_ticks(top, max_ticks=5):
    if max_ticks < 2:
        raise ValueError("max_ticks must be >= 2")
    if top <= 0:
        return [0]
    scale = 1
    while True:
        for base in (1, 2, 5):
            step = base * scale
            count = int(-(-top // step))
            if count + 1 <= max_ticks:
                return [i * step for i in range(count + 1)]
        scale *= 10
""",
      [("full range of blocks", "assert sparkline([0, 1, 2, 3, 4, 5, 6, 7]) == '▁▂▃▄▅▆▇█'"),
       ("round ticks", "assert nice_ticks(1750) == [0, 500, 1000, 1500, 2000]"),
       ("gaps and scaling", "assert sparkline([100, None, 800]) == '▁ █'"),
       ("flat, empty, all None", "assert sparkline([9, 9]) == '▁▁' and sparkline([]) == '' and sparkline([None]) == ' '"),
       ("small and exact tops", "assert nice_ticks(3) == [0, 1, 2, 3] and nice_ticks(100) == [0, 50, 100] and nice_ticks(8, max_ticks=5) == [0, 2, 4, 6, 8]"),
       ("tighter tick budget", "assert nice_ticks(95, max_ticks=3) == [0, 50, 100] and nice_ticks(5, max_ticks=2) == [0, 5]"),
       ("edge cases", "assert nice_ticks(0) == [0] and nice_ticks(-4) == [0]\ntry:\n    nice_ticks(10, 1)\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok")],
      ["Good axes use steps people can count in (1, 2, 5 times a power of ten); a sparkline just rescales each value onto eight heights.",
       "Sparkline: normalise to 0..1, multiply by 7. Ticks: try steps in increasing order and take the first that fits the budget.",
       "-(-top // step) is a ceiling division; loop over (1, 2, 5) inside a while loop that multiplies the scale by 10.",
       "Guard a zero span before dividing. The tick count includes the 0, so it is ceil(top/step) + 1.",
       "count = int(-(-top // step)); if count + 1 <= max_ticks: return [i * step for i in range(count + 1)]."])

# ═══ security-statistics ══════════════════════════════════════════════════════
S = "security-statistics"

_task(S, 2, "Spot stalled cases in the support tickets",
      [("quartiles(values)", "Q1, median, Q3 by linear interpolation."),
       ("iqr_outliers(tickets, k=1.5)", "Tickets outside the Tukey fences.")],
      "A few week-long tickets inflate the mean so much that the three-sigma alert never fires.",
      """
Use the interquartile range, which outliers cannot drag around.

  quartiles(values) -> (q1, q2, q3) over the non-None values, each rounded to 2 decimals
     - quantile p sits at position (n-1)*p of the sorted data, interpolated linearly; no data -> None

  iqr_outliers(tickets, k=1.5) -> list of ticket_id in input order
     - tickets are {'ticket_id', 'minutes_to_resolve'}; None minutes are ignored
     - flag values below q1 - k*IQR or above q3 + k*IQR
     - fewer than 4 values -> []
""",
      """
def quartiles(values):
    data = sorted(v for v in values if v is not None)
    if not data:
        return None
    out = []
    for p in (0.25, 0.5, 0.75):
        pos = (len(data) - 1) * p
        lo = int(pos)
        hi = min(lo + 1, len(data) - 1)
        out.append(round(data[lo] + (data[hi] - data[lo]) * (pos - lo), 2))
    return tuple(out)


def iqr_outliers(tickets, k=1.5):
    values = [t["minutes_to_resolve"] for t in tickets if t["minutes_to_resolve"] is not None]
    if len(values) < 4:
        return []
    q1, _, q3 = quartiles(values)
    low, high = q1 - k * (q3 - q1), q3 + k * (q3 - q1)
    return [t["ticket_id"] for t in tickets
            if t["minutes_to_resolve"] is not None and not low <= t["minutes_to_resolve"] <= high]
""",
      [("interpolated quartiles", "assert quartiles([4, 1, 3, 2]) == (1.75, 2.5, 3.25)"),
       ("the stalled ticket is flagged", "t = [{'ticket_id': i, 'minutes_to_resolve': m} for i, m in enumerate([30, 35, 40, 45, 50, 9000])]\nassert iqr_outliers(t) == [5]"),
       ("None is skipped", "assert quartiles([None, 10]) == (10, 10, 10) and quartiles([None]) is None"),
       ("unusually fast closes are flagged too", "t = [{'ticket_id': i, 'minutes_to_resolve': m} for i, m in enumerate([500, 510, 520, 530, 540, 1, None])]\nassert iqr_outliers(t) == [5]"),
       ("too few tickets", "t = [{'ticket_id': i, 'minutes_to_resolve': m} for i, m in enumerate([1, 1, 999])]\nassert iqr_outliers(t) == []"),
       ("k widens the fences", "t = [{'ticket_id': i, 'minutes_to_resolve': m} for i, m in enumerate([10, 11, 12, 13, 14, 20])]\nassert iqr_outliers(t, k=1.5) == [5] and iqr_outliers(t, k=10) == []"),
       ("values on a fence are not outliers", "t = [{'ticket_id': i, 'minutes_to_resolve': m} for i, m in enumerate([5, 5, 5, 5])]\nassert iqr_outliers(t) == []")],
      ["Mean and standard deviation are themselves distorted by the very tickets you are hunting. Quartiles barely move when one value is huge.",
       "Sort the durations, read the 25th and 75th percentiles, and build fences k IQRs beyond them.",
       "pos = (n - 1) * p; blend data[int(pos)] and the next element by the fraction of pos.",
       "Compute fences from the non-None values but walk the original tickets when collecting ids. Use strict comparisons: a value on a fence is normal.",
       "low, high = q1 - k*(q3-q1), q3 + k*(q3-q1); flag when not low <= minutes <= high."])

_task(S, 3, "Spot tampered probes in the sensor readings",
      [("spikes(values, window, threshold)", "Jumps relative to the readings just before."),
       ("stuck_runs(values, min_len)", "Stretches where the sensor repeats one value.")],
      "A frozen probe reports the same temperature for hours and sudden jumps hide inside the daily spread.",
      """
Detect two faults in a temp_c series.

  spikes(values, window, threshold) -> list of indexes
     - index i is a spike when |values[i] - median(previous `window` non-None readings)| > threshold
     - earlier readings already flagged as spikes are NOT part of that history
     - None readings are never flagged; nothing is judged until `window` good readings exist

  stuck_runs(values, min_len) -> list of (start_index, length)
     - maximal runs of the identical non-None value at consecutive positions with length >= min_len
     - window < 1 or min_len < 2 raises ValueError
""",
      """
import statistics


def spikes(values, window, threshold):
    if window < 1:
        raise ValueError("window must be >= 1")
    good, out = [], []
    for i, v in enumerate(values):
        if v is None:
            continue
        if len(good) >= window and abs(v - statistics.median(good[-window:])) > threshold:
            out.append(i)
        else:
            good.append(v)
    return out


def stuck_runs(values, min_len):
    if min_len < 2:
        raise ValueError("min_len must be >= 2")
    out, start = [], 0
    for i in range(1, len(values) + 1):
        if i == len(values) or values[i] != values[start]:
            if values[start] is not None and i - start >= min_len:
                out.append((start, i - start))
            start = i
    return out
""",
      [("a single jump", "assert spikes([20, 21, 20, 80, 21], 3, 10) == [3]"),
       ("a frozen probe", "assert stuck_runs([1, 5, 5, 5, 2], 3) == [(1, 3)]"),
       ("spikes do not poison the history", "assert spikes([20, 20, 20, 90, 90, 90, 21], 3, 10) == [3, 4, 5]"),
       ("warm-up and None", "assert spikes([99, None, 1], 2, 5) == [] and spikes([20, None, 20, None, 60], 2, 5) == [4]"),
       ("runs at both ends", "assert stuck_runs([7, 7, 1, 2, 2], 2) == [(0, 2), (3, 2)]"),
       ("None breaks a run and is never one", "assert stuck_runs([None, None, None, 4, None, 4], 2) == []"),
       ("bad arguments", "for call in (lambda: spikes([1], 0, 1), lambda: stuck_runs([1], 1)):\n    try:\n        call()\n        raise SystemExit('accepted')\n    except ValueError:\n        pass\nassert stuck_runs([], 2) == []")],
      ["A spike is unusual compared with what just happened, not with the whole day. A stuck sensor is the opposite: suspiciously unchanged.",
       "Keep a list of trusted readings and compare each new one with the median of its last `window` entries. For runs, remember where the current value started.",
       "statistics.median over good[-window:]; for runs iterate to len(values) inclusive so the final run gets closed.",
       "Append a reading to the history only when it was not flagged, otherwise two spikes in a row make the third look normal. Skip None in both functions.",
       "if len(good) >= window and abs(v - statistics.median(good[-window:])) > threshold: out.append(i) else: good.append(v)."])

_task(S, 4, "Spot abusive requests in the web hits",
      [("mad(values)", "Median absolute deviation."),
       ("robust_outliers(hits, limit=3.5)", "Hits with an extreme modified z-score.")],
      "A burst of very slow requests raised the average so much that the slow ones no longer look unusual.",
      """
Score load_ms with the modified z-score.

  mad(values) -> median of |v - median| over the non-None values (None when there is no data)

  robust_outliers(hits, limit=3.5) -> list of (hit_id, score), largest |score| first (ties keep input order)
     - hits are {'hit_id', 'load_ms'}; None load_ms is ignored
     - score = 0.6745 * (v - median) / MAD, rounded to 2 decimals
     - flag when |score| > limit (compare the unrounded score)
     - if MAD is 0, return []
""",
      """
import statistics


def mad(values):
    data = [v for v in values if v is not None]
    if not data:
        return None
    mid = statistics.median(data)
    return statistics.median(abs(v - mid) for v in data)


def robust_outliers(hits, limit=3.5):
    data = [(h["hit_id"], h["load_ms"]) for h in hits if h["load_ms"] is not None]
    spread = mad([v for _, v in data])
    if not spread:
        return []
    mid = statistics.median(v for _, v in data)
    scored = [(i, 0.6745 * (v - mid) / spread) for i, v in data]
    flagged = sorted((s for s in scored if abs(s[1]) > limit), key=lambda s: -abs(s[1]))
    return [(i, round(s, 2)) for i, s in flagged]
""",
      [("median absolute deviation", "assert mad([1, 2, 3, 4, 100]) == 1"),
       ("the slow request is scored", "h = [{'hit_id': i, 'load_ms': v} for i, v in enumerate([100, 110, 90, 105, 95, 1000])]\nassert robust_outliers(h) == [(5, 80.72)]"),
       ("no data", "assert mad([]) is None and mad([None]) is None and robust_outliers([]) == []"),
       ("zero spread flags nothing", "h = [{'hit_id': i, 'load_ms': v} for i, v in enumerate([5, 5, 5, 5, 500])]\nassert robust_outliers(h) == []"),
       ("both tails, worst first", "h = [{'hit_id': k, 'load_ms': v} for k, v in (('a', 500), ('b', 505), ('c', 495), ('d', 510), ('e', 490), ('slow', 900), ('fast', 1), ('x', None))]\nr = robust_outliers(h)\nassert [i for i, _ in r] == ['fast', 'slow'] and r[0][1] < 0 < r[1][1], r"),
       ("the limit is respected", "h = [{'hit_id': i, 'load_ms': v} for i, v in enumerate([10, 11, 12, 13, 14, 20])]\nassert robust_outliers(h, limit=100) == [] and [i for i, _ in robust_outliers(h, limit=2)] == [5]")],
      ["If the outliers are part of the average and the spread you compare them against, they can hide themselves. Medians resist that.",
       "Find the median, then the median of the distances from it (the MAD); express each request's distance in MADs, scaled by 0.6745.",
       "statistics.median works on any iterable, including a generator of abs differences.",
       "A MAD of 0 means more than half the values are identical; return [] instead of dividing. Sort by -abs(score); sorted() keeps ties in input order.",
       "scored = [(i, 0.6745 * (v - mid) / spread) for i, v in data]; keep abs(score) > limit; round only in the returned tuples."])

_task(S, 5, "Spot ward-level anomalies in the hospital visits",
      [("ward_stats(visits)", "Mean and sample stdev of wait per ward."),
       ("unusual_waits(visits, k=2.0)", "Visits far from their own ward's norm.")],
      "A 90-minute ICU wait goes unnoticed because it is normal for the emergency room.",
      """
Judge each wait against its own ward.

  ward_stats(visits) -> {ward: (mean, stdev)} rounded to 2 decimals
     - visits are {'visit_id', 'ward', 'wait_min'}; None waits are ignored
     - stdev is the sample standard deviation, None with fewer than 2 waits; wards with no waits are absent

  unusual_waits(visits, k=2.0) -> list of visit_id in input order
     - a visit is unusual when |wait - mean| > k * stdev of the OTHER visits in the same ward
       (leave the visit itself out)
     - needs at least 3 other waits in the ward; if their stdev is 0, any different value is unusual
""",
      """
import statistics


def _by_ward(visits):
    wards = {}
    for i, v in enumerate(visits):
        if v["wait_min"] is not None:
            wards.setdefault(v["ward"], []).append((i, v["wait_min"]))
    return wards


def ward_stats(visits):
    out = {}
    for ward, items in _by_ward(visits).items():
        vals = [x for _, x in items]
        out[ward] = (round(statistics.fmean(vals), 2),
                     round(statistics.stdev(vals), 2) if len(vals) > 1 else None)
    return out


def unusual_waits(visits, k=2.0):
    flagged = []
    for items in _by_ward(visits).values():
        for i, x in items:
            others = [y for j, y in items if j != i]
            if len(others) >= 3 and abs(x - statistics.fmean(others)) > k * statistics.stdev(others):
                flagged.append(i)
    return [visits[i]["visit_id"] for i in sorted(flagged)]
""",
      [("statistics are per ward", "v = [{'visit_id': i, 'ward': w, 'wait_min': m} for i, (w, m) in enumerate([('er', 60), ('er', 80), ('icu', 5)])]\nassert ward_stats(v) == {'er': (70.0, 14.14), 'icu': (5.0, None)}"),
       ("ICU outlier found despite a busy ER", "v = [{'visit_id': i, 'ward': w, 'wait_min': m} for i, (w, m) in enumerate([('icu', 5), ('er', 80), ('icu', 6), ('er', 100), ('icu', 7), ('er', 80), ('icu', 90), ('er', 100)])]\nassert unusual_waits(v) == [6]"),
       ("None waits are skipped", "assert ward_stats([{'visit_id': 1, 'ward': 'opd', 'wait_min': None}]) == {}"),
       ("needs three peers", "v = [{'visit_id': i, 'ward': 'er', 'wait_min': m} for i, m in enumerate([1, 2, 500])]\nassert unusual_waits(v) == []"),
       ("identical peers", "v = [{'visit_id': i, 'ward': 'er', 'wait_min': m} for i, m in enumerate([10, 10, 10, 11])]\nassert unusual_waits(v) == [3]"),
       ("results follow input order", "v = [{'visit_id': n, 'ward': w, 'wait_min': m} for n, w, m in (('z', 'b', 99), ('y', 'a', 1), ('x', 'a', 1), ('w', 'b', 5), ('v', 'a', 50), ('u', 'b', 5), ('t', 'a', 1), ('s', 'b', 5))]\nassert unusual_waits(v) == ['z', 'v'], unusual_waits(v)")],
      ["'Long' depends on where you are. Group by ward first, then ask whether a visit is far from that ward's usual wait.",
       "Judge each visit against the other visits only: a big value included in its own mean and stdev shrinks its own score.",
       "Keep (index, wait) pairs per ward so you can exclude one by index and still return results in input order; statistics.fmean and stdev do the maths.",
       "stdev needs at least two numbers (you require three peers anyway). With zero spread the > test naturally flags any different value.",
       "others = [y for j, y in items if j != i]; if len(others) >= 3 and abs(x - fmean(others)) > k * stdev(others): flag i."])

_task(S, 6, "Spot weight fraud in the parcels",
      [("weight_mismatches(parcels, tolerance_pct=10, min_kg=0.5)", "Parcels whose measured weight disagrees with the label."),
       ("repeat_senders(parcels, mismatched_ids, min_count=2)", "Senders behind repeated mismatches.")],
      "Senders declare 2 kg for 9 kg boxes and nobody compares the label with the depot scale.",
      """
Compare declared and measured weight_kg.

  weight_mismatches(parcels, tolerance_pct=10, min_kg=0.5) -> list of (parcel_id, diff_kg), largest diff first
     - parcels are {'parcel_id', 'sender', 'declared_kg', 'weight_kg'}
     - diff = weight_kg - declared_kg (positive = under-declared), rounded to 3 decimals
     - flag only when |diff| > min_kg AND |diff| > tolerance_pct % of declared_kg
     - skip parcels with either weight None; declared_kg <= 0 is always flagged if measured
     - order by |diff| descending, ties keep input order

  repeat_senders(parcels, mismatched_ids, min_count=2) -> sorted senders with at least min_count
     UNDER-declared parcels among mismatched_ids
""",
      """
def weight_mismatches(parcels, tolerance_pct=10, min_kg=0.5):
    out = []
    for p in parcels:
        declared, measured = p["declared_kg"], p["weight_kg"]
        if declared is None or measured is None:
            continue
        diff = measured - declared
        if declared <= 0 or (abs(diff) > min_kg and abs(diff) > declared * tolerance_pct / 100):
            out.append((p["parcel_id"], round(diff, 3)))
    return sorted(out, key=lambda t: -abs(t[1]))


def repeat_senders(parcels, mismatched_ids, min_count=2):
    wanted, counts = set(mismatched_ids), {}
    for p in parcels:
        if p["parcel_id"] in wanted and (p["weight_kg"] or 0) > (p["declared_kg"] or 0):
            counts[p["sender"]] = counts.get(p["sender"], 0) + 1
    return sorted(s for s, n in counts.items() if n >= min_count)
""",
      [("both thresholds must be exceeded", "p = [{'parcel_id': 1, 'sender': 'a', 'declared_kg': 2, 'weight_kg': 9}, {'parcel_id': 2, 'sender': 'a', 'declared_kg': 2, 'weight_kg': 2.4}, {'parcel_id': 3, 'sender': 'a', 'declared_kg': 100, 'weight_kg': 108}]\nassert weight_mismatches(p) == [(1, 7)]"),
       ("repeat offenders", "p = [{'parcel_id': i, 'sender': s, 'declared_kg': 1, 'weight_kg': 5} for i, s in enumerate(['z', 'a', 'z', 'a', 'q'])]\nassert repeat_senders(p, [0, 1, 2, 3, 4]) == ['a', 'z']"),
       ("over-declared is flagged but negative, biggest first", "p = [{'parcel_id': 'x', 'sender': 's', 'declared_kg': 5, 'weight_kg': 7}, {'parcel_id': 'y', 'sender': 's', 'declared_kg': 20, 'weight_kg': 10}]\nassert weight_mismatches(p) == [('y', -10), ('x', 2)]"),
       ("missing and zero declarations", "p = [{'parcel_id': 1, 'sender': 's', 'declared_kg': None, 'weight_kg': 3}, {'parcel_id': 2, 'sender': 's', 'declared_kg': 0, 'weight_kg': 0.2}, {'parcel_id': 3, 'sender': 's', 'declared_kg': 1, 'weight_kg': None}]\nassert weight_mismatches(p) == [(2, 0.2)]"),
       ("tolerances are adjustable", "p = [{'parcel_id': 1, 'sender': 's', 'declared_kg': 100, 'weight_kg': 108}]\nassert weight_mismatches(p, tolerance_pct=5) == [(1, 8)] and weight_mismatches(p, tolerance_pct=5, min_kg=20) == []"),
       ("only listed, under-declared parcels count", "p = [{'parcel_id': 1, 'sender': 's', 'declared_kg': 9, 'weight_kg': 1}, {'parcel_id': 2, 'sender': 's', 'declared_kg': 1, 'weight_kg': 9}]\nassert repeat_senders(p, [1, 2], min_count=1) == ['s'] and repeat_senders(p, [1, 2]) == [] and repeat_senders(p, [], min_count=1) == []")],
      ["Scales are not exact, so a small difference is noise. Require the gap to be large both in kilograms and relative to the label.",
       "Compute diff once per parcel; apply the two thresholds with `and`; keep the sign so under-declaring can be told apart.",
       "declared * tolerance_pct / 100 is the relative limit; sorted(key=lambda t: -abs(t[1])) is stable for ties.",
       "Check for None before subtracting and treat declared <= 0 as flagged. For senders, count only mismatched ids where measured exceeds declared.",
       "if declared <= 0 or (abs(diff) > min_kg and abs(diff) > declared * tolerance_pct / 100): out.append((parcel_id, round(diff, 3)))."])

_task(S, 7, "Spot cheating in the quiz attempts",
      [("rushed(attempts, min_seconds_per_question=5, min_score=80)", "High scores achieved implausibly fast."),
       ("copied_pairs(attempts, min_shared_wrong=3)", "Students who share the same wrong answers.")],
      "Two students hand in identical wrong answers and a 20-question quiz is aced in 30 seconds.",
      """
Flag suspicious quiz attempts.

  rushed(attempts, min_seconds_per_question=5, min_score=80) -> sorted attempt_ids
     - attempts are {'attempt_id', 'student', 'seconds', 'score', 'answers': [..]}
     - rushed when score >= min_score and seconds < len(answers) * min_seconds_per_question

  copied_pairs(attempts, key, min_shared_wrong=3) -> list of (attempt_id, attempt_id, shared)
     - key is the list of correct answers
     - shared = number of questions both answered with the SAME WRONG option (a None answer is blank, never counts)
     - report pairs from different students with shared >= min_shared_wrong; each pair has the smaller id first;
       list ordered by shared descending, then ids
""",
      """
from itertools import combinations


def rushed(attempts, min_seconds_per_question=5, min_score=80):
    return sorted(a["attempt_id"] for a in attempts
                  if a["score"] >= min_score and a["seconds"] < len(a["answers"]) * min_seconds_per_question)


def copied_pairs(attempts, key, min_shared_wrong=3):
    out = []
    for a, b in combinations(sorted(attempts, key=lambda x: x["attempt_id"]), 2):
        if a["student"] == b["student"]:
            continue
        shared = sum(1 for x, y, right in zip(a["answers"], b["answers"], key)
                     if x is not None and x == y and x != right)
        if shared >= min_shared_wrong:
            out.append((a["attempt_id"], b["attempt_id"], shared))
    return sorted(out, key=lambda t: (-t[2], t[0], t[1]))
""",
      [("too fast and too good", "a = [{'attempt_id': 2, 'student': 'a', 'seconds': 30, 'score': 95, 'answers': ['a'] * 20}, {'attempt_id': 1, 'student': 'b', 'seconds': 900, 'score': 95, 'answers': ['a'] * 20}]\nassert rushed(a) == [2]"),
       ("shared wrong answers", "K = ['a', 'b', 'c', 'd']\na = [{'attempt_id': 5, 'student': 'x', 'answers': ['b', 'c', 'd', 'd']}, {'attempt_id': 3, 'student': 'y', 'answers': ['b', 'c', 'd', 'a']}]\nassert copied_pairs(a, K) == [(3, 5, 3)]"),
       ("fast but failing is not flagged; limit is strict", "a = [{'attempt_id': 1, 'student': 'a', 'seconds': 1, 'score': 20, 'answers': ['a'] * 4}, {'attempt_id': 2, 'student': 'a', 'seconds': 20, 'score': 100, 'answers': ['a'] * 4}]\nassert rushed(a) == []"),
       ("correct answers are not evidence", "K = ['a'] * 5\na = [{'attempt_id': i, 'student': i, 'answers': ['a'] * 5} for i in (1, 2)]\nassert copied_pairs(a, K, 1) == []"),
       ("blanks do not count", "K = ['a'] * 4\na = [{'attempt_id': i, 'student': i, 'answers': [None] * 4} for i in (1, 2)]\nassert copied_pairs(a, K, 1) == []"),
       ("a student's own retakes are ignored", "K = ['a'] * 3\na = [{'attempt_id': i, 'student': 'same', 'answers': ['b'] * 3} for i in (1, 2)]\nassert copied_pairs(a, K) == []"),
       ("strongest evidence first", "K = ['a'] * 4\nA = lambda i, s, t: {'attempt_id': i, 'student': s, 'answers': list(t)}\nassert copied_pairs([A(1, 'p', 'bbba'), A(2, 'q', 'bbba'), A(3, 'r', 'cccc'), A(4, 's', 'cccc')], K) == [(3, 4, 4), (1, 2, 3)]")],
      ["Two students both getting a question right proves nothing; choosing the same wrong option again and again is unlikely by chance.",
       "One check is per attempt (time against question count), the other is per pair of attempts.",
       "itertools.combinations over attempts sorted by attempt_id yields every pair once with the smaller id first; zip the two answer lists with the key.",
       "Count positions where x is not None, x == y and x != correct. Skip pairs from the same student and sort by (-shared, id, id).",
       "shared = sum(1 for x, y, right in zip(a['answers'], b['answers'], key) if x is not None and x == y and x != right)."])

_task(S, 8, "Spot card fraud in the transactions",
      [("bursts(txns, max_count, window_seconds)", "Accounts transacting too often in a short window."),
       ("structuring(txns, limit, margin_pct=5, min_count=3)", "Accounts repeatedly staying just under the limit.")],
      "Stolen cards are drained with rapid small payments, and deposits are split to stay under the reporting limit.",
      """
txns are {'account', 'ts' (epoch seconds), 'amount'}, in any order.

  bursts(txns, max_count, window_seconds) -> sorted account list
     - an account is flagged when it has MORE than max_count transactions whose timestamps lie within a
       window of window_seconds (first and last differ by at most window_seconds)

  structuring(txns, limit, margin_pct=5, min_count=3) -> {account: (count, total)}
     - 'just under' means limit * (1 - margin_pct/100) <= amount < limit
     - include accounts with at least min_count such transactions; total rounded to 2 decimals

  max_count < 1 or window_seconds < 0 raises ValueError.
""",
      """
def bursts(txns, max_count, window_seconds):
    if max_count < 1 or window_seconds < 0:
        raise ValueError("bad window")
    times = {}
    for t in txns:
        times.setdefault(t["account"], []).append(t["ts"])
    flagged = []
    for account, ts in times.items():
        ts.sort()
        if any(ts[i + max_count] - ts[i] <= window_seconds for i in range(len(ts) - max_count)):
            flagged.append(account)
    return sorted(flagged)


def structuring(txns, limit, margin_pct=5, min_count=3):
    floor = limit * (1 - margin_pct / 100)
    found = {}
    for t in txns:
        if floor <= t["amount"] < limit:
            found.setdefault(t["account"], []).append(t["amount"])
    return {a: (len(v), round(sum(v), 2)) for a, v in found.items() if len(v) >= min_count}
""",
      [("four in a minute", "t = [{'account': 'c1', 'ts': s, 'amount': 1} for s in (50, 0, 20, 40)]\nassert bursts(t, 3, 60) == ['c1']"),
       ("split deposits", "t = [{'account': 'a', 'ts': i, 'amount': v} for i, v in enumerate([9900, 9600, 9999, 100])]\nassert structuring(t, 10000) == {'a': (3, 29499)}"),
       ("exactly max_count is allowed", "t = [{'account': 'c', 'ts': s, 'amount': 1} for s in (0, 1, 2)]\nassert bursts(t, 3, 60) == []"),
       ("the window edge is inclusive and sliding", "t = [{'account': 'c', 'ts': s, 'amount': 1} for s in (0, 100, 130, 160)]\nassert bursts(t, 2, 60) == ['c'] and bursts(t, 2, 59) == []"),
       ("accounts are separate", "t = [{'account': a, 'ts': 0, 'amount': 1} for a in ('x', 'y', 'z')]\nassert bursts(t, 1, 10) == []"),
       ("limit itself is not just under", "t = [{'account': 'a', 'ts': i, 'amount': 10000} for i in range(3)] + [{'account': 'b', 'ts': i, 'amount': 9500} for i in range(3)]\nassert structuring(t, 10000) == {'b': (3, 28500)} and structuring(t, 10000, margin_pct=1) == {}"),
       ("bad arguments", "for call in (lambda: bursts([], 0, 1), lambda: bursts([], 1, -1)):\n    try:\n        call()\n        raise SystemExit('accepted')\n    except ValueError:\n        pass")],
      ["Single transactions look innocent; the pattern over time is what gives fraud away. Think per account.",
       "For bursts, sort each account's timestamps: more than max_count in a window means some timestamp and the one max_count places later are close enough.",
       "setdefault groups by account; any(ts[i + max_count] - ts[i] <= window_seconds for i in range(len(ts) - max_count)) is the whole sliding window.",
       "For structuring, collect amounts in [floor, limit) per account and keep only lists of at least min_count.",
       "floor = limit * (1 - margin_pct / 100); if floor <= t['amount'] < limit: found.setdefault(account, []).append(amount)."])

_task(S, 9, "Spot energy theft in the meter reads",
      [("rollbacks(reads)", "Meters whose cumulative register went backwards."),
       ("sudden_drops(reads, baseline=3, ratio=0.4)", "Consumption collapsing against its own history.")],
      "Tampered meters either wind the register back or suddenly report a fraction of normal use.",
      """
reads are {'meter_id', 'read_on' ('YYYY-MM-DD'), 'kwh'} where kwh is the CUMULATIVE register, in any order.

  rollbacks(reads) -> list of (meter_id, read_on) where the register is lower than that meter's previous
     reading by date; sorted by meter_id then date; None readings are skipped

  sudden_drops(reads, baseline=3, ratio=0.4) -> list of (meter_id, read_on)
     - usage is the difference between consecutive readings of one meter (ignore pairs that roll back)
     - a usage is a drop when it is below ratio * the mean of the previous `baseline` usages
     - nothing is judged until `baseline` earlier usages exist; report the date of the later reading
     - same sort order; baseline < 1 raises ValueError
""",
      """
def _series(reads):
    meters = {}
    for r in reads:
        if r["kwh"] is not None:
            meters.setdefault(r["meter_id"], []).append((r["read_on"], r["kwh"]))
    return [(m, sorted(meters[m])) for m in sorted(meters)]


def rollbacks(reads):
    return [(m, d) for m, s in _series(reads) for (_, a), (d, b) in zip(s, s[1:]) if b < a]


def sudden_drops(reads, baseline=3, ratio=0.4):
    if baseline < 1:
        raise ValueError("baseline must be >= 1")
    out = []
    for meter, series in _series(reads):
        usages = []
        for (_, a), (day, b) in zip(series, series[1:]):
            if b < a:
                continue
            used = b - a
            if len(usages) >= baseline and used < ratio * sum(usages[-baseline:]) / baseline:
                out.append((meter, day))
            usages.append(used)
    return out
""",
      [("register wound back", "r = [{'meter_id': 'm1', 'read_on': '2024-03-02', 'kwh': 90}, {'meter_id': 'm1', 'read_on': '2024-03-01', 'kwh': 100}]\nassert rollbacks(r) == [('m1', '2024-03-02')]"),
       ("usage collapses", "r = [{'meter_id': 'm', 'read_on': '2024-03-0%d' % i, 'kwh': k} for i, k in enumerate([0, 10, 20, 30, 31], 1)]\nassert sudden_drops(r) == [('m', '2024-03-05')]"),
       ("None readings are skipped", "r = [{'meter_id': 'm', 'read_on': '2024-03-0%d' % i, 'kwh': k} for i, k in enumerate([5, None, 6], 1)]\nassert rollbacks(r) == [] and rollbacks([]) == []"),
       ("each meter is compared with itself", "r = [{'meter_id': m, 'read_on': d, 'kwh': k} for m, d, k in (('b', '2024-03-01', 9), ('a', '2024-03-01', 1), ('b', '2024-03-02', 3), ('a', '2024-03-02', 2))]\nassert rollbacks(r) == [('b', '2024-03-02')]"),
       ("no verdict without a baseline", "r = [{'meter_id': 'm', 'read_on': '2024-03-0%d' % i, 'kwh': k} for i, k in enumerate([0, 10, 10], 1)]\nassert sudden_drops(r) == [] and sudden_drops(r, baseline=1) == [('m', '2024-03-03')]"),
       ("a rollback is not a usage", "r = [{'meter_id': 'm', 'read_on': '2024-03-0%d' % i, 'kwh': k} for i, k in enumerate([100, 110, 120, 130, 50, 60], 1)]\nassert sudden_drops(r) == []"),
       ("threshold and bad baseline", "r = [{'meter_id': 'm', 'read_on': '2024-03-0%d' % i, 'kwh': k} for i, k in enumerate([0, 10, 20, 30, 35], 1)]\nassert sudden_drops(r) == [] and sudden_drops(r, ratio=0.6) == [('m', '2024-03-05')]\ntry:\n    sudden_drops(r, baseline=0)\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok")],
      ["A cumulative meter can only go up, and a household rarely halves its use overnight. Both checks need each meter's readings in date order.",
       "Group by meter_id, sort by date, then walk consecutive pairs; usage is the difference of the pair.",
       "zip(series, series[1:]) gives consecutive pairs; ISO dates sort correctly as text; usages[-baseline:] is the recent history.",
       "Skip None before pairing, so the neighbours of a missing read still compare. A negative difference belongs to rollbacks, not to the usage history.",
       "used = b - a; if len(usages) >= baseline and used < ratio * sum(usages[-baseline:]) / baseline: report (meter, day)."])

_task(S, 10, "Spot match fixing in the matches",
      [("short_matches(matches, fraction=0.5)", "Matches far shorter than usual for their map."),
       ("suspects(matches, short_ids, min_matches=3, share=0.5)", "Players whose losses are mostly suspiciously short.")],
      "Some players throw games: their losses end in a few minutes and drown in the all-maps average.",
      """
matches are {'match_id', 'map', 'duration_s', 'winner', 'loser'}.

  short_matches(matches, fraction=0.5) -> list of match_id in input order
     - a match is short when duration_s < fraction * the MEDIAN duration of its map
     - maps with fewer than 3 recorded durations are not judged; None durations are ignored

  suspects(matches, short_ids, min_matches=3, share=0.5) -> list of (player, short_losses, losses)
     - a suspect has at least min_matches losses and short_losses / losses >= share
     - order by short_losses descending, then player name
""",
      """
import statistics


def short_matches(matches, fraction=0.5):
    maps = {}
    for m in matches:
        if m["duration_s"] is not None:
            maps.setdefault(m["map"], []).append(m["duration_s"])
    typical = {k: statistics.median(v) for k, v in maps.items() if len(v) >= 3}
    return [m["match_id"] for m in matches
            if m["duration_s"] is not None and m["map"] in typical and m["duration_s"] < fraction * typical[m["map"]]]


def suspects(matches, short_ids, min_matches=3, share=0.5):
    short, lost = set(short_ids), {}
    for m in matches:
        n, s = lost.get(m["loser"], (0, 0))
        lost[m["loser"]] = (n + 1, s + (m["match_id"] in short))
    out = [(p, s, n) for p, (n, s) in lost.items() if n >= min_matches and s / n >= share]
    return sorted(out, key=lambda t: (-t[1], t[0]))
""",
      [("short for this map", "M = [{'match_id': i, 'map': 'dust', 'duration_s': d, 'winner': 'a', 'loser': 'b'} for i, d in enumerate([1800, 1700, 1900, 200])]\nassert short_matches(M) == [3]"),
       ("a thrower stands out", "M = [{'match_id': i, 'map': 'm', 'duration_s': 1, 'winner': 'w', 'loser': 'joe'} for i in range(3)]\nassert suspects(M, [0, 1]) == [('joe', 2, 3)]"),
       ("each map has its own normal", "M = [{'match_id': i, 'map': mp, 'duration_s': d, 'winner': 'a', 'loser': 'b'} for i, (mp, d) in enumerate([('long', 3000), ('long', 3100), ('long', 2900), ('quick', 600), ('quick', 620), ('quick', 580), ('long', 900)])]\nassert short_matches(M) == [6]"),
       ("thin data is not judged", "M = [{'match_id': i, 'map': 'new', 'duration_s': d, 'winner': 'a', 'loser': 'b'} for i, d in enumerate([1000, 5, None, None])]\nassert short_matches(M) == []"),
       ("strictly shorter than the fraction", "M = [{'match_id': i, 'map': 'x', 'duration_s': d, 'winner': 'a', 'loser': 'b'} for i, d in enumerate([100, 100, 100, 50, 49])]\nassert short_matches(M) == [4]"),
       ("needs enough losses", "M = [{'match_id': i, 'map': 'm', 'duration_s': 1, 'winner': 'w', 'loser': 'new'} for i in range(2)]\nassert suspects(M, [0, 1]) == [] and suspects(M, [0, 1], min_matches=2) == [('new', 2, 2)]"),
       ("ordering", "M = [{'match_id': i, 'map': 'm', 'duration_s': 1, 'winner': 'w', 'loser': p} for i, p in enumerate(['zed'] * 3 + ['amy'] * 3 + ['bo'] * 4)]\nassert suspects(M, range(10)) == [('bo', 4, 4), ('amy', 3, 3), ('zed', 3, 3)]")],
      ["Four minutes is normal on one map and absurd on another. Compare each match with the median of its own map, then look for players with many such losses.",
       "First pass: durations per map and their median. Second pass: per loser, count losses and short losses.",
       "statistics.median resists the thrown matches themselves; booleans add as 0/1, which makes counting short losses one line.",
       "Skip None durations and maps with fewer than 3 values. Require both a minimum number of losses and a minimum share before accusing anyone.",
       "typical = {k: median(v) for k, v in maps.items() if len(v) >= 3}; short if duration_s < fraction * typical[map]; suspects when n >= min_matches and s / n >= share."])

# ═══ automation-notebooks ═════════════════════════════════════════════════════
A = "automation-notebooks"

_task(A, 2, "Parameterise the support tickets report notebook",
      [("inject_parameters(nb, params)", "Return a copy of nb with a cell overriding its parameters.")],
      "The weekly tickets report is re-edited by hand for each team because the values are hard-coded.",
      """
A notebook is a dict {'cells': [...], ...}; each cell has 'cell_type', 'metadata' and 'source' (list of lines).

  inject_parameters(nb, params) -> new notebook (the original must not change)
     - build a code cell: metadata {'tags': ['injected-parameters']}, execution_count None, outputs [],
       source = one line per parameter '<name> = <repr(value)>' in sorted name order, joined the
       splitlines(keepends=True) way (no newline after the last line)
     - put it directly after the first code cell tagged 'parameters' (in metadata['tags']);
       with no such cell, put it first
     - remove any existing 'injected-parameters' cell first, so running twice does not stack cells
     - a name that is not a valid Python identifier or is a keyword raises ValueError
""",
      """
import copy
import keyword


def inject_parameters(nb, params):
    for name in params:
        if not name.isidentifier() or keyword.iskeyword(name):
            raise ValueError("bad parameter name: %r" % name)
    out = copy.deepcopy(nb)
    cells = [c for c in out["cells"] if "injected-parameters" not in c.get("metadata", {}).get("tags", [])]
    text = "\\n".join("%s = %r" % (k, params[k]) for k in sorted(params))
    cell = {"cell_type": "code", "metadata": {"tags": ["injected-parameters"]}, "execution_count": None,
            "outputs": [], "source": text.splitlines(keepends=True)}
    at = next((i + 1 for i, c in enumerate(cells)
               if c["cell_type"] == "code" and "parameters" in c.get("metadata", {}).get("tags", [])), 0)
    cells.insert(at, cell)
    out["cells"] = cells
    return out
""",
      [("goes after the parameters cell", "nb = {'cells': [{'cell_type': 'markdown', 'metadata': {}, 'source': ['# r']}, {'cell_type': 'code', 'metadata': {'tags': ['parameters']}, 'source': ['team = \"x\"']}, {'cell_type': 'code', 'metadata': {}, 'source': ['run()']}]}\nr = inject_parameters(nb, {'team': 'network'})\nassert r['cells'][2]['source'] == [\"team = 'network'\"] and len(r['cells']) == 4"),
       ("sorted, one line each", "c = inject_parameters({'cells': []}, {'b': 2, 'a': [1]})['cells'][0]\nassert c['source'] == ['a = [1]\\n', 'b = 2'], c"),
       ("a proper code cell", "c = inject_parameters({'cells': []}, {'x': None})['cells'][0]\nassert c['cell_type'] == 'code' and c['metadata'] == {'tags': ['injected-parameters']} and c['outputs'] == [] and c['execution_count'] is None"),
       ("re-running replaces the cell", "nb = inject_parameters({'cells': []}, {'x': 1})\nr = inject_parameters(nb, {'x': 2})\nassert len(r['cells']) == 1 and r['cells'][0]['source'] == ['x = 2']"),
       ("the input is not modified", "nb = {'cells': [{'cell_type': 'code', 'metadata': {}, 'source': ['1']}], 'nbformat': 4}\nr = inject_parameters(nb, {'x': 1})\nassert len(nb['cells']) == 1 and r['nbformat'] == 4"),
       ("invalid names are rejected", "for bad in ('1x', 'for', 'a b', ''):\n    try:\n        inject_parameters({'cells': []}, {bad: 1})\n        raise SystemExit('accepted')\n    except ValueError:\n        pass")],
      ["Automation tools run one notebook for many teams by adding a cell that overrides the defaults, rather than editing the notebook.",
       "Work on a deep copy: drop an old injected cell, find the tagged cell, insert the new one after it.",
       "repr(value) writes a value as Python source; str.isidentifier() and keyword.iskeyword() validate names; next(..., 0) finds an insert position with a default.",
       "Join the assignments with '\\n' and then splitlines(keepends=True). Read tags with cell.get('metadata', {}).get('tags', []).",
       "text = '\\n'.join('%s = %r' % (k, params[k]) for k in sorted(params)); at = next((i+1 for i, c in enumerate(cells) if 'parameters' in tags(c)), 0); cells.insert(at, cell)."])

_task(A, 3, "Export the sensor readings notebook as a script",
      [("to_script(nb)", "Convert a notebook into a runnable .py text.")],
      "The sensor report must run from cron, but it only exists as a notebook full of %magics.",
      """
  to_script(nb) -> str, built from nb['cells'] in order
     - a code cell becomes '# In[<n>]:' (n = 1,2,3... counting code cells) followed by its source
     - lines starting (after spaces) with '%' or '!' are kept as comments: '# ' in front
     - a markdown cell becomes its lines prefixed '# ' (an empty line becomes '#')
     - other cell types and code cells whose source is blank are skipped (blank code cells do not use a number)
     - 'source' may be a string or a list of lines
     - blocks are separated by one blank line; the text ends with exactly one newline; no blocks -> ''
""",
      """
def to_script(nb):
    blocks, n = [], 0
    for cell in nb["cells"]:
        src = cell["source"]
        text = src if isinstance(src, str) else "".join(src)
        lines = text.rstrip("\\n").split("\\n")
        if cell["cell_type"] == "markdown":
            blocks.append("\\n".join("# " + l if l.strip() else "#" for l in lines))
        elif cell["cell_type"] == "code" and text.strip():
            n += 1
            body = ["# " + l if l.lstrip().startswith(("%", "!")) else l for l in lines]
            blocks.append("\\n".join(["# In[%d]:" % n] + body))
    return "\\n\\n".join(blocks) + "\\n" if blocks else ""
""",
      [("numbered code cells", "nb = {'cells': [{'cell_type': 'code', 'source': ['a = 1\\n', 'b = 2']}, {'cell_type': 'code', 'source': 'print(a)'}]}\nassert to_script(nb) == '# In[1]:\\na = 1\\nb = 2\\n\\n# In[2]:\\nprint(a)\\n', repr(to_script(nb))"),
       ("magics are commented", "nb = {'cells': [{'cell_type': 'code', 'source': '%matplotlib inline\\n!pip list\\nx = 7 % 2'}]}\nassert to_script(nb) == '# In[1]:\\n# %matplotlib inline\\n# !pip list\\nx = 7 % 2\\n', repr(to_script(nb))"),
       ("markdown becomes comments", "assert to_script({'cells': [{'cell_type': 'markdown', 'source': ['# Title\\n', '\\n', 'text']}]}) == '# # Title\\n#\\n# text\\n'"),
       ("blank and raw cells are skipped without using a number", "nb = {'cells': [{'cell_type': 'code', 'source': []}, {'cell_type': 'raw', 'source': 'r'}, {'cell_type': 'code', 'source': 'y'}]}\nassert to_script(nb) == '# In[1]:\\ny\\n'"),
       ("trailing newlines collapse", "assert to_script({'cells': [{'cell_type': 'code', 'source': 'z\\n\\n\\n'}]}) == '# In[1]:\\nz\\n'"),
       ("the result compiles", "nb = {'cells': [{'cell_type': 'markdown', 'source': 'load'}, {'cell_type': 'code', 'source': '  \\n%time x\\ndef f():\\n    return 1'}]}\ncompile(to_script(nb), 'n', 'exec')"),
       ("empty notebook", "assert to_script({'cells': []}) == ''")],
      ["A script is the code cells in order; anything that is not Python (prose, IPython magics, shell lines) must become comments.",
       "Turn each cell into one text block, collect the blocks, then join them with a blank line.",
       "''.join(source) handles the list form; rstrip('\\n').split('\\n') gives clean lines; str.startswith accepts a tuple ('%', '!').",
       "Only lines that START with % or ! are magics: `x = 7 % 2` is ordinary Python. Increase the cell counter only for non-blank code cells.",
       "body = ['# ' + l if l.lstrip().startswith(('%', '!')) else l for l in lines]; return '\\n\\n'.join(blocks) + '\\n' if blocks else ''."])

_task(A, 4, "Add a results table to the web hits report notebook",
      [("markdown_table(rows, columns)", "Render dicts as a Markdown table."),
       ("add_table(nb, heading, rows, columns)", "Append a titled table cell to a copy of nb.")],
      "Page names containing '|' break the table in the generated load-time report.",
      """
  markdown_table(rows, columns) -> str
     - header '| a | b |', separator '| --- | --- |' ('---:' for a column whose present values are all numbers),
       then one line per row; lines joined with '\\n'
     - None/absent values are empty; '|' is written '\\|' and newlines inside a value become a space
     - columns must be non-empty, else ValueError

  add_table(nb, heading, rows, columns) -> new notebook with one markdown cell appended:
     metadata {}, source = ('## <heading>\\n\\n' + table).splitlines(keepends=True); nb is not modified
""",
      """
import copy


def markdown_table(rows, columns):
    if not columns:
        raise ValueError("no columns")

    def text(v):
        return "" if v is None else str(v).replace("|", "\\\\|").replace("\\n", " ")

    def numeric(col):
        vals = [r.get(col) for r in rows if r.get(col) is not None]
        return bool(vals) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals)

    lines = [[text(c) for c in columns], ["---:" if numeric(c) else "---" for c in columns]]
    lines += [[text(r.get(c)) for c in columns] for r in rows]
    return "\\n".join("| " + " | ".join(cells) + " |" for cells in lines)


def add_table(nb, heading, rows, columns):
    out = copy.deepcopy(nb)
    source = "## %s\\n\\n%s" % (heading, markdown_table(rows, columns))
    out["cells"].append({"cell_type": "markdown", "metadata": {}, "source": source.splitlines(keepends=True)})
    return out
""",
      [("numbers align right", "assert markdown_table([{'page': 'home', 'ms': 12}], ['page', 'ms']) == '| page | ms |\\n| --- | ---: |\\n| home | 12 |'"),
       ("appends one cell to a copy", "nb = {'cells': []}\nr = add_table(nb, 'Slow', [{'a': 'x'}], ['a'])\nassert nb == {'cells': []} and r['cells'][0]['source'] == ['## Slow\\n', '\\n', '| a |\\n', '| --- |\\n', '| x |']"),
       ("pipes and newlines are neutralised", "t = markdown_table([{'p': 'a|b\\nc'}], ['p'])\nassert t.split('\\n')[2] == '| a\\\\|b c |', repr(t)"),
       ("None and absent are empty, zero is not", "t = markdown_table([{'a': None, 'b': 0}, {}], ['a', 'b'])\nassert t.split('\\n')[1:] == ['| --- | ---: |', '|  | 0 |', '|  |  |'], repr(t)"),
       ("mixed column is left aligned", "assert markdown_table([{'a': 1}, {'a': 'x'}], ['a']).split('\\n')[1] == '| --- |'"),
       ("no rows still has a header", "assert markdown_table([], ['a', 'b']) == '| a | b |\\n| --- | --- |'"),
       ("no columns is an error", _raises("markdown_table([], [])"))],
      ["A Markdown table is just lines of text with '|' between cells, so any '|' inside a value has to be escaped.",
       "Build three kinds of line the same way (header, separator, rows), then join. The notebook step only wraps that text in a markdown cell.",
       "' | '.join(cells) wrapped in '| ' and ' |'; isinstance(v, (int, float)) decides alignment; splitlines(keepends=True) makes the cell source.",
       "Escape with value.replace('|', '\\\\|') and replace newlines with a space. Treat bool as not numeric, and use `is None` so 0 stays visible.",
       "lines = [header, ['---:' if numeric(c) else '---' for c in columns]] + [[text(r.get(c)) for c in columns] for r in rows]."])

_task(A, 5, "Redact the hospital visits report notebook",
      [("redact(nb)", "Copy of nb with patient identifiers masked."),
       ("leaks(nb)", "Indexes of cells that still contain identifiers.")],
      "A shared notebook exposed patient record numbers in both code and printed output.",
      """
A patient identifier is 'MRN-' followed by exactly 6 digits.

  leaks(nb) -> list of cell indexes whose source OR any output text contains an identifier
     - source and output 'text' may be a string or a list of lines
     - outputs look like {'output_type': 'stream', 'text': ...} or
       {'output_type': 'execute_result'|'display_data', 'data': {'text/plain': ..., 'text/html': ...}}

  redact(nb) -> deep copy where
     - every identifier in any source is replaced by 'MRN-XXXXXX' (keep the source's str/list shape)
     - any code cell output that contains an identifier is REMOVED, and that cell's execution_count set to None
     - everything else is unchanged
""",
      """
import copy
import json
import re

MRN = re.compile(r"MRN-\\d{6}(?!\\d)")


def _join(x):
    return x if isinstance(x, str) else "".join(x)


def _output_text(out):
    parts = [_join(out.get("text", ""))]
    parts += [_join(v) if isinstance(v, (str, list)) else json.dumps(v) for v in out.get("data", {}).values()]
    return "\\n".join(parts)


def leaks(nb):
    return [i for i, c in enumerate(nb["cells"])
            if MRN.search(_join(c["source"])) or any(MRN.search(_output_text(o)) for o in c.get("outputs", []))]


def redact(nb):
    out = copy.deepcopy(nb)
    for cell in out["cells"]:
        src = cell["source"]
        sub = lambda s: MRN.sub("MRN-XXXXXX", s)
        cell["source"] = sub(src) if isinstance(src, str) else [sub(s) for s in src]
        outputs = cell.get("outputs")
        if outputs is not None:
            kept = [o for o in outputs if not MRN.search(_output_text(o))]
            if len(kept) != len(outputs):
                cell["outputs"], cell["execution_count"] = kept, None
    return out
""",
      [("source identifiers are masked", "nb = {'cells': [{'cell_type': 'markdown', 'source': ['see MRN-123456\\n', 'ok']}]}\nassert redact(nb)['cells'][0]['source'] == ['see MRN-XXXXXX\\n', 'ok']"),
       ("leaking cells are listed", "nb = {'cells': [{'cell_type': 'code', 'source': 'q()', 'outputs': [{'output_type': 'stream', 'text': ['MRN-000001 waited\\n']}]}, {'cell_type': 'code', 'source': 'pass', 'outputs': []}]}\nassert leaks(nb) == [0]"),
       ("only leaking outputs are removed", "nb = {'cells': [{'cell_type': 'code', 'source': 'x', 'execution_count': 3, 'outputs': [{'output_type': 'stream', 'text': 'count 4'}, {'output_type': 'execute_result', 'data': {'text/plain': ['MRN-654321']}}]}]}\nc = redact(nb)['cells'][0]\nassert c['outputs'] == [{'output_type': 'stream', 'text': 'count 4'}] and c['execution_count'] is None"),
       ("clean cells keep their count and string shape", "nb = {'cells': [{'cell_type': 'code', 'source': 'a', 'execution_count': 2, 'outputs': [{'output_type': 'stream', 'text': 'fine'}]}]}\nassert redact(nb) == nb and redact(nb) is not nb"),
       ("original untouched and result is clean", "nb = {'cells': [{'cell_type': 'code', 'source': 'id=\"MRN-111111\"', 'outputs': [{'output_type': 'display_data', 'data': {'text/html': '<td>MRN-111111</td>'}}]}]}\nr = redact(nb)\nassert leaks(r) == [] and leaks(nb) == [0]"),
       ("exactly six digits", "nb = {'cells': [{'cell_type': 'raw', 'source': 'MRN-12345 MRN-1234567'}]}\nassert leaks(nb) == []")],
      ["Identifiers hide in two places: the code you typed and the output it printed. Clearing only one still leaks data.",
       "Write one helper that flattens a source or an output to text, one regex for the identifier, then use both in leaks and redact.",
       "re.compile(r'MRN-\\d{6}(?!\\d)') finds exactly six digits; outputs carry text directly or inside 'data' by MIME type; copy.deepcopy protects the caller.",
       "Mask sources with .sub, keeping str as str and list as list. Filter outputs rather than editing them, and reset execution_count only when something was dropped.",
       "kept = [o for o in outputs if not MRN.search(output_text(o))]; if len(kept) != len(outputs): cell['outputs'], cell['execution_count'] = kept, None."])

_task(A, 6, "Lint the parcels report notebook before release",
      [("lint(nb)", "Problems that make a notebook unsafe to publish.")],
      "Published notebooks show results from cells run out of order or that crashed halfway.",
      """
  lint(nb) -> list of (cell_index, code) sorted by cell index, then code
     - only code cells with non-blank source are checked (source: str or list of lines)
     - 'not-run': execution_count is None
     - 'error': any output has output_type 'error'
     - 'out-of-order': execution_count is not greater than that of the previous executed code cell
     - 'hidden-state': execution_count jumps by more than 1 from the previous executed code cell
       (the first executed cell is compared with 0)
     - a cell can report several codes; a clean notebook returns []
""",
      """
def lint(nb):
    problems, last = [], 0
    for i, cell in enumerate(nb["cells"]):
        src = cell["source"]
        if cell["cell_type"] != "code" or not (src if isinstance(src, str) else "".join(src)).strip():
            continue
        if any(o.get("output_type") == "error" for o in cell.get("outputs", [])):
            problems.append((i, "error"))
        n = cell.get("execution_count")
        if n is None:
            problems.append((i, "not-run"))
            continue
        if n <= last:
            problems.append((i, "out-of-order"))
        elif n > last + 1:
            problems.append((i, "hidden-state"))
        last = n
    return sorted(problems)
""",
      [("a clean run", "C = lambda n: {'cell_type': 'code', 'source': 'x', 'execution_count': n, 'outputs': []}\nassert lint({'cells': [C(1), C(2)]}) == []"),
       ("unexecuted and crashed", "nb = {'cells': [{'cell_type': 'code', 'source': 'a', 'execution_count': 1, 'outputs': [{'output_type': 'error'}]}, {'cell_type': 'code', 'source': 'b', 'execution_count': None, 'outputs': []}]}\nassert lint(nb) == [(0, 'error'), (1, 'not-run')]"),
       ("out of order", "C = lambda n: {'cell_type': 'code', 'source': 'x', 'execution_count': n, 'outputs': []}\nassert lint({'cells': [C(1), C(2), C(2)]}) == [(2, 'out-of-order')]"),
       ("skipped numbers mean deleted or re-run cells", "C = lambda n: {'cell_type': 'code', 'source': 'x', 'execution_count': n, 'outputs': []}\nassert lint({'cells': [C(5), C(6)]}) == [(0, 'hidden-state')]"),
       ("markdown and blank cells are ignored", "nb = {'cells': [{'cell_type': 'markdown', 'source': 'h'}, {'cell_type': 'code', 'source': ['  \\n'], 'execution_count': None, 'outputs': []}]}\nassert lint(nb) == []"),
       ("two codes on one cell", "nb = {'cells': [{'cell_type': 'code', 'source': 'x', 'execution_count': 3, 'outputs': [{'output_type': 'error'}]}]}\nassert lint(nb) == [(0, 'error'), (0, 'hidden-state')]")],
      ["execution_count records the order cells really ran. If it does not read 1, 2, 3 from the top, a fresh run may give different results.",
       "Walk the cells once, remembering the count of the previous executed code cell.",
       "enumerate gives indexes; any(o.get('output_type') == 'error' ...) finds crashes; return sorted tuples.",
       "Start the previous count at 0. An unexecuted cell reports 'not-run' and must not change the remembered count.",
       "if n <= last: 'out-of-order' elif n > last + 1: 'hidden-state'; last = n."])

_task(A, 7, "Autograde the quiz attempts report notebook",
      [("cell_output(cell)", "Plain text a code cell printed or returned."),
       ("grade(nb, expected)", "Score tagged answer cells against expected text.")],
      "Instructors compare notebook outputs by eye and miss that a crashed cell scored full marks.",
      """
  cell_output(cell) -> str
     - concatenate, in order, the 'text' of 'stream' outputs with name 'stdout' and the data['text/plain'] of
       'execute_result' outputs (each value may be a str or list of lines); strip the final result

  grade(nb, expected) -> {'score': int, 'total': int, 'failed': [tags]}
     - expected is {tag: (expected_text, points)}; an answer cell is the first code cell with that tag
       in metadata['tags']
     - it passes when it has no 'error' output and its cell_output equals expected_text stripped
     - missing cells fail; 'failed' is sorted
""",
      """
def _join(x):
    return x if isinstance(x, str) else "".join(x)


def cell_output(cell):
    parts = []
    for o in cell.get("outputs", []):
        if o["output_type"] == "stream" and o.get("name") == "stdout":
            parts.append(_join(o["text"]))
        elif o["output_type"] == "execute_result":
            parts.append(_join(o.get("data", {}).get("text/plain", "")))
    return "".join(parts).strip()


def grade(nb, expected):
    score, failed = 0, []
    for tag, (want, points) in expected.items():
        cell = next((c for c in nb["cells"]
                     if c["cell_type"] == "code" and tag in c.get("metadata", {}).get("tags", [])), None)
        if (cell is None or any(o["output_type"] == "error" for o in cell.get("outputs", []))
                or cell_output(cell) != want.strip()):
            failed.append(tag)
        else:
            score += points
    return {"score": score, "total": sum(p for _, p in expected.values()), "failed": sorted(failed)}
""",
      [("stdout and results", "c = {'outputs': [{'output_type': 'stream', 'name': 'stdout', 'text': ['4\\n', '5\\n']}, {'output_type': 'execute_result', 'data': {'text/plain': '6'}}]}\nassert cell_output(c) == '4\\n5\\n6'"),
       ("points are summed", "nb = {'cells': [{'cell_type': 'code', 'metadata': {'tags': ['q1']}, 'outputs': [{'output_type': 'stream', 'name': 'stdout', 'text': '42\\n'}]}]}\nassert grade(nb, {'q1': ('42', 5), 'q2': ('x', 3)}) == {'score': 5, 'total': 8, 'failed': ['q2']}"),
       ("stderr is ignored", "c = {'outputs': [{'output_type': 'stream', 'name': 'stderr', 'text': 'warn'}, {'output_type': 'stream', 'name': 'stdout', 'text': 'ok'}]}\nassert cell_output(c) == 'ok'"),
       ("a crashed cell fails even with the right text", "nb = {'cells': [{'cell_type': 'code', 'metadata': {'tags': ['q']}, 'outputs': [{'output_type': 'stream', 'name': 'stdout', 'text': '1'}, {'output_type': 'error'}]}]}\nassert grade(nb, {'q': ('1', 2)}) == {'score': 0, 'total': 2, 'failed': ['q']}"),
       ("the first tagged code cell counts", "C = lambda t: {'cell_type': 'code', 'metadata': {'tags': ['q']}, 'outputs': [{'output_type': 'stream', 'name': 'stdout', 'text': t}]}\nnb = {'cells': [{'cell_type': 'markdown', 'metadata': {'tags': ['q']}}, C('right'), C('wrong')]}\nassert grade(nb, {'q': (' right ', 1)})['score'] == 1"),
       ("nothing expected", "assert grade({'cells': []}, {}) == {'score': 0, 'total': 0, 'failed': []}")],
      ["An answer is what the cell produced, not what its code looks like, and a traceback can follow correct-looking output.",
       "First extract a cell's visible answer, then look up each tagged cell and compare.",
       "Stream outputs have 'name' and 'text'; execute_result keeps text under data['text/plain']; next(..., None) finds the tagged cell or nothing.",
       "Fail on a missing cell, any 'error' output, or different stripped text. total is the sum of all points, earned or not.",
       "cell = next((c for c in nb['cells'] if c['cell_type'] == 'code' and tag in c.get('metadata', {}).get('tags', [])), None)."])

_task(A, 8, "Merge the transactions report notebooks",
      [("merge_notebooks(notebooks)", "Combine several reports into one.")],
      "Month-end reports are pasted together by hand, producing duplicate cell ids that Jupyter rejects.",
      """
  merge_notebooks(notebooks) -> dict
     - notebooks is a list of (title, nb); nb has 'nbformat', 'metadata', 'cells'
     - result: nbformat 4, nbformat_minor 5, metadata copied from the first notebook, and for each input a
       markdown heading cell ['# <title>'] (metadata {}) followed by copies of its cells
     - every cell gets 'id' 'cell-1', 'cell-2', ... in final order (replacing any old id)
     - code cells get outputs [] and execution_count None
     - an empty list raises ValueError; so does a notebook whose metadata kernelspec name differs from the
       first one's
     - the inputs are not modified
""",
      """
import copy


def merge_notebooks(notebooks):
    if not notebooks:
        raise ValueError("nothing to merge")
    kernels = {nb.get("metadata", {}).get("kernelspec", {}).get("name") for _, nb in notebooks}
    if len(kernels) > 1:
        raise ValueError("kernels differ: %r" % sorted(map(str, kernels)))
    cells = []
    for title, nb in notebooks:
        cells.append({"cell_type": "markdown", "metadata": {}, "source": ["# " + title]})
        for cell in copy.deepcopy(nb["cells"]):
            if cell["cell_type"] == "code":
                cell["outputs"], cell["execution_count"] = [], None
            cells.append(cell)
    for n, cell in enumerate(cells, 1):
        cell["id"] = "cell-%d" % n
    return {"nbformat": 4, "nbformat_minor": 5,
            "metadata": copy.deepcopy(notebooks[0][1].get("metadata", {})), "cells": cells}
""",
      [("headings separate the parts", "A = {'metadata': {}, 'cells': [{'cell_type': 'markdown', 'metadata': {}, 'source': ['a']}]}\nr = merge_notebooks([('Jan', A), ('Feb', A)])\nassert [c['source'] for c in r['cells']] == [['# Jan'], ['a'], ['# Feb'], ['a']]"),
       ("ids are unique and sequential", "A = {'metadata': {}, 'cells': [{'cell_type': 'markdown', 'metadata': {}, 'source': [], 'id': 'x'}]}\nassert [c['id'] for c in merge_notebooks([('a', A), ('b', A)])['cells']] == ['cell-1', 'cell-2', 'cell-3', 'cell-4']"),
       ("outputs are cleared without touching inputs", "A = {'metadata': {}, 'cells': [{'cell_type': 'code', 'metadata': {}, 'source': [], 'outputs': [1], 'execution_count': 4}]}\nc = merge_notebooks([('t', A)])['cells'][1]\nassert c['outputs'] == [] and c['execution_count'] is None and A['cells'][0]['outputs'] == [1] and 'id' not in A['cells'][0]"),
       ("format and metadata", "A = {'metadata': {'kernelspec': {'name': 'python3'}}, 'cells': []}\nr = merge_notebooks([('t', A)])\nassert (r['nbformat'], r['nbformat_minor']) == (4, 5) and r['metadata'] == A['metadata'] and r['metadata'] is not A['metadata']"),
       ("different kernels are refused", "A = {'metadata': {'kernelspec': {'name': 'python3'}}, 'cells': []}\nB = {'metadata': {'kernelspec': {'name': 'ir'}}, 'cells': []}\ntry:\n    merge_notebooks([('a', A), ('b', B)])\n    ok = False\nexcept ValueError:\n    ok = True\nassert ok"),
       ("nothing to merge is an error", _raises("merge_notebooks([])"))],
      ["Merging notebooks is concatenating cell lists, plus the housekeeping Jupyter requires: unique ids and one kernel.",
       "Check the preconditions first, then build the new cell list, then number it in one final pass.",
       "Collect the kernelspec names in a set; copy.deepcopy each input's cells before changing them; enumerate(cells, 1) numbers them.",
       "Assign ids after all headings and cells are in place. Clear outputs and execution_count on code cells only.",
       "kernels = {nb['metadata'].get('kernelspec', {}).get('name') for _, nb in notebooks}; if len(kernels) > 1: raise ValueError."])

_task(A, 9, "Build a contents page for the meter reads report notebook",
      [("headings(nb)", "Every Markdown heading with its level and cell."),
       ("add_toc(nb)", "Copy of nb with a contents cell at the top.")],
      "The 200-cell meter report has no contents, and '#' comments inside code are mistaken for headings.",
      """
  headings(nb) -> list of (level, text, cell_index)
     - only markdown cells; a heading is a line starting with 1-6 '#' followed by a space
     - lines inside ``` fenced blocks are not headings (source: str or list of lines)

  add_toc(nb) -> new notebook with a markdown cell inserted at position 0:
     - metadata {'tags': ['toc']}, source lines: '**Contents**\\n', then one '<indent>- [text](#anchor)' per heading
     - indent is two spaces per level above the smallest level present
     - anchor is the text with spaces replaced by '-'; a repeat of an anchor gets '-1', '-2', ...
     - source = text.splitlines(keepends=True); an existing 'toc' cell is replaced, never duplicated
""",
      """
import copy
import re


def headings(nb):
    out = []
    for i, cell in enumerate(nb["cells"]):
        if cell["cell_type"] != "markdown" or "toc" in cell.get("metadata", {}).get("tags", []):
            continue
        src = cell["source"]
        fenced = False
        for line in (src if isinstance(src, str) else "".join(src)).split("\\n"):
            if line.lstrip().startswith("```"):
                fenced = not fenced
            elif not fenced:
                m = re.match(r"(#{1,6}) +(.*\\S)", line)
                if m:
                    out.append((len(m.group(1)), m.group(2), i))
    return out


def add_toc(nb):
    out = copy.deepcopy(nb)
    out["cells"] = [c for c in out["cells"] if "toc" not in c.get("metadata", {}).get("tags", [])]
    found = headings(out)
    top = min((h[0] for h in found), default=1)
    seen, lines = {}, ["**Contents**"]
    for level, text, _ in found:
        anchor = text.replace(" ", "-")
        n = seen.get(anchor, 0)
        seen[anchor] = n + 1
        if n:
            anchor = "%s-%d" % (anchor, n)
        lines.append("%s- [%s](#%s)" % ("  " * (level - top), text, anchor))
    out["cells"].insert(0, {"cell_type": "markdown", "metadata": {"tags": ["toc"]},
                            "source": "\\n".join(lines).splitlines(keepends=True)})
    return out
""",
      [("levels, text and cell", "nb = {'cells': [{'cell_type': 'markdown', 'source': ['# Usage\\n', 'x\\n', '## By feeder']}, {'cell_type': 'code', 'source': '# not this'}]}\nassert headings(nb) == [(1, 'Usage', 0), (2, 'By feeder', 0)]"),
       ("a nested contents cell", "nb = {'cells': [{'cell_type': 'markdown', 'metadata': {}, 'source': '## A b\\n### C'}]}\nassert add_toc(nb)['cells'][0]['source'] == ['**Contents**\\n', '- [A b](#A-b)\\n', '  - [C](#C)']"),
       ("fences and near-misses are not headings", "nb = {'cells': [{'cell_type': 'markdown', 'source': '```\\n# code\\n```\\n#tag\\n####### seven\\n# real'}]}\nassert headings(nb) == [(1, 'real', 0)]"),
       ("repeated titles get numbered anchors", "nb = {'cells': [{'cell_type': 'markdown', 'metadata': {}, 'source': '# T\\n# T\\n# T'}]}\nassert [l.strip() for l in add_toc(nb)['cells'][0]['source'][1:]] == ['- [T](#T)', '- [T](#T-1)', '- [T](#T-2)']"),
       ("running twice does not duplicate", "nb = {'cells': [{'cell_type': 'markdown', 'metadata': {}, 'source': '# T'}]}\nassert add_toc(add_toc(nb)) == add_toc(nb) and len(add_toc(add_toc(nb))['cells']) == 2"),
       ("input untouched, empty notebook", "nb = {'cells': []}\nassert add_toc(nb)['cells'][0]['source'] == ['**Contents**'] and nb == {'cells': []}")],
      ["'#' means a heading only in Markdown, at the start of a line, outside a code fence. In a code cell it is a comment.",
       "Scan markdown cells line by line with a flag for 'inside a fence', collect headings, then format them.",
       "re.match(r'(#{1,6}) +(.*\\S)', line) gives level and text; a dict counts how often each anchor has appeared.",
       "Remove any old 'toc' cell before collecting headings so re-running is safe. Indent relative to the smallest level found.",
       "lines.append('%s- [%s](#%s)' % ('  ' * (level - top), text, anchor)); insert the cell at index 0 of a deep copy."])

_task(A, 10, "Diff two matches report notebooks",
      [("code_diff(old, new)", "What changed in the code, ignoring outputs."),
       ("summary(changes)", "One-line change summary.")],
      "Review of the matches notebook is impossible: every re-run rewrites outputs and execution counts.",
      """
Compare only the code cells' source (str or list of lines; ignore trailing whitespace of the whole cell).

  code_diff(old, new) -> list of (op, old_index, new_index)
     - indexes count CODE cells only (0-based)
     - op is 'changed', 'removed' (new_index None) or 'added' (old_index None); unchanged cells are omitted
     - align the two source lists with difflib.SequenceMatcher(None, a, b, autojunk=False); in a 'replace' block
       pair cells position by position as 'changed', and report any surplus as removed/added

  summary(changes) -> 'N changed, N added, N removed' or 'no code changes'
""",
      """
import difflib


def _code(nb):
    out = []
    for c in nb["cells"]:
        if c["cell_type"] == "code":
            src = c["source"]
            out.append((src if isinstance(src, str) else "".join(src)).rstrip())
    return out


def code_diff(old, new):
    a, b = _code(old), _code(new)
    changes = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        paired = min(i2 - i1, j2 - j1)
        changes += [("changed", i1 + k, j1 + k) for k in range(paired)]
        changes += [("removed", i, None) for i in range(i1 + paired, i2)]
        changes += [("added", None, j) for j in range(j1 + paired, j2)]
    return changes


def summary(changes):
    if not changes:
        return "no code changes"
    count = {op: sum(1 for c in changes if c[0] == op) for op in ("changed", "added", "removed")}
    return "%(changed)d changed, %(added)d added, %(removed)d removed" % count
""",
      [("an edited cell", "C = lambda s: {'cell_type': 'code', 'source': s}\nassert code_diff({'cells': [C('a'), C('b')]}, {'cells': [C('a'), C('B')]}) == [('changed', 1, 1)]"),
       ("summary text", "assert summary([('added', None, 0), ('changed', 1, 1)]) == '1 changed, 1 added, 0 removed' and summary([]) == 'no code changes'"),
       ("outputs, markdown and str/list shape do not matter", "old = {'cells': [{'cell_type': 'code', 'source': ['x = 1\\n', 'y'], 'outputs': [], 'execution_count': 1}]}\nnew = {'cells': [{'cell_type': 'markdown', 'source': 'new'}, {'cell_type': 'code', 'source': 'x = 1\\ny\\n', 'outputs': [1], 'execution_count': 9}]}\nassert code_diff(old, new) == []"),
       ("an inserted cell does not shift the rest into changes", "C = lambda s: {'cell_type': 'code', 'source': s}\nassert code_diff({'cells': [C('a'), C('b'), C('c')]}, {'cells': [C('a'), C('new'), C('b'), C('c')]}) == [('added', None, 1)]"),
       ("removed cells", "C = lambda s: {'cell_type': 'code', 'source': s}\nassert code_diff({'cells': [C('a'), C('b')]}, {'cells': [C('b')]}) == [('removed', 0, None)]"),
       ("a lopsided replacement", "C = lambda s: {'cell_type': 'code', 'source': s}\nassert code_diff({'cells': [C('a'), C('b'), C('z')]}, {'cells': [C('q'), C('z')]}) == [('changed', 0, 0), ('removed', 1, None)]")],
      ["Reviewers care about code, not about output noise. Reduce each notebook to the list of its code sources and compare those.",
       "Comparing by position breaks as soon as one cell is inserted; a sequence matcher finds the unchanged runs first.",
       "difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() yields (tag, i1, i2, j1, j2) with tag equal/replace/delete/insert.",
       "For every non-equal block pair min(i2-i1, j2-j1) cells as changed; the rest of the old side is removed and the rest of the new side added.",
       "paired = min(i2 - i1, j2 - j1); changed i1+k/j1+k for k < paired, then removed range(i1+paired, i2) and added range(j1+paired, j2)."])


# ═══ observability-exports ═══════════════════════════════════════════════════
T = "observability-exports"

_task(T, 2, "Export support tickets as TSV that survives free text",
      [("to_tsv(rows, fields)", "TSV text with a header row and backslash escapes."),
       ("from_tsv(text)", "Rows (dicts of strings) from to_tsv output.")],
      "A ticket subject containing a tab or a line break shifts every later column in the spreadsheet import.",
      r"""
The support desk imports ticket exports as tab-separated text. Implement:

  to_tsv(rows, fields) -> text: a header line, then one line per row in `fields` order, each ending in '\n'
     - None and absent values are empty
     - inside a value, backslash, tab, newline and carriage return are written as \\ \t \n \r

  from_tsv(text) -> list of {field: str}: the exact inverse for string values
""",
      r'''
_ESCAPES = {"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"}
_BACK = {"\\": "\\", "t": "\t", "n": "\n", "r": "\r"}


def _escape(value):
    return "" if value is None else "".join(_ESCAPES.get(c, c) for c in str(value))


def _unescape(text):
    out, chars = [], iter(text)
    for c in chars:
        out.append(_BACK[next(chars)] if c == "\\" else c)
    return "".join(out)


def to_tsv(rows, fields):
    lines = ["\t".join(_escape(f) for f in fields)]
    lines += ["\t".join(_escape(r.get(f)) for f in fields) for r in rows]
    return "".join(line + "\n" for line in lines)


def from_tsv(text):
    lines = text.split("\n")[:-1]
    fields = [_unescape(c) for c in lines[0].split("\t")]
    return [dict(zip(fields, (_unescape(c) for c in line.split("\t")))) for line in lines[1:]]
''',
      [("header then one line per row", r"assert to_tsv([{'ticket_id': 1, 'team': 'billing'}], ['ticket_id', 'team']) == 'ticket_id\tteam\n1\tbilling\n'"),
       ("a tab inside a value is escaped", r"assert to_tsv([{'s': 'a\tb'}], ['s']) == 's\na\\tb\n'"),
       ("newlines do not add lines", r"assert to_tsv([{'s': 'x\r\ny'}], ['s']).count('\n') == 2"),
       ("None and absent are empty", r"assert to_tsv([{'a': None}], ['a', 'b']) == 'a\tb\n\t\n'"),
       ("no rows is just the header", r"assert to_tsv([], ['a']) == 'a\n' and from_tsv('a\n') == []"),
       ("round trip", r"rows = [{'a': 'x\ty', 'b': 'c\\n d\ne'}, {'a': '', 'b': '\\'}]" + "\n" + r"assert from_tsv(to_tsv(rows, ['a', 'b'])) == rows, from_tsv(to_tsv(rows, ['a', 'b']))"),
       ("a literal backslash-t stays literal", r"assert from_tsv(to_tsv([{'a': '\\t'}], ['a'])) == [{'a': '\\t'}]")],
      ["Joining values with tabs only works while no value contains one. Decide how each special character is written, then how it is read back.",
       "Escape character by character so a backslash you add is never escaped a second time.",
       "A dict of {character: replacement} with ''.join(table.get(c, c) for c in value) does the writing side.",
       "Reading back must scan left to right: a backslash consumes the next character. Chained str.replace calls get '\\\\t' wrong.",
       "lines = text.split('\\n')[:-1]; the first is the header; dict(zip(fields, cells)) builds each row."])

_task(T, 3, "Emit sensor probe results as logfmt",
      [("to_logfmt(record)", "One logfmt line, without a newline."),
       ("to_log(records)", "One line per record, each ending in a newline.")],
      "The log pipeline splits probe messages at every space, so half of each message becomes junk keys.",
      r"""
The log pipeline parses logfmt (key=value pairs separated by one space). Implement:

  to_logfmt(record) -> str
     - pairs in the dict's order; keys must match [A-Za-z_][A-Za-z0-9_.]* else ValueError
     - None -> key=  ; True/False -> true/false ; numbers with str()
     - a string is double-quoted if it is empty or contains a space, '=', '"', '\' or a newline;
       inside quotes write \\ for backslash, \" for quote and \n for newline

  to_log(records) -> text: one line per record, each ending in '\n'
""",
      r'''
import re


def _value(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    text = str(v)
    if text and not any(c in text for c in ' ="\\\n'):
        return text
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return '"%s"' % text


def to_logfmt(record):
    for key in record:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", key):
            raise ValueError("bad key: %r" % (key,))
    return " ".join("%s=%s" % (k, _value(v)) for k, v in record.items())


def to_log(records):
    return "".join(to_logfmt(r) + "\n" for r in records)
''',
      [("plain pairs in order", r"assert to_logfmt({'sensor': 's-a', 'temp_c': 4.5}) == 'sensor=s-a temp_c=4.5'"),
       ("a value with a space is quoted", r"""assert to_logfmt({'msg': 'probe lost'}) == 'msg="probe lost"'"""),
       ("None and booleans", r"assert to_logfmt({'a': None, 'b': True, 'c': False}) == 'a= b=true c=false'"),
       ("the empty string is quoted", r"""assert to_logfmt({'a': ''}) == 'a=""'"""),
       ("quotes, backslashes and newlines are escaped", r"""assert to_logfmt({'m': 'a"b\\c\nd'}) == 'm="a\\"b\\\\c\\nd"', to_logfmt({'m': 'a"b\\c\nd'})"""),
       ("an equals sign forces quoting", r"""assert to_logfmt({'q': 'a=1'}) == 'q="a=1"'"""),
       ("bad keys are rejected", _raises("to_logfmt({'bad key': 1})")),
       ("one line per record", r"assert to_log([{'a': 1}, {'a': 2}]) == 'a=1\na=2\n' and to_log([]) == ''")],
      ["logfmt is only unambiguous if values that contain separators are quoted.",
       "Handle None and bool before turning the value into a string; bool is also an int.",
       "re.fullmatch validates a key; any(c in text for c in ...) decides whether quoting is needed.",
       "Escape the backslash first, then the quote, then the newline.",
       "' '.join('%s=%s' % (k, _value(v)) for k, v in record.items()), then add '\\n' per record in to_log."])

_task(T, 4, "Write page timings in InfluxDB line protocol",
      [("to_line(measurement, tags, fields, ts)", "One InfluxDB line protocol point.")],
      "Writes are rejected as soon as a page name contains a space or a comma.",
      r"""
Page timings go to a time-series database. Implement to_line(measurement, tags, fields, ts) -> str:

     measurement,tag1=v1,tag2=v2 field1=v1,field2=v2 ts
  - tags and fields are dicts, written sorted by key; with no tags there is no comma after the measurement
  - tags with an empty or None value are left out; at least one field is required else ValueError
  - escape with a backslash: in the measurement ',' and ' '; in tag keys, tag values and field keys ',' '=' and ' '
  - field values: bool -> true/false ; int -> 12i ; float -> str() ; str -> double-quoted with '\' and '"' escaped
  - ts is an int and is written as is
""",
      r'''
def _escape(text, special):
    return "".join("\\" + c if c in special else c for c in str(text))


def _field(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return "%di" % v
    if isinstance(v, float):
        return str(v)
    return '"%s"' % _escape(v, '\\"')


def to_line(measurement, tags, fields, ts):
    if not fields:
        raise ValueError("a point needs at least one field")
    head = _escape(measurement, ", ")
    for key in sorted(tags):
        if tags[key] not in (None, ""):
            head += ",%s=%s" % (_escape(key, ",= "), _escape(tags[key], ",= "))
    body = ",".join("%s=%s" % (_escape(k, ",= "), _field(fields[k])) for k in sorted(fields))
    return "%s %s %d" % (head, body, ts)
''',
      [("a tag and an integer field", r"assert to_line('load', {'page': 'home'}, {'load_ms': 120}, 5) == 'load,page=home load_ms=120i 5'"),
       ("spaces and commas in a tag are escaped", r"assert to_line('load', {'page': 'my cart,v2'}, {'n': 1}, 5) == 'load,page=my\\ cart\\,v2 n=1i 5'"),
       ("tags and fields are sorted", r"assert to_line('m', {'b': '2', 'a': '1'}, {'y': 1.5, 'x': True}, 9) == 'm,a=1,b=2 x=true,y=1.5 9'"),
       ("no tags, no comma", r"assert to_line('m', {}, {'v': 0}, 1) == 'm v=0i 1'"),
       ("empty tags are left out", r"assert to_line('m', {'a': '', 'b': None}, {'v': 1}, 1) == 'm v=1i 1'"),
       ("string fields are quoted", r"""assert to_line('m', {}, {'s': 'say "hi"'}, 1) == 'm s="say \\"hi\\"" 1'"""),
       ("no fields is an error", _raises("to_line('m', {}, {}, 1)")),
       ("measurement escapes space but not equals", r"assert to_line('a b=c', {}, {'v': 1}, 1) == 'a\\ b=c v=1i 1'")],
      ["Spaces and commas separate the parts of a point, so they must be escaped inside names.",
       "Each position has its own list of characters to escape; write one helper that takes that list.",
       "isinstance(v, bool) must come before isinstance(v, int).",
       "Build the head (measurement and sorted tags), the field list and the timestamp, then join them with single spaces.",
       "''.join('\\\\' + c if c in special else c for c in text) is the whole escaping helper."])

_task(T, 5, "Publish hospital waiting figures as a Markdown table",
      [("to_markdown(rows, fields)", "A GitHub-flavoured Markdown table.")],
      "A visit note containing a pipe splits one cell into two and the status page renders a broken table.",
      r"""
The status page renders Markdown. Implement to_markdown(rows, fields) -> str:

  | f1 | f2 |
  | --- | ---: |
  | a | 3 |

  - every line ends in '\n'; rows are in `fields` order
  - a column is right-aligned (---:) when every non-None value in it is an int or float (not bool) and there is
    at least one; otherwise ---
  - None and absent values are empty cells
  - in a cell, '\' becomes '\\', '|' becomes '\|' and a newline becomes <br>
""",
      r'''
def _cell(value):
    if value is None:
        return ""
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")


def _numeric(values):
    present = [v for v in values if v is not None]
    return bool(present) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in present)


def to_markdown(rows, fields):
    def line(cells):
        return "| " + " | ".join(cells) + " |\n"

    align = ["---:" if _numeric([r.get(f) for r in rows]) else "---" for f in fields]
    out = line([_cell(f) for f in fields]) + line(align)
    return out + "".join(line([_cell(r.get(f)) for f in fields]) for r in rows)
''',
      [("header, alignment and a row", r"assert to_markdown([{'ward': 'er', 'wait_min': 3}], ['ward', 'wait_min']) == '| ward | wait_min |\n| --- | ---: |\n| er | 3 |\n'"),
       ("a pipe is escaped", r"assert to_markdown([{'n': 'a|b'}], ['n']).splitlines()[2] == '| a\\|b |'"),
       ("newlines become <br>", r"assert to_markdown([{'n': 'a\nb'}], ['n']).splitlines()[2] == '| a<br>b |'"),
       ("None keeps a numeric column numeric", r"t = to_markdown([{'w': None}, {'w': 2.5}], ['w'])" + "\n" + r"assert t.splitlines()[1] == '| ---: |' and t.splitlines()[2] == '|  |', t"),
       ("a column of only None is not numeric", r"assert to_markdown([{'w': None}], ['w']).splitlines()[1] == '| --- |'"),
       ("booleans are not numbers", r"assert to_markdown([{'b': True}], ['b']).splitlines()[1] == '| --- |'"),
       ("no rows is header and divider", r"assert to_markdown([], ['a', 'b']) == '| a | b |\n| --- | --- |\n'"),
       ("backslash is escaped before the pipe", r"assert to_markdown([{'n': '\\|'}], ['n']).splitlines()[2] == '| \\\\\\| |'")],
      ["The pipe is the column separator, so a pipe inside a value has to be escaped.",
       "Build one helper for a cell and one for a whole line.",
       "isinstance(True, int) is True, so exclude bool when deciding whether a column is numeric.",
       "Alignment is decided per column from all rows before any row is written.",
       "'| ' + ' | '.join(cells) + ' |\\n' builds every line, including the divider."])

_task(T, 6, "Publish parcel changes as stable NDJSON",
      [("changes(old, new, key)", "Added, removed and changed records between two snapshots."),
       ("to_ndjson(events)", "One compact sorted-key JSON object per line.")],
      "The nightly feed resends every parcel, and downstream cannot tell what actually changed.",
      r"""
The warehouse feed wants only what changed between two snapshots. Implement:

  changes(old, new, key) -> list of events, ordered by key value
     - {'op': 'add', 'key': k, 'after': row}
     - {'op': 'remove', 'key': k, 'before': row}
     - {'op': 'change', 'key': k, 'fields': {name: [old_value, new_value]}}   (a missing field counts as None)
     - unchanged rows produce nothing; a key repeated within one snapshot raises ValueError

  to_ndjson(events) -> text: one JSON object per line, sorted keys, separators ',' and ':', each ending in '\n'
""",
      r'''
import json


def _index(rows, key):
    out = {}
    for row in rows:
        if row[key] in out:
            raise ValueError("duplicate key: %r" % (row[key],))
        out[row[key]] = row
    return out


def changes(old, new, key):
    before, after = _index(old, key), _index(new, key)
    events = []
    for k in sorted(set(before) | set(after)):
        if k not in before:
            events.append({"op": "add", "key": k, "after": after[k]})
        elif k not in after:
            events.append({"op": "remove", "key": k, "before": before[k]})
        else:
            a, b = before[k], after[k]
            fields = {f: [a.get(f), b.get(f)] for f in set(a) | set(b) if a.get(f) != b.get(f)}
            if fields:
                events.append({"op": "change", "key": k, "fields": fields})
    return events


def to_ndjson(events):
    return "".join(json.dumps(e, sort_keys=True, separators=(",", ":")) + "\n" for e in events)
''',
      [("a changed weight", "assert changes([{'id': 1, 'kg': 2}], [{'id': 1, 'kg': 3}], 'id') == [{'op': 'change', 'key': 1, 'fields': {'kg': [2, 3]}}]"),
       ("compact ndjson", r"""assert to_ndjson([{'op': 'add', 'key': 1}]) == '{"key":1,"op":"add"}\n'"""),
       ("add and remove", "out = changes([{'id': 1}], [{'id': 2}], 'id')\nassert out == [{'op': 'remove', 'key': 1, 'before': {'id': 1}}, {'op': 'add', 'key': 2, 'after': {'id': 2}}], out"),
       ("unchanged rows are silent", "assert changes([{'id': 1, 'a': 1}], [{'a': 1, 'id': 1}], 'id') == []"),
       ("ordered by key, not by input", "assert [e['key'] for e in changes([], [{'id': 3}, {'id': 1}, {'id': 2}], 'id')] == [1, 2, 3]"),
       ("a field that appears counts from None", "assert changes([{'id': 1}], [{'id': 1, 'x': 0}], 'id')[0]['fields'] == {'x': [None, 0]}"),
       ("duplicate keys are rejected", _raises("changes([{'id': 1}, {'id': 1}], [], 'id')")),
       ("no events is the empty string", "assert to_ndjson([]) == ''")],
      ["Comparing the two files line by line reports moves as changes. Index both snapshots by key first.",
       "The union of the two key sets, sorted, visits every record exactly once in a stable order.",
       "json.dumps(e, sort_keys=True, separators=(',', ':')) gives compact stable lines.",
       "For a record in both, compare the union of its field names with .get() on each side.",
       "A dict comprehension {f: [a.get(f), b.get(f)] for f in set(a) | set(b) if a.get(f) != b.get(f)} is the change set."])

_task(T, 7, "Expose quiz scores as a Prometheus histogram",
      [("to_histogram(name, scores, bounds)", "Prometheus text for one histogram.")],
      "The dashboard shows impossible percentiles because the exported bucket counts are not cumulative.",
      r"""
Scores are scraped by Prometheus. Implement to_histogram(name, scores, bounds) -> str:

  # TYPE <name> histogram
  <name>_bucket{le="<bound>"} <count of scores <= bound>     one line per bound, ascending
  <name>_bucket{le="+Inf"} <number of scores>
  <name>_sum <sum of scores>
  <name>_count <number of scores>

  - every line ends in '\n'; bounds and the sum are written with str(); the sum of no scores is 0
  - name must match [a-zA-Z_:][a-zA-Z0-9_:]* ; bounds must be strictly ascending and not empty; else ValueError
""",
      r'''
import re


def to_histogram(name, scores, bounds):
    if not re.fullmatch(r"[a-zA-Z_:][a-zA-Z0-9_:]*", name):
        raise ValueError("bad metric name")
    if not bounds or any(b <= a for a, b in zip(bounds, bounds[1:])):
        raise ValueError("bounds must be strictly ascending")
    lines = ["# TYPE %s histogram" % name]
    lines += ['%s_bucket{le="%s"} %d' % (name, b, sum(1 for s in scores if s <= b)) for b in bounds]
    lines.append('%s_bucket{le="+Inf"} %d' % (name, len(scores)))
    lines.append("%s_sum %s" % (name, sum(scores)))
    lines.append("%s_count %d" % (name, len(scores)))
    return "".join(line + "\n" for line in lines)
''',
      [("buckets are cumulative", r"""t = to_histogram('score', [10, 60, 90], [50, 80])""" + "\n" + r"""assert t.splitlines()[1:4] == ['score_bucket{le="50"} 1', 'score_bucket{le="80"} 2', 'score_bucket{le="+Inf"} 3'], t"""),
       ("sum and count", r"assert to_histogram('s', [1, 2], [5]).splitlines()[-2:] == ['s_sum 3', 's_count 2']"),
       ("a score on the bound is inside it", r"""assert to_histogram('s', [50], [50]).splitlines()[1] == 's_bucket{le="50"} 1'"""),
       ("type line and trailing newline", r"t = to_histogram('s', [], [1])" + "\n" + r"assert t.startswith('# TYPE s histogram\n') and t.endswith('s_sum 0\ns_count 0\n'), t"),
       ("unordered bounds are rejected", _raises("to_histogram('s', [1], [80, 50])")),
       ("repeated bounds are rejected", _raises("to_histogram('s', [1], [5, 5])")),
       ("no bounds is rejected", _raises("to_histogram('s', [1], [])")),
       ("bad names are rejected", _raises("to_histogram('1s', [1], [5])"))],
      ["A Prometheus bucket counts everything at or below its bound, including what the lower buckets counted.",
       "Count with <=, once per bound, and add the +Inf bucket that always equals the total.",
       "zip(bounds, bounds[1:]) gives neighbouring pairs for the ascending check.",
       "Validate the name and the bounds before building any text.",
       "sum(1 for s in scores if s <= b) is one bucket; join the lines with a newline after each."])

_task(T, 8, "Export payments without spreadsheet formula injection",
      [("safe_cell(value)", "A value that a spreadsheet will not execute."),
       ("to_safe_csv(rows, fields)", "CSV text with every cell made safe.")],
      "A payment memo starting with = was executed as a formula when finance opened the export.",
      r"""
Finance opens exports in a spreadsheet. Implement:

  safe_cell(value)
     - None -> ''
     - int and float are returned unchanged (refunds are negative numbers, not formulas)
     - a string that starts with = + - @, a tab or a carriage return gets a leading single quote
     - other strings are unchanged

  to_safe_csv(rows, fields) -> text: header then one line per row in `fields` order, '\n' line endings,
     csv-module quoting, every header and cell passed through safe_cell
""",
      r'''
import csv
import io


def safe_cell(value):
    if value is None:
        return ""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def to_safe_csv(rows, fields):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([safe_cell(f) for f in fields])
    for row in rows:
        writer.writerow([safe_cell(row.get(f)) for f in fields])
    return buf.getvalue()
''',
      [("a formula is neutralised", """assert safe_cell('=SUM(A1:A9)') == "'=SUM(A1:A9)" """.strip()),
       ("negative numbers stay numbers", "assert safe_cell(-250) == -250 and safe_cell(-2.5) == -2.5"),
       ("every trigger character", r"""assert all(safe_cell(c + 'x') == "'" + c + 'x' for c in '=+-@\t\r')"""),
       ("ordinary text is unchanged", "assert safe_cell('rent = 5') == 'rent = 5' and safe_cell('') == ''"),
       ("None is empty", "assert safe_cell(None) == ''"),
       ("csv applies it to every cell", r"""t = to_safe_csv([{'memo': '@cmd', 'amount': -5}], ['memo', 'amount'])""" + "\n" + r"""assert t == "memo,amount\n'@cmd,-5\n", repr(t)"""),
       ("quoting still works", r"""assert to_safe_csv([{'m': 'a,b'}], ['m']) == 'm\n"a,b"\n'"""),
       ("headers are made safe too", r"""assert to_safe_csv([], ['=x']) == "'=x\n" """.strip())],
      ["A spreadsheet treats a cell that starts with certain characters as a formula, even inside CSV quotes.",
       "Only strings are dangerous; do not turn numbers into text.",
       "str.startswith accepts a tuple of prefixes.",
       "Write the header and the rows through the same safe_cell function.",
       "csv.writer(io.StringIO(), lineterminator='\\n') handles the commas and quotes."])

_task(T, 9, "Send meter readings to StatsD",
      [("to_statsd(name, value, kind, tags=None, rate=1.0)", "One StatsD datagram line."),
       ("batch(lines, max_bytes=512)", "Lines packed into datagrams no longer than max_bytes.")],
      "The metrics agent drops whole packets: they are too large and some names contain separators.",
      r"""
Readings are sent to a StatsD agent. Implement:

  to_statsd(name, value, kind, tags=None, rate=1.0) -> "name:value|type[|@rate][|#k:v,k:v]"
     - kind 'count' -> c, 'gauge' -> g, 'timing' -> ms; anything else raises ValueError
     - in name, tag keys and tag values replace each of : | @ # , space and newline with _
     - rate must be in (0, 1] else ValueError; write |@rate only when rate < 1
     - tags sorted by key; no tags, no |# part

  batch(lines, max_bytes=512) -> list of str
     - join consecutive lines with '\n', keeping each datagram's UTF-8 length <= max_bytes, order unchanged
     - a single line longer than max_bytes raises ValueError
""",
      r'''
import re

_KINDS = {"count": "c", "gauge": "g", "timing": "ms"}


def _clean(text):
    return re.sub(r"[:|@#, \n]", "_", str(text))


def to_statsd(name, value, kind, tags=None, rate=1.0):
    if kind not in _KINDS or not 0 < rate <= 1:
        raise ValueError("bad metric")
    line = "%s:%s|%s" % (_clean(name), value, _KINDS[kind])
    if rate < 1:
        line += "|@%s" % rate
    if tags:
        line += "|#" + ",".join("%s:%s" % (_clean(k), _clean(tags[k])) for k in sorted(tags))
    return line


def batch(lines, max_bytes=512):
    out = []
    for line in lines:
        if len(line.encode("utf-8")) > max_bytes:
            raise ValueError("line too long")
        if out and len((out[-1] + "\n" + line).encode("utf-8")) <= max_bytes:
            out[-1] += "\n" + line
        else:
            out.append(line)
    return out
''',
      [("a gauge with tags", "assert to_statsd('kwh', 4.5, 'gauge', {'feeder': 'f1'}) == 'kwh:4.5|g|#feeder:f1'"),
       ("lines are packed up to the limit", r"assert batch(['aaa', 'bbb', 'ccc'], 7) == ['aaa\nbbb', 'ccc']"),
       ("separators are replaced", "assert to_statsd('a b:c', 1, 'count', {'k|x': 'v,w#'}) == 'a_b_c:1|c|#k_x:v_w_'"),
       ("sample rate and sorted tags", "assert to_statsd('t', 3, 'timing', {'b': 2, 'a': 1}, 0.5) == 't:3|ms|@0.5|#a:1,b:2'"),
       ("unknown kind and bad rate", _raises("to_statsd('a', 1, 'meter')") + "\n" + _raises("to_statsd('a', 1, 'count', rate=0)")),
       ("length is counted in bytes", r"assert batch(['é', 'é'], 4) == ['é', 'é'] and batch(['é', 'é'], 5) == ['é\né']"),
       ("an oversize line is an error", _raises("batch(['abcdef'], 5)")),
       ("nothing to send", "assert batch([]) == []")],
      ["The characters that separate the parts of a datagram must not appear inside names or tags.",
       "Build the line in order: name, value and type, then the optional rate, then the optional tags.",
       "re.sub with a character class replaces all the separators at once; len(text.encode('utf-8')) is the size on the wire.",
       "When batching, try adding the line to the last datagram and start a new one only if it would not fit.",
       "out[-1] + '\\n' + line is the candidate; keep it when its encoded length is <= max_bytes."])

_task(T, 10, "Render match results as an HTML report",
      [("to_html_table(rows, fields, caption)", "An HTML table with every value escaped.")],
      "A match note containing <script> ran in the browser of everyone who opened the report.",
      r"""
The league publishes results as HTML. Implement to_html_table(rows, fields, caption) -> str, with no
whitespace between tags:

  <table><caption>C</caption><thead><tr><th>f</th>...</tr></thead><tbody><tr><td>v</td>...</tr>...</tbody></table>

  - escape caption, field names and values for HTML, including both quote characters
  - None and absent values are empty cells
  - a cell holding an int or float (not bool) is written as <td class="num">v</td>
""",
      r'''
from html import escape


def _cell(value):
    if value is None:
        return "<td></td>"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return '<td class="num">%s</td>' % value
    return "<td>%s</td>" % escape(str(value), quote=True)


def to_html_table(rows, fields, caption):
    head = "".join("<th>%s</th>" % escape(str(f), quote=True) for f in fields)
    body = "".join("<tr>%s</tr>" % "".join(_cell(r.get(f)) for f in fields) for r in rows)
    return "<table><caption>%s</caption><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (
        escape(str(caption), quote=True), head, body)
''',
      [("a small table", "assert to_html_table([{'map': 'dust'}], ['map'], 'R') == '<table><caption>R</caption><thead><tr><th>map</th></tr></thead><tbody><tr><td>dust</td></tr></tbody></table>'"),
       ("markup in a value is inert", "t = to_html_table([{'n': '<script>x</script>'}], ['n'], 'R')\nassert '<script>' not in t and '&lt;script&gt;' in t, t"),
       ("numbers are classed", "assert '<td class=\"num\">90</td>' in to_html_table([{'d': 90}], ['d'], 'R')"),
       ("booleans are not numbers", "assert '<td>True</td>' in to_html_table([{'d': True}], ['d'], 'R')"),
       ("None and absent are empty", "assert to_html_table([{'a': None}], ['a', 'b'], 'R').count('<td></td>') == 2"),
       ("caption and headers are escaped", "t = to_html_table([], ['<b>'], 'A & B')\nassert '<th>&lt;b&gt;</th>' in t and '<caption>A &amp; B</caption>' in t, t"),
       ("both quotes are escaped", "t = to_html_table([{'n': '\"\\''}], ['n'], 'R')\nassert '&quot;&#x27;' in t, t"),
       ("no rows gives an empty body", "assert to_html_table([], ['a'], 'R').endswith('<tbody></tbody></table>')")],
      ["Any value can contain markup. Escape at the moment you write it into HTML.",
       "Build the header cells, the body rows and the wrapper separately, then format them together.",
       "html.escape(text, quote=True) covers &, <, > and both quotes.",
       "Decide the cell form in one helper: None, number (but not bool), or escaped text.",
       "''.join('<tr>%s</tr>' % ''.join(_cell(r.get(f)) for f in fields) for r in rows) is the body."])
