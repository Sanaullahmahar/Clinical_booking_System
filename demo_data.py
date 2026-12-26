"""Fills the dashboard with made-up patients for a demo video.
Run: python demo_data.py      Remove everything: delete clinic.db"""

import random

import booking as bk

NAMES = ["Ahmed Raza", "Fatima Noor", "Bilal Hussain", "Zainab Tariq", "Omar Siddiqui", "Maryam Khalid",
         "Hamza Sheikh", "Sana Javed", "Usman Ghani", "Iqra Aslam", "Danish Iqbal", "Noor Fatima"]

if __name__ == "__main__":
    if any(bk.list_bookings(search="0300000")):
        raise SystemExit("Bookings are already there.")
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
