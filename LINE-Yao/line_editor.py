"""Edit one prescription field at a time in the caregiver chat."""
from contextlib import closing
from uuid import uuid4

from contract.schema import Drug, SLOTS
from line_menu import SLOT_LABELS, card, text_line


def edit_button(label, data):
    return {"type": "postback", "label": label[:20], "data": data}


class GuidedEditor:
    def copy_active_draft(self, db):
        active = self.bot.schedule
        schedule = active.model_copy(deep=True, update={
            "schedule_id": "sch_" + uuid4().hex, "approved": False, "approved_at": None, "approved_by": None})
        self.save(db, "draft", schedule.model_dump_json())
        db.execute("""INSERT INTO line_pill_photos SELECT ?,drug_id,image FROM line_pill_photos
                      WHERE schedule_id=?""", (schedule.schedule_id, active.schedule_id))
        return schedule

    def editable_schedule(self):
        schedule = self.draft()
        if not schedule and self.bot.schedule:
            with closing(self.bot.connect()) as db, db:
                schedule = self.copy_active_draft(db)
        return schedule

    def correction(self, *, review=False):
        schedule = self.editable_schedule()
        if review or not schedule:
            return self.review(schedule)
        return self.pick_drug(schedule, 0)

    def pick_drug(self, schedule, offset):
        prefix = f"fix:{schedule.schedule_id}:{schedule.version}:"
        actions = [edit_button(d.name or d.drug_id, prefix + d.drug_id + ":choose")
                   for d in schedule.drugs[offset:offset+6]]
        if offset + 6 < len(schedule.drugs):
            actions.append(edit_button(self.t("下一頁", "Next page"), prefix + f"page:{offset+6}"))
        return card(self.t("選擇要更正的藥品", "Choose medication"),
                    [text_line(self.t("點選原始處方上需要更正的項目。", "Select the medicine you want to correct."))], actions)

    def guided(self, data, typed=None):
        schedule = self.draft()
        _, sid, version, drug_id, action = data.split(":", 4)
        if not schedule or (sid, version) != (schedule.schedule_id, str(schedule.version)):
            return self.review(schedule)
        if drug_id == "page":
            return self.pick_drug(schedule, int(action))
        drug = next((d for d in schedule.drugs if d.drug_id == drug_id), None)
        if not drug:
            return self.review(schedule)
        prefix = f"fix:{sid}:{version}:{drug_id}:"
        back = edit_button(self.t("返回", "Back"), prefix+"choose")
        fields = {"name": self.t("藥名", "Name"), "pills_per_dose": self.t("每次數量", "Dose"),
                  "slots": self.t("服藥時段", "Times"), "meal": self.t("用餐時間", "Meal timing")}
        meals = {"before": self.t("飯前", "Before food"), "after": self.t("飯後", "After food"),
                 "none": self.t("不限", "No restriction")}
        def slot_name(slot):
            return self.t(SLOT_LABELS[slot], slot.capitalize())
        if action == "choose":
            self.clear_mode()
            values = [drug.name, drug.pills_per_dose, ", ".join(map(slot_name,drug.slots or [])), meals.get(drug.meal)]
            return card(drug.name or drug_id, [text_line(f"{label} · {value or '—'}")
                        for label, value in zip(fields.values(), values)],
                        [edit_button(label, prefix+key) for key,label in fields.items()] +
                        ([edit_button(self.t("移除此項", "Remove item"), prefix+"remove")] if len(schedule.drugs) > 1 else []))
        if action == "remove":
            return card(self.t("移除此項？", "Remove this item?"), [text_line(drug.name or drug_id)],
                        [edit_button(self.t("確認移除", "Remove from draft"), prefix+"remove-ok"), back])
        if action == "remove-ok":
            return self.edit("/remove " + drug_id)
        if action in {"name", "pills_per_dose"}:
            if typed is None:
                with closing(self.bot.connect()) as db, db:
                    self.save(db, "mode", data)
                prompt = self.t("請輸入正確藥名。", "Type the correct medication name.") if action == "name" else self.t(
                    "請輸入每次的整數顆數。", "Type the whole number of pills per dose.")
                return card(fields[action], [text_line(drug.name or drug_id, bold=True), text_line(prompt)], [back])
            if not typed or len(typed)>160 or (action == "pills_per_dose" and
                    (not typed.isascii() or not typed.isdigit() or not 1 <= int(typed) <= 999)):
                return self.guided(data)
            changes = {action: typed if action == "name" else int(typed)}
            if action == "name" and typed != drug.name:
                changes.update(verified=False, name_en=None, tfda_permit=None, pill_class=None, appearance={})
        elif action == "meal":
            return card(fields["meal"], [text_line(drug.name or drug_id)],
                        [edit_button(label, prefix+"meal="+key) for key,label in meals.items()]+[back])
        elif action.startswith("meal=") and action[5:] in meals:
            changes = {"meal": action[5:]}
        elif action == "slots" or action.startswith("slots="):
            selected = set(drug.slots or []) if action == "slots" else set(filter(None,action[6:].split(",")))
            if not selected <= set(SLOTS):
                return self.review(schedule)
            actions = []
            for slot in SLOTS:
                toggled = selected ^ {slot}
                value = ",".join(s for s in SLOTS if s in toggled)
                actions.append(edit_button(("✓ " if slot in selected else "□ ")+slot_name(slot),prefix+"slots="+value))
            if selected:
                actions.append(edit_button(self.t("儲存時段", "Save times"),prefix+"save="+",".join(s for s in SLOTS if s in selected)))
            return card(fields["slots"], [text_line(drug.name or drug_id),
                        text_line(self.t("可複選，再按儲存。", "Select all that apply, then save."))], actions+[back])
        elif action.startswith("save=") and all(s in SLOTS for s in action[5:].split(",")):
            changes = {"slots": action[5:].split(",")}
        else:
            return self.review(schedule)
        updated = Drug.model_validate({**drug.model_dump(), **changes})
        schedule.drugs = [updated if d.drug_id == drug_id else d for d in schedule.drugs]
        resolved = {
            "pills_per_dose": "quantity per dose missing or invalid",
            "slots": "fixed time slots missing or unclear",
            "meal": "meal timing missing or unclear",
        }
        cleared = {f"{drug_id}: {value}" for field in changes for value in (field, resolved.get(field)) if value}
        schedule.flags = [flag for flag in schedule.flags if flag not in cleared]
        schedule.version += 1
        with closing(self.bot.connect()) as db, db:
            if "appearance" in changes:
                db.execute("DELETE FROM line_pill_photos WHERE schedule_id=? AND drug_id=?", (sid,drug_id))
            self.save(db,"draft",schedule.model_dump_json())
            db.execute("DELETE FROM line_intake WHERE key='mode'")
        return self.review(schedule)
