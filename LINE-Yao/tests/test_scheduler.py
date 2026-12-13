from datetime import time, timedelta
from unittest.mock import Mock

import httpx

from conftest import CAREGIVER, PATIENT, Clock, fixture_schedule, make_bot, make_family
from line_intake import CaregiverIntake


def scheduled_bot(store, *, drugs=1, delay=30):
    schedule = fixture_schedule(drugs=drugs)
    for drug in schedule.drugs:
        drug.slots = ["morning"]
    family = make_family(store, schedule)
    clock = Clock()  # 07:00 Taipei
    bot = make_bot(store, family, times={"morning": time(8, 0)}, delay=delay, now=clock)
    bot.start_reminders_now()
    bot.push = Mock()
    return bot, family, clock.when.replace(hour=8, minute=0)


def sent(bot):
    return [(call.args[0], call.args[2].rsplit("/", 1)[-1]) for call in bot.push.call_args_list]


def test_reminder_missed_during_downtime_is_sent_late_with_an_alert(store):
    bot, _, due = scheduled_bot(store)
    bot.tick(due + timedelta(minutes=45))  # the service was down from 07:59 to 08:45
    assert sent(bot) == [(PATIENT, "reminder"), (CAREGIVER, "alert")]
    reminder = bot.push.call_args_list[0].args[1]
    assert "08:00" in str(reminder) and "延遲" in str(reminder)
    bot.tick(due + timedelta(minutes=46))
    assert len(sent(bot)) == 2


def test_short_downtime_sends_a_late_reminder_only(store):
    bot, _, due = scheduled_bot(store)
    bot.tick(due + timedelta(minutes=4))
    assert sent(bot) == [(PATIENT, "reminder")]
    bot.tick(due + timedelta(minutes=31))
    assert sent(bot)[-1] == (CAREGIVER, "alert")


def test_long_outage_does_not_send_stale_reminders(store):
    bot, _, due = scheduled_bot(store)
    bot.tick(due + timedelta(hours=7))
    assert sent(bot) == []


def test_time_set_after_its_clock_does_not_fire_backwards(store):
    bot, family, due = scheduled_bot(store)
    bot.now.when = due + timedelta(minutes=10)
    intake = CaregiverIntake(bot)
    intake.command("/clock morning")
    intake.command("08:05")  # already past today
    bot.tick(due + timedelta(minutes=11))
    assert "reminder" not in [kind for _, kind in sent(bot)]
    bot.tick(due + timedelta(days=1, minutes=5))  # tomorrow it runs normally
    assert [kind for _, kind in sent(bot)].count("reminder") == 1


def test_taken_after_the_alert_tells_the_caregiver(store):
    bot, family, due = scheduled_bot(store)
    bot.tick(due)
    data = bot.push.call_args.args[1]["contents"]["footer"]["contents"][0]["action"]["data"]
    bot.tick(due + timedelta(minutes=30))
    assert sent(bot)[-1] == (CAREGIVER, "alert")
    bot.now.when = due + timedelta(minutes=42)
    reply = bot.confirm(PATIENT, data)
    assert "已記錄" in reply["text"] and "08:00" in reply["text"]
    assert sent(bot)[-1] == (CAREGIVER, "taken")
    assert "已補服藥" in str(bot.push.call_args.args[1]) and "08:42" in str(bot.push.call_args.args[1])


def test_taken_on_time_tells_the_caregiver_and_stops_the_alert(store):
    bot, _, due = scheduled_bot(store)
    bot.tick(due)
    data = bot.push.call_args.args[1]["contents"]["footer"]["contents"][0]["action"]["data"]
    bot.now.when = due + timedelta(minutes=3)
    assert bot.confirm(PATIENT, data)
    assert sent(bot) == [(PATIENT, "reminder"), (CAREGIVER, "taken")]
    notice = str(bot.push.call_args.args[1])
    assert "✓ 已服藥" in notice and "08:00" in notice and "08:03" in notice
    bot.tick(due + timedelta(minutes=31))
    assert sent(bot) == [(PATIENT, "reminder"), (CAREGIVER, "taken")]  # no alert, no repeat


