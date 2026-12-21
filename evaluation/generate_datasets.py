"""Seeded synthetic datasets, with and without injected anomalies, plus the ground truth.

Writes evaluation/datasets/*.xlsx, evaluation/datasets/ground_truth.json and sample-data/*.
All people, companies and figures are invented. Run: python evaluation/generate_datasets.py
"""

import json
import random
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evaluation" / "datasets"
SAMPLES = ROOT / "sample-data"
VERSION = "synthetic-v2"
SEED = 20250101
FIRST, LAST = date(2025, 1, 1), date(2025, 10, 31)

FIRST_NAMES = "Amara Ben Carla Dev Elena Farid Grace Hugo Ines Jonas Kiri Liam Maya Nikhil Olga Pavel Quinn Rosa Sven Tara".split()
LAST_NAMES = "Abara Brandt Costa Dufour Eriksen Fofana Garcia Haddad Ito Jansen Kaur Lopez Moreau Novak Okafor Petrov Rossi Silva Tran Weber".split()
CATALOGUE = {
    "Accessories": ((5, 80), ["Dock", "Cable", "Keyboard", "Mouse", "Headset", "Webcam"]),
    "Hardware": ((150, 1800), ["Laptop", "Monitor", "Printer", "Router", "Tablet", "Server"]),
    "Services": ((50, 600), ["Setup", "Training", "Support Plan", "Audit", "Migration", "Consulting"]),
    "Software": ((20, 400), ["Suite", "Backup", "Antivirus", "CRM", "Analytics", "Editor"]),
}
LINES = ["Core", "Plus", "Pro", "Max", "Air", "Go", "One", "Edge", "Prime", "Lite", "Flex", "Nova", "Zen"]

Row = dict[str, Any]
Truth = list[dict[str, Any]]


def catalogue(rng: random.Random) -> list[Row]:
    products = []
    for category, ((low, high), kinds) in CATALOGUE.items():
        for kind in kinds:
            for line in LINES:
                price = round(low * (high / low) ** rng.random(), 2)
                products.append({"product": f"{kind} {line}", "category": category, "price": price})
    return products


