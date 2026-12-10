"""Private caregiver input for the LINE reminder demo."""

import logging
import re
from contextlib import closing
from io import BytesIO

import httpx
from PIL import Image, ImageOps
from pydantic import ValidationError

from contract.schema import SLOTS, Schedule
from f1_prepare import prepare, vlm
from f1_prepare.api import MAX_PHOTO_BYTES, get_lookup
from f1_prepare.ocr_fallback import LayoutReview

log = logging.getLogger(__name__)
HELP = (
    "照顧者指令\n/label：上傳藥袋或處方照片\n"
    "/review：查看目前的草稿\n/pill d1：上傳第 1 項藥品的參考照片\n"
    "/edit d1 | 藥名 | 每次數量 | morning,noon | after\n"
    "時段：morning、noon、evening、bedtime；飯前／飯後：before、after、none。\n"
    "/remove d1：從草稿移除誤讀項目"
)
HELP_EN = (
    "Caregiver commands\n/label — upload a prescription photo\n"
    "/review — view the draft\n/pill d1 — add a reference photo for item d1\n"
    "/edit d1 | Medication name | 1 | morning,noon | after\n"
    "Times: morning, noon, evening, bedtime. Meals: before, after, none.\n"
    "/remove d1 — remove a row that was read by mistake"
)
GREEN = "#177668"
SLOT_LABELS = {"morning": "早上", "noon": "中午", "evening": "晚上", "bedtime": "睡前"}


def message_action(label, command):
    return {"type": "message", "label": label, "text": command}


def quick_replies(*actions):
    return {"items": [{"type": "action", "action": action} for action in actions]}


def text_line(text, *, bold=False, color="#193F39", size="sm"):
    return {"type": "text", "text": text, "wrap": True, "size": size,
            "weight": "bold" if bold else "regular", "color": color}


def thumbnail(data):
    try:
        with Image.open(BytesIO(data)) as original:
            if original.width * original.height > 24_000_000:
                raise ValueError("Photo resolution is too large.")
            oriented = ImageOps.exif_transpose(original)
            oriented.thumbnail((768, 768))
            output = BytesIO()
            oriented.convert("RGB").save(output, "JPEG", quality=85, optimize=True)
            return output.getvalue()
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError("Invalid medication photo.") from error


def card(title, body, actions=()):
    bubble = {
        "type": "bubble",
        "header": {"type": "box", "layout": "vertical", "backgroundColor": GREEN,
                   "contents": [text_line(title, bold=True, color="#FFFFFF", size="lg")]},
        "body": {"type": "box", "layout": "vertical", "spacing": "md", "contents": body},
    }
    if actions:
        bubble["footer"] = {"type": "box", "layout": "vertical", "spacing": "sm", "contents": [
            {"type": "button", "height": "sm", "style": "primary" if index == 0 else "secondary",
             "color": GREEN if index == 0 else "#E6F2EE", "action": action}
            for index, action in enumerate(actions)
        ]}
    return {"type": "flex", "altText": title, "contents": bubble}


