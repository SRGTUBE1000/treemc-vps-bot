def parse_duration(duration: str | None) -> int | None:
    """Parse a duration string used in deployment commands.
    
    Args:
        duration: A string such as '30m' (minutes), '2h' (hours), '1d' (days) or 'NO' for no time limit.
    
    Returns:
        The amount of seconds as int or None if the string was 'NO'.
    
    Raises:
        ValueError: if the string does not match the expected format.
    """
    if duration is None:
        return None
    dur = duration.strip().lower()
    if dur == "no" or dur == "none" or dur == "never" or dur == "inf" or dur == "infinite":
        return None
    m = re.match(r"^([0-9]+)\s*([mhd])$", dur)
    if not m:
        raise ValueError("Invalid duration format. Expected e.g. 30m, 2h, 1d, or NO")
    amount = int(m.group(1))
    unit = m.group(2)
    if unit == "m":
        return amount * 60
    if unit == "h":
        return amount * 60 * 60
    if unit == "d":
        return amount * 24 * 60 * 60
    raise ValueError("Unsupported time unit in duration")