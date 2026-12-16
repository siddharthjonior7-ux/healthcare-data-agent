import csv, sqlite3, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CSV_FILE = HERE / "diabetic_data.csv"     # the ORIGINAL file from the UCI website
DB_FILE = HERE / "hospital.db"

# The columns we need from the original file.
NEEDED = ["encounter_id", "patient_nbr", "race", "gender", "age", "admission_type_id",
          "discharge_disposition_id", "admission_source_id", "time_in_hospital",
          "medical_specialty", "num_lab_procedures", "num_procedures", "num_medications",
          "number_outpatient", "number_emergency", "number_inpatient", "diag_1",
          "number_diagnoses", "A1Cresult", "insulin", "change", "diabetesMed", "readmitted"]

# The original file stores places and types as numbers. These tables turn them into words.
# Anything not listed here becomes "Unknown".
ADMISSION_TYPE = {1: "Emergency", 2: "Urgent", 3: "Elective", 4: "Newborn", 7: "Trauma Center"}

ADMISSION_SOURCE = {
    1: "Physician referral", 2: "Clinic referral", 3: "HMO referral",
    4: "Transfer from a hospital", 5: "Transfer from a skilled nursing facility",
    6: "Transfer from another health care facility", 7: "Emergency room",
    8: "Court or law enforcement", 10: "Transfer from a critical access hospital",
    11: "Normal delivery", 12: "Premature delivery", 13: "Sick baby", 14: "Extramural birth",
    18: "Transfer from another home health agency",
    19: "Readmission to same home health agency",
    22: "Transfer from hospital inpatient (same facility)", 23: "Born inside this hospital",
    24: "Born outside this hospital", 25: "Transfer from ambulatory surgery center",
    26: "Transfer from hospice"}

DISCHARGE = {
    1: "Home", 2: "Short-term hospital", 3: "Skilled nursing facility",
    4: "Intermediate care facility", 5: "Other inpatient care institution",
    6: "Home with home health service", 7: "Left against medical advice",
    8: "Home with IV provider", 9: "Admitted as inpatient to this hospital",
    10: "Neonate to another hospital", 11: "Expired",
    12: "Still patient or return for outpatient", 13: "Hospice at home",
    14: "Hospice in a medical facility", 15: "Swing bed in this institution",
    16: "Referred to another institution (outpatient)",
    17: "Referred to this institution (outpatient)", 19: "Expired at home (hospice)",
    20: "Expired in a medical facility (hospice)", 21: "Expired, place unknown (hospice)",
    22: "Rehabilitation facility", 23: "Long-term care hospital",
    24: "Nursing facility (Medicaid only)", 27: "Federal health care facility",
    28: "Psychiatric hospital", 29: "Critical access hospital",
    30: "Other health care institution"}

DIED_OR_HOSPICE = {11, 13, 14, 19, 20, 21}   # these patients cannot be readmitted

# The comments after -- are stored in the database, so the AI reads them as column notes.
SCHEMA = """CREATE TABLE encounters (
    encounter_id INTEGER PRIMARY KEY,  -- one hospital stay
    patient_nbr INTEGER,               -- patient id (one patient can have many stays)
    race TEXT,                         -- Caucasian, AfricanAmerican, Hispanic, Asian, Other; NULL if unknown
    gender TEXT,                       -- Female, Male, Unknown/Invalid
    age_group TEXT,                    -- '[0-10)', '[10-20)' ... '[90-100)'
    admission_type TEXT,               -- Emergency, Urgent, Elective, Newborn, Trauma Center, Unknown
    admission_source TEXT,             -- where the patient came from
    discharge_disposition TEXT,        -- where the patient went after the stay
    medical_specialty TEXT,            -- specialty of the admitting doctor; NULL if unknown
    primary_diagnosis_group TEXT,      -- Circulatory, Respiratory, Digestive, Diabetes, Injury, Musculoskeletal, Genitourinary, Neoplasms, Other
    time_in_hospital INTEGER,          -- days in hospital (1-14)
    num_lab_procedures INTEGER,        -- lab tests during the stay
    num_procedures INTEGER,            -- procedures other than lab tests
    num_medications INTEGER,           -- different medicines given
    number_outpatient INTEGER,         -- outpatient visits in the year before the stay
    number_emergency INTEGER,          -- emergency visits in the year before the stay
    number_inpatient INTEGER,          -- inpatient stays in the year before the stay
    number_diagnoses INTEGER,          -- diagnoses entered for the stay
    a1c_result TEXT,                   -- 'Not tested', 'Norm' (below 7%), '>7' (7% to 8%), '>8' (above 8%)
    insulin TEXT,                      -- No, Steady, Up, Down
    medication_changed TEXT,           -- Yes/No: diabetes medication changed during the stay
    diabetes_med TEXT,                 -- Yes/No: diabetes medication prescribed
    readmitted TEXT,                   -- '<30' back within 30 days, '>30' back after 30 days, 'NO' not back
    readmitted_30d INTEGER,            -- 1 if readmitted within 30 days, else 0
    readmitted_any INTEGER,            -- 1 if readmitted at any time, else 0
    died_or_hospice INTEGER            -- 1 if the patient died or went to hospice
)"""