def test_failed_taken_notice_is_retried_once_by_the_next_tick(store):
    bot, family, due = scheduled_bot(store)
    bot.tick(due)
    data = bot.push.call_args.args[1]["contents"]["footer"]["contents"][0]["action"]["data"]
    bot.push.side_effect = httpx.ConnectError("offline")
    assert "已記錄" in bot.confirm(PATIENT, data)["text"]  # the patient still gets an answer
    assert not store.doses(family)[0]["notified"]
    bot.push.side_effect = None
    bot.tick(due + timedelta(minutes=1))
    bot.tick(due + timedelta(minutes=2))
    assert [kind for _, kind in sent(bot)].count("taken") == 2  # one failed attempt, one delivery
    assert store.doses(family)[0]["notified"]
    retry_keys = {call.args[2] for call in bot.push.call_args_list if call.args[2].endswith("/taken")}
    assert len(retry_keys) == 1  # LINE drops a duplicate with the same retry key


def test_doses_confirmed_before_this_change_are_not_notified_again(store):
    bot, family, due = scheduled_bot(store)
    store.add_dose(family, "old", "morning", (due - timedelta(days=1)).isoformat())
    store.update_dose(family, "old", {"reminded": True, "confirmed": True})
    assert store.dose(family, "old")["notified"]  # existing rows default to already notified
    bot.tick(due - timedelta(minutes=30))
    assert "taken" not in [kind for _, kind in sent(bot)]


def test_replaced_reminder_says_so(store):
    bot, family, due = scheduled_bot(store)
    bot.tick(due)
    data = bot.push.call_args.args[1]["contents"]["footer"]["contents"][0]["action"]["data"]
    store.cancel_open_doses(family)
    assert "最新" in bot.confirm(PATIENT, data)["text"]


def test_failed_alert_is_retried(store):
    bot, _, due = scheduled_bot(store)
    bot.tick(due)
    bot.push.side_effect = httpx.ConnectError("offline")
    bot.tick(due + timedelta(minutes=30))
    bot.push.side_effect = None
    bot.tick(due + timedelta(minutes=31))
    assert sent(bot)[-1] == (CAREGIVER, "alert")
    assert store.doses(bot.family)[0]["alerted"]


def test_many_medicines_become_a_carousel_with_one_taken_button(store):
    bot, _, due = scheduled_bot(store, drugs=3)
    bot.schedule.drugs = bot.schedule.drugs * 2  # 6 medicines in the morning
    reminder = bot.reminder("morning", "dose-1")
    bubbles = reminder["contents"]["contents"]
    assert reminder["contents"]["type"] == "carousel" and len(bubbles) == 7
    buttons = [b for bubble in bubbles for b in bubble.get("footer", {}).get("contents", [])]
    assert [b["action"]["data"] for b in buttons] == ["confirm=dose-1"]


def test_time_saved_during_its_own_minute_fires_and_tells_the_patient(store):
    # From the live data: evening was set to 18:44 at 18:44:16 and no reminder was ever created.
    bot, family, due = scheduled_bot(store)
    bot.now.when = due.replace(hour=18, minute=44, second=16)
    intake = CaregiverIntake(bot)
    intake.command("/clock morning")
    intake.command("18:44")
    assert store.get(family, "patient_update").startswith("times/")
    bot.tick(bot.now.when.replace(second=20))
    assert [user for user, _ in sent(bot)] == [PATIENT, PATIENT] and sent(bot)[1][1] == "reminder"
    update = bot.push.call_args_list[0].args[1]
    assert "照顧者已更新提醒時間" in str(update) and "18:44" in str(update)
    assert bot.push.call_args_list[0].args[2].startswith(f"{PATIENT}/medicines/times/")


def test_time_set_more_than_two_minutes_in_the_past_waits_for_tomorrow(store):
    bot, family, due = scheduled_bot(store)
    bot.now.when = due.replace(hour=18, minute=44, second=16)
    intake = CaregiverIntake(bot)
    intake.command("/clock morning")
    intake.command("18:41")
    bot.push.reset_mock()
    bot.store.update(family, delete=("patient_update",))
    bot.tick(bot.now.when.replace(second=20))
    assert sent(bot) == []


def test_times_in_test_mode_do_not_message_the_patient(store):
    bot, family, due = scheduled_bot(store)
    intake = CaregiverIntake(bot)
    intake.command("/clock-test")
    intake.command("/clock morning")
    intake.command("09:30")
    assert store.get(family, "patient_update") is None
    intake.command("/clock-enable")
    assert store.get(family, "patient_update").startswith("times/")
