"""Fills the dashboard with made-up patients for a demo video.
Run: python demo_data.py      Remove everything: delete clinic.db"""

import random

import booking as bk

NAMES = ["Sample Ahmed", "Sample Fatima", "Sample Bilal", "Sample Zainab", "Sample Omar", "Sample Maryam",
         "Sample Hamza", "Sample Sana", "Sample Usman", "Sample Iqra", "Sample Danish", "Sample Noor"]

if __name__ == "__main__":
    if any(bk.list_bookings(search="Sample")):
        raise SystemExit("Sample bookings are already there.")
    days = bk.open_days()[:4]
    made = 0
    for i, name in enumerate(NAMES):
        service = random.choice(list(bk.SERVICES))
        for day in days[i % len(days):] + days:
            times = bk.free_times(service, day["date"])
            if times:
                slot = random.choice(times)
                bk.book(name, f"0300000{i:04d}", service, day["date"], slot["time"], slot["doctor"])
                made += 1
                break
    print(f"Added {made} sample bookings.")
