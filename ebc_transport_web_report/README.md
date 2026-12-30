# EBC Transport Web Report
## Install
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

## Configure
Set the variables in `.env.example` in your shell.

## Run
python3 web_report.py

The app opens in your browser automatically. It starts at port 5000, or uses the next available port if 5000 is occupied.

The dashboard uses the existing `transport` MySQL database and reports:
- Transport bookings joined with `destinations` and `travel_time`.
- Guest bookings from `guest_bookings`, filtered by the selected booking-day range.
- All-time and selected-period totals for both booking types.
- Authenticated JSON data at `GET /api/report`, with the latest 1,000 rows per type and today totals.

Report columns: Full Name, Department, Destination, Travel Time, Travel Date, Booking Time, Status.
Passengers are intentionally excluded.
