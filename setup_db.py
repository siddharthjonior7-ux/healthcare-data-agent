import sqlite3, random

random.seed(1)
con = sqlite3.connect("hospital.db")
con.execute("DROP TABLE IF EXISTS patients")
con.execute("""CREATE TABLE patients (
    id INTEGER PRIMARY KEY,
    age_group TEXT,
    gender TEXT,
    time_in_hospital INTEGER,
    num_medications INTEGER,
    readmitted TEXT)""")

ages = ["[30-40)", "[40-50)", "[50-60)", "[60-70)", "[70-80)"]
rows = []
for i in range(1, 301):
    age = random.choice(ages)
    days = random.randint(1, 14)
    meds = random.randint(3, 30)
    chance = 0.15 + 0.05 * ages.index(age) + 0.01 * days
    readmitted = "YES" if random.random() < chance else "NO"
    rows.append((i, age, random.choice(["Male", "Female"]), days, meds, readmitted))

con.executemany("INSERT INTO patients VALUES (?,?,?,?,?,?)", rows)
con.commit()
con.close()
print("Done: hospital.db created with", len(rows), "patients")