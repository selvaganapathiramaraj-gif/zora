"""The recommendation agent: fixed steps in code around one self-hosted model.

extract (LLM) -> map to catalogue (code) -> eligibility (code, plan facts)
-> evidence (search) -> report (code). The LLM never decides eligibility.
"""
