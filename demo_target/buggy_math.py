"""A tiny module with an intentional bug for the demo workflow."""


def divide(left: float, right: float) -> float:
    """Return left divided by right.

    The implementation is intentionally wrong so the automation service
    has a deterministic bug to fix during the demo.
    """

    return left * right