def sales_rows(inject: bool) -> tuple[list[Row], Truth]:
    rng = random.Random(SEED)
    products = catalogue(rng)
    people = [f"{f} {last}" for f, last in zip(FIRST_NAMES * 2, LAST_NAMES + LAST_NAMES[::-1], strict=True)]
    regions, weights = ["North", "South", "East", "West"], [30, 27, 23, 20]
    weekday = [1.0, 1.05, 1.1, 1.05, 1.0, 0.55, 0.45]
    truth: Truth = []
    rows: list[Row] = []
    days = (LAST - FIRST).days + 1
    for offset in range(days):
        day = FIRST + timedelta(days=offset)
        orders = round(178 * weekday[day.weekday()] * (1 + 0.15 * offset / days) * rng.uniform(0.93, 1.07))
        if inject and day == date(2025, 8, 14):
            orders *= 4
        if inject and day in (date(2025, 5, 20), date(2025, 5, 21)):
            orders = round(orders * 0.1)
        for _ in range(orders):
            item = rng.choice(products)
            quantity, discount = rng.randint(1, 12), rng.choice([0, 0, 0, 0.05, 0.1, 0.15, 0.2])
            missing = 0.7 if inject and date(2025, 6, 10) <= day <= date(2025, 6, 13) else 0.01
            rows.append({
                "Order Date": day, "Region": rng.choices(regions, weights)[0], "Product Category": item["category"],
                "Product": item["product"], "Quantity": quantity, "Unit Price": item["price"], "Discount": discount,
                "Revenue": round(quantity * item["price"] * (1 - discount), 2),
                "Salesperson": None if rng.random() < missing else rng.choice(people),
            })
    if not inject:
        return rows, truth

    truth += [
        {"detector": "TIME_SERIES", "column": "revenue", "start": "2025-08-14", "end": "2025-08-14", "note": "spike"},
        {"detector": "TIME_SERIES", "column": "revenue", "start": "2025-05-20", "end": "2025-05-21", "note": "drop"},
        # The number of orders was changed, so the total quantity of these days is unusual too.
        {"detector": "TIME_SERIES", "column": "quantity", "start": "2025-08-14", "end": "2025-08-14", "note": "spike"},
        {"detector": "TIME_SERIES", "column": "quantity", "start": "2025-05-20", "end": "2025-05-21", "note": "drop"},
        {"detector": "MISSING_SPIKE", "column": "salesperson", "start": "2025-06-10", "end": "2025-06-13"},
    ]
    quiet = [i for i, r in enumerate(rows) if not date(2025, 5, 15) <= r["Order Date"] <= date(2025, 8, 20)]
    chosen = rng.sample(quiet, 40)
    for i in chosen[:6]:  # a misplaced decimal point on ordinary hardware orders
        item = rng.choice([p for p in products if p["category"] == "Hardware" and p["price"] > 500])
        rows[i] |= {"Product Category": "Hardware", "Product": item["product"], "Unit Price": item["price"],
                    "Quantity": 8, "Discount": 0, "Revenue": round(item["price"] * 8 * 100, 2)}
        truth.append({"detector": "NUMERIC_OUTLIER", "column": "revenue", "row": i})
    for i in chosen[6:10]:
        rows[i]["Quantity"] = -rows[i]["Quantity"]
        truth.append({"detector": "INVALID_VALUE", "column": "quantity", "row": i})
    for i in chosen[10:19]:
        rows[i]["Region"] = "Nroth"
    for i in chosen[19:24]:
        rows[i]["Region"] = "SOUTH"
    truth += [{"detector": "RARE_CATEGORY", "column": "region", "value": v} for v in ("Nroth", "SOUTH")]
    for i in sorted(chosen[24:30], reverse=True):
        rows.insert(i + 1, dict(rows[i]))
        for item in truth:  # keep recorded positions aligned with the shifted rows
            if item.get("row", -1) > i:
                item["row"] += 1
            item["rows"] = [r + (r > i) for r in item.get("rows", [])]
        truth.append({"detector": "DUPLICATE_ROW", "column": None, "rows": [i, i + 1]})
    return rows, truth


DEPARTMENTS = [("D01", "Engineering", "Lisbon", 92_000), ("D02", "Sales", "Madrid", 61_000), ("D03", "Marketing", "Madrid", 58_000),
               ("D04", "Finance", "Lisbon", 69_000), ("D05", "Support", "Porto", 38_000), ("D06", "Operations", "Porto", 47_000),
               ("D07", "Legal", "Lisbon", 88_000), ("D08", "Research", "Berlin", 97_000)]
TITLES = ["Associate", "Specialist", "Senior Specialist", "Lead", "Manager"]


def hr_tables(inject: bool) -> tuple[dict[str, list[Row]], Truth]:
    rng = random.Random(SEED + 1)
    truth: Truth = []
    employees: list[Row] = []
    for n in range(1, 321):
        dept, _, _, base = DEPARTMENTS[(n * 7 + rng.randrange(3)) % 8]
        level = rng.choices(range(5), [30, 30, 20, 12, 8])[0]
        employees.append({
            "Employee ID": f"E{n:04}", "Full Name": f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}", "Department ID": dept,
            "Job Title": TITLES[level], "Hire Date": date(2016, 1, 4) + timedelta(days=rng.randrange(3500)),
            "Salary": round(base * (0.9 + 0.1 * level) * rng.uniform(0.95, 1.05), -2), "Weekly Hours": rng.choice([40, 40, 40, 38, 35, 32]),
            "Is Active": "no" if rng.random() < 0.08 else "yes",
        })
    if inject:
        support = [i for i, e in enumerate(employees) if e["Department ID"] == "D05"]
        picks = rng.sample(support, 2)
        for i in picks:  # ordinary company-wide, extraordinary for Support
            employees[i]["Salary"] = 99_500
            truth.append({"detector": "GROUP_OUTLIER", "column": "salary", "row": i})
        rest = [i for i in range(len(employees)) if i not in picks]
        bad = rng.sample(rest, 3)
        employees[bad[0]]["Hire Date"] = date(2052, 3, 1)
        employees[bad[1]]["Hire Date"] = date(1925, 6, 15)
        truth += [{"detector": "INVALID_VALUE", "column": "hire_date", "row": i} for i in bad[:2]]
        employees[bad[2]]["Job Title"] = "Speciallist"
        truth.append({"detector": "RARE_CATEGORY", "column": "job_title", "value": "Speciallist"})
    departments = [{"Department ID": i, "Department Name": n, "Location": loc, "Annual Budget": b * 45} for i, n, loc, b in DEPARTMENTS]
    return {"Employees": employees, "Departments": departments}, truth


