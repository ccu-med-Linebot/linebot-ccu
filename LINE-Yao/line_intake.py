"""Caregiver input: read a prescription, check it one row at a time, approve it, set reminder times."""

import json
import logging
import re
from datetime import datetime, time, timedelta, timezone
from uuid import uuid4

import httpx
from pydantic import ValidationError

from contract.schema import SLOTS, Schedule
from f1_prepare import prepare, vlm
from f1_prepare.api import MAX_PHOTO_BYTES, get_lookup
from f1_prepare.images import thumbnail
from f1_prepare.ocr_fallback import LayoutReview
from line_editor import GuidedEditor, edit_button
from line_menu import SLOT_LABELS, TILES, card, message_action, quick_replies, text_line

log = logging.getLogger(__name__)
MAX_MEDICINES = 10
WARN = "#87490B"
MUTED = "#42635D"
HELP = (
    "照顧者指令\n/label：上傳藥袋或處方照片\n"
    "/review：逐項核對草稿\n/row 2：查看第 2 項\n/pill-draft d1：為 d1 拍攝藥品照片\n"
    "/edit d1 | 藥名 | 每次數量 | morning,noon | after\n"
    "時段：morning、noon、evening、bedtime；飯前／飯後：before、after、none。\n"
    "/remove d1：從草稿移除誤讀項目"
)
HELP_EN = (
    "Caregiver commands\n/label — upload a prescription photo\n"
    "/review — check the draft row by row\n/row 2 — show row 2\n/pill-draft d1 — take a photo for item d1\n"
    "/edit d1 | Medication name | 1 | morning,noon | after\n"
    "Times: morning, noon, evening, bedtime. Meals: before, after, none.\n"
    "/remove d1 — remove a row that was read by mistake"
)


def complete(drug):
    return bool(drug.name.strip() and drug.slots and drug.pills_per_dose and drug.meal)


def preview(url):
    return {"type": "image", "url": url, "size": "full", "aspectRatio": "4:3", "aspectMode": "fit"}


