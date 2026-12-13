"""Edit one prescription field at a time in the caregiver chat."""
from uuid import uuid4

from contract.schema import Appearance, Drug, SLOTS
from f1_prepare import tfda_photos
from f1_prepare.api import get_lookup
from f1_prepare.tfda import verify
from line_menu import SLOT_LABELS, card, text_line


def edit_button(label, data):
    return {"type": "postback", "label": label[:20], "data": data}


class GuidedEditor:
    def copy_active_draft(self):
        """Start a draft from the approved prescription. Its rows were already checked once."""
        active = self.bot.schedule
        schedule = active.model_copy(deep=True, update={
            "schedule_id": "sch_" + uuid4().hex, "approved": False, "approved_at": None, "approved_by": None})
        self.bot.store.copy_photos(self.family, active.schedule_id, schedule.schedule_id)
        self.save_draft(schedule, confirmed={drug.drug_id for drug in schedule.drugs})
        return schedule

    def editable_schedule(self):
        schedule = self.draft()
        if not schedule and self.bot.schedule:
            schedule = self.copy_active_draft()
        return schedule

    def correction(self, *, review=False):
        schedule = self.editable_schedule()
        if review or not schedule:
            return self.review(schedule)
        return self.pick_drug(schedule, 0)

    def renamed(self, schedule, drug):
        """Recheck a renamed drug against TFDA and replace a TFDA photo that no longer fits."""
        drug.verified, drug.tfda_permit, drug.name_en, drug.pill_class = False, None, None, None
        drug.appearance = Appearance()
        flags = verify(drug, get_lookup())
        schedule.flags = [f for f in schedule.flags if f.split(":", 1)[0] != drug.drug_id] + flags
        photos = self.bot.store.photos(self.family, schedule.schedule_id)
        if photos.get(drug.drug_id, {}).get("source") == "tfda":
            self.bot.store.delete_photos(self.family, schedule.schedule_id, [drug.drug_id])
        tfda_photos.attach(self.bot.store, self.family, schedule.schedule_id, [drug])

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
        index = schedule.drugs.index(drug)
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
                        ([edit_button(self.t("移除此項", "Remove item"), prefix+"remove")] if len(schedule.drugs) > 1 else []) +
                        [edit_button(self.t("返回此項", "Back to row"), prefix+"row")])
        if action == "row":
            self.clear_mode()
            return self.row_card(schedule, index)
        if action == "remove":
            return card(self.t("移除此項？", "Remove this item?"), [text_line(drug.name or drug_id)],
                        [edit_button(self.t("確認移除", "Remove from draft"), prefix+"remove-ok"), back])
        if action == "remove-ok":
            return self.edit("/remove " + drug_id)
        if action in {"name", "pills_per_dose"}:
            if typed is None:
                self.save("mode", data)
                prompt = self.t("請輸入正確藥名。", "Type the correct medication name.") if action == "name" else self.t(
                    "請輸入每次的整數顆數。", "Type the whole number of pills per dose.")
                return card(fields[action], [text_line(drug.name or drug_id, bold=True), text_line(prompt)], [back])
            if not typed or len(typed)>160 or (action == "pills_per_dose" and
                    (not typed.isascii() or not typed.isdigit() or not 1 <= int(typed) <= 999)):
                return self.guided(data)
            changes = {action: typed if action == "name" else int(typed)}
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
        schedule.drugs[index] = updated
        resolved = {
            "pills_per_dose": "quantity per dose missing or invalid",
            "slots": "fixed time slots missing or unclear",
            "meal": "meal timing missing or unclear",
        }
        cleared = {f"{drug_id}: {value}" for field in changes for value in (field, resolved.get(field)) if value}
        schedule.flags = [flag for flag in schedule.flags if flag not in cleared]
        if changes.get("name", drug.name) != drug.name:
            self.renamed(schedule, updated)
        schedule.version += 1
        self.clear_mode()
        self.save_draft(schedule, unconfirm={drug_id})
        return self.row_card(schedule, index, notice=self.t("已更新，請再確認此項。", "Updated. Check this row again."))
