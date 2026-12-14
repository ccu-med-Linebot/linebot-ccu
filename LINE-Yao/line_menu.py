"""Six caregiver shortcuts shared by LINE's rich menu and chat controls."""
from pathlib import Path
from threading import Lock

import httpx

GREEN = "#177668"
SLOT_LABELS = {"morning": "早上", "noon": "中午", "evening": "晚上", "bedtime": "睡前"}


def message_action(label, command):
    return {"type": "message", "label": label, "text": command}


def quick_replies(*actions):
    return {"items": [{"type": "action", "action": action} for action in actions]}


def text_line(text, *, bold=False, color="#193F39", size="sm"):
    return {"type": "text", "text": text, "wrap": True, "size": size,
            "weight": "bold" if bold else "regular", "color": color}


def card(title, body, actions=()):
    bubble = {
        "type": "bubble",
        "header": {"type": "box", "layout": "vertical", "backgroundColor": GREEN,
                   "contents": [text_line(title, bold=True, color="#FFFFFF", size="lg")]},
        "body": {"type": "box", "layout": "vertical", "spacing": "md", "contents": body},
    }
    if actions:
        uniform_buttons = len(actions) > 2
        bubble["footer"] = {"type": "box", "layout": "vertical", "spacing": "sm", "contents": [
            {"type": "button", "height": "sm", "style": "primary" if uniform_buttons or index == 0 else "secondary",
             "color": GREEN if uniform_buttons or index == 0 else "#E6F2EE", "action": action}
            for index, action in enumerate(actions)
        ]}
    return {"type": "flex", "altText": title, "contents": bubble}


TILES = (
    ("1 上傳照片", "1 Upload photos", "/upload"),
    ("2 核對確認", "2 Check & confirm", "/review"),
    ("3 本週提醒", "3 Weekly schedule", "/week"),
)


class RichMenu:
    def __init__(self, token):
        self.headers = {"Authorization": f"Bearer {token}"}
        self.lock = Lock()
        self.menu_id = None
        self.linked = set()

    def link(self, user):
        api = "https://api.line.me/v2/bot"
        with self.lock, httpx.Client(headers=self.headers, timeout=8) as client:
            if user in self.linked:
                return
            if not self.menu_id:
                name = "來吃藥 • Caregiver"  # internal; a new name makes LINE get a fresh menu
                listing = client.get(f"{api}/richmenu/list")
                listing.raise_for_status()
                existing = next((m for m in listing.json()["richmenus"] if m["name"] == name), None)
                if existing:
                    menu_id = existing["richMenuId"]
                else:
                    areas = [{"bounds": {"x": i % 3 * 400, "y": i // 3 * 400, "width": 400, "height": 400},
                              "action": {"type": "message", "text": command}}
                             for i, (_, _, command) in enumerate(TILES)]
                    created = client.post(f"{api}/richmenu", json={
                        "name": name, "chatBarText": "來吃藥", "selected": True,
                        "size": {"width": 1200, "height": 400}, "areas": areas})
                    created.raise_for_status()
                    menu_id = created.json()["richMenuId"]
                content = Path(__file__).with_name("caregiver-menu.png").read_bytes()
                upload = not existing
                if existing:
                    check = client.get(f"https://api-data.line.me/v2/bot/richmenu/{menu_id}/content")
                    upload = check.status_code == 404
                    if not upload:
                        check.raise_for_status()
                if upload:
                    client.post(f"https://api-data.line.me/v2/bot/richmenu/{menu_id}/content",
                                headers={"Content-Type": "image/png"}, content=content).raise_for_status()
                self.menu_id = menu_id
            client.post(f"{api}/user/{user}/richmenu/{self.menu_id}").raise_for_status()
            self.linked.add(user)


    def unlink(self, user):
        with self.lock:
            response = httpx.delete(f"https://api.line.me/v2/bot/user/{user}/richmenu",
                                    headers=self.headers, timeout=8)
            if response.status_code != 404:
                response.raise_for_status()
            self.linked.discard(user)