class CaregiverIntake:
    def __init__(self, bot):
        self.bot = bot
        with closing(bot.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS line_intake (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS line_image_receipts (id TEXT PRIMARY KEY);
            """)
        if active := self.read("active"):
            bot.schedule = Schedule.model_validate_json(active)

    def t(self, chinese, english):
        return english if self.bot.english(self.bot.caregiver) else chinese

    def photo_prompt(self, title, description):
        result = card(title, [text_line(description)])
        result["quickReply"] = quick_replies(
            {"type": "camera", "label": self.t("拍照", "Take photo")},
            {"type": "cameraRoll", "label": self.t("從相簿選取", "Choose photo")},
            message_action(self.t("返回選單", "Back to menu"), "/menu"),
        )
        return result

    def read(self, key):
        with closing(self.bot.connect()) as db:
            row = db.execute("SELECT value FROM line_intake WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def save(db, key, value):
        db.execute("INSERT OR REPLACE INTO line_intake VALUES (?, ?)", (key, value))

    def draft(self):
        data = self.read("draft")
        return Schedule.model_validate_json(data) if data else None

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

    def image(self, message):
        message_id = message["id"]
        with closing(self.bot.connect()) as db:
            if db.execute("SELECT 1 FROM line_image_receipts WHERE id = ?", (message_id,)).fetchone():
                return None
        if message.get("contentProvider", {}).get("type") != "line":
            return {"type": "text", "text": self.t("請直接上傳 JPG 或 PNG 照片。", "Please upload a JPG or PNG photo directly.")}
        mode = self.read("mode")
        if not mode:
            return {"type": "text", "text": self.t("請先輸入 /label 上傳處方，或 /pill d1 上傳藥品參考照片。", "Open /menu and choose whether to upload a prescription or a pill photo.")}
        image = self.download(message_id)
        if mode.startswith("pill:"):
            _, schedule_id, drug_id = mode.split(":")
            image = thumbnail(image)
            with closing(self.bot.connect()) as db, db:
                db.execute("INSERT OR REPLACE INTO line_pill_photos VALUES (?, ?, ?)", (schedule_id, drug_id, image))
                db.execute("INSERT INTO line_image_receipts VALUES (?)", (message_id,))
                db.execute("DELETE FROM line_intake WHERE key = 'mode'")
            if schedule_id != self.bot.schedule.schedule_id:
                return card(self.t("照片已存入草稿", "Photo saved to draft"), [
                    text_line(self.t("核准這份處方後，照片才會出現在長者的提醒中。",
                                     "Approve this prescription before the photo can appear in the patient's reminders."))
                ], [message_action(self.t("查看並核准", "Review draft"), "/review")])
            return {"type": "text", "text": self.t(f"{drug_id} 的照片已加入目前提醒。",
                                                  f"Photo saved to the active schedule for {drug_id}.")}
        if vlm.mode() == "demo":
            return {"type": "text", "text": self.t("目前為固定範例模式，請先啟用真實辨識。", "The reader is in sample mode. Enable live reading before uploading a prescription.")}
        raw = vlm.extract_drugs(image)
        if not raw:
            return {"type": "text", "text": self.t("沒有讀到藥品，請重新拍攝。", "No medication was found. Please take another photo.")}
        schedule = prepare.draft(raw, self.bot.schedule.patient_id, get_lookup())
        with closing(self.bot.connect()) as db, db:
            self.save(db, "draft", schedule.model_dump_json())
            db.execute("INSERT INTO line_image_receipts VALUES (?)", (message_id,))
            db.execute("DELETE FROM line_intake WHERE key = 'mode'")
        return self.review(schedule)

    def review(self, schedule):
        if not schedule:
            return card(self.t("目前沒有草稿", "No draft yet"), [text_line(self.t("先拍攝或上傳處方照片。", "Take or upload a prescription photo to get started."))],
                        [message_action(self.t("上傳處方", "Upload prescription"), "/label")])
        meal_names = {"before": self.t("飯前", "Before food"), "after": self.t("飯後", "After food"),
                      "none": self.t("無", "No meal restriction")}
        missing = self.t("未填", "Missing")
        body = [text_line(self.t("請比對原始處方，再核准用藥資料。", "Check the name, dose, time and meal instructions against the original."), color="#42635D")]
        actions = []
        for drug in schedule.drugs:
            slots = self.t("、", ", ").join(self.t(SLOT_LABELS[slot], slot.capitalize())
                                           for slot in drug.slots or []) or missing
            meal = meal_names.get(drug.meal, missing)
            count = drug.pills_per_dose
            dose = self.t(f"{count} 顆", f"{count} {'pill' if count == 1 else 'pills'}") if count else missing
            body.extend([{"type": "separator", "color": "#DCEBE6"},
                         text_line(f"{drug.drug_id}  {drug.name or missing}", bold=True),
                         text_line(self.t(f"每次 {dose}", f"Dose: {dose}") + f"　·　{slots}　·　{meal}", color="#42635D")])
        if schedule.flags:
            body.extend([text_line(self.t("請留意", "Check these details"), bold=True, color="#87490B"),
                         text_line("\n".join(schedule.flags), color="#87490B")])
        if all(drug.name.strip() and drug.slots and drug.pills_per_dose and drug.meal for drug in schedule.drugs):
            actions.append({"type": "postback", "label": self.t("核對並核准", "Review and approve"),
                            "data": f"approve={schedule.schedule_id}:{schedule.version}"})
        actions.extend([message_action(self.t("更正用藥資料", "How to edit"), "/help"),
                        message_action(self.t("附到這份草稿", "Add to this draft"), "/photos-draft")])
        if sum(len(line.get("text", "")) for line in body) > 2400 or len(schedule.drugs) > 20:
            return card(self.t("處方內容較多", "Prescription is too long"), [text_line(self.t("請使用清楚的單頁照片重新上傳。", "Upload a clear photo of a single page."))],
                        [message_action(self.t("重新上傳", "Upload again"), "/label")])
        result = card("確認用藥資料", body, actions)
        return result

    def approve(self, data):
        schedule = self.draft()
        if not schedule or data != f"approve={schedule.schedule_id}:{schedule.version}":
            return self.t("這份草稿已更新，請輸入 /review。", "This draft has changed. Open /review to see the latest version.")
        if not schedule.drugs or any(not (d.name.strip() and d.slots and d.pills_per_dose and d.meal)
                                     for d in schedule.drugs):
            return self.t("請先補全藥名、每次數量、時段與用餐時間。輸入 /help 查看更正方式。", "Fill in the medication name, amount, time and meal instructions. Use /help for the edit format.")
        approved = prepare.approve(schedule, prepare.Approval(approved_by="LINE caregiver"), require_pill_class=False)
        with self.bot.schedule_lock:
            with closing(self.bot.connect()) as db, db:
                self.save(db, "active", approved.model_dump_json())
                db.execute("DELETE FROM line_intake WHERE key IN ('draft', 'mode')")
                db.execute("UPDATE doses SET cancelled = 1 WHERE confirmed = 0 AND alerted = 0")
            self.bot.schedule = approved
        return self.t("已核准，提醒已使用這份藥單。請用長者的 LINE 傳送 /test 測試。",
                      "Approved. Reminders now use this schedule. Send /test from the patient's LINE chat to try it.")

    def command(self, text):
        if text in {"/en", "/zh"}:
            self.bot.set_language(self.bot.caregiver, text[1:])
            text = "/menu"
        if text in {"/menu", "/start", "menu", "選單", "你好", "สวัสดี"}:
            return card(self.t("照顧者選單", "Caregiver menu"), [text_line(self.t("上傳處方、核對用藥資料，或附上藥品照片。", "Upload a prescription, review the schedule, or add a pill photo."))],
                        [message_action(self.t("上傳處方", "Upload prescription"), "/label"), message_action(self.t("查看草稿", "Review draft"), "/review"),
                         message_action(self.t("附上藥品照片", "Add pill photo"), "/photos"),
                         message_action(self.t("English", "繁體中文"), self.t("/en", "/zh"))])
        if text == "/help":
            return {"type": "text", "text": self.t(HELP, HELP_EN), "quickReply": quick_replies(
                message_action(self.t("回到草稿", "Back to draft"), "/review"), message_action(self.t("返回選單", "Back to menu"), "/menu"))}
        if text == "/review":
            return self.review(self.draft())
        if text == "/label":
            with closing(self.bot.connect()) as db, db:
                self.save(db, "mode", "label")
            return self.photo_prompt(self.t("上傳處方照片", "Upload a prescription"), self.t("請拍清楚藥名與用法。測試時請遮住姓名與身分資料。", "Make sure the name and instructions are legible. Cover personal details on test photos."))
        if text in {"/photos", "/photos-active", "/photos-draft"}:
            draft = self.draft() if text == "/photos-draft" else None
            if text == "/photos-draft" and not draft:
                return self.review(None)
            schedule = draft or self.bot.schedule
            command = "/pill-draft" if draft else "/pill-active"
            title = self.t("選擇草稿藥品", "Choose a draft item") if draft else self.t("選擇目前藥品", "Choose an active item")
            actions = [message_action(self.t("改用目前藥單", "Use active schedule"), "/photos-active")] if draft else []
            note = self.t("照片會在草稿核准後顯示。", "Photos will appear after this draft is approved.") if draft else self.t(
                "照片會顯示在長者的下一次提醒。", "Photos will appear in the patient's next reminder.")
            result = card(title, [text_line(note), *(text_line(f"{drug.drug_id}  {drug.name}", bold=True)
                                                     for drug in schedule.drugs[:10])], actions)
            result["quickReply"] = quick_replies(
                *(message_action(self.t(f"拍攝 {drug.drug_id}", f"Photo for {drug.drug_id}"),
                                 f"{command} {drug.drug_id}") for drug in schedule.drugs[:10]),
                message_action(self.t("返回選單", "Back to menu"), "/menu"),
            )
            return result
        if text.startswith(("/pill ", "/pill-active ", "/pill-draft ")):
            draft = None if text.startswith("/pill-active ") else self.draft()
            if text.startswith("/pill-draft ") and not draft:
                return self.review(None)
            schedule = draft or self.bot.schedule
            drug_id = text.split()[-1]
            if not any(drug.drug_id == drug_id for drug in schedule.drugs):
                return {"type": "text", "text": self.t("找不到這項藥品，請檢查編號。", "Medication not found. Check the item number.")}
            with closing(self.bot.connect()) as db, db:
                self.save(db, "mode", f"pill:{schedule.schedule_id}:{drug_id}")
            return self.photo_prompt(self.t("拍攝藥品照片", "Take a pill photo"), self.t(
                f"請上傳 {drug_id} 的一張藥品參考照片。", f"Upload one reference photo for {drug_id}."))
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
        else:
            drug_id, name, count, slots, meal = (part.strip() for part in fields.split("|"))
            if not name or not any(drug.drug_id == drug_id for drug in schedule.drugs):
                raise ValueError("Missing name or invalid drug ID.")
            slot_list = list(dict.fromkeys(part.strip() for part in slots.split(",")))
            if not set(slot_list) <= set(SLOTS) or meal not in {"before", "after", "none"}:
                raise ValueError("Invalid slot or meal.")
            edit = prepare.DrugEdit(drug_id=drug_id, name=name, pills_per_dose=int(count), slots=slot_list, meal=meal)
            drugs = [type(drug).model_validate({
                **drug.model_dump(), **edit.model_dump(exclude_unset=True),
                **({"verified": False, "tfda_permit": None, "name_en": None, "pill_class": None}
                   if drug.name != name else {}),
            }) if drug.drug_id == drug_id else drug for drug in schedule.drugs]
        edited = schedule.model_copy(update={"drugs": drugs, "version": schedule.version + 1})
        with closing(self.bot.connect()) as db, db:
            self.save(db, "draft", edited.model_dump_json())
        return self.review(edited)

    def handle(self, event):
        message = event.get("message", {})
        if event["type"] == "follow":
            return self.command("/menu")
        if event["type"] == "postback":
            data = event["postback"]["data"]
            if data.startswith("approve="):
                return {"type": "text", "text": self.approve(data), "quickReply": quick_replies(
                    message_action(self.t("返回選單", "Back to menu"), "/menu"))}
            return None
        if message.get("type") == "image":
            try:
                return self.image(message)
            except (ValueError, LayoutReview, vlm.VLMError, httpx.HTTPError) as error:
                log.info("LINE camera input failed (%s)", type(error).__name__)
                return {"type": "text", "text": self.t("照片無法處理。請用清楚的 JPG 或 PNG 照片再試一次。", "The photo could not be processed. Try a clear JPG or PNG.")}
        if message.get("type") == "text":
            try:
                return self.command(message["text"].strip())
            except (ValueError, ValidationError):
                return {"type": "text", "text": self.t("格式錯誤，請輸入 /help 查看範例。", "Invalid format. Send /help for an example.")}
        return None
