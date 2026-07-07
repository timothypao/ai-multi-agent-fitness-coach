"""Maps each training-log file to its layout family (the 7 verified layouts).

Two parsers cover 12 of 18 files (standard_block + candito); the rest are
one-offs. Filenames are matched exactly against the ``Google Sheets Training
Logs`` folder.
"""
from __future__ import annotations

LAYOUT_BY_FILE = {
    # ── Standard block: Exercise|Sets|Reps|Weight|@RPE|Notes (8 files) ─────────
    "2022-6-8 Bodybuilding Break w_ Erika (10 Weeks).xlsx": "standard_block",
    "2022-8-12 Trevor Zierke Rehab (20 Weeks).xlsx": "standard_block",
    "2023-1-5 JPG Bodybuilding Era (17 Weeks).xlsx": "standard_block",
    "2023-5-8 We_re So Back...nvm lol (12 Weeks).xlsx": "standard_block",
    "2023-8-12 Revival (17 Weeks).xlsx": "standard_block",
    "2023-12-2024-3 Bearathon NRC Half-Marathon (14 Weeks).xlsx": "standard_block",
    "2024-3-12 Hybrid Baby (40 Weeks).xlsx": "standard_block",
    "2025-2026 1st Marathon (57 Weeks).xlsx": "standard_block",
    # ── Lift Vault Candito formula template (4 files) ──────────────────────────
    "2020-7-9 Candito 6 Int 1.xlsx": "candito",
    "2020-9-10 Candito 6 Int_Adv Bench 2.xlsx": "candito",
    "2020-10-Fail Candito 6 Int_Adv Bench 3.xlsx": "candito",
    "2021-2-3 Candito 6 Int 4.xlsx": "candito",
    # ── One-offs ───────────────────────────────────────────────────────────────
    "2019-9-2020-7 Lifting Log.xlsx": "nuckols",
    "2020-11-2021-1 Juggernaut Method 3.1.xlsx": "juggernaut",
    "2021-11-2022-6 Idriss Kahia x Tim Kaya 22 (29 Weeks).xlsx": "idriss",
    "2021-3-Fail PRs 15 Week.xlsx": "prs",
    "2021-5-8 Mikey Pyon x Tim Summer OFS 21 (14 Weeks).xlsx": "mikey_pyon",
    "2021-8-11 Mikey Pyon x Tim Fall Comp 21 (12 Weeks).xlsx": "mikey_pyon",
}