CATEGORIES = {"Travel": (80, 900), "Meals": (12, 140), "Software": (30, 600), "Office": (10, 260), "Training": (100, 800)}


def expense_tables(inject: bool) -> tuple[dict[str, list[Row]], Truth]:
    rng = random.Random(SEED + 2)
    truth: Truth = []
    vendors = [{"Vendor ID": f"V{n:03}", "Vendor Name": f"{rng.choice(LAST_NAMES)} {rng.choice(['Travel', 'Supplies', 'Digital', 'Catering', 'Academy'])} {n}",
                "Country": rng.choice(["Portugal", "Spain", "Germany", "France"])} for n in range(1, 41)]
    expenses: list[Row] = []
    for n in range(1, 1501):
        category = rng.choice(list(CATEGORIES))
        low, high = CATEGORIES[category]
        day = FIRST + timedelta(days=round(303 * n / 1501))
        expenses.append({
            "Expense No": f"X{n:05}", "Date": day, "Category": category, "Vendor ID": rng.choice(vendors)["Vendor ID"],
            "Amount": round(rng.uniform(low, high), 2), "Tax Rate": rng.choice([0.06, 0.13, 0.23]),
            "Approved By": None if rng.random() < 0.02 else rng.choice(FIRST_NAMES[:8]),
        })
    if inject:
        calm = [i for i, e in enumerate(expenses) if not date(2025, 6, 25) <= e["Date"] <= date(2025, 8, 5)]
        chosen = rng.sample(calm, 12)
        for i in chosen[:4]:
            expenses[i]["Amount"] = round(rng.uniform(18_000, 30_000), 2)
            truth.append({"detector": "NUMERIC_OUTLIER", "column": "amount", "row": i})
        for i in chosen[4:6]:
            expenses[i]["Tax Rate"] = 2.3
            truth.append({"detector": "INVALID_VALUE", "column": "tax_rate", "row": i})
        for i in chosen[6:9]:
            expenses[i]["Category"] = "Travle"
        truth.append({"detector": "RARE_CATEGORY", "column": "category", "value": "Travle"})
        for i, e in enumerate(expenses):
            if date(2025, 7, 1) <= e["Date"] <= date(2025, 7, 31) and rng.random() < 0.75:
                expenses[i]["Approved By"] = None
        truth.append({"detector": "MISSING_SPIKE", "column": "approved_by", "start": "2025-07-01", "end": "2025-07-31"})
        for i in sorted(chosen[9:11], reverse=True):
            expenses.insert(i + 1, dict(expenses[i]))
            for item in truth:
                if item.get("row", -1) > i:
                    item["row"] += 1
                item["rows"] = [r + (r > i) for r in item.get("rows", [])]
            truth.append({"detector": "DUPLICATE_ROW", "column": None, "rows": [i, i + 1]})
    budgets = [{"Category": c, "H1 Budget": (n + 2) * 9_000, "H2 Budget": (n + 3) * 9_500} for n, c in enumerate(CATEGORIES)]
    return {"Expenses 2025": expenses, "Vendors": vendors, "Budgets": budgets}, truth


# --- writing -----------------------------------------------------------------------------------------


