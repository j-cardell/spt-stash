"""Small text helpers shared by the UI."""


def human_size(n):
    """12 bytes -> '12 B', 17448 -> '17.0 KB', 3500000 -> '3.3 MB'. Never '0.0 MB' for a small file."""
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024**3:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{n / 1024**3:.2f} GB"
