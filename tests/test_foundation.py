import unittest
from dataclasses import replace
from decimal import Decimal, Inexact, Rounded, localcontext
from threading import Event, Thread, current_thread

from tmo_domain.foundation import Conflict, InvalidWorkflow, SyntheticFoundation
from tmo_domain.pricing import EstimateLine, PricingError, PricingPolicy, calculate_draft


def line(category: str, qty: str, unit: str, **kwargs) -> EstimateLine:
    return EstimateLine(category=category, description=category.title(),
                        quantity=Decimal(qty), unit_cost=Decimal(unit), **kwargs)


def policy(method: str = "TARGET_GROSS_MARGIN", rate: str = "0.250000",
           confirmed: bool = False) -> PricingPolicy:
    return PricingPolicy(version="synthetic-v1", method=method, rate=Decimal(rate),
                         contingency_rate=Decimal("0"), overhead_rate=Decimal("0.100000"),
                         confirmed=confirmed)


class PricingTests(unittest.TestCase):
    def setUp(self):
        self.lines = (
            line("LABOR", "10", "60", labor_base_rate=Decimal("48"),
                 labor_burden_amount=Decimal("12")),
            line("MATERIAL", "1", "500"),
            line("SUBCONTRACT", "1", "300"),
            line("PERMIT", "1", "100"),
        )

    def test_margin_and_markup_are_distinct(self):
        margin = calculate_draft(self.lines, policy())
        markup = calculate_draft(self.lines, policy("MARKUP"))
        self.assertEqual(margin.direct_cost, Decimal("1500.00"))
        self.assertEqual(margin.overhead_recovery, Decimal("150.00"))
        self.assertEqual(margin.price_before_tax, Decimal("2200.00"))
        self.assertEqual(markup.price_before_tax, Decimal("2062.50"))
        self.assertFalse(margin.as_json()["can_submit_or_issue"])
        self.assertIn("tax_rule_unconfirmed", margin.blockers)

    def test_binary_float_and_missing_labor_burden_are_rejected(self):
        with self.assertRaises(PricingError):
            calculate_draft((EstimateLine("MATERIAL", "bad", 1.1, 2.0),), policy())
        with self.assertRaises(PricingError):
            calculate_draft((line("LABOR", "1", "60"),), policy())

    def test_nonlabor_line_rejects_labor_fields_even_when_nonfinite(self):
        with self.assertRaises(PricingError):
            calculate_draft((line("MATERIAL", "1", "10",
                                  labor_base_rate=Decimal("NaN")),), policy())

    def test_margin_one_and_excess_input_scale_rejected(self):
        with self.assertRaises(PricingError):
            calculate_draft(self.lines, policy(rate="1.000000"))
        with self.assertRaises(PricingError):
            calculate_draft((line("MATERIAL", "0.33333", "3"),), policy())

    def test_fractional_quantity_uses_decimal_context(self):
        result = calculate_draft((line("MATERIAL", "0.3333", "3.0000"),),
                                 PricingPolicy(version="synthetic-thirds", method="MARKUP",
                                               rate=Decimal("0"), contingency_rate=Decimal("0"),
                                               overhead_rate=Decimal("0")))
        self.assertEqual(result.direct_precont, Decimal("1.00"))
        self.assertEqual(result.trace_price, Decimal("0.999900000000"))

    def test_half_cent_rounding_and_overhead_base(self):
        result = calculate_draft((line("MATERIAL", "1.0000", "0.0050"),),
                                 PricingPolicy(version="synthetic-rounding", method="MARKUP",
                                               rate=Decimal("0"), contingency_rate=Decimal("0"),
                                               overhead_rate=Decimal("0")))
        self.assertEqual(result.price_before_tax, Decimal("0.01"))
        result2 = calculate_draft((line("MATERIAL", "1", "100"),),
                                  PricingPolicy(version="synthetic-cost-bases", method="MARKUP",
                                                rate=Decimal("0"), contingency_rate=Decimal("0.100000"),
                                                overhead_rate=Decimal("0.100000")))
        self.assertEqual(result2.direct_cost, Decimal("110.00"))
        self.assertEqual(result2.overhead_recovery, Decimal("11.00"))
        self.assertEqual(result2.price_before_tax, Decimal("121.00"))

    def test_rounded_components_show_reconciliation_adjustment(self):
        result = calculate_draft((line("MATERIAL", "0.0150", "1.0000"),),
                                 PricingPolicy(version="synthetic-adjustment", method="MARKUP",
                                               rate=Decimal("0"), contingency_rate=Decimal("0"),
                                               overhead_rate=Decimal("1.000000")))
        self.assertEqual(result.direct_cost, Decimal("0.02"))
        self.assertEqual(result.overhead_recovery, Decimal("0.02"))
        self.assertEqual(result.cost_base_display_adjustment, Decimal("-0.01"))
        self.assertEqual(result.priced_cost_base, Decimal("0.03"))
        self.assertEqual(result.direct_cost + result.overhead_recovery
                         + result.cost_base_display_adjustment, result.priced_cost_base)

    def test_confirmation_flag_cannot_enable_release(self):
        result = calculate_draft(self.lines, policy(confirmed=True))
        self.assertFalse(result.as_json()["can_submit_or_issue"])
        self.assertIn("approval_rules_unconfirmed", result.blockers)

    def test_validation_and_calculation_ignore_callers_decimal_context(self):
        sample = line("LABOR", "10", "60", labor_base_rate=Decimal("48"),
                      labor_burden_amount=Decimal("12"))
        expected = calculate_draft((sample,), policy())
        with localcontext() as caller_context:
            caller_context.prec = 2
            caller_context.traps[Inexact] = True
            caller_context.traps[Rounded] = True
            sample.validate()
            policy().validate()
            self.assertEqual(calculate_draft((sample,), policy()), expected)
            self.assertEqual(caller_context.prec, 2)
            self.assertTrue(caller_context.traps[Inexact])
            self.assertTrue(caller_context.traps[Rounded])

    def test_source_note_and_policy_version_match_storage_bounds(self):
        with self.assertRaises(PricingError):
            line("MATERIAL", "1", "1", source_note="x" * 501).validate()
        for version in ("", "  ", "v" * 81):
            with self.subTest(version_length=len(version)):
                with self.assertRaises(PricingError):
                    replace(policy(), version=version).validate()
        replace(policy(), version="v" * 80).validate()
        line("MATERIAL", "1", "1", source_note="x" * 500).validate()


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.store = SyntheticFoundation()
        self.customer = self.store.create_customer("Synthetic Homeowner", "demo@example.invalid")
        self.property = self.store.add_property(self.customer.id, "10 Example Street")
        self.job = self.store.create_job(self.customer.id, self.property.id, "BOILER",
                                         "Replace sample circulator")

    def test_customer_property_job_and_duplicate_guard(self):
        self.assertEqual(self.job.customer_id, self.customer.id)
        second_property = self.store.add_property(self.customer.id, "20 Second Street")
        self.assertEqual({p.id for p in self.store.list_properties(self.customer.id)},
                         {self.property.id, second_property.id})
        with self.assertRaises(Conflict):
            self.store.create_customer("Other", "demo@example.invalid")
        same_name = self.store.create_customer("Synthetic Homeowner", "another@example.invalid")
        self.assertNotEqual(same_name.id, self.customer.id)
        self.assertEqual(len(self.store.duplicate_candidates(name="Synthetic Homeowner")), 2)
        other = self.store.create_customer("Other")
        with self.assertRaises(InvalidWorkflow):
            self.store.create_job(other.id, self.property.id, "HVAC", "Cross-link")

    def test_draft_revision_copy_freezes_prior(self):
        estimate, draft = self.store.create_estimate(self.job.id)
        edited = self.store.update_draft(draft.id, 1, "Sample estimate",
                                         (line("MATERIAL", "2", "25"),), policy(confirmed=True))
        self.assertEqual(edited.version, 2)
        self.assertFalse(edited.policy.confirmed)
        self.assertEqual(self.store.calculate(draft.id).price_before_tax, Decimal("73.33"))
        next_revision = self.store.new_revision(estimate.id, draft.id, edited.version)
        self.assertEqual(next_revision.revision_no, 2)
        self.assertEqual(self.store.revisions[draft.id].state, "SUPERSEDED")
        self.assertEqual(next_revision.lines, edited.lines)
        with self.assertRaises(Conflict):
            self.store.update_draft(draft.id, 3, "Changed", (), None)

    def test_stale_edit_conflicts(self):
        _, draft = self.store.create_estimate(self.job.id)
        with self.assertRaises(Conflict):
            self.store.update_draft(draft.id, 99, "Sample", (), None)

    def test_stale_revision_copy_conflicts(self):
        estimate, draft = self.store.create_estimate(self.job.id)
        self.store.update_draft(draft.id, draft.version, "Editor two changed scope", (), None)
        with self.assertRaises(Conflict):
            self.store.new_revision(estimate.id, draft.id, draft.version)
        self.assertEqual(self.store.revisions[draft.id].state, "DRAFT")

    def test_contact_bounds_reject_without_creating_partial_records(self):
        before = self.store.list_customers()
        for email, phone in (("e" * 255, ""), ("", "p" * 41)):
            with self.subTest(email_length=len(email), phone_length=len(phone)):
                with self.assertRaises(InvalidWorkflow):
                    self.store.create_customer("Synthetic boundary", email, phone)
                self.assertEqual(self.store.list_customers(), before)
        accepted = self.store.create_customer("Synthetic boundary", "e" * 254, "p" * 40)
        self.assertEqual((len(accepted.email), len(accepted.phone)), (254, 40))

    def test_invalid_draft_metadata_does_not_mutate_revision(self):
        _, draft = self.store.create_estimate(self.job.id)
        attempts = (
            ((line("MATERIAL", "1", "1", source_note="x" * 501),), policy()),
            ((line("MATERIAL", "1", "1"),), replace(policy(), version=" ")),
        )
        for lines, pricing_policy in attempts:
            with self.assertRaises(PricingError):
                self.store.update_draft(draft.id, draft.version, "Sample", lines, pricing_policy)
            self.assertEqual(self.store.get_revision(draft.id), draft)

    def test_filtered_reads_hold_snapshot_while_writer_waits(self):
        # Pause a real dictionary iterator to deterministically expose the former
        # read/write race; no timing-dependent bulk stress or CPython lock hooks.
        for collection_name in ("properties", "jobs"):
            with self.subTest(collection=collection_name):
                store = SyntheticFoundation()
                customer = store.create_customer("Synthetic concurrency")
                prop = store.add_property(customer.id, "10 Synthetic Street")
                job = store.create_job(customer.id, prop.id, "HVAC", "Synthetic scope")
                reading, resume, writing, written = Event(), Event(), Event(), Event()
                errors, results = [], []

                class PausingValues(dict):
                    def values(self):
                        for position, value in enumerate(super().values()):
                            yield value
                            if position == 0 and current_thread() is reader_thread:
                                reading.set()
                                if not resume.wait(5):
                                    raise RuntimeError("synthetic reader was not resumed")

                setattr(store, collection_name, PausingValues(getattr(store, collection_name)))

                def reader():
                    try:
                        results.extend(store.list_properties(customer.id) if collection_name == "properties"
                                       else store.list_jobs_by_ids(frozenset({job.id})))
                    except Exception as exc:
                        errors.append(exc)

                def writer():
                    writing.set()
                    try:
                        if collection_name == "properties":
                            store.add_property(customer.id, "20 Synthetic Street")
                        else:
                            store.create_job(customer.id, prop.id, "HVAC", "Synthetic second scope")
                    except Exception as exc:
                        errors.append(exc)
                    finally:
                        written.set()

                reader_thread, writer_thread = Thread(target=reader), Thread(target=writer)
                reader_thread.start()
                try:
                    self.assertTrue(reading.wait(5), "reader did not reach its iterator")
                    writer_thread.start()
                    self.assertTrue(writing.wait(5), "writer did not attempt its mutation")
                    self.assertFalse(written.wait(0.2), "writer mutated an active read snapshot")
                finally:
                    resume.set()
                    reader_thread.join(5)
                    if writer_thread.ident is not None:
                        writer_thread.join(5)
                self.assertFalse(reader_thread.is_alive())
                self.assertFalse(writer_thread.is_alive())
                self.assertEqual(errors, [])
                self.assertEqual([item.id for item in results],
                                 [prop.id if collection_name == "properties" else job.id])


if __name__ == "__main__":
    unittest.main()
