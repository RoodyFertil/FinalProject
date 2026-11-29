"""Ingredient Runway: a human-reviewed early-warning system for restaurant ingredient shortages.

Package layout follows the component list in the Solution Design Report (Section 6/7):

    C1 intake.py      Intake & Validation
    C2 db.py/store.py Inventory Record Store
    C3 evidence.py    Evidence Builder
    C4 engine.py      Runway Engine (deterministic)
    C5 explain.py     Explanation Assistant (LLM, optional) + template text
    C6 checker.py     Output Checker
    C7 review.py/web  Review Workspace
    C8 notify.py      Notification & Escalation
    C9 audit.py       Audit & Traceability Log
"""
__version__ = "1.0.0"
