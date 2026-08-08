"""Render sample prescription images for testing MedAssist AI.

    python samples/generate_samples.py

Writes five PNGs plus `ground_truth.json` next to this file. Every prescriber,
clinic and registration number is invented, each page is watermarked SAMPLE,
and nothing controlled is prescribed — these are software test fixtures, not
usable scripts.

Between them the five cover the notations the schedule parser has to handle:
OD / BD / TDS / QID / HS / SOS, 1-0-1 and 0-0-1, "every 8 hours", weekly
Sunday dosing, durations in days / weeks / months / ongoing, the food
relations, and follow-up text like "review on Monday" that must NOT be
mistaken for a dosing day.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
W, H = 1240, 1754  # A4 at 150 dpi

INK = (24, 28, 38)
MUTED = (108, 118, 134)
RULE = (198, 205, 216)
ACCENT = (13, 105, 120)
PAPER = (253, 253, 251)

FONTS = Path("C:/Windows/Fonts")


def font(name: str, size: int):
    for candidate in (name, name.upper(), name.lower()):
        path = FONTS / candidate
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


REG = "arial.ttf"
BOLD = "arialbd.ttf"
ITAL = "ariali.ttf"
MONO = "cour.ttf"
HAND = "Inkfree.ttf"
HAND2 = "BRADHITC.TTF"


# ── drawing helpers ──────────────────────────────────────────────────────────

def text(d, xy, s, f, fill=INK, anchor=None):
    d.text(xy, s, font=f, fill=fill, anchor=anchor)


def rule(d, y, x0=70, x1=W - 70, fill=RULE, width=2):
    d.line([(x0, y), (x1, y)], fill=fill, width=width)


def watermark(img: Image.Image) -> Image.Image:
    """Faint rotated SPECIMEN wash.

    Kept at very low opacity on purpose: it has to mark the page as synthetic
    without degrading the OCR these fixtures exist to exercise.
    """
    w, h = img.size
    band = Image.new("RGBA", (int(w * 1.4), 240), (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    bd.text((band.width // 2, 78), "SPECIMEN", font=font(BOLD, 118),
            fill=(203, 74, 74, 30), anchor="mm")
    bd.text((band.width // 2, 168), "generated sample - not a real prescription",
            font=font(REG, 34), fill=(203, 74, 74, 34), anchor="mm")
    band = band.rotate(24, expand=True, resample=Image.BICUBIC)

    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    layer.paste(band, ((w - band.width) // 2, (h - band.height) // 2), band)
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def letterhead(d, clinic, tagline, doctor, quals, reg, addr, tint=ACCENT):
    d.rectangle([(0, 0), (W, 14)], fill=tint)
    text(d, (70, 58), clinic, font(BOLD, 40), tint)
    text(d, (70, 108), tagline, font(REG, 20), MUTED)
    text(d, (W - 70, 58), doctor, font(BOLD, 26), INK, anchor="ra")
    text(d, (W - 70, 92), quals, font(REG, 19), MUTED, anchor="ra")
    text(d, (W - 70, 118), f"Reg. No. {reg}", font(REG, 17), MUTED, anchor="ra")
    text(d, (70, 140), addr, font(REG, 17), MUTED)
    rule(d, 176)


def patient_block(d, y, name, age_sex, date, extra=None):
    text(d, (70, y), "Patient", font(REG, 17), MUTED)
    text(d, (70, y + 24), name, font(BOLD, 24))
    text(d, (520, y), "Age / Sex", font(REG, 17), MUTED)
    text(d, (520, y + 24), age_sex, font(BOLD, 24))
    text(d, (W - 70, y), "Date", font(REG, 17), MUTED, anchor="ra")
    text(d, (W - 70, y + 24), date, font(BOLD, 24), anchor="ra")
    if extra:
        text(d, (70, y + 66), extra, font(ITAL, 20), MUTED)
    return y + (104 if extra else 74)


def signature(d, y, doctor, note="Signature"):
    d.line([(W - 400, y + 6), (W - 70, y + 6)], fill=RULE, width=2)
    text(d, (W - 70, y + 18), doctor, font(BOLD, 21), anchor="ra")
    text(d, (W - 70, y + 46), note, font(REG, 17), MUTED, anchor="ra")
    return y + 76


def canvas():
    img = Image.new("RGB", (W, H), PAPER)
    return img, ImageDraw.Draw(img)


def finish(img, y_end, footer_line, name):
    """Crop the page to its content, then add the footer and the watermark.

    Rendering on a full A4 and trimming keeps every layout tight instead of
    leaving half a page of blank paper under short prescriptions.
    """
    page_h = min(H, int(y_end) + 150)
    img = img.crop((0, 0, W, page_h))
    d = ImageDraw.Draw(img)

    rule(d, page_h - 74)
    text(d, (70, page_h - 54), footer_line, font(REG, 16), MUTED)
    text(d, (W - 70, page_h - 54), "Generated sample for software testing",
         font(ITAL, 16), MUTED, anchor="ra")

    img = watermark(img)
    path = OUT / name
    img.save(path, "PNG", optimize=True)
    print(f"  wrote {path.name}  ({W}x{page_h}, {path.stat().st_size // 1024} KB)")


# ── 1. Typed clinic prescription ─────────────────────────────────────────────

def sample_1():
    img, d = canvas()
    letterhead(
        d, "Sunrise Family Clinic", "General Medicine & Diabetology",
        "Dr. Ananya Rao", "MBBS, MD (Internal Medicine)", "KA/2011/48213",
        "14 Lakeview Road, Indiranagar, Bengaluru 560038  -  080 4000 1122",
    )
    y = patient_block(d, 208, "Rahul Menon", "52 / M", "04-08-2026",
                      "Diagnosis: Type 2 Diabetes Mellitus with Vitamin D deficiency")

    text(d, (70, y + 10), "Rx", font(BOLD, 54), ACCENT)
    y += 86

    meds = [
        ("1.", "Tab. METFORMIN 500 mg", "1-0-1", "30 days", "after food"),
        ("2.", "Tab. TELMISARTAN 40 mg", "OD (morning)", "30 days", "before food"),
        ("3.", "Sachet VITAMIN D3 60000 IU", "Once weekly - Sunday", "8 weeks", "with milk"),
    ]
    for num, name, freq, dur, note in meds:
        text(d, (86, y), num, font(BOLD, 24), MUTED)
        text(d, (132, y), name, font(BOLD, 26))
        text(d, (132, y + 38), f"{freq}   |   {dur}   |   {note}", font(REG, 22), MUTED)
        rule(d, y + 78, 132, W - 90)
        y += 108

    y += 20
    text(d, (70, y), "Advice", font(BOLD, 22), ACCENT)
    text(d, (70, y + 34), "Low carbohydrate diet. 30 minutes brisk walk daily.", font(REG, 21))
    text(d, (70, y + 66), "Review on Monday after 4 weeks with fasting sugar report.",
         font(REG, 21))

    end = signature(d, y + 150, "Dr. Ananya Rao")
    finish(img, end, "Sunrise Family Clinic  -  Mon to Sat, 9:00 AM to 1:00 PM",
           "01_clinic_typed.png")


# ── 2. Hospital discharge, tabular ───────────────────────────────────────────

def sample_2():
    img, d = canvas()
    letterhead(
        d, "Northfield General Hospital", "Department of ENT  -  Discharge Prescription",
        "Dr. Imran Qureshi", "MS (ENT), DNB", "MH/2015/77104",
        "Plot 22, Sector 9, Navi Mumbai 400703  -  022 6655 4400",
        tint=(30, 70, 140),
    )
    y = patient_block(d, 208, "Priya Deshmukh", "34 / F", "05-08-2026",
                      "Diagnosis: Acute bacterial tonsillitis.  IP No. 2026/11894")

    text(d, (70, y + 10), "Discharge Medication", font(BOLD, 28), (30, 70, 140))
    y += 66

    cols = [86, 470, 700, 900]
    headers = ["Medicine", "Dose", "Frequency", "Duration"]
    d.rectangle([(70, y - 6), (W - 70, y + 40)], fill=(238, 242, 248))
    for x, h in zip(cols, headers):
        text(d, (x, y + 6), h, font(BOLD, 21), (30, 70, 140))
    y += 52

    rows = [
        ("Cap. Amoxicillin", "500 mg", "TDS", "5 days"),
        ("Tab. Pantoprazole", "40 mg", "OD", "10 days"),
        ("Tab. Paracetamol", "650 mg", "SOS", "as needed"),
        ("Syp. Betadine gargle", "10 ml", "BD", "7 days"),
    ]
    for name, dose, freq, dur in rows:
        for x, v, f in zip(cols, (name, dose, freq, dur),
                           (font(REG, 22), font(REG, 22), font(BOLD, 22), font(REG, 22))):
            text(d, (x, y), v, f)
        rule(d, y + 40, 70, W - 70, (226, 231, 240), 1)
        y += 56

    y += 24
    text(d, (70, y), "Instructions", font(BOLD, 22), (30, 70, 140))
    for i, line in enumerate([
        "Amoxicillin to be taken after food. Complete the full course.",
        "Pantoprazole 30 minutes before breakfast, on an empty stomach.",
        "Warm saline gargle three times a day. Avoid cold drinks.",
        "Follow up in OPD on Thursday if fever persists beyond 48 hours.",
    ]):
        text(d, (70, y + 36 + i * 32), f"-  {line}", font(REG, 20))

    end = signature(d, y + 200, "Dr. Imran Qureshi", "Consultant ENT Surgeon")
    finish(img, end, "Northfield General Hospital  -  24x7 Emergency: 022 6655 4411",
           "02_hospital_tabular.png")


# ── 3. Handwritten ───────────────────────────────────────────────────────────

def sample_3():
    img, d = canvas()
    d.rectangle([(0, 0), (W, 12)], fill=(120, 40, 60))
    text(d, (70, 52), "Dr. S. Krishnan", font(BOLD, 36), (120, 40, 60))
    text(d, (70, 100), "MBBS, DCH  -  Consulting Physician", font(REG, 20), MUTED)
    text(d, (W - 70, 60), "Greenpark Nursing Home", font(BOLD, 22), INK, anchor="ra")
    text(d, (W - 70, 92), "45 MG Road, Kochi 682016", font(REG, 17), MUTED, anchor="ra")
    text(d, (W - 70, 116), "Reg. No. KL/2009/31877", font(REG, 17), MUTED, anchor="ra")
    rule(d, 156)

    hand = font(HAND, 34)
    hand_sm = font(HAND, 28)

    text(d, (70, 186), "Name:", font(REG, 20), MUTED)
    text(d, (150, 178), "Arjun Nair", hand)
    text(d, (620, 186), "Age:", font(REG, 20), MUTED)
    text(d, (680, 178), "28 / M", hand)
    text(d, (900, 186), "Date:", font(REG, 20), MUTED)
    text(d, (975, 178), "06-08-2026", hand)
    rule(d, 232, 70, W - 70, (222, 228, 238), 1)

    text(d, (80, 250), "c/o", font(REG, 19), MUTED)
    text(d, (130, 244), "fever, sore throat x 3 days", hand_sm)

    text(d, (70, 310), "Rx", font(BOLD, 56), (120, 40, 60))

    y = 396
    lines = [
        ("Tab. Azithromycin 500 mg", "1 - 0 - 0   x 3 days   (after food)"),
        ("Tab. Cetirizine 10 mg", "0 - 0 - 1   HS   x 5 days"),
        ("Tab. Montelukast 10 mg", "at bedtime  x 15 days"),
        ("Syp. Paracetamol 650 mg", "SOS  if fever > 100 F"),
    ]
    for i, (name, sig) in enumerate(lines, 1):
        text(d, (86, y + 4), f"{i})", hand_sm, MUTED)
        text(d, (140, y), name, hand)
        text(d, (170, y + 44), sig, hand_sm, (60, 66, 82))
        y += 116

    text(d, (86, y + 10), "Plenty of fluids. Steam inhalation BD.", hand_sm)
    text(d, (86, y + 52), "Review on Friday if not better.", hand_sm)

    # Right-anchored so a long signature can't run off the page edge.
    text(d, (W - 110, y + 120), "S. Krishnan", font(HAND2, 40), (30, 40, 90), anchor="ra")
    d.line([(W - 400, y + 182), (W - 70, y + 182)], fill=RULE, width=2)
    text(d, (W - 70, y + 192), "Signature", font(REG, 17), MUTED, anchor="ra")

    finish(img, y + 226, "Greenpark Nursing Home  -  OPD 10 AM to 1 PM, 5 PM to 8 PM",
           "03_handwritten.png")


# ── 4. Paediatric, interval dosing ───────────────────────────────────────────

def sample_4():
    img, d = canvas()
    letterhead(
        d, "Little Steps Child Care", "Paediatrics & Neonatology",
        "Dr. Meera Iyer", "MBBS, MD (Paediatrics)", "TN/2013/59026",
        "3rd Cross, Anna Nagar, Chennai 600040  -  044 2620 8080",
        tint=(190, 90, 30),
    )
    y = patient_block(d, 208, "Kavya Raman", "4 yrs / F", "06-08-2026",
                      "Weight: 16 kg    Diagnosis: Acute otitis media")

    text(d, (70, y + 10), "Rx", font(BOLD, 54), (190, 90, 30))
    y += 86

    meds = [
        ("Syp. AMOXICILLIN 125 mg / 5 ml", "5 ml every 8 hours", "7 days",
         "after feeds, shake well"),
        ("Syp. PARACETAMOL 250 mg / 5 ml", "5 ml QID", "3 days", "if fever above 100 F"),
        ("Nasal drops SALINE 0.65%", "2 drops each nostril, TDS", "5 days", "before feeds"),
        ("ORS sachet", "as needed", "ongoing", "1 sachet in 200 ml water"),
    ]
    for i, (name, freq, dur, note) in enumerate(meds, 1):
        text(d, (86, y), f"{i}.", font(BOLD, 24), MUTED)
        text(d, (132, y), name, font(BOLD, 25))
        text(d, (132, y + 36), f"{freq}   |   {dur}", font(BOLD, 21), (190, 90, 30))
        text(d, (132, y + 66), note, font(ITAL, 20), MUTED)
        rule(d, y + 100, 132, W - 90, (232, 226, 218))
        y += 128

    y += 16
    text(d, (70, y), "Parent instructions", font(BOLD, 22), (190, 90, 30))
    for i, line in enumerate([
        "Give the antibiotic at evenly spaced times - 6 AM, 2 PM and 10 PM.",
        "Do not stop the course early even if the ear pain settles.",
        "Return on Tuesday for an ear check, or sooner if there is discharge.",
    ]):
        text(d, (70, y + 36 + i * 32), f"-  {line}", font(REG, 20))

    end = signature(d, y + 176, "Dr. Meera Iyer", "Consultant Paediatrician")
    finish(img, end, "Little Steps Child Care  -  Emergency: 044 2620 8090",
           "04_paediatric_syrup.png")


# ── 5. Chronic repeat prescription ───────────────────────────────────────────

def sample_5():
    img, d = canvas()
    letterhead(
        d, "Meridian Heart Institute", "Cardiology  -  Repeat Prescription",
        "Dr. Vikram Sethi", "MD, DM (Cardiology)", "DL/2007/22940",
        "Block C, Saket, New Delhi 110017  -  011 4155 7700",
        tint=(120, 40, 90),
    )
    y = patient_block(d, 208, "Sunita Agarwal", "61 / F", "02-08-2026",
                      "Diagnosis: Hypothyroidism, Dyslipidaemia, Hypertension (controlled)")

    text(d, (70, y + 6), "Continue the following", font(BOLD, 28), (120, 40, 90))
    y += 62

    meds = [
        ("Tab. LEVOTHYROXINE", "50 mcg", "OD, empty stomach", "continue",
         "30 min before breakfast"),
        ("Tab. ATORVASTATIN", "20 mg", "0-0-1", "3 months", "at night"),
        ("Tab. METOPROLOL XL", "25 mg", "BD", "3 months", "after food"),
        ("Tab. ASPIRIN", "75 mg", "OD", "continue", "after lunch"),
        ("Cap. OMEGA-3", "1000 mg", "OD", "2 months", "with dinner"),
    ]
    for i, (name, dose, freq, dur, note) in enumerate(meds, 1):
        band = (250, 246, 249) if i % 2 else PAPER
        d.rectangle([(70, y - 8), (W - 70, y + 76)], fill=band)
        text(d, (92, y), f"{i}.", font(BOLD, 22), MUTED)
        text(d, (136, y - 2), name, font(BOLD, 25))
        text(d, (136, y + 34), f"{dose}   |   {freq}   |   {dur}   |   {note}",
             font(REG, 21), MUTED)
        y += 92

    y += 24
    text(d, (70, y), "Notes", font(BOLD, 22), (120, 40, 90))
    for i, line in enumerate([
        "Thyroid function test after 8 weeks, before the next visit.",
        "Lipid profile and LFT after 3 months.",
        "Do not stop aspirin without consulting the clinic.",
        "Next appointment: Wednesday, 04 November 2026.",
    ]):
        text(d, (70, y + 36 + i * 32), f"-  {line}", font(REG, 20))

    end = signature(d, y + 210, "Dr. Vikram Sethi", "Senior Consultant, Cardiology")
    finish(img, end, "Meridian Heart Institute  -  Repeat prescriptions valid for 3 months",
           "05_chronic_repeat.png")


# ── Expected extraction, for checking the agents ─────────────────────────────

GROUND_TRUTH = {
    "01_clinic_typed.png": {
        "doctor": "Dr. Ananya Rao", "hospital": "Sunrise Family Clinic",
        "patient": "Rahul Menon", "date": "2026-08-04",
        "medications": [
            {"name": "Metformin", "dosage": "500 mg", "frequency": "1-0-1",
             "expect_doses_per_day": 2, "expect_days": [], "duration_days": 30},
            {"name": "Telmisartan", "dosage": "40 mg", "frequency": "OD (morning)",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": 30},
            {"name": "Vitamin D3", "dosage": "60000 IU", "frequency": "once weekly Sunday",
             "expect_doses_per_day": 1, "expect_days": [6], "duration_days": 56},
        ],
        "trap": "'Review on Monday' must NOT become a dosing day.",
    },
    "02_hospital_tabular.png": {
        "doctor": "Dr. Imran Qureshi", "hospital": "Northfield General Hospital",
        "patient": "Priya Deshmukh", "date": "2026-08-05",
        "medications": [
            {"name": "Amoxicillin", "dosage": "500 mg", "frequency": "TDS",
             "expect_doses_per_day": 3, "expect_days": [], "duration_days": 5},
            {"name": "Pantoprazole", "dosage": "40 mg", "frequency": "OD",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": 10},
            {"name": "Paracetamol", "dosage": "650 mg", "frequency": "SOS",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": None},
            {"name": "Betadine gargle", "dosage": "10 ml", "frequency": "BD",
             "expect_doses_per_day": 2, "expect_days": [], "duration_days": 7},
        ],
        "trap": "'Follow up in OPD on Thursday' is not a dosing day. "
                "Pantoprazole should read as empty stomach / before food.",
    },
    "03_handwritten.png": {
        "doctor": "Dr. S. Krishnan", "hospital": "Greenpark Nursing Home",
        "patient": "Arjun Nair", "date": "2026-08-06",
        "medications": [
            {"name": "Azithromycin", "dosage": "500 mg", "frequency": "1-0-0",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": 3},
            {"name": "Cetirizine", "dosage": "10 mg", "frequency": "0-0-1 HS",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": 5},
            {"name": "Montelukast", "dosage": "10 mg", "frequency": "at bedtime",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": 15},
            {"name": "Paracetamol", "dosage": "650 mg", "frequency": "SOS",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": None},
        ],
        "trap": "Handwritten - hardest OCR of the set. "
                "'Review on Friday' is not a dosing day.",
    },
    "04_paediatric_syrup.png": {
        "doctor": "Dr. Meera Iyer", "hospital": "Little Steps Child Care",
        "patient": "Kavya Raman", "date": "2026-08-06",
        "medications": [
            {"name": "Amoxicillin syrup", "dosage": "5 ml", "frequency": "every 8 hours",
             "expect_doses_per_day": 3, "expect_days": [], "duration_days": 7,
             "expect_times": ["06:00", "14:00", "22:00"]},
            {"name": "Paracetamol syrup", "dosage": "5 ml", "frequency": "QID",
             "expect_doses_per_day": 4, "expect_days": [], "duration_days": 3},
            {"name": "Saline nasal drops", "dosage": "2 drops", "frequency": "TDS",
             "expect_doses_per_day": 3, "expect_days": [], "duration_days": 5},
            {"name": "ORS", "dosage": "1 sachet", "frequency": "as needed",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": None},
        ],
        "trap": "'every 8 hours' must space evenly (06:00/14:00/22:00), not "
                "use the generic 3x pattern. 'Return on Tuesday' is not a dosing day.",
    },
    "05_chronic_repeat.png": {
        "doctor": "Dr. Vikram Sethi", "hospital": "Meridian Heart Institute",
        "patient": "Sunita Agarwal", "date": "2026-08-02",
        "medications": [
            {"name": "Levothyroxine", "dosage": "50 mcg", "frequency": "OD",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": None,
             "food": "empty stomach"},
            {"name": "Atorvastatin", "dosage": "20 mg", "frequency": "0-0-1",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": 90},
            {"name": "Metoprolol XL", "dosage": "25 mg", "frequency": "BD",
             "expect_doses_per_day": 2, "expect_days": [], "duration_days": 90},
            {"name": "Aspirin", "dosage": "75 mg", "frequency": "OD",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": None},
            {"name": "Omega-3", "dosage": "1000 mg", "frequency": "OD",
             "expect_doses_per_day": 1, "expect_days": [], "duration_days": 60},
        ],
        "trap": "'continue' means no end date. 'Next appointment: Wednesday' "
                "is not a dosing day. 3 months should resolve to ~90 days.",
    },
}


def main() -> None:
    print(f"Rendering sample prescriptions into {OUT}\n")
    sample_1()
    sample_2()
    sample_3()
    sample_4()
    sample_5()

    gt = OUT / "ground_truth.json"
    gt.write_text(json.dumps(GROUND_TRUTH, indent=2), encoding="utf-8")
    print(f"  wrote {gt.name}")
    print("\nUpload these on the Upload page and compare against ground_truth.json.")


if __name__ == "__main__":
    main()