class CaregiverIntake(GuidedEditor):
    def __init__(self, bot):
        self.bot = bot
        self.family = bot.family

    def t(self, chinese, english):
        return english if self.bot.english(self.bot.caregiver) else chinese

    def recipient_status(self):
        if self.bot.patient:
            return self.t("接收者：此帳號已配對的長者。", "Recipient: the patient paired with this caregiver account.")
        return self.t("尚未配對長者。配對後才會寄送藥單與提醒。",
                      "No patient is paired with this account. Pair a patient to send the medication list and reminders.")

    def photo_prompt(self, title, description):
        result = card(title, [text_line(description)])
        result["quickReply"] = quick_replies(
            {"type": "camera", "label": self.t("拍照", "Take photo")},
            {"type": "cameraRoll", "label": self.t("從相簿選取", "Choose photo")},
            message_action(self.t("返回選單", "Back to menu"), "/menu"),
        )
        return result

    # Stored state

    def read(self, key):
        return self.bot.store.get(self.family, key)

    def save(self, key, value):
        self.bot.store.update(self.family, {key: value})

    def clear_mode(self):
        self.bot.store.update(self.family, delete=("mode",))

    def draft(self):
        data = self.read("draft")
        return Schedule.model_validate_json(data) if data else None

    def confirmed_rows(self):
        return set(json.loads(self.read("row_confirmed") or "[]"))

    def save_draft(self, schedule, *, confirmed=None, confirm=(), unconfirm=()):
        rows = set(confirmed) if confirmed is not None else self.confirmed_rows()
        rows = ((rows | set(confirm)) - set(unconfirm)) & {drug.drug_id for drug in schedule.drugs}
        self.bot.store.update(self.family, {"draft": schedule.model_dump_json(), "row_confirmed": json.dumps(sorted(rows))})

    def saved_photos(self, schedule):
        return self.bot.store.photos(self.family, schedule.schedule_id)

    def download(self, message_id):
        if not re.fullmatch(r"[0-9]+", message_id):
            raise ValueError("Invalid image ID.")
        image = bytearray()
        url = f"https://api-data.line.me/v2/bot/message/{message_id}/content"
        with httpx.stream("GET", url, headers={"Authorization": f"Bearer {self.bot.token}"}, timeout=12) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                image.extend(chunk)
                if len(image) > MAX_PHOTO_BYTES:
                    raise ValueError("Image exceeds limit.")
        data = bytes(image)
        vlm.image_mime(data)
        return data

    # Reminder times

    def clock_settings(self, notice=None):
        times = self.bot.planned_times
        rows = [text_line(self.t("選擇時段，輸入 24 小時制時間。時區為台北。",
                                 "Choose a time slot, then enter a 24-hour time. Times are in Taipei."))]
        if notice:
            rows.append(text_line(notice, bold=True))
        if self.bot.times:
            rows.append(text_line(self.t("定時提醒已開啟", "Scheduled reminders are on"), bold=True))
            if self.bot.sharing_paused or not self.bot.schedule:
                rows.append(text_line(self.t("核准藥單後才會開始提醒。", "Confirm the prescription to start reminders.")))
            if not self.bot.patient:
                rows.append(text_line(self.t("請配對長者以接收提醒。", "Pair a patient to receive reminders.")))
        else:
            rows.append(text_line(self.t("測試模式：不會自動提醒。", "Test mode: no automatic reminders."), bold=True))
            rows.append(text_line(self.t("若要依下方時間提醒，請點「開啟定時提醒」。",
                                         "Tap Enable auto alerts to start sending at these times.")))
        actions = []
        if not self.bot.times:
            actions.append(message_action(self.t("開啟定時提醒", "Enable auto alerts"), "/clock-enable"))
        actions.extend(
            message_action(f"{self.t(SLOT_LABELS[slot], slot.title())} · {times[slot]:%H:%M}"
                           if slot in times else self.t(SLOT_LABELS[slot], slot.title()), f"/clock {slot}")
            for slot in SLOTS
        )
        if self.bot.times:
            actions.append(message_action(self.t("切換到測試", "Switch to test mode"), "/clock-test"))
        actions.append(message_action(self.t("本週提醒", "Weekly schedule"), "/week"))
        return card(self.t("設定提醒時間", "Set reminder times"), rows, actions)

    def update_clock(self, times, enabled, *, edited_slot=None):
        missing = self.missing_clocks(self.bot.schedule, times)
        if enabled and (missing or not times):
            labels = ", ".join(self.t(SLOT_LABELS[slot], slot.title()) for slot in SLOTS if slot in missing)
            return self.clock_settings(self.t(f"請設定提醒時間。{labels}",
                                              f"Set the missing reminder times. {labels}").strip())
        settings = {"times": {slot: value.strftime("%H:%M") for slot, value in times.items()}, "enabled": enabled}
        before = dict(self.bot.times)
        with self.bot.schedule_lock:
            self.bot.revise_pending_times(times if enabled else {})
            self.bot.store.update(self.family, {"reminder_settings": json.dumps(settings)}, delete=("mode",))
            self.bot.start_reminders_now()
            self.bot.planned_times = times
            self.bot.times = times if enabled else {}
            if enabled and self.bot.times != before and self.bot.schedule and not self.bot.sharing_paused:
                self.bot.share_update(f"times/{uuid4()}")  # the patient's card lists the new times
        notice = self.t("已儲存提醒設定。", "Reminder settings saved.") if enabled else self.t(
            "時間已儲存。", "Times saved.")
        if enabled and edited_slot:
            clock = times[edited_slot].strftime("%H:%M")
            notice = self.t(f"已儲存。此時段將於 {clock} 提醒。", f"Saved. This slot will remind at {clock}.")
        return self.clock_settings(notice)

    @staticmethod
    def missing_clocks(schedule, times):
        return {slot for drug in schedule.drugs for slot in drug.slots or [] if slot not in times} if schedule else set()

    def clock_prompt(self, slot, invalid=False):
        self.save("mode", "clock:" + slot)
        instructions = self.t("請輸入 24 小時制時間（例如 08:30）。", "Enter a 24-hour time such as 08:30.")
        if invalid:
            instructions = self.t("時間格式不正確，請輸入 00:00 至 23:59。", "Use a time from 00:00 to 23:59.")
        return card(self.t(SLOT_LABELS[slot], slot.title()), [text_line(instructions)],
                    [message_action(self.t("返回時間設定", "Back to times"), "/clocks")])

    def weekly(self):
        schedule = self.bot.schedule
        if not schedule:
            action = TILES[1] if self.draft() else TILES[0]
            return card(self.t("3 · 本週提醒", "3 · Weekly schedule"), [
                text_line(self.t("核准藥單後，就會在這裡看到本週用藥時段。",
                                 "Your weekly schedule appears here after you confirm a prescription."))],
                [message_action(self.t(*action[:2]), action[2]),
                 message_action(self.t("設定提醒時間", "Set reminder times"), "/clocks")])
        today = datetime.now(timezone(timedelta(hours=8))).date()
        monday = today - timedelta(days=today.weekday())
        rows = [text_line(f"{monday:%d %b} – {monday + timedelta(days=6):%d %b %Y} · Taipei", bold=True)]
        rows.append(text_line(self.t("依目前核准藥單，每日重複。", "Daily plan from the current approved prescription.")))
        times = self.bot.planned_times
        if not self.bot.times:
            rows.append(text_line(self.t("測試模式：僅預覽，不會自動發送。",
                                         "Preview only in test mode. Automatic reminders are off.")))
        if self.bot.sharing_paused:
            rows.append(text_line(self.t("請重新核對並核准藥單，再分享給新配對的長者。",
                                        "Review and confirm the prescription before sharing it with the new patient."), bold=True))
        if not self.bot.patient:
            rows.append(text_line(self.t("尚未配對長者，提醒尚無接收者。", "Pair a patient to receive reminders.")))
        slots = [slot for slot in SLOTS if any(slot in drug.slots for drug in schedule.drugs)]
        enabled = [slot for slot in slots if slot in times]
        clocks = " · ".join(times[slot].strftime("%H:%M") for slot in sorted(enabled, key=times.get))
        for i in range(7):
            day = monday + timedelta(days=i)
            label = self.t("週" + "一二三四五六日"[i], day.strftime("%a"))
            rows.append(text_line(f"{label} {day:%m/%d}   {clocks or '—'}", bold=day == today))
        for slot in slots:
            names = ", ".join(f"{d.name} × {d.pills_per_dose}" for d in schedule.drugs if slot in d.slots)
            when = times[slot].strftime("%H:%M") if slot in times else self.t("未設定時間", "Time not set")
            rows.append(text_line(f"{self.t(SLOT_LABELS[slot],slot.title())} {when} · {names}"))
        actions = [] if self.bot.patient else [message_action(self.t("配對長者","Pair patient"),"/invite")]
        actions.append(message_action(self.t("設定提醒時間", "Set reminder times"), "/clocks"))
        actions.append(message_action(self.t("返回選單", "Caregiver menu"), "/menu"))
        return card(self.t("3 · 本週提醒", "3 · Weekly schedule"), rows, actions)

    # Photos

    def image(self, message):
        message_id = message["id"]
        image_set = message.get("imageSet") or {}
        if image_set.get("total", 0) > 1:
            if image_set.get("index") != 1:
                return None
            return {"type": "text", "text": self.t(
                "請一次傳一張。先單獨傳藥袋，再依提示傳藥品照片。",
                "Send one photo at a time. Send the label alone first, then add a pill photo when asked.")}
        store = self.bot.store
        if store.receipt_seen(self.family, message_id):
            return None
        if message.get("contentProvider", {}).get("type") != "line":
            return {"type": "text", "text": self.t("請直接上傳 JPG 或 PNG 照片。", "Please upload a JPG or PNG photo directly.")}
        mode = self.read("mode") or ""
        if mode not in {"label", "add-label"} and not mode.startswith("pill:"):
            return {"type": "text", "text": self.t("請先從選單選擇上傳處方或藥品照片。", "Open /menu and choose whether to upload a prescription or a pill photo.")}
        image = self.download(message_id)
        if mode.startswith("pill:"):
            _, schedule_id, drug_id = mode.split(":")
            draft = self.draft()
            store.put_photo(self.family, schedule_id, drug_id, thumbnail(image), source="caregiver")
            store.add_receipt(self.family, message_id)
            self.clear_mode()
            if self.bot.schedule and schedule_id == self.bot.schedule.schedule_id:
                self.bot.share_update(f"photo/{message_id}")
            if draft and schedule_id == draft.schedule_id:
                draft.version += 1
                self.save_draft(draft, unconfirm={drug_id})
                index = next((i for i, d in enumerate(draft.drugs) if d.drug_id == drug_id), 0)
                return self.row_card(draft, index, notice=self.t("已儲存照片，請確認此項。", "Photo saved. Check this row."))
            return {"type": "text", "text": self.t(f"{drug_id} 的照片已加入目前提醒。",
                                                  f"Photo saved to the active schedule for {drug_id}.")}
        if vlm.mode() == "demo":
            return {"type": "text", "text": self.t("目前為固定範例模式，請先啟用真實辨識。", "The reader is in sample mode. Enable live reading before uploading a prescription.")}
        raw = vlm.extract_drugs(image)
        if not raw:
            return {"type": "text", "text": self.t("沒有讀到藥品，請重新拍攝。", "No medication was found. Please take another photo.")}
        current = (self.draft() or self.bot.schedule) if mode == "add-label" else None
        if len(raw) + (len(current.drugs) if current else 0) > MAX_MEDICINES:
            return card(self.t(f"最多 {MAX_MEDICINES} 項藥品", f"Up to {MAX_MEDICINES} medicines"), [
                text_line(self.t("這張藥袋超過剩餘名額。請上傳一張藥品較少的藥袋或先移除一項。",
                                 "This label exceeds the available spaces. Send a label with fewer medicines or remove an item."))],
                [message_action(self.t("核對藥單", "Review list"), "/review")])
        previous = self.draft()
        label_preview = thumbnail(image)
        extracted = prepare.draft(raw, self.bot.patient_key, get_lookup())
        if current:
            schedule = previous or self.copy_active_draft()
            # Never recycle removed ids, because older cards can still reference a photo.
            mapping = {drug.drug_id: f"d_{message_id}_{index}" for index, drug in enumerate(extracted.drugs, 1)}
            schedule.drugs.extend(drug.model_copy(update={"drug_id": mapping[drug.drug_id]}) for drug in extracted.drugs)
            for flag in extracted.flags:
                drug_id, sep, detail = flag.partition(":")
                schedule.flags.append(mapping.get(drug_id, drug_id) + sep + detail)
            schedule.version += 1
            for drug_id in mapping.values():
                store.put_photo(self.family, schedule.schedule_id, "_label_" + drug_id, label_preview, source="label")
            confirmed, new_ids = self.confirmed_rows(), set(mapping.values())
        else:
            schedule = extracted
            if previous:
                store.delete_photos(self.family, previous.schedule_id)
            store.put_photo(self.family, schedule.schedule_id, "_label", label_preview, source="label")
            confirmed, new_ids = set(), {drug.drug_id for drug in schedule.drugs}
        new_drugs = [drug for drug in schedule.drugs if drug.drug_id in new_ids]
        self.save_draft(schedule, confirmed=confirmed)
        store.add_receipt(self.family, message_id)
        self.clear_mode()
        count = len(new_drugs)
        notice = self.t(f"讀到 {count} 項藥品。請為每項藥品拍照，並逐項核對。",
                        f"Found {count} medicine{'s' if count != 1 else ''}. Take a photo of each pill and check each row.")
        return self.row_card(schedule, schedule.drugs.index(new_drugs[0]), notice=notice)

    # Row-by-row review

    def row_card(self, schedule, index, notice=None):
        if not schedule or not schedule.drugs:
            return self.review(None)
        drugs = schedule.drugs
        index = max(0, min(index, len(drugs) - 1))
        drug = drugs[index]
        confirmed = self.confirmed_rows()
        photos = self.saved_photos(schedule)
        label_key = "_label_" + drug.drug_id if "_label_" + drug.drug_id in photos else "_label"
        urls = self.bot.photo_urls(schedule.schedule_id, [drug.drug_id, label_key])
        missing = self.t("未填", "Missing")
        body = []
        if notice:
            body.append(text_line(notice, bold=True, color="#177668"))
        if label_key in urls:
            body.extend([text_line(self.t("原始藥袋：請對照這一列", "Original label: compare this row"), color=MUTED),
                         preview(urls[label_key])])
        body.append({"type": "separator", "color": "#DCEBE6"})
        body.append(text_line(drug.name or missing, bold=True, size="lg"))
        if drug.verified:
            body.append(text_line(self.t(f"✓ 衛福部藥品資料：{drug.name_en or drug.tfda_permit}",
                                         f"✓ TFDA match: {drug.name_en or drug.tfda_permit}"), color="#177668"))
        else:
            body.append(text_line(self.t("⚠ 衛福部資料查無此藥名，請核對拼字。",
                                         "⚠ Not matched in the TFDA list. Check the spelling."), color=WARN))
        meals = {"before": self.t("飯前", "Before food"), "after": self.t("飯後", "After food"),
                 "none": self.t("不限用餐", "No meal restriction")}
        count = drug.pills_per_dose
        dose = self.t(f"每次 {count} 顆", f"{count} {'pill' if count == 1 else 'pills'} per dose") if count else \
            self.t("每次數量：未填", "Dose: missing")
        slots = self.t("、", ", ").join(self.t(SLOT_LABELS[s], s.capitalize()) for s in drug.slots or []) or \
            self.t("時段：未填", "Times: missing")
        body.append(text_line(f"{dose}　·　{slots}　·　{meals.get(drug.meal, missing)}", color=MUTED))
        flags = [f.split(":", 1)[1].strip() for f in schedule.flags if f.split(":", 1)[0] == drug.drug_id]
        if flags:
            body.append(text_line("\n".join(flags)[:600], color=WARN))
        meta = photos.get(drug.drug_id)
        if meta:
            body.append(text_line(self.t("藥品照片（長者提醒時會看到）", "Pill photo (the patient sees this in reminders)"), bold=True))
            body.append(preview(urls[drug.drug_id]) if drug.drug_id in urls else
                        text_line(self.t("照片暫時無法顯示", "Preview unavailable"), color=WARN))
        else:
            body.append(text_line(self.t("請拍攝這項藥品，或從相簿選取照片。長者提醒時會看到這張照片。",
                                         "Take or choose a photo of this pill. The patient sees it in each reminder."),
                                  bold=True, color=WARN))
            # The next photo the caregiver sends belongs to this row: no extra tap needed.
            self.save("mode", f"pill:{schedule.schedule_id}:{drug.drug_id}")
        if drug.drug_id in confirmed:
            body.append(text_line(self.t("✓ 已確認此項", "✓ Row confirmed"), bold=True, color="#177668"))
        prefix = f"fix:{schedule.schedule_id}:{schedule.version}:{drug.drug_id}:"
        actions = []
        if not meta:
            actions.append(message_action(self.t("拍攝藥品照片", "Take pill photo"), f"/pill-draft {drug.drug_id}"))
        elif complete(drug) and drug.drug_id not in confirmed:
            actions.append({"type": "postback", "label": self.t("✓ 這一項正確", "✓ This row is correct"),
                            "data": f"row=confirm:{schedule.schedule_id}:{schedule.version}:{drug.drug_id}"})
        actions.append(edit_button(self.t("更正", "Edit"), prefix + "choose"))
        if meta:
            actions.append(message_action(self.t("重拍照片", "Retake photo"), f"/pill-draft {drug.drug_id}"))
        if index > 0:
            actions.append(message_action(self.t("上一項", "Previous row"), f"/row {index}"))
        if index < len(drugs) - 1:
            actions.append(message_action(self.t("下一項", "Next row"), f"/row {index + 2}"))
        actions.append(message_action(self.t("總覽", "Summary"), "/summary"))
        result = card(self.t(f"2 · 第 {index + 1}/{len(drugs)} 項", f"2 · Row {index + 1} of {len(drugs)}"), body, actions)
        camera = [] if meta else [{"type": "camera", "label": self.t("拍照", "Take photo")},
                                  {"type": "cameraRoll", "label": self.t("從相簿選取", "Choose photo")}]
        extra = [message_action(self.t("新增藥品", "Add medicine"), "/add-label")] if len(drugs) < MAX_MEDICINES else []
        result["quickReply"] = quick_replies(*camera, *extra,
            message_action(self.t("重新開始藥單", "Replace entire list"), "/replace-label"),
            message_action(self.t("返回選單", "Back to menu"), "/menu"))
        return result

    def next_row(self, schedule, after=-1, notice=None):
        confirmed = self.confirmed_rows()
        count = len(schedule.drugs)
        for step in range(1, count + 1):
            index = (after + step) % count
            if schedule.drugs[index].drug_id not in confirmed:
                return self.row_card(schedule, index, notice)
        return self.summary(schedule, notice)

    def review(self, schedule, notice=None):
        if not schedule:
            return card(self.t("目前沒有草稿", "No draft yet"), [text_line(self.t("先拍攝或上傳處方照片。", "Take or upload a prescription photo to get started."))],
                        [message_action(self.t("上傳處方", "Upload prescription"), "/label")])
        return self.next_row(schedule, notice=notice)

    def confirm_row(self, data):
        sid, version, drug_id = data.removeprefix("row=confirm:").split(":", 2)
        schedule = self.draft()
        if not schedule or (sid, version) != (schedule.schedule_id, str(schedule.version)):
            return self.review(schedule, self.t("草稿已更新，請看最新版本。", "The draft changed. Here is the latest version."))
        index = next((i for i, d in enumerate(schedule.drugs) if d.drug_id == drug_id), None)
        if index is None:
            return self.review(schedule)
        drug = schedule.drugs[index]
        if not complete(drug) or drug_id not in self.saved_photos(schedule):
            return self.row_card(schedule, index, self.t("請先補全資料與照片。", "Complete the details and photo first."))
        self.save_draft(schedule, confirm={drug_id})
        return self.next_row(schedule, after=index, notice=self.t(f"第 {index + 1} 項已確認。", f"Row {index + 1} confirmed."))

    def summary(self, schedule, notice=None):
        if not schedule:
            return self.review(None)
        confirmed = self.confirmed_rows()
        meals = {"before": self.t("飯前", "before food"), "after": self.t("飯後", "after food"), "none": ""}
        body = []
        if notice:
            body.append(text_line(notice, bold=True, color="#177668"))
        body.append(text_line(self.recipient_status(), bold=True))
        for index, drug in enumerate(schedule.drugs, 1):
            slots = self.t("、", ", ").join(self.t(SLOT_LABELS[s], s.capitalize()) for s in drug.slots or [])
            details = " · ".join(part for part in (
                self.t(f"{drug.pills_per_dose} 顆", f"{drug.pills_per_dose} pill(s)") if drug.pills_per_dose else "",
                slots, meals.get(drug.meal, "")) if part)
            mark = "✓" if drug.drug_id in confirmed else "○"
            status = "" if drug.drug_id in confirmed else self.t("（尚未確認）", " (not checked yet)")
            body.append(text_line(f"{mark} {index}. {drug.name}{status}", bold=True))
            if details:
                body.append(text_line(f"    {details}", color=MUTED))
        unchecked = [d for d in schedule.drugs if d.drug_id not in confirmed]
        actions = []
        if len(schedule.drugs) > MAX_MEDICINES:
            body.append(text_line(self.t(f"請移除藥品，最多保留 {MAX_MEDICINES} 項。",
                                         f"Remove medicines until {MAX_MEDICINES} or fewer remain."), color=WARN))
        elif unchecked:
            actions.append(message_action(self.t("核對下一項", "Check next row"), "/review"))
        elif self.bot.times and self.missing_clocks(schedule, self.bot.times):
            actions.append(message_action(self.t("補上提醒時間", "Set missing times"), "/clocks"))
        else:
            actions.append({"type": "postback", "label": self.t("全部確認並啟用", "Confirm all"),
                            "data": f"approve={schedule.schedule_id}:{schedule.version}"})
        if len(schedule.drugs) < MAX_MEDICINES:
            actions.append(message_action(self.t("新增藥品", "Add medicine"), "/add-label"))
        actions.append(message_action(self.t("更正或移除藥品", "Edit / remove item"), "/correct"))
        result = card(self.t("2 · 核對總覽", "2 · Check & confirm"), body, actions)
        result["quickReply"] = quick_replies(message_action(
            self.t("重新開始藥單", "Replace entire list"), "/replace-label"))
        return result

    def approve(self, data):
        schedule = self.draft()
        if not schedule or data != f"approve={schedule.schedule_id}:{schedule.version}":
            return self.t("這份草稿已更新，請輸入 /review。", "This draft has changed. Open /review to see the latest version.")
        if not 1 <= len(schedule.drugs) <= MAX_MEDICINES:
            return self.t(f"藥單需保留一至 {MAX_MEDICINES} 項藥品。", f"Keep 1 to {MAX_MEDICINES} medicines in the list.")
        if self.bot.times and self.missing_clocks(schedule, self.bot.times):
            return self.t("請設定所有使用時段的提醒時間。", "Set a reminder time for each slot used.")
        if any(not complete(d) for d in schedule.drugs):
            return self.t("請先補全藥名、每次數量、時段與用餐時間。輸入 /help 查看更正方式。", "Fill in the medication name, amount, time and meal instructions. Use /help for the edit format.")
        saved = self.saved_photos(schedule)
        if any(d.drug_id not in saved for d in schedule.drugs):
            return self.t("請先補上藥品照片。", "Add the missing pill photos first.")
        if any(d.drug_id not in self.confirmed_rows() for d in schedule.drugs):
            return self.t("請逐項確認每一項藥品。", "Confirm every row first.")
        approved = prepare.approve(schedule, prepare.Approval(approved_by="LINE caregiver"), require_pill_class=False)
        store = self.bot.store
        with self.bot.schedule_lock:
            store.update(self.family, {"active": approved.model_dump_json()},
                         delete=("draft", "mode", "sharing_paused", "row_confirmed"))
            store.delete_photos(self.family, approved.schedule_id, [key for key in saved if key.startswith("_label")])
            store.keep_photos(self.family, {approved.schedule_id})
            store.cancel_open_doses(self.family)
            self.bot.set_schedule(approved)
            self.bot.sharing_paused = False
            self.bot.start_reminders_now()
            self.bot.share_update(f"medicines/{approved.schedule_id}/{approved.version}")
        if not self.bot.patient:
            return self.t("藥單已儲存。配對長者後才會寄送。", "Prescription saved. Pair a patient to send it.")
        if self.bot.times:
            return self.t("已核准，將依設定時間提醒。", "Approved. Reminders will use the configured times.")
        return self.t("已核准，提醒已使用這份藥單。請用長者的 LINE 傳送 /test 測試。",
                      "Approved. Reminders now use this schedule. Send /test from the patient's LINE chat to try it.")

    # Commands

    def command(self, text):
        mode = self.read("mode") or ""
        if mode.startswith("clock:") and not text.startswith("/"):
            if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", text):
                return self.clock_prompt(mode.split(":")[1], invalid=True)
            slot = mode.split(":")[1]
            return self.update_clock({**self.bot.planned_times, slot: time.fromisoformat(text)},
                                     bool(self.bot.times), edited_slot=slot)
        if mode.startswith("fix:") and not text.startswith("/"):
            return self.guided(mode, typed=text)
        if text.startswith("/"):
            self.clear_mode()
        if text == "/replace-label":
            return card(self.t("換一張藥袋？", "Replace this draft?"), [
                text_line(self.t("新藥袋讀取成功後會取代目前草稿。", "The new label will replace this draft once it is read."))],
                [message_action(self.t("上傳新藥袋", "Upload new label"), "/label"),
                 message_action(self.t("繼續目前草稿", "Continue draft"), "/review")])
        if text == "/clocks":
            return self.clock_settings()
        if text in {"/clock-enable", "/clock-test"}:
            return self.update_clock(self.bot.planned_times, text == "/clock-enable")
        if text.startswith("/clock ") and text[7:] in SLOTS:
            return self.clock_prompt(text[7:])
        if text == "/week":
            return self.weekly()
        if text == "/upload":
            if self.draft():
                text = "/review"
            elif self.bot.schedule:
                text = "/review"
            else:
                text = "/label"
        if row := re.fullmatch(r"/row ([0-9]{1,4})", text):
            return self.row_card(self.draft(), int(row.group(1)) - 1)
        if text == "/summary":
            return self.summary(self.draft())
        if text == "/review-existing":
            return self.correction(review=True)
        if text == "/correct":
            return self.correction()
        if text == "/language":
            return card("語言 · Language", [text_line("選擇語言 · Choose language")], [
                message_action("English", "/en"), message_action("繁體中文", "/zh")])
        if text == "/photos-menu":
            if not self.draft():
                text = "/photos-active"
            elif not self.bot.schedule:
                text = "/photos-draft"
            else:
                return card(self.t("藥品照片", "Pill photos"), [text_line(self.t("選擇藥單。", "Choose a prescription."))], [
                    message_action(self.t("草稿", "Draft"), "/photos-draft"),
                    message_action(self.t("目前使用中", "Active schedule"), "/photos-active")])
        if text in {"/en", "/zh"}:
            self.bot.set_language(self.bot.caregiver, text[1:])
            text = "/menu"
        if text in {"/menu", "/start", "menu", "選單", "你好", "สวัสดี"}:
            result = card(self.t("照顧者選單", "Caregiver menu"), [
                text_line(self.t("先上傳處方，再逐項核對並核准藥單。", "Start with a prescription photo, then check each row and approve it.")),
                text_line(self.recipient_status(), bold=True)],
                [message_action(self.t(zh, en), cmd) for zh, en, cmd in TILES])
            result["quickReply"] = quick_replies(message_action(self.t("配對與角色", "Pairing & role"), "/family"),
                message_action("語言 · Language", "/language"),
                message_action(self.t("設定提醒時間", "Set reminder times"), "/clocks"))
            return result
        if text == "/help":
            return {"type": "text", "text": self.t(HELP, HELP_EN), "quickReply": quick_replies(
                message_action(self.t("回到草稿", "Back to draft"), "/review"), message_action(self.t("返回選單", "Back to menu"), "/menu"))}
        if text == "/review":
            schedule = self.draft()
            if not schedule and self.bot.schedule:
                note = [text_line(self.t("請重新核對藥單，再分享給新長者。",
                                         "Review this prescription before sharing it with a new patient."))] if self.bot.sharing_paused else []
                return card(self.t("目前藥單", "Active prescription"),
                            [*note, *(text_line(d.name, bold=True) for d in self.bot.schedule.drugs)],
                            [message_action(self.t("核對或移除藥品", "Review / remove"), "/review-existing"),
                             *([message_action(self.t("新增藥品", "Add medicine"), "/add-label")]
                               if len(self.bot.schedule.drugs) < MAX_MEDICINES else []),
                             message_action(self.t("重新開始藥單", "Replace entire list"), "/replace-label")])
            return self.review(schedule)
        if text in {"/label", "/add-label"}:
            current = self.draft() or self.bot.schedule
            if text == "/add-label" and current and len(current.drugs) >= MAX_MEDICINES:
                return self.command("/review")
            self.save("mode", text[1:])
            note = self.t("上傳另一張藥袋。已加入的藥品會保留。",
                          "Send another label. The medicines already in the list will stay.") if text == "/add-label" else self.t(
                "上傳一張清楚的藥袋照片，之後會逐項核對。請遮住個資。",
                "Send one clear photo of the label. You will then check it one row at a time. Cover personal details.")
            return self.photo_prompt(self.t("1 · 上傳藥袋照片", "1 · Upload label photo"), note)
        picker = re.fullmatch(r"(/photos(?:-active|-draft)?)(?: ([0-9]{1,4}))?", text)
        if picker:
            text = picker.group(1)
            offset = int(picker.group(2) or 0) * 10
            draft = self.draft() if text == "/photos-draft" else None
            if text == "/photos-draft" and not draft:
                return self.review(None)
            schedule = draft or self.bot.schedule
            if not schedule:
                return self.review(None)
            command = "/pill-draft" if draft else "/pill-active"
            title = self.t("選擇草稿藥品", "Choose a draft item") if draft else self.t("選擇目前藥品", "Choose an active item")
            actions = [message_action(self.t("改用目前藥單", "Use active schedule"), "/photos-active")] if draft else []
            note = self.t("照片會在草稿核准後顯示。", "Photos will appear after this draft is approved.") if draft else self.t(
                "照片會顯示在長者的下一次提醒。", "Photos will appear in the patient's next reminder.")
            if offset + 10 < len(schedule.drugs):
                actions.append(message_action(self.t("下一頁", "Next medicines"), f"{text} {offset//10+1}"))
            result = card(title, [text_line(note), *(text_line(f"{drug.drug_id}  {drug.name}", bold=True)
                                                     for drug in schedule.drugs[offset:offset+10])], actions)
            result["quickReply"] = quick_replies(
                *(message_action((drug.name or drug.drug_id)[:20],
                                 f"{command} {drug.drug_id}") for drug in schedule.drugs[offset:offset+10]),
                message_action(self.t("返回選單", "Back to menu"), "/menu"),
            )
            return result
        if text.startswith(("/pill ", "/pill-active ", "/pill-draft ")):
            draft = None if text.startswith("/pill-active ") else self.draft()
            if text.startswith("/pill-draft ") and not draft:
                return self.review(None)
            schedule = draft or self.bot.schedule
            if not schedule:
                return self.review(None)
            drug_id = text.split()[-1]
            if not any(drug.drug_id == drug_id for drug in schedule.drugs):
                return {"type": "text", "text": self.t("找不到這項藥品，請檢查編號。", "Medication not found. Check the item number.")}
            self.save("mode", f"pill:{schedule.schedule_id}:{drug_id}")
            name = next(d.name for d in schedule.drugs if d.drug_id == drug_id)
            return self.photo_prompt(self.t("拍攝藥品照片", "Take a pill photo"), self.t(
                f"請上傳 {name} 的一張藥品參考照片。", f"Upload one reference photo for {name}."))
        if text.startswith(("/edit ", "/remove ")):
            return self.edit(text)
        return None

    def edit(self, text):
        schedule = self.draft()
        if not schedule:
            return self.review(None)
        command, fields = text.split(maxsplit=1)
        if command == "/remove":
            drug_id = fields.strip()
            drugs = [drug for drug in schedule.drugs if drug.drug_id != drug_id]
            if not drugs or len(drugs) == len(schedule.drugs):
                return {"type": "text", "text": self.t("無法移除這項藥品，草稿至少要保留一項。", "This item could not be removed. Keep at least one medication in the draft.")}
            edited = schedule.model_copy(update={"drugs": drugs, "version": schedule.version + 1})
            self.bot.store.delete_photos(self.family, schedule.schedule_id, [drug_id, "_label_" + drug_id])
            self.save_draft(edited, unconfirm={drug_id})
            return self.review(edited, self.t("已移除該項。", "Row removed."))
        drug_id, name, count, slots, meal = (part.strip() for part in fields.split("|"))
        if not name or not any(drug.drug_id == drug_id for drug in schedule.drugs):
            raise ValueError("Missing name or invalid drug ID.")
        slot_list = list(dict.fromkeys(part.strip() for part in slots.split(",")))
        if not set(slot_list) <= set(SLOTS) or meal not in {"before", "after", "none"}:
            raise ValueError("Invalid slot or meal.")
        edit = prepare.DrugEdit(drug_id=drug_id, name=name, pills_per_dose=int(count), slots=slot_list, meal=meal)
        index = next(i for i, d in enumerate(schedule.drugs) if d.drug_id == drug_id)
        old = schedule.drugs[index]
        updated = type(old).model_validate({**old.model_dump(), **edit.model_dump(exclude_unset=True)})
        schedule.drugs[index] = updated
        if updated.name != old.name:
            self.renamed(schedule, updated)
        schedule.version += 1
        self.save_draft(schedule, unconfirm={drug_id})
        return self.row_card(schedule, index, notice=self.t("已更新，請再確認此項。", "Updated. Check this row again."))

    def handle(self, event):
        message = event.get("message", {})
        if event["type"] == "follow":
            return self.command("/menu")
        if event["type"] == "postback":
            data = event["postback"]["data"]
            if data.startswith("fix:"):
                self.clear_mode()
                return self.guided(data)
            if data.startswith("row=confirm:"):
                return self.confirm_row(data)
            if data.startswith("approve="):
                notice = self.approve(data)
                if self.draft():
                    return self.summary(self.draft(), notice)
                actions = []
                if not self.bot.patient:
                    actions.append(message_action(self.t("配對長者", "Pair patient"), "/invite"))
                actions.append(message_action(self.t("3 本週提醒", "3. Weekly schedule"), "/week"))
                return card(self.t("用藥提醒", "Medication reminders"), [text_line(notice)], actions)
            return None
        if message.get("type") == "image":
            try:
                return self.image(message)
            except LayoutReview as error:
                log.warning("LINE label OCR could not identify the label fields (%s)",
                            "after Gemini fallback" if error.gemini_reason else "local OCR")
                description = self.t(
                    "已收到照片，但無法讀出藥袋欄位。請裁掉背景，讓整張標籤與用法清楚可見，再單獨上傳。",
                    "The photo arrived, but the label reader could not identify its fields. Crop out the background, keep the full label and directions visible, and resend just that photo.")
            except (vlm.VLMError, vlm.VLMUnavailable) as error:
                log.warning("LINE label reader unavailable (%s)", type(error).__name__)
                description = self.t("辨識服務暫時無法使用，請稍後再傳原圖。",
                                     "The label reader is temporarily unavailable. Try sending the same label again in a few minutes.")
            except httpx.HTTPError as error:
                log.warning("LINE photo download failed (%s)", type(error).__name__)
                description = self.t("暫時無法從 LINE 下載照片，請再傳一次。",
                                     "Could not download the photo from LINE. Please resend it.")
            except ValueError as error:
                log.warning("LINE photo could not be used (%s)", type(error).__name__)
                description = self.t("無法使用這張照片，請重拍清楚的 JPG 或 PNG。",
                                     "This photo could not be used. Try a clear JPG or PNG.")
            return self.photo_prompt(self.t("請重試", "Try again"), description)
        if message.get("type") == "text":
            try:
                return self.command(message["text"].strip())
            except (ValueError, ValidationError):
                return {"type": "text", "text": self.t("格式錯誤，請輸入 /help 查看範例。", "Invalid format. Send /help for an example.")}
        return None