def clean(value):
    """The file writes 'missing' as ?  We store a real NULL instead."""
    return None if value in ("?", "") else value


def diagnosis_group(code):
    """Group an ICD-9 diagnosis code into a readable family (same grouping as the original study)."""
    if not code:
        return None
    if code[0] in "VE":
        return "Other"
    try:
        n = int(float(code))
    except ValueError:
        return None
    if n == 250:
        return "Diabetes"
    if 390 <= n <= 459 or n == 785:
        return "Circulatory"
    if 460 <= n <= 519 or n == 786:
        return "Respiratory"
    if 520 <= n <= 579 or n == 787:
        return "Digestive"
    if 800 <= n <= 999:
        return "Injury"
    if 710 <= n <= 739:
        return "Musculoskeletal"
    if 580 <= n <= 629 or n == 788:
        return "Genitourinary"
    if 140 <= n <= 239:
        return "Neoplasms"
    return "Other"


def make_row(r):
    discharge_id = int(r["discharge_disposition_id"])
    readmitted = r["readmitted"]
    return (
        int(r["encounter_id"]), int(r["patient_nbr"]), clean(r["race"]), r["gender"], r["age"],
        ADMISSION_TYPE.get(int(r["admission_type_id"]), "Unknown"),
        ADMISSION_SOURCE.get(int(r["admission_source_id"]), "Unknown"),
        DISCHARGE.get(discharge_id, "Unknown"),
        clean(r["medical_specialty"]), diagnosis_group(clean(r["diag_1"])),
        int(r["time_in_hospital"]), int(r["num_lab_procedures"]), int(r["num_procedures"]),
        int(r["num_medications"]), int(r["number_outpatient"]), int(r["number_emergency"]),
        int(r["number_inpatient"]), int(r["number_diagnoses"]),
        "Not tested" if r["A1Cresult"] == "None" else r["A1Cresult"],
        r["insulin"], "Yes" if r["change"] == "Ch" else "No", r["diabetesMed"],
        readmitted, 1 if readmitted == "<30" else 0, 0 if readmitted == "NO" else 1,
        1 if discharge_id in DIED_OR_HOSPICE else 0)


def main():
    if not CSV_FILE.exists():
        sys.exit(f"Cannot find {CSV_FILE.name} next to build_db.py.\n"
                 "Download the dataset from https://archive.ics.uci.edu/dataset/296 "
                 "and put diabetic_data.csv in this folder.")
    if DB_FILE.exists():
        try:
            DB_FILE.unlink()
        except PermissionError:
            sys.exit("hospital.db is in use. Stop the app first (Ctrl+C in its terminal), then run this again.")

    with open(CSV_FILE, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = [c for c in NEEDED if c not in (reader.fieldnames or [])]
        if missing:
            sys.exit("This does not look like the original diabetic_data.csv.\n"
                     "Missing columns: " + ", ".join(missing) + "\n"
                     "Download the original file from https://archive.ics.uci.edu/dataset/296")
        con = sqlite3.connect(DB_FILE)
        con.execute(SCHEMA)
        con.executemany("INSERT INTO encounters VALUES (" + ",".join(["?"] * 26) + ")",
                        (make_row(r) for r in reader))
        con.commit()

    stays = con.execute("SELECT COUNT(*) FROM encounters").fetchone()[0]
    patients = con.execute("SELECT COUNT(DISTINCT patient_nbr) FROM encounters").fetchone()[0]
    early = con.execute("SELECT SUM(readmitted_30d) FROM encounters").fetchone()[0]
    con.execute("VACUUM")
    con.close()
    print(f"Done: {stays:,} stays, {patients:,} patients, {early:,} readmitted within 30 days")
    print(f"hospital.db is {DB_FILE.stat().st_size / 1_000_000:.1f} MB")
    if stays != 101766:
        print("Note: the original file has 101,766 rows. Yours has a different number.")


if __name__ == "__main__":
    main()
