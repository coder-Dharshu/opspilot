from datetime import datetime, timedelta, timezone
from typing import Any

from .config import Settings, get_settings
from .models import Order, User


class PolicyViolationError(ValueError):
    """Raised when an AI-proposed or human-submitted action violates server-side business rules."""


def validate_refund_policy(
    *,
    order: Order,
    ticket_user_id: Any,
    requested_amount_paise: int | None,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> None:
    cfg = settings or get_settings()
    current_time = now or datetime.now(timezone.utc)

    if order.user_id != ticket_user_id:
        raise PolicyViolationError("Target order does not belong to the ticket user")

    if order.status in {"refunded", "cancelled"}:
        raise PolicyViolationError(f"Order {order.id} is already in '{order.status}' status")

    if requested_amount_paise is not None and requested_amount_paise != order.amount_paise:
        raise PolicyViolationError(
            f"Requested refund ({requested_amount_paise} paise) does not match order amount ({order.amount_paise} paise)"
        )

    if order.amount_paise > cfg.max_auto_refund_paise:
        raise PolicyViolationError(
            f"Order amount ({order.amount_paise} paise) exceeds automated refund limit ({cfg.max_auto_refund_paise} paise)"
        )

    if order.status == "delivered":
        if order.delivered_at is None:
            raise PolicyViolationError("Delivered order is missing delivered_at timestamp")
        age = current_time - order.delivered_at
        if age > timedelta(days=cfg.refund_window_days):
            raise PolicyViolationError(
                f"Order delivered {age.days} days ago exceeds {cfg.refund_window_days}-day refund window"
            )
    elif order.status == "paid":
        age = current_time - order.created_at
        if age < timedelta(days=cfg.late_delivery_days):
            raise PolicyViolationError(
                f"Paid order is only {age.days} days old; late-delivery refund requires >= {cfg.late_delivery_days} days"
            )
    else:
        raise PolicyViolationError(f"Unsupported order status '{order.status}' for refund")


def validate_trial_extension_policy(
    *,
    user: User,
    extend_days: int,
    settings: Settings | None = None,
) -> None:
    cfg = settings or get_settings()
    if user.plan_tier == "enterprise":
        raise PolicyViolationError("Enterprise accounts require manual CSM handling for trial extensions")
    if extend_days < 1 or extend_days > cfg.max_trial_extend_days:
        raise PolicyViolationError(
            f"extend_days ({extend_days}) must be between 1 and {cfg.max_trial_extend_days}"
        )
