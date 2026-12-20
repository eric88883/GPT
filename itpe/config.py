"""Session definition. All clock times are Pacific.

The owner's session runs 06:30 to 14:00 Pacific: 450 minutes, 30 buckets of
15 minutes. The cash equity close falls at minute 390 (13:00 Pacific); the
last 60 minutes are the post-cash segment.
"""

SESSION_OPEN_PT = "06:30"
SESSION_CLOSE_PT = "14:00"
MINUTES = 450
BUCKET_MINUTES = 15
BUCKETS = MINUTES // BUCKET_MINUTES  # 30
CASH_CLOSE_MINUTE = 390
OVERNIGHT_MINUTES = 930  # 15:00 Pacific reopen to 06:30 Pacific


def minute_to_clock(minute: int) -> str:
    """Minute index within the session (0 = 06:30) to a Pacific clock string."""
    total = 6 * 60 + 30 + int(minute)
    return f"{total // 60:02d}:{total % 60:02d}"
