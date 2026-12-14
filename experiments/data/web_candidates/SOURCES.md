# Web sample medicine bags: verified candidates

Checked by Claude on 2026-12-11. Leads came from the user's Gemini Deep Research report (Google Doc
"Taiwanese Medicine Bag Image Sources"), and every PDF below was downloaded and the named page opened
and read. None of these documents states a license. Use them only for course evaluation, cite the
source, and do not redistribute them.

Ground truth follows `PLAN.md`: record only what is explicitly printed. Blank = not printed or not a
whole number of pills.

## Usable for the main test set (oral tablets/capsules)

| id | File (this folder) | Page | Source | Kind | Mock / de-identified? |
|---|---|---|---|---|---|
| W1 | `vghtpe_drug_bag_guide.pdf` | 2 | Taipei Veterans General Hospital, 看懂藥袋說明 | Scan of real bag layout, bilingual | Yes, chart no. `85XXXXX-X` |
| W2 | `tfda/tfda_education.pdf` | 13 | TFDA education slides (2010) | Digital mockup | Yes, `xxx`, `x9x9`, `OO` |
| W3 | `jah/jah_bag_examples_101_clean.pdf` | 2 | 中區醫療區域管理委員會 藥袋標示範例 (2012), hospital Western bag | Scan of a real bag form with numbered red markers | Yes, mock name 甄快樂, age 100 |
| W4 | `jah/jah_bag_examples_101_clean.pdf` | 4 | Same document, clinic Western bag (table layout) | Digital table | Yes, 張## / 李## |
| W5 | `tonyen/tyh_security001.pdf` | 1 | 東元綜合醫院 新版藥袋 | Image of real bag, small, includes pill photo | Yes, mock 賈小明, 01234567 |
| W6 | `cth/W6_cardinal_tien_celebrex.jpg` | — | 天主教耕莘醫院 病安知識「完整藥袋標示」(posted 2013-10-22), https://www.cth.org.tw/?aid=58&pid=97&page_name=detail&iid=133 | Scan of a real outpatient bag, bilingual | Yes, chart no. and name masked with white boxes; age/sex and staff names visible |
| W7 | `user_photo/W7_anxin_voren.png` | — | Supplied by the user (安馨民雄診所 bag, dated 115/03/17) | **Real phone photo**: creases, diagonal shadow, checkbox pictograms | Yes, name, sex, age, doctor and pharmacist masked |

`jah_bag_examples_101.pdf` is the raw download. The server put 106 bytes of debug text before the PDF,
so use the `_clean` copy.

### Ground truth

| id | drug | name_zh | name_en | pills_per_dose | slots | meal | Printed directions |
|---|---|---|---|---|---|---|---|
| W1 | 1 | 癲通 長效膜衣錠 200毫克 (卡巴氮平) | TEGRETOL CR.FC tab 200 mg (Carbamazepine) | 1 | morning;noon;evening | after | 每日3餐後 每次1粒 / Three times a day after meals (morning, noon, evening) |
| W2 | 1 | 乙醯胺酚錠劑 | Acetaminophen 80mg tab | 1 | morning;noon;evening | after | 口服 每日三餐飯後 每次一粒 |
| W3 | 1 | 阿斯匹靈錠 | ASPIRIN tablet 100mg | 1 | morning | before | 口服 每日一次 早飯前服用 每次1粒 |
| W4 | 1 | | Kascoal 40mg | 1 | *(blank)* | before | 白：一天三次飯前, 一次量 1/tab |
| W4 | 2 | | Trancolon 7.5mg | 1 | *(blank)* | before | 白：一天三次飯前, 一次量 1/tab |
| W5 | 1 | 安柏寧 | Alprazolam 0.5mg/TAB | *(blank: 0.5)* | morning;noon;evening | after | (內服藥)口服飯後 每日三次(早、午、晚各一次), 每次 0.5 顆 |
| W6 | 1 | 希樂葆膠囊 | Celebrex Cap -200mg | 1 | morning | after | 用法：每天一次；早飯後 每次 1顆 / Administration: 1 CAP each dose, once daily after meal |
| W7 | 1 | 非炎 Diclofenac sodium 50mg | Voren EMC 50mg Cap | 1 | morning;evening | after | Ticked boxes 早上☑ 晚上☑ 飯後☑; text 每天早晚各一次 每次 1. 粒 |

Notes:

- **W2 slots: lenient rule chosen by the user (2026-12-11).** Phrases naming the three meals
  (每日三餐, 三餐飯後, 3餐) count as morning;noon;evening. Pure frequencies (一天三次, 每日3次, TID) stay
  blank. The rule is recorded in `PLAN.md` Decisions.
- **W3:** the strength 100mg is printed in a separate "Unit" column, and the name is followed by
  `**藥廠`. 早飯前 gives morning + before.
- **W4:** 白 (daytime) plus a frequency is not an explicit slot, so slots are blank.
- **W6:** 早飯後 gives morning (lenient meal-anchored rule) + after. The name_zh `希樂葆膠囊` carries no
  strength; the English name does (200mg).
- **W7:** the times are printed as **ticked checkboxes with pictograms**, a good test that neither
  model has seen in the mock labels. The drug is the same as F2's `voren_50mg` pill class. It is
  already a real photo, so it is used as-is (condition `original`), not reprinted.
- **W5:** the image is small inside the PDF. Re-check 飯後 at full zoom before final use. 0.5 tablet
  gives a blank dose, which is a good test of the "never guess fractions" rule.

## Edge cases only (not pills, so outside the app's schema)

| File | Page | What | Why not in the main set |
|---|---|---|---|
| `jah/…_clean.pdf` | 3 | Hospital TCM bag (scan), herbs in grams | Grams/packets, not pills |
| `jah/…_clean.pdf` | 5 | Clinic TCM bag, 3 餐飯後使用一包 | Packets, not pills |
| `taitung/taitung_manual.pdf` | **9** (printed p.15) | Drawing of a bag, Aripiprazole oral solution, 每次 2 毫升 | Liquid; tiny, tilted cartoon text. Gemini said "pages 14–15", but that is the printed page number. |

## Not usable / not verified

| Source | Status |
|---|---|
| Yangmin `yangmin/lozenges.pdf` (204 pages) | **A drug-information sheet, not a medicine bag.** Its 用法用量 row (e.g. 每日一次 早上 飯後使用) gives **no pills per dose**. Gemini's "1 tablet" values came from the general dosing advice, so its transcription is wrong for our purpose. |
| MHLS `tuftsmedicine.org/.../mandarin20health20literacy20scale28mhls29.pdf` | **Download refused (HTTP 403).** Not verified. It may contain 4 mock bags, including a half-tablet Euglucon. Try opening it in a browser. |
| cgh.org.tw `1317-08.pdf` | Duplicate of W2 according to Gemini; skipped. |
| Taichung Tzu Chi 認識藥袋 page | Not checked. The page states © 2023 台中慈濟醫院. |
| NYCU theses, s-MHLS journal PDF | Not checked. |

## Gemini report errors found during checking

1. Several URLs had footnote numbers stuck to the end (`…pdf5`, `cid=235022` instead of `cid=23502`).
2. Taitung page numbers were the printed numbers, not PDF pages.
3. It called the jah hospital examples (pages 2–3) "unverified", but they are clearly visible scans.
4. It took the Yangmin doses from the wrong field.
5. It copied raw strings instead of applying the blank rule.
