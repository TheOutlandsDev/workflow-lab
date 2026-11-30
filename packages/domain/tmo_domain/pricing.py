"""Deterministic draft estimate calculations. No business policy is approved here."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext, Context
from typing import Literal

CENT = Decimal("0.01")
TRACE = Decimal("0.000000000001")
INPUT = Decimal("0.0001")
POLICY_RATE = Decimal("0.000001")
CONTEXT = Context(prec=34, rounding=ROUND_HALF_UP)


class PricingError(ValueError):
    pass


def decimal_value(value: str | Decimal, name: str, scale: Decimal = INPUT) -> Decimal:
    if isinstance(value, float):
        raise PricingError(f"{name}: binary float is forbidden")
    # Validation must be as deterministic as calculation, including direct calls.
    with localcontext(CONTEXT):
        try:
            result = Decimal(value)
        except (InvalidOperation, TypeError):
            raise PricingError(f"{name}: invalid decimal") from None
        try:
            if not result.is_finite() or result != result.quantize(scale):
                raise PricingError(f"{name}: nonfinite or excess precision")
        except InvalidOperation:
            raise PricingError(f"{name}: outside supported precision") from None
    return result


@dataclass(frozen=True)
class EstimateLine:
    category: Literal["LABOR", "MATERIAL", "EQUIPMENT", "SUBCONTRACT", "PERMIT", "OTHER"]
    description: str
    quantity: Decimal
    unit_cost: Decimal
    labor_base_rate: Decimal | None = None
    labor_burden_amount: Decimal | None = None
    source_note: str = ""

    def validate(self) -> None:
        if self.category not in ("LABOR", "MATERIAL", "EQUIPMENT", "SUBCONTRACT", "PERMIT", "OTHER"):
            raise PricingError("unsupported line category")
        if not self.description.strip() or len(self.description) > 500:
            raise PricingError("line description required (500 characters maximum)")
        if len(self.source_note) > 500:
            raise PricingError("line source note exceeds supported length")
        qty = decimal_value(self.quantity, "quantity")
        cost = decimal_value(self.unit_cost, "unit_cost")
        if not (Decimal("0") < qty <= Decimal("100000")):
            raise PricingError("quantity outside supported bounds")
        if not (Decimal("0") <= cost <= Decimal("1000000")):
            raise PricingError("unit_cost outside supported bounds")
        if self.category == "LABOR":
            if self.labor_base_rate is None or self.labor_burden_amount is None:
                raise PricingError("labor requires base and burden components")
            base = decimal_value(self.labor_base_rate, "labor_base_rate")
            burden = decimal_value(self.labor_burden_amount, "labor_burden_amount")
            with localcontext(CONTEXT):
                if base < 0 or burden < 0 or base + burden != cost:
                    raise PricingError("loaded labor rate must equal base plus burden")
        elif self.labor_base_rate is not None or self.labor_burden_amount is not None:
            raise PricingError("labor components are permitted only on labor lines")


@dataclass(frozen=True)
class PricingPolicy:
    version: str
    method: Literal["MARKUP", "TARGET_GROSS_MARGIN"]
    rate: Decimal
    contingency_rate: Decimal
    overhead_rate: Decimal
    contingency_basis: Literal["DIRECT_PRECONT"] = "DIRECT_PRECONT"
    overhead_basis: Literal["DIRECT_WITH_CONTINGENCY"] = "DIRECT_WITH_CONTINGENCY"
    rounding: Literal["ROUND_HALF_UP"] = "ROUND_HALF_UP"
    tax_mode: Literal["UNDETERMINED", "EXEMPT", "RULE_DEFINED"] = "UNDETERMINED"
    confirmed: bool = False

    def validate(self) -> None:
        if not self.version.strip() or len(self.version) > 80:
            raise PricingError("policy version required (80 characters maximum)")
        rate = decimal_value(self.rate, "rate", POLICY_RATE)
        contingency = decimal_value(self.contingency_rate, "contingency_rate", POLICY_RATE)
        overhead = decimal_value(self.overhead_rate, "overhead_rate", POLICY_RATE)
        if self.method == "TARGET_GROSS_MARGIN":
            if not Decimal("0") <= rate < Decimal("1"):
                raise PricingError("target gross margin must be in [0, 1)")
        elif self.method == "MARKUP":
            if not Decimal("0") <= rate <= Decimal("10"):
                raise PricingError("markup outside supported bounds")
        else:
            raise PricingError("unsupported pricing method")
        if not Decimal("0") <= contingency <= Decimal("1"):
            raise PricingError("contingency outside supported bounds")
        if not Decimal("0") <= overhead <= Decimal("1"):
            raise PricingError("overhead outside supported bounds")
        if self.contingency_basis != "DIRECT_PRECONT" or self.overhead_basis != "DIRECT_WITH_CONTINGENCY":
            raise PricingError("unsupported cost basis")
        if self.rounding != "ROUND_HALF_UP":
            raise PricingError("unsupported rounding mode")
        if self.tax_mode not in ("UNDETERMINED", "EXEMPT", "RULE_DEFINED"):
            raise PricingError("unsupported tax mode")


@dataclass(frozen=True)
class DraftCalculation:
    direct_precont: Decimal
    contingency: Decimal
    direct_cost: Decimal
    direct_display_adjustment: Decimal
    overhead_recovery: Decimal
    priced_cost_base: Decimal
    cost_base_display_adjustment: Decimal
    price_before_tax: Decimal
    trace_price: Decimal
    blockers: tuple[str, ...]
    policy_version: str

    def as_json(self) -> dict[str, object]:
        return {
            "direct_precont": f"{self.direct_precont:.2f}",
            "contingency": f"{self.contingency:.2f}",
            "direct_cost": f"{self.direct_cost:.2f}",
            "direct_display_adjustment": f"{self.direct_display_adjustment:.2f}",
            "overhead_recovery": f"{self.overhead_recovery:.2f}",
            "priced_cost_base": f"{self.priced_cost_base:.2f}",
            "cost_base_display_adjustment": f"{self.cost_base_display_adjustment:.2f}",
            "price_before_tax": f"{self.price_before_tax:.2f}",
            "trace_price": str(self.trace_price),
            "blockers": list(self.blockers),
            "policy_version": self.policy_version,
            "can_submit_or_issue": False,
        }


def calculate_draft(lines: tuple[EstimateLine, ...], policy: PricingPolicy) -> DraftCalculation:
    with localcontext(CONTEXT):
        policy.validate()
        if not lines:
            raise PricingError("at least one estimate line is required")
        for line in lines:
            line.validate()
        precont = sum((line.quantity * line.unit_cost for line in lines), Decimal("0"))
        contingency = precont * policy.contingency_rate
        direct = precont + contingency
        overhead = direct * policy.overhead_rate
        base = direct + overhead
        if policy.method == "TARGET_GROSS_MARGIN":
            price = base / (Decimal("1") - policy.rate)
        else:
            price = base * (Decimal("1") + policy.rate)
        blockers = ["pricing_policy_unconfirmed", "approval_rules_unconfirmed", "terms_unconfirmed"]
        if policy.tax_mode == "UNDETERMINED":
            blockers.append("tax_rule_unconfirmed")
        if not policy.confirmed:
            blockers.append("synthetic_preview_only")
        # Even a confirmed policy cannot release a proposal in this bounded foundation slice.
        display_precont = precont.quantize(CENT)
        display_contingency = contingency.quantize(CENT)
        display_direct = direct.quantize(CENT)
        display_overhead = overhead.quantize(CENT)
        display_base = base.quantize(CENT)
        return DraftCalculation(
            direct_precont=display_precont,
            contingency=display_contingency,
            direct_cost=display_direct,
            direct_display_adjustment=display_direct - display_precont - display_contingency,
            overhead_recovery=display_overhead,
            priced_cost_base=display_base,
            cost_base_display_adjustment=display_base - display_direct - display_overhead,
            price_before_tax=price.quantize(CENT),
            trace_price=price.quantize(TRACE),
            blockers=tuple(blockers),
            policy_version=policy.version,
        )
