"""Run the Function 1 API and local label reader without the team web app."""

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI

from f1_prepare.api import router

load_dotenv(Path(__file__).with_name(".env"))

app = FastAPI(title="Function 1 — Prescription reader")
app.include_router(router, prefix="/api")
