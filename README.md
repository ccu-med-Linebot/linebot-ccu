# LINE-Yao (來吃藥)

LINE-Yao is a LINE bot for caregivers and elders:
- The caregiver photographs a prescription.
- The bot reads it with Gemini plus Tesseract OCR and checks each medicine name against the TFDA drug list.
- The caregiver photographs each pill; the elder sees those photos in every reminder.
- The caregiver checks it one row at a time.
- The paired elder gets reminders with a **Taken** button.

- [LINE-Yao](LINE-Yao/) is the bot. It runs on Render with Supabase and cron-job.org; setup steps are in its README.
- [Experiments](experiments/) contains the Gemini vs Tesseract label-reading evaluation.
- [render.yaml](render.yaml) is the Render deployment blueprint. [.github/workflows/tests.yml](.github/workflows/tests.yml) runs the tests that gate each deploy.