def add_sheet(book: openpyxl.Workbook, name: str, rows: list[Row], title: str | None = None, totals: list[str] | None = None,
              percent: tuple[str, ...] = (), text_money: str | None = None) -> int:
    """Returns the source row of the first data row."""
    sheet = book.create_sheet(name)
    if title:
        sheet.append([title])
        sheet.append([])
    keys = list(rows[0])
    sheet.append(keys)
    first = sheet.max_row + 1
    for row in rows:
        values = dict(row)
        if text_money:
            values[text_money] = f"${row[text_money]:,.2f}"
        sheet.append(list(values.values()))
    for key in percent:
        for cells in sheet.iter_rows(min_row=first, min_col=keys.index(key) + 1, max_col=keys.index(key) + 1):
            cells[0].number_format = "0%"
    if totals:
        line: list[Any] = ["Total"] + [round(sum(r[k] or 0 for r in rows), 2) if k in totals else None for k in keys[1:]]
        sheet.append(line)
    return first


def locate(truth: Truth, table: str, first: int) -> Truth:
    """Turn 0-based row positions into source row numbers, which are the `_row_id` values."""
    out = []
    for item in truth:
        item = {"table": table, **item}
        if "row" in item:
            item["row_ids"] = [item.pop("row") + first]
        elif item.get("rows"):
            item["row_ids"] = [r + first for r in item["rows"]]
        item.pop("rows", None)
        out.append(item)
    return out


def save(book: openpyxl.Workbook, path: Path) -> None:
    book.remove(book.worksheets[0])
    book.properties.created = book.properties.modified = datetime(2025, 11, 1)
    book.save(path)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    SAMPLES.mkdir(exist_ok=True)
    ground: dict[str, Any] = {"version": VERSION, "seed": SEED, "datasets": {}}
    for inject in (False, True):
        suffix = "_anomalies" if inject else ""

        rows, truth = sales_rows(inject)
        book = openpyxl.Workbook()
        first = add_sheet(book, "Sales", rows, "Sales 2025, all regions", ["Quantity", "Revenue"], ("Discount",))
        save(book, OUT / f"sales{suffix}.xlsx")
        ground["datasets"][f"sales{suffix}"] = locate(truth, "sales", first)

        tables, truth = hr_tables(inject)
        book = openpyxl.Workbook()
        first = add_sheet(book, "Employees", tables["Employees"])
        add_sheet(book, "Departments", tables["Departments"])
        save(book, OUT / f"hr{suffix}.xlsx")
        ground["datasets"][f"hr{suffix}"] = locate(truth, "employees", first)

        tables, truth = expense_tables(inject)
        book = openpyxl.Workbook()
        first = add_sheet(book, "Expenses 2025", tables["Expenses 2025"], "Employee expenses", ["Amount"], ("Tax Rate",), "Amount")
        add_sheet(book, "Vendors", tables["Vendors"], "Approved vendors")
        add_sheet(book, "Budgets", tables["Budgets"], totals=["H1 Budget", "H2 Budget"])
        save(book, OUT / f"expenses{suffix}.xlsx")
        ground["datasets"][f"expenses{suffix}"] = locate(truth, "expenses_2025", first)

    (OUT / "ground_truth.json").write_text(json.dumps(ground, indent=1), encoding="utf-8", newline="\n")
    shutil.copy(OUT / "sales_anomalies.xlsx", SAMPLES / "sales_2025.xlsx")
    shutil.copy(OUT / "hr.xlsx", SAMPLES / "hr.xlsx")
    shutil.copy(OUT / "expenses_anomalies.xlsx", SAMPLES / "expenses.xlsx")

    rng = random.Random(SEED + 3)  # European conventions: semicolons, decimal commas, day.month.year
    lines = ["Bestellnr;Datum;Kunde;Land;Betrag;Bezahlt"]
    for n in range(1, 801):
        day = FIRST + timedelta(days=rng.randrange(300))
        amount = f"{rng.uniform(20, 4000):,.2f}".translate(str.maketrans(",.", ".,"))
        lines.append(f"{n:05};{day:%d.%m.%Y};{rng.choice(LAST_NAMES)} GmbH;{rng.choice(['Österreich', 'Deutschland', 'Schweiz'])};{amount} €;{rng.choice(['ja', 'nein'])}")
    (SAMPLES / "orders.csv").write_text("\n".join(lines) + "\n", encoding="cp1252", newline="\n")
    print({k: len(v) for k, v in ground["datasets"].items()})


if __name__ == "__main__":
    main()
