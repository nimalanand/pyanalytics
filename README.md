# Leadership 360 Application

A secure, role-based Flask application for running leadership 360 feedback using:

- Likert questionnaire (11 statements, 1-4 scale)
- Best-Worst Scaling (BWS) questionnaire (4 sets)

## Run

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Login:
- Admin default: `ADMIN001` / `ADMIN001`
- Imported users: `employee_id` / `employee_id`

## CSV upload format

Upload this from the Admin page (supports incremental uploads):

- `giver_employee_id`
- `giver_name`
- `recipient_employee_id`
- `recipient_name`
- `recipient_function_name`
- `feedback_giver_class`

After application setup, upload your input CSV via the Administrator page.
